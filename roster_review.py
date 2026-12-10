"""Day 3 roster validation, safe manual edits, and change-impact analysis."""
from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from database import fetch_all, get_connection


def _effective_employee_allocations(employee_id: int) -> dict[int, int]:
    """Mirror Day 2's allocation normalisation for a single employee."""
    rows = fetch_all(
        """SELECT a.id, a.allocation_pct
           FROM assignments a
           JOIN brands b ON b.id = a.brand_id AND b.active = 1
           JOIN processes p ON p.id = a.process_id AND p.active = 1
           WHERE a.employee_id = ? ORDER BY a.id""",
        (employee_id,),
    )
    if not rows:
        return {}
    weights = [max(1, int(row["allocation_pct"])) for row in rows]
    total = sum(weights)
    if total <= 100:
        return {int(row["id"]): weight for row, weight in zip(rows, weights)}
    raw = [weight * 100 / total for weight in weights]
    allocated = [int(value) for value in raw]
    remainder = 100 - sum(allocated)
    order = sorted(range(len(rows)), key=lambda i: (raw[i] - allocated[i], -i), reverse=True)
    for idx in order[:remainder]:
        allocated[idx] += 1
    return {int(row["id"]): max(1, amount) for row, amount in zip(rows, allocated)}


def revalidate_roster(run_id: int) -> dict[str, Any]:
    """Rebuild all validation issues and employee-day statuses for a saved run."""
    run_rows = fetch_all("SELECT * FROM roster_runs WHERE id = ?", (run_id,))
    if not run_rows:
        raise ValueError("Roster run was not found.")
    run = run_rows[0]
    year, month = int(run["roster_year"]), int(run["roster_month"])
    start = date(year, month, 1)
    last = date(year, month, calendar.monthrange(year, month)[1])
    month_start, month_end = start.isoformat(), last.isoformat()

    rule_rows = fetch_all(
        """SELECT bp.brand_id, bp.process_id, bp.operates_sundays,
                  bp.operates_public_holidays, bp.min_staff,
                  b.name AS brand_name, p.name AS process_name
           FROM brand_processes bp
           JOIN brands b ON b.id = bp.brand_id AND b.active = 1
           JOIN processes p ON p.id = bp.process_id AND p.active = 1"""
    )
    rules = {(int(r["brand_id"]), int(r["process_id"])): dict(r) for r in rule_rows}
    holidays = {
        str(r["holiday_date"]): str(r["name"])
        for r in fetch_all(
            "SELECT holiday_date, name FROM public_holidays WHERE holiday_date BETWEEN ? AND ?",
            (month_start, month_end),
        )
    }
    weekly_offs: dict[int, set[int]] = defaultdict(set)
    for row in fetch_all("SELECT employee_id, weekday FROM employee_weekly_offs"):
        weekly_offs[int(row["employee_id"])].add(int(row["weekday"]))
    absences = {
        (int(r["employee_id"]), str(r["off_date"])): str(r["off_type"])
        for r in fetch_all(
            """SELECT employee_id, off_date, off_type FROM employee_time_off
               WHERE status = 'APPROVED' AND off_date BETWEEN ? AND ?""",
            (month_start, month_end),
        )
    }
    employees = [dict(r) for r in fetch_all(
        "SELECT id, employee_code, name, active FROM employees ORDER BY name"
    )]
    entries = [dict(r) for r in fetch_all(
        """SELECT r.id, r.work_date, r.employee_id, r.brand_id, r.process_id,
                  r.allocation_pct, e.employee_code, e.name AS employee_name, e.active AS employee_active,
                  b.name AS brand_name, p.name AS process_name,
                  a.id AS master_assignment_id
           FROM roster_entries r
           JOIN employees e ON e.id = r.employee_id
           JOIN brands b ON b.id = r.brand_id
           JOIN processes p ON p.id = r.process_id
           LEFT JOIN assignments a ON a.employee_id = r.employee_id
                AND a.brand_id = r.brand_id AND a.process_id = r.process_id
           WHERE r.run_id = ? ORDER BY r.work_date, b.name, p.name, e.name""",
        (run_id,),
    )]

    entries_by_day_pair: dict[tuple[str, int, int], list[dict[str, Any]]] = defaultdict(list)
    entries_by_employee_day: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    for entry in entries:
        entries_by_day_pair[(str(entry["work_date"]), int(entry["brand_id"]), int(entry["process_id"]))].append(entry)
        entries_by_employee_day[(int(entry["employee_id"]), str(entry["work_date"]))].append(entry)

    issues: list[tuple[str, int, int, str, str]] = []
    seen: set[tuple[str, int, int, str, str]] = set()

    def add_issue(work_date: str, brand_id: int, process_id: int, issue_type: str, message: str) -> None:
        item = (work_date, brand_id, process_id, issue_type, message)
        if item not in seen:
            seen.add(item)
            issues.append(item)

    # Validate each scheduled entry against working rules, assignments and availability.
    for entry in entries:
        work_date = str(entry["work_date"])
        day = date.fromisoformat(work_date)
        employee_id = int(entry["employee_id"])
        brand_id, process_id = int(entry["brand_id"]), int(entry["process_id"])
        pair = (brand_id, process_id)
        rule = rules.get(pair)
        brand_name = str(entry["brand_name"])
        process_name = str(entry["process_name"])
        if rule:
            if day.weekday() == 6 and not int(rule["operates_sundays"]):
                add_issue(work_date, brand_id, process_id, "NON_OPERATING_DAY",
                          f"{brand_name} / {process_name} is scheduled on a Sunday-off day.")
            if work_date in holidays and not int(rule["operates_public_holidays"]):
                add_issue(work_date, brand_id, process_id, "NON_OPERATING_DAY",
                          f"{brand_name} / {process_name} is scheduled on public holiday: {holidays[work_date]}.")
        if not entry["master_assignment_id"]:
            add_issue(work_date, brand_id, process_id, "EMPLOYEE_NOT_ASSIGNED",
                      f"{entry['employee_name']} is scheduled for {brand_name} / {process_name} but has no current master assignment.")
        if not int(entry["employee_active"]):
            add_issue(work_date, brand_id, process_id, "INACTIVE_EMPLOYEE",
                      f"Inactive employee {entry['employee_name']} remains on the roster.")
        if day.weekday() in weekly_offs.get(employee_id, set()):
            add_issue(work_date, brand_id, process_id, "EMPLOYEE_AVAILABILITY_CONFLICT",
                      f"{entry['employee_name']} is scheduled on their configured weekly off.")
        absence = absences.get((employee_id, work_date))
        if absence:
            absence_label = "approved planned leave" if absence == "PLANNED_LEAVE" else "approved comp-off"
            add_issue(work_date, brand_id, process_id, "EMPLOYEE_AVAILABILITY_CONFLICT",
                      f"{entry['employee_name']} is scheduled despite {absence_label}.")

    # Coverage validation for every operating brand/process day, including zero-entry gaps.
    day = start
    while day <= last:
        work_date = day.isoformat()
        for (brand_id, process_id), rule in rules.items():
            operates = not (day.weekday() == 6 and not int(rule["operates_sundays"]))
            operates = operates and not (work_date in holidays and not int(rule["operates_public_holidays"]))
            if not operates:
                continue
            required = max(1, int(rule["min_staff"] or 1))
            scheduled = entries_by_day_pair.get((work_date, brand_id, process_id), [])
            staff_count = len({int(item["employee_id"]) for item in scheduled})
            if staff_count < required:
                add_issue(
                    work_date, brand_id, process_id, "MISSING_COVERAGE",
                    f"{rule['brand_name']} / {rule['process_name']} has {staff_count}/{required} employees. Review availability or add a qualified backup.",
                )
        day += timedelta(days=1)

    # Detect an employee's daily assignment load exceeding 100% or duplicate process entries.
    for (employee_id, work_date), employee_entries in entries_by_employee_day.items():
        total_allocation = sum(max(0, int(item["allocation_pct"])) for item in employee_entries)
        if total_allocation > 100:
            first = employee_entries[0]
            tasks = ", ".join(f"{item['brand_name']}/{item['process_name']}" for item in employee_entries)
            add_issue(
                work_date, int(first["brand_id"]), int(first["process_id"]), "EMPLOYEE_CAPACITY_OVERLOAD",
                f"{first['employee_name']} is allocated {total_allocation}% on {work_date} across: {tasks}.",
            )
        seen_pairs: set[tuple[int, int]] = set()
        for item in employee_entries:
            pair = (int(item["brand_id"]), int(item["process_id"]))
            if pair in seen_pairs:
                add_issue(work_date, pair[0], pair[1], "DUPLICATE_ASSIGNMENT",
                          f"{item['employee_name']} has duplicate roster entries for {item['brand_name']} / {item['process_name']}.")
            seen_pairs.add(pair)

    # Refresh employee-day summary statuses from the actual roster entries and current availability.
    employee_day_rows: list[tuple[str, int, str, str]] = []
    day = start
    while day <= last:
        work_date = day.isoformat()
        for employee in employees:
            employee_id = int(employee["id"])
            assigned = entries_by_employee_day.get((employee_id, work_date), [])
            absence = absences.get((employee_id, work_date))
            availability_conflict = (
                day.weekday() in weekly_offs.get(employee_id, set()) or absence is not None
            )
            if assigned:
                status = "CONFLICT" if availability_conflict else "WORKING"
                responsibilities = "; ".join(
                    f"{item['brand_name']} / {item['process_name']}" for item in assigned
                )
                notes = f"Scheduled: {responsibilities}"
                if availability_conflict:
                    notes += ". WARNING: overlaps a weekly off or approved absence."
            elif absence == "PLANNED_LEAVE":
                status, notes = "LEAVE", "Approved planned leave."
            elif absence == "COMP_OFF":
                status, notes = "COMP-OFF", "Approved compensatory off."
            elif day.weekday() in weekly_offs.get(employee_id, set()):
                status, notes = "WEEKLY OFF", "Configured weekly off."
            elif work_date in holidays:
                status, notes = "PUBLIC HOLIDAY", holidays[work_date]
            else:
                status, notes = "NOT SCHEDULED", "Available, but no process responsibility was allocated."
            employee_day_rows.append((work_date, employee_id, status, notes))
        day += timedelta(days=1)

    issue_count = len(issues)
    old_status = str(run["status"])
    if old_status == "PUBLISHED":
        new_status = "CHANGES_REQUIRED" if issue_count else "PUBLISHED"
    else:
        new_status = "GENERATED_WITH_ISSUES" if issue_count else "GENERATED"

    with get_connection() as conn:
        conn.execute("DELETE FROM roster_issues WHERE run_id = ?", (run_id,))
        if issues:
            conn.executemany(
                """INSERT INTO roster_issues
                   (run_id, work_date, brand_id, process_id, issue_type, message)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                [(run_id, *item) for item in issues],
            )
        conn.execute("DELETE FROM roster_employee_days WHERE run_id = ?", (run_id,))
        conn.executemany(
            """INSERT INTO roster_employee_days (run_id, work_date, employee_id, status, notes)
               VALUES (?, ?, ?, ?, ?)""",
            [(run_id, *item) for item in employee_day_rows],
        )
        conn.execute(
            "UPDATE roster_runs SET issue_count = ?, status = ? WHERE id = ?",
            (issue_count, new_status, run_id),
        )
        conn.commit()

    return {"run_id": run_id, "issue_count": issue_count, "employee_days": len(employee_day_rows),
            "status": new_status}


def add_roster_assignment(run_id: int, work_date: str, employee_id: int,
                          brand_id: int, process_id: int) -> int:
    """Add a qualified employee to a date/process after checking hard constraints."""
    run_rows = fetch_all("SELECT * FROM roster_runs WHERE id = ?", (run_id,))
    if not run_rows:
        raise ValueError("Roster run was not found.")
    if run_rows[0]["status"] == "PUBLISHED":
        raise ValueError("Published rosters are locked. Generate a new draft before editing.")
    year, month = int(run_rows[0]["roster_year"]), int(run_rows[0]["roster_month"])
    target = date.fromisoformat(work_date)
    if target.year != year or target.month != month:
        raise ValueError("The selected date is outside this roster month.")

    rule_rows = fetch_all(
        """SELECT bp.*, b.name AS brand_name, p.name AS process_name
           FROM brand_processes bp JOIN brands b ON b.id = bp.brand_id
           JOIN processes p ON p.id = bp.process_id
           WHERE bp.brand_id = ? AND bp.process_id = ? AND b.active = 1 AND p.active = 1""",
        (brand_id, process_id),
    )
    if not rule_rows:
        raise ValueError("No active working rule exists for this brand/process.")
    rule = rule_rows[0]
    if target.weekday() == 6 and not int(rule["operates_sundays"]):
        raise ValueError("This brand/process does not operate on Sundays.")
    holiday_rows = fetch_all("SELECT name FROM public_holidays WHERE holiday_date = ?", (work_date,))
    if holiday_rows and not int(rule["operates_public_holidays"]):
        raise ValueError(f"This brand/process does not operate on this public holiday ({holiday_rows[0]['name']}).")

    employee_rows = fetch_all("SELECT id, name, active FROM employees WHERE id = ?", (employee_id,))
    if not employee_rows or not int(employee_rows[0]["active"]):
        raise ValueError("Choose an active employee.")
    assignment_rows = fetch_all(
        """SELECT id, allocation_pct FROM assignments
           WHERE employee_id = ? AND brand_id = ? AND process_id = ?""",
        (employee_id, brand_id, process_id),
    )
    if not assignment_rows:
        raise ValueError("This employee is not assigned to the selected brand/process. Add the master assignment first.")
    if fetch_all(
        "SELECT 1 FROM roster_entries WHERE run_id = ? AND work_date = ? AND employee_id = ? AND brand_id = ? AND process_id = ?",
        (run_id, work_date, employee_id, brand_id, process_id),
    ):
        raise ValueError("This employee is already scheduled for this responsibility on that date.")

    weekly_off_rows = fetch_all(
        "SELECT 1 FROM employee_weekly_offs WHERE employee_id = ? AND weekday = ?",
        (employee_id, target.weekday()),
    )
    if weekly_off_rows:
        raise ValueError("This employee is on a configured weekly off on that date.")
    absence_rows = fetch_all(
        """SELECT off_type FROM employee_time_off
           WHERE employee_id = ? AND off_date = ? AND status = 'APPROVED'""",
        (employee_id, work_date),
    )
    if absence_rows:
        raise ValueError(f"This employee has approved {str(absence_rows[0]['off_type']).replace('_', ' ').lower()} on that date.")

    allocation_map = _effective_employee_allocations(employee_id)
    assignment_id = int(assignment_rows[0]["id"])
    allocation = int(allocation_map.get(assignment_id, assignment_rows[0]["allocation_pct"]))
    existing = fetch_all(
        "SELECT COALESCE(SUM(allocation_pct), 0) AS total FROM roster_entries WHERE run_id = ? AND work_date = ? AND employee_id = ?",
        (run_id, work_date, employee_id),
    )
    current_load = int(existing[0]["total"])
    if current_load + allocation > 100:
        raise ValueError(f"This would allocate the employee {current_load + allocation}% on that date (maximum 100%).")

    with get_connection() as conn:
        cursor = conn.execute(
            """INSERT INTO roster_entries
               (run_id, work_date, employee_id, brand_id, process_id, allocation_pct)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (run_id, work_date, employee_id, brand_id, process_id, allocation),
        )
        conn.commit()
        return int(cursor.lastrowid)


def remove_roster_assignment(run_id: int, entry_id: int) -> None:
    """Remove an entry from an editable roster draft."""
    run_rows = fetch_all("SELECT status FROM roster_runs WHERE id = ?", (run_id,))
    if not run_rows:
        raise ValueError("Roster run was not found.")
    if run_rows[0]["status"] == "PUBLISHED":
        raise ValueError("Published rosters are locked. Create a new draft before editing.")
    with get_connection() as conn:
        conn.execute("DELETE FROM roster_entries WHERE id = ? AND run_id = ?", (entry_id, run_id))
        conn.commit()
