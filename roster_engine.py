"""Deterministic monthly roster generation with availability and coverage checks."""
from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, datetime
from typing import Any

from database import get_connection, fetch_all


def _normalised_allocations(assignments: list[dict[str, Any]]) -> dict[int, int]:
    """Scale an employee's legacy assignment percentages to 100 only for scheduling.

    The Day 1 sample data used 100% on every process assignment. When an employee
    owns several processes, those percentages are proportionally normalised for
    capacity checks; the saved master-data values are not changed.
    """
    by_employee: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for item in assignments:
        by_employee[int(item["employee_id"])].append(item)

    result: dict[int, int] = {}
    for employee_id, rows in by_employee.items():
        weights = [max(1, int(row["allocation_pct"])) for row in rows]
        total = sum(weights)
        if total <= 100:
            for row, weight in zip(rows, weights):
                result[int(row["assignment_id"])] = weight
            continue

        raw = [weight * 100 / total for weight in weights]
        floors = [int(value) for value in raw]
        remainder = 100 - sum(floors)
        order = sorted(range(len(rows)), key=lambda idx: (raw[idx] - floors[idx], -idx), reverse=True)
        for idx in order[:remainder]:
            floors[idx] += 1
        for row, value in zip(rows, floors):
            result[int(row["assignment_id"])] = max(1, value)
    return result


def generate_monthly_roster(year: int, month: int) -> dict[str, int | str]:
    """Generate and save a roster. Returns run ID and summary counts."""
    if month < 1 or month > 12:
        raise ValueError("Month must be between 1 and 12.")

    first_day = date(year, month, 1)
    last_day = date(year, month, calendar.monthrange(year, month)[1])
    start_text, end_text = first_day.isoformat(), last_day.isoformat()

    employee_rows = fetch_all("SELECT id, employee_code, name FROM employees WHERE active = 1 ORDER BY id")
    employees = [dict(row) for row in employee_rows]
    if not employees:
        raise ValueError("There are no active employees. Add employees before generating a roster.")
    employee_ids = {int(row["id"]) for row in employees}

    assignment_rows = fetch_all(
        """SELECT a.id AS assignment_id, a.employee_id, a.brand_id, a.process_id,
                  a.allocation_pct, e.employee_code, e.name AS employee_name,
                  b.name AS brand_name, pr.name AS process_name,
                  bp.operates_sundays, bp.operates_public_holidays, bp.min_staff
           FROM assignments a
           JOIN employees e ON e.id = a.employee_id AND e.active = 1
           JOIN brands b ON b.id = a.brand_id AND b.active = 1
           JOIN processes pr ON pr.id = a.process_id AND pr.active = 1
           JOIN brand_processes bp ON bp.brand_id = a.brand_id AND bp.process_id = a.process_id
           ORDER BY a.brand_id, a.process_id, a.employee_id"""
    )
    assignments = [dict(row) for row in assignment_rows]
    allocation_by_assignment = _normalised_allocations(assignments)

    assignments_by_pair: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
    rules: dict[tuple[int, int], dict[str, Any]] = {}
    for item in assignments:
        pair = (int(item["brand_id"]), int(item["process_id"]))
        assignments_by_pair[pair].append(item)
        rules[pair] = item

    # Also include configured brand/process pairs that currently have no employee assignment.
    rule_rows = fetch_all(
        """SELECT bp.brand_id, bp.process_id, bp.operates_sundays,
                  bp.operates_public_holidays, bp.min_staff, b.name AS brand_name,
                  pr.name AS process_name
           FROM brand_processes bp
           JOIN brands b ON b.id = bp.brand_id AND b.active = 1
           JOIN processes pr ON pr.id = bp.process_id AND pr.active = 1
           ORDER BY bp.brand_id, bp.process_id"""
    )
    for row in rule_rows:
        pair = (int(row["brand_id"]), int(row["process_id"]))
        if pair not in rules:
            rules[pair] = dict(row)

    weekly_off_rows = fetch_all("SELECT employee_id, weekday FROM employee_weekly_offs")
    weekly_offs: dict[int, set[int]] = defaultdict(set)
    for row in weekly_off_rows:
        weekly_offs[int(row["employee_id"])].add(int(row["weekday"]))

    time_off_rows = fetch_all(
        """SELECT employee_id, off_date, off_type FROM employee_time_off
           WHERE status = 'APPROVED' AND off_date BETWEEN ? AND ?""",
        (start_text, end_text),
    )
    time_off: dict[tuple[int, str], str] = {
        (int(row["employee_id"]), str(row["off_date"])): str(row["off_type"])
        for row in time_off_rows
    }
    holiday_rows = fetch_all(
        "SELECT holiday_date, name FROM public_holidays WHERE holiday_date BETWEEN ? AND ?",
        (start_text, end_text),
    )
    holidays = {str(row["holiday_date"]): str(row["name"]) for row in holiday_rows}

    days: list[date] = []
    cursor = first_day
    while cursor <= last_day:
        days.append(cursor)
        cursor = date.fromordinal(cursor.toordinal() + 1)

    entries: list[tuple[str, int, int, int, int]] = []
    employee_day_rows: list[tuple[str, int, str, str]] = []
    issue_rows: list[tuple[str, int, int, str, str]] = []

    # Month-to-date fairness counters rotate shared process coverage between staff.
    process_days_worked: dict[tuple[int, int, int], int] = defaultdict(int)
    employee_days_worked: dict[int, int] = defaultdict(int)

    for work_day in days:
        work_date = work_day.isoformat()
        daily_load: dict[int, int] = defaultdict(int)
        scheduled_employee_ids: set[int] = set()

        for pair in sorted(rules):
            rule = rules[pair]
            if work_day.weekday() == 6 and not int(rule["operates_sundays"]):
                continue
            if work_date in holidays and not int(rule["operates_public_holidays"]):
                continue

            required = max(1, int(rule["min_staff"] or 1))
            candidates = assignments_by_pair.get(pair, [])
            if not candidates:
                issue_rows.append((work_date, pair[0], pair[1], "NO_ASSIGNED_EMPLOYEE",
                                   f"{rule['brand_name']} / {rule['process_name']} requires {required} employee(s), but no employee is assigned."))
                continue

            eligible: list[dict[str, Any]] = []
            blocked_by_availability = 0
            blocked_by_capacity = 0
            for candidate in candidates:
                employee_id = int(candidate["employee_id"])
                if work_day.weekday() in weekly_offs.get(employee_id, set()):
                    blocked_by_availability += 1
                    continue
                absence = time_off.get((employee_id, work_date))
                if absence:
                    blocked_by_availability += 1
                    continue
                allocation = allocation_by_assignment.get(int(candidate["assignment_id"]), int(candidate["allocation_pct"]))
                if daily_load[employee_id] + allocation > 100:
                    blocked_by_capacity += 1
                    continue
                eligible.append(candidate)

            eligible.sort(
                key=lambda item: (
                    process_days_worked[(pair[0], pair[1], int(item["employee_id"]))],
                    employee_days_worked[int(item["employee_id"])],
                    daily_load[int(item["employee_id"])],
                    int(item["employee_id"]),
                )
            )
            selected = eligible[:required]
            for candidate in selected:
                employee_id = int(candidate["employee_id"])
                allocation = allocation_by_assignment.get(int(candidate["assignment_id"]), int(candidate["allocation_pct"]))
                daily_load[employee_id] += allocation
                scheduled_employee_ids.add(employee_id)
                process_days_worked[(pair[0], pair[1], employee_id)] += 1
                entries.append((work_date, employee_id, pair[0], pair[1], allocation))

            if len(selected) < required:
                if blocked_by_capacity:
                    issue_type = "CAPACITY_LIMIT"
                    explanation = "Some otherwise available employees exceeded their 100% daily allocation after other assignments."
                elif blocked_by_availability:
                    issue_type = "NO_AVAILABLE_EMPLOYEE"
                    explanation = "Assigned employees are on weekly off or approved leave/comp-off."
                else:
                    issue_type = "INSUFFICIENT_STAFF"
                    explanation = "There are fewer assigned employees than the minimum staffing requirement."
                issue_rows.append((work_date, pair[0], pair[1], issue_type,
                                   f"{rule['brand_name']} / {rule['process_name']}: coverage is {len(selected)}/{required}. {explanation}"))

        for employee in employees:
            employee_id = int(employee["id"])
            absence = time_off.get((employee_id, work_date))
            if employee_id in scheduled_employee_ids:
                status, notes = "WORKING", "Assigned to one or more brand/process responsibilities."
                employee_days_worked[employee_id] += 1
            elif absence == "PLANNED_LEAVE":
                status, notes = "LEAVE", "Approved planned leave."
            elif absence == "COMP_OFF":
                status, notes = "COMP-OFF", "Approved compensatory off."
            elif work_day.weekday() in weekly_offs.get(employee_id, set()):
                status, notes = "WEEKLY OFF", "Configured weekly off."
            elif work_date in holidays:
                status, notes = "PUBLIC HOLIDAY", holidays[work_date]
            else:
                status, notes = "NOT SCHEDULED", "Available, but no assignment was allocated for this date."
            employee_day_rows.append((work_date, employee_id, status, notes))

    with get_connection() as conn:
        cursor = conn.execute(
            "INSERT INTO roster_runs (roster_year, roster_month, status, issue_count) VALUES (?, ?, ?, ?)",
            (year, month, "GENERATED_WITH_ISSUES" if issue_rows else "GENERATED", len(issue_rows)),
        )
        run_id = int(cursor.lastrowid)
        conn.executemany(
            "INSERT INTO roster_entries (run_id, work_date, employee_id, brand_id, process_id, allocation_pct) VALUES (?, ?, ?, ?, ?, ?)",
            [(run_id, *row) for row in entries],
        )
        conn.executemany(
            "INSERT INTO roster_employee_days (run_id, work_date, employee_id, status, notes) VALUES (?, ?, ?, ?, ?)",
            [(run_id, *row) for row in employee_day_rows],
        )
        conn.executemany(
            "INSERT INTO roster_issues (run_id, work_date, brand_id, process_id, issue_type, message) VALUES (?, ?, ?, ?, ?, ?)",
            [(run_id, *row) for row in issue_rows],
        )
        conn.commit()

    return {
        "run_id": run_id,
        "scheduled_entries": len(entries),
        "issue_count": len(issue_rows),
        "employee_days": len(employee_day_rows),
        "days_in_month": len(days),
    }
