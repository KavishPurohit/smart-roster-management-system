from __future__ import annotations

import calendar
from datetime import date

import pandas as pd
import streamlit as st

from database import execute, execute_many, fetch_all, init_db
from roster_engine import generate_monthly_roster
from roster_review import add_roster_assignment, remove_roster_assignment, revalidate_roster

st.set_page_config(page_title="Smart Roster Management", page_icon="📅", layout="wide")
init_db()

st.title("📅 Smart Roster Management System")
st.caption("DataStraw internship assessment")

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
WEEKDAY_TO_NUMBER = {name: index for index, name in enumerate(WEEKDAYS)}


def df_query(sql: str, params: tuple = ()) -> pd.DataFrame:
    rows = fetch_all(sql, params)
    return pd.DataFrame([dict(row) for row in rows])


def show_empty(message: str) -> None:
    st.info(message)


def active_employee_options() -> tuple[list[str], dict[str, int]]:
    rows = fetch_all("SELECT id, employee_code, name FROM employees WHERE active = 1 ORDER BY name")
    labels = [f"{r['employee_code']} – {r['name']}" for r in rows]
    return labels, {f"{r['employee_code']} – {r['name']}": int(r["id"]) for r in rows}


def active_brand_options() -> tuple[list[str], dict[str, int]]:
    rows = fetch_all("SELECT id, name FROM brands WHERE active = 1 ORDER BY name")
    return [r["name"] for r in rows], {r["name"]: int(r["id"]) for r in rows}


def active_process_options() -> tuple[list[str], dict[str, int]]:
    rows = fetch_all("SELECT id, name FROM processes WHERE active = 1 ORDER BY name")
    return [r["name"] for r in rows], {r["name"]: int(r["id"]) for r in rows}


pages = [
    "Overview", "Employees", "Pods", "Brands", "Processes", "Assignments",
    "Working Rules", "Availability", "Roster Generator", "Roster Review & Editing", "Change Impact",
]
page = st.sidebar.radio("Navigation", pages)
st.sidebar.divider()
st.sidebar.caption("Manage your team, scheduling rules and rosters")

if page == "Overview":
    employees = df_query("SELECT COUNT(*) AS n FROM employees WHERE active = 1").iloc[0, 0]
    brands = df_query("SELECT COUNT(*) AS n FROM brands WHERE active = 1").iloc[0, 0]
    processes = df_query("SELECT COUNT(*) AS n FROM processes WHERE active = 1").iloc[0, 0]
    pods = df_query("SELECT COUNT(*) AS n FROM pods WHERE active = 1").iloc[0, 0]
    assignments = df_query("SELECT COUNT(*) AS n FROM assignments").iloc[0, 0]
    rules = df_query("SELECT COUNT(*) AS n FROM brand_processes").iloc[0, 0]
    weekly_offs = df_query("SELECT COUNT(*) AS n FROM employee_weekly_offs").iloc[0, 0]

    metric_cols = st.columns(7)
    labels = ["Active employees", "Active brands", "Processes", "Pods", "Assignments", "Brand/process rules", "Weekly offs"]
    values = [employees, brands, processes, pods, assignments, rules, weekly_offs]
    for col, label, value in zip(metric_cols, labels, values):
        col.metric(label, int(value))

    st.subheader("Brand staffing overview")
    staffing = df_query(
        """SELECT b.name AS Brand, COUNT(DISTINCT a.employee_id) AS Employees,
                  COUNT(DISTINCT a.process_id) AS Processes
           FROM brands b LEFT JOIN assignments a ON a.brand_id = b.id
           WHERE b.active = 1 GROUP BY b.id, b.name ORDER BY b.name"""
    )
    st.dataframe(staffing, use_container_width=True, hide_index=True)
    st.info("Configure employees, brands, processes, operating rules and availability, then generate and review monthly rosters. "
            "Resolve coverage warnings before publishing a roster.")

elif page == "Employees":
    st.header("Employee management")
    with st.expander("➕ Add employee"):
        pod_rows = fetch_all("SELECT id, name FROM pods WHERE active = 1 ORDER BY name")
        pod_map = {r["name"]: int(r["id"]) for r in pod_rows}
        with st.form("add_employee_form"):
            name = st.text_input("Full name")
            email = st.text_input("Email")
            pod_name = st.selectbox("Pod", list(pod_map) if pod_map else ["No pods available"])
            submitted = st.form_submit_button("Add employee", type="primary")
            if submitted:
                if not name.strip() or not email.strip() or "@" not in email:
                    st.error("Enter a name and a valid email address.")
                elif not pod_map:
                    st.error("Create a pod before adding an employee.")
                else:
                    next_id = int(df_query("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM employees").iloc[0, 0])
                    try:
                        execute(
                            "INSERT INTO employees (employee_code, name, email, pod_id) VALUES (?, ?, ?, ?)",
                            (f"DS{next_id:03d}", name.strip(), email.strip().lower(), pod_map[pod_name]),
                        )
                        st.success(f"Added {name.strip()}.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Could not add employee: {exc}")

    employee_df = df_query(
        """SELECT e.id, e.employee_code AS Code, e.name AS Name, e.email AS Email,
                  COALESCE(p.name, 'Unassigned') AS Pod, e.active AS Active
           FROM employees e LEFT JOIN pods p ON p.id = e.pod_id ORDER BY e.id"""
    )
    st.dataframe(employee_df.drop(columns=["id"]), use_container_width=True, hide_index=True)

    st.subheader("Edit or deactivate an employee")
    ids = fetch_all("SELECT id, employee_code, name FROM employees ORDER BY name")
    if ids:
        employee_map = {f"{r['employee_code']} – {r['name']}": int(r["id"]) for r in ids}
        selected_label = st.selectbox("Select employee", list(employee_map))
        selected_id = employee_map[selected_label]
        current = fetch_all("SELECT * FROM employees WHERE id = ?", (selected_id,))[0]
        pod_rows = fetch_all("SELECT id, name FROM pods WHERE active = 1 ORDER BY name")
        pod_map = {r["name"]: int(r["id"]) for r in pod_rows}
        current_pod = next((name for name, pid in pod_map.items() if pid == current["pod_id"]), None)
        with st.form("edit_employee_form"):
            new_name = st.text_input("Name", value=current["name"])
            new_email = st.text_input("Email", value=current["email"])
            pod_names = list(pod_map)
            selected_pod_index = pod_names.index(current_pod) if current_pod in pod_names else 0
            new_pod = st.selectbox("Pod", pod_names, index=selected_pod_index) if pod_names else None
            active = st.checkbox("Active", value=bool(current["active"]))
            save = st.form_submit_button("Save changes")
            if save:
                try:
                    execute(
                        "UPDATE employees SET name = ?, email = ?, pod_id = ?, active = ? WHERE id = ?",
                        (new_name.strip(), new_email.strip().lower(), pod_map[new_pod] if new_pod else None,
                         int(active), selected_id),
                    )
                    st.success("Employee updated.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not update employee: {exc}")

elif page == "Pods":
    st.header("Pod management")
    with st.expander("➕ Add pod"):
        with st.form("add_pod_form"):
            pod_name = st.text_input("Pod name")
            submitted = st.form_submit_button("Add pod", type="primary")
            if submitted:
                if not pod_name.strip():
                    st.error("Enter a pod name.")
                else:
                    try:
                        execute("INSERT INTO pods (name) VALUES (?)", (pod_name.strip(),))
                        st.success("Pod added.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Could not add pod: {exc}")
    pod_df = df_query(
        """SELECT p.id, p.name AS Pod, COALESCE(e.name, 'Not assigned') AS 'Pod Lead',
                  COUNT(DISTINCT m.id) AS 'Team Size', p.active AS Active
           FROM pods p LEFT JOIN employees e ON e.id = p.lead_employee_id
           LEFT JOIN employees m ON m.pod_id = p.id
           GROUP BY p.id, p.name, e.name, p.active ORDER BY p.name"""
    )
    st.dataframe(pod_df.drop(columns=["id"]), use_container_width=True, hide_index=True)
    st.subheader("Assign pod lead")
    pod_rows = fetch_all("SELECT id, name FROM pods ORDER BY name")
    employee_rows = fetch_all("SELECT id, employee_code, name FROM employees WHERE active = 1 ORDER BY name")
    if pod_rows and employee_rows:
        pod_map = {r["name"]: int(r["id"]) for r in pod_rows}
        emp_map = {f"{r['employee_code']} – {r['name']}": int(r["id"]) for r in employee_rows}
        with st.form("pod_lead_form"):
            selected_pod = st.selectbox("Pod", list(pod_map))
            selected_lead = st.selectbox("Pod lead", list(emp_map))
            save = st.form_submit_button("Save pod lead")
            if save:
                execute("UPDATE pods SET lead_employee_id = ? WHERE id = ?", (emp_map[selected_lead], pod_map[selected_pod]))
                st.success("Pod lead updated.")
                st.rerun()

elif page == "Brands":
    st.header("Brand management")
    with st.expander("➕ Add brand"):
        with st.form("add_brand_form"):
            brand_name = st.text_input("Brand name")
            description = st.text_area("Description", height=70)
            submitted = st.form_submit_button("Add brand", type="primary")
            if submitted:
                if not brand_name.strip():
                    st.error("Enter a brand name.")
                else:
                    try:
                        execute("INSERT INTO brands (name, description) VALUES (?, ?)", (brand_name.strip(), description.strip()))
                        st.success("Brand added.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Could not add brand: {exc}")
    brand_df = df_query(
        """SELECT b.id, b.name AS Brand, b.description AS Description,
                  COUNT(DISTINCT a.employee_id) AS Employees,
                  COUNT(DISTINCT a.process_id) AS Processes, b.active AS Active
           FROM brands b LEFT JOIN assignments a ON a.brand_id = b.id
           GROUP BY b.id, b.name, b.description, b.active ORDER BY b.name"""
    )
    st.dataframe(brand_df.drop(columns=["id"]), use_container_width=True, hide_index=True)
    st.subheader("Activate or deactivate a brand")
    brand_rows = fetch_all("SELECT id, name, active FROM brands ORDER BY name")
    if brand_rows:
        brand_map = {r["name"]: (int(r["id"]), int(r["active"])) for r in brand_rows}
        chosen = st.selectbox("Brand", list(brand_map))
        new_active = st.toggle("Brand active", value=bool(brand_map[chosen][1]))
        if st.button("Save brand status"):
            execute("UPDATE brands SET active = ? WHERE id = ?", (int(new_active), brand_map[chosen][0]))
            st.success("Brand status updated.")
            st.rerun()

elif page == "Processes":
    st.header("Process management")
    with st.expander("➕ Add process"):
        with st.form("add_process_form"):
            process_name = st.text_input("Process name")
            description = st.text_area("Description", height=70)
            submitted = st.form_submit_button("Add process", type="primary")
            if submitted:
                if not process_name.strip():
                    st.error("Enter a process name.")
                else:
                    try:
                        execute("INSERT INTO processes (name, description) VALUES (?, ?)", (process_name.strip(), description.strip()))
                        st.success("Process added.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Could not add process: {exc}")
    process_df = df_query(
        """SELECT p.id, p.name AS Process, p.description AS Description,
                  COUNT(DISTINCT a.brand_id) AS 'Brands Using It', p.active AS Active
           FROM processes p LEFT JOIN assignments a ON a.process_id = p.id
           GROUP BY p.id, p.name, p.description, p.active ORDER BY p.name"""
    )
    st.dataframe(process_df.drop(columns=["id"]), use_container_width=True, hide_index=True)

elif page == "Assignments":
    st.header("Employee-to-brand/process assignments")
    st.write("An assignment connects one employee to one process for one brand. Employees can have several process assignments, and a process can have multiple employees.")
    employee_labels, emp_map = active_employee_options()
    brand_labels, brand_map = active_brand_options()
    process_labels, process_map = active_process_options()
    if employee_labels and brand_labels and process_labels:
        with st.expander("➕ Add assignment"):
            with st.form("add_assignment_form"):
                employee_label = st.selectbox("Employee", employee_labels)
                brand_label = st.selectbox("Brand", brand_labels)
                process_label = st.selectbox("Process", process_labels)
                allocation = st.slider("Allocation (%)", min_value=1, max_value=100, value=100)
                primary = st.checkbox("Primary responsibility", value=False)
                submitted = st.form_submit_button("Create assignment", type="primary")
                if submitted:
                    try:
                        execute("INSERT OR IGNORE INTO brand_processes (brand_id, process_id) VALUES (?, ?)",
                                (brand_map[brand_label], process_map[process_label]))
                        execute(
                            "INSERT INTO assignments (employee_id, brand_id, process_id, allocation_pct, is_primary) VALUES (?, ?, ?, ?, ?)",
                            (emp_map[employee_label], brand_map[brand_label], process_map[process_label], allocation, int(primary)),
                        )
                        st.success("Assignment created.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Could not create assignment. It may already exist. Details: {exc}")
    assignments_df = df_query(
        """SELECT a.id, e.employee_code AS Code, e.name AS Employee, p.name AS Pod,
                  b.name AS Brand, pr.name AS Process, a.allocation_pct AS 'Allocation %',
                  a.is_primary AS "Primary"
           FROM assignments a JOIN employees e ON e.id = a.employee_id
           LEFT JOIN pods p ON p.id = e.pod_id
           JOIN brands b ON b.id = a.brand_id
           JOIN processes pr ON pr.id = a.process_id
           ORDER BY b.name, pr.name, e.name"""
    )
    if assignments_df.empty:
        show_empty("No assignments have been created yet.")
    else:
        st.dataframe(assignments_df.drop(columns=["id"]), use_container_width=True, hide_index=True)
        st.subheader("Remove an assignment")
        assignment_labels = {
            f"{r['Brand']} · {r['Process']} · {r['Employee']} (ID {r['id']})": int(r["id"])
            for _, r in assignments_df.iterrows()
        }
        selected = st.selectbox("Choose assignment to remove", list(assignment_labels))
        if st.button("Remove selected assignment", type="secondary"):
            execute("DELETE FROM assignments WHERE id = ?", (assignment_labels[selected],))
            st.success("Assignment removed.")
            st.rerun()

elif page == "Working Rules":
    st.header("Client-specific working rules")
    st.caption("Weekdays (Monday–Saturday) are treated as operating days. Configure Sunday and public-holiday exceptions for each brand/process.")

    brand_labels, brand_map = active_brand_options()
    process_labels, process_map = active_process_options()
    with st.expander("➕ Add a brand/process operating rule"):
        if brand_labels and process_labels:
            with st.form("add_brand_process_rule_form"):
                new_brand = st.selectbox("Brand", brand_labels, key="rule_new_brand")
                new_process = st.selectbox("Process", process_labels, key="rule_new_process")
                sunday = st.checkbox("Operates on Sundays", value=True, key="rule_new_sunday")
                holiday = st.checkbox("Operates on public holidays", value=True, key="rule_new_holiday")
                minimum = st.number_input("Minimum employees required", min_value=1, max_value=50, value=1, step=1)
                submitted = st.form_submit_button("Add operating rule", type="primary")
                if submitted:
                    try:
                        execute(
                            "INSERT INTO brand_processes (brand_id, process_id, operates_sundays, operates_public_holidays, min_staff) VALUES (?, ?, ?, ?, ?)",
                            (brand_map[new_brand], process_map[new_process], int(sunday), int(holiday), int(minimum)),
                        )
                        st.success("Operating rule added.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Could not add rule. This brand/process pair may already exist. Details: {exc}")
        else:
            st.info("Add at least one active brand and one active process first.")

    rule_df = df_query(
        """SELECT bp.id, b.name AS Brand, pr.name AS Process,
                  CASE WHEN bp.operates_sundays = 1 THEN 'Yes' ELSE 'No' END AS 'Sunday operations',
                  CASE WHEN bp.operates_public_holidays = 1 THEN 'Yes' ELSE 'No' END AS 'Public holiday operations',
                  bp.min_staff AS 'Minimum staff', COUNT(a.id) AS 'Assigned employees'
           FROM brand_processes bp JOIN brands b ON b.id = bp.brand_id
           JOIN processes pr ON pr.id = bp.process_id
           LEFT JOIN assignments a ON a.brand_id = bp.brand_id AND a.process_id = bp.process_id
           WHERE b.active = 1 AND pr.active = 1
           GROUP BY bp.id, b.name, pr.name, bp.operates_sundays, bp.operates_public_holidays, bp.min_staff
           ORDER BY b.name, pr.name"""
    )
    if rule_df.empty:
        show_empty("No brand/process rules yet. Add one above or create an employee assignment.")
    else:
        st.dataframe(rule_df.drop(columns=["id"]), use_container_width=True, hide_index=True)
        st.subheader("Edit an operating rule")
        rule_labels = {f"{r['Brand']} — {r['Process']}": int(r["id"]) for _, r in rule_df.iterrows()}
        selected_rule_label = st.selectbox("Select brand/process", list(rule_labels))
        selected_rule = fetch_all("SELECT * FROM brand_processes WHERE id = ?", (rule_labels[selected_rule_label],))[0]
        with st.form("edit_brand_process_rule_form"):
            new_sunday = st.checkbox("Operates on Sundays", value=bool(selected_rule["operates_sundays"]))
            new_holiday = st.checkbox("Operates on public holidays", value=bool(selected_rule["operates_public_holidays"]))
            new_min_staff = st.number_input("Minimum employees required", min_value=1, max_value=50,
                                             value=int(selected_rule["min_staff"]), step=1)
            save_rule = st.form_submit_button("Save working rule", type="primary")
            if save_rule:
                execute(
                    "UPDATE brand_processes SET operates_sundays = ?, operates_public_holidays = ?, min_staff = ? WHERE id = ?",
                    (int(new_sunday), int(new_holiday), int(new_min_staff), int(selected_rule["id"])),
                )
                st.success("Working rule updated.")
                st.rerun()

    st.caption("Examples: 365-day operation = Sunday Yes + Public holidays Yes; Sunday off = Sunday No; public holidays off = Public holiday No.")

elif page == "Availability":
    st.header("Employee availability")
    st.caption("Approved planned leave and comp-off block an employee from the roster. Pending or rejected requests do not block scheduling.")
    employee_labels, emp_map = active_employee_options()

    st.subheader("1. Configure weekly offs")
    if employee_labels:
        chosen_employee = st.selectbox("Employee", employee_labels, key="weekly_off_employee")
        selected_employee_id = emp_map[chosen_employee]
        current_off_rows = fetch_all("SELECT weekday FROM employee_weekly_offs WHERE employee_id = ? ORDER BY weekday", (selected_employee_id,))
        current_days = [WEEKDAYS[int(r["weekday"])] for r in current_off_rows]
        with st.form("weekly_off_form"):
            selected_days = st.multiselect("Weekly off day(s)", WEEKDAYS, default=current_days,
                                           help="Select one or more weekly off days. Clear all to leave the employee available every weekday.")
            save_offs = st.form_submit_button("Save weekly offs", type="primary")
            if save_offs:
                with __import__("database").get_connection() as conn:
                    conn.execute("DELETE FROM employee_weekly_offs WHERE employee_id = ?", (selected_employee_id,))
                    conn.executemany(
                        "INSERT INTO employee_weekly_offs (employee_id, weekday) VALUES (?, ?)",
                        [(selected_employee_id, WEEKDAY_TO_NUMBER[day]) for day in selected_days],
                    )
                    conn.commit()
                st.success(f"Weekly offs saved for {chosen_employee}.")
                st.rerun()

    st.subheader("2. Add planned leave or comp-off")
    if employee_labels:
        with st.form("time_off_form"):
            time_off_employee = st.selectbox("Employee", employee_labels, key="time_off_employee")
            off_date = st.date_input("Date", value=date.today())
            off_type_label = st.selectbox("Type", ["Planned leave", "Comp-off"])
            off_status_label = st.selectbox("Approval status", ["Approved", "Pending", "Rejected"], index=0)
            reason = st.text_input("Reason (optional)")
            add_time_off = st.form_submit_button("Save time off")
            if add_time_off:
                type_value = "PLANNED_LEAVE" if off_type_label == "Planned leave" else "COMP_OFF"
                status_value = off_status_label.upper()
                try:
                    execute(
                        "INSERT INTO employee_time_off (employee_id, off_date, off_type, status, reason) VALUES (?, ?, ?, ?, ?)",
                        (emp_map[time_off_employee], off_date.isoformat(), type_value, status_value, reason.strip()),
                    )
                    st.success("Time off saved.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not save time off. This employee may already have this type of time off on that date. Details: {exc}")

    time_off_df = df_query(
        """SELECT t.id, e.employee_code AS Code, e.name AS Employee, t.off_date AS Date,
                  CASE t.off_type WHEN 'PLANNED_LEAVE' THEN 'Planned leave' ELSE 'Comp-off' END AS Type,
                  t.status AS Status, t.reason AS Reason
           FROM employee_time_off t JOIN employees e ON e.id = t.employee_id
           ORDER BY t.off_date DESC, e.name"""
    )
    st.subheader("Time-off records")
    if time_off_df.empty:
        show_empty("No leave or comp-off records have been added yet.")
    else:
        st.dataframe(time_off_df.drop(columns=["id"]), use_container_width=True, hide_index=True)
        time_off_map = {f"{r['Date']} · {r['Employee']} · {r['Type']} · {r['Status']}": int(r["id"])
                        for _, r in time_off_df.iterrows()}
        chosen_time_off = st.selectbox("Select a time-off record to delete", list(time_off_map))
        if st.button("Delete selected time-off record"):
            execute("DELETE FROM employee_time_off WHERE id = ?", (time_off_map[chosen_time_off],))
            st.success("Time-off record deleted.")
            st.rerun()

    st.subheader("3. Public holidays")
    with st.form("public_holiday_form"):
        holiday_date = st.date_input("Holiday date", value=date.today())
        holiday_name = st.text_input("Holiday name", placeholder="e.g. Republic Day")
        add_holiday = st.form_submit_button("Add public holiday")
        if add_holiday:
            if not holiday_name.strip():
                st.error("Enter the holiday name.")
            else:
                try:
                    execute("INSERT INTO public_holidays (holiday_date, name) VALUES (?, ?)",
                            (holiday_date.isoformat(), holiday_name.strip()))
                    st.success("Public holiday added.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not add holiday. That date may already exist. Details: {exc}")
    holidays_df = df_query("SELECT id, holiday_date AS Date, name AS Holiday FROM public_holidays ORDER BY holiday_date")
    if holidays_df.empty:
        st.info("No public holidays configured yet. Add the holidays relevant to the month you plan to generate.")
    else:
        st.dataframe(holidays_df.drop(columns=["id"]), use_container_width=True, hide_index=True)
        holiday_map = {f"{r['Date']} · {r['Holiday']}": int(r["id"]) for _, r in holidays_df.iterrows()}
        chosen_holiday = st.selectbox("Select a public holiday to delete", list(holiday_map))
        if st.button("Delete selected public holiday"):
            execute("DELETE FROM public_holidays WHERE id = ?", (holiday_map[chosen_holiday],))
            st.success("Public holiday deleted.")
            st.rerun()

elif page == "Roster Generator":
    st.header("Monthly roster generator")
    st.write("Choose a month and generate a schedule using brand/process rules, assignments, weekly offs, approved leave, comp-offs and public holidays.")
    current_year = date.today().year
    years = list(range(current_year - 1, current_year + 4))
    month_names = [calendar.month_name[m] for m in range(1, 13)]
    select_cols = st.columns(2)
    selected_year = select_cols[0].selectbox("Year", years, index=years.index(current_year))
    selected_month_name = select_cols[1].selectbox("Month", month_names, index=date.today().month - 1)
    selected_month = month_names.index(selected_month_name) + 1

    if st.button("⚙️ Generate Monthly Roster", type="primary", use_container_width=True):
        try:
            summary = generate_monthly_roster(int(selected_year), int(selected_month))
            st.success(
                f"Roster generated. {summary['scheduled_entries']} process assignments created across "
                f"{summary['days_in_month']} days. Coverage issues found: {summary['issue_count']}."
            )
        except Exception as exc:
            st.error(f"Could not generate roster: {exc}")

    run_rows = fetch_all(
        """SELECT * FROM roster_runs WHERE roster_year = ? AND roster_month = ? ORDER BY id DESC LIMIT 1""",
        (int(selected_year), int(selected_month)),
    )
    if not run_rows:
        st.info("No roster has been generated for this month yet. Configure rules and availability, then click Generate Monthly Roster.")
    else:
        run = run_rows[0]
        run_id = int(run["id"])
        entry_count = int(fetch_all("SELECT COUNT(*) AS n FROM roster_entries WHERE run_id = ?", (run_id,))[0]["n"])
        status_count = int(fetch_all("SELECT COUNT(*) AS n FROM roster_employee_days WHERE run_id = ?", (run_id,))[0]["n"])
        issue_count = int(fetch_all("SELECT COUNT(*) AS n FROM roster_issues WHERE run_id = ?", (run_id,))[0]["n"])
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Process assignments", entry_count)
        m2.metric("Employee-day records", status_count)
        m3.metric("Coverage issues", issue_count)
        m4.metric("Days in month", calendar.monthrange(int(selected_year), int(selected_month))[1])
        st.caption(f"Latest run #{run_id} · Generated {run['generated_at']} · Status: {run['status']}")

        issue_df = df_query(
            """SELECT i.work_date AS Date, b.name AS Brand, p.name AS Process,
                      i.issue_type AS Type, i.message AS Issue
               FROM roster_issues i JOIN brands b ON b.id = i.brand_id
               JOIN processes p ON p.id = i.process_id
               WHERE i.run_id = ? ORDER BY i.work_date, b.name, p.name""",
            (run_id,),
        )
        if issue_df.empty:
            st.success("No coverage gaps were detected in this roster run.")
        else:
            st.warning(f"{len(issue_df)} coverage issue(s) need an operations manager's attention.")
            st.dataframe(issue_df, use_container_width=True, hide_index=True)
            st.download_button("Download coverage issues (CSV)", issue_df.to_csv(index=False).encode("utf-8"),
                               file_name=f"roster_issues_{selected_year}_{selected_month:02d}.csv", mime="text/csv")

        tabs = st.tabs(["Company daily", "Pod-wise", "Brand-wise", "Process-wise", "Employee view", "Scheduled coverage"])
        all_dates = [r["work_date"] for r in fetch_all(
            "SELECT DISTINCT work_date FROM roster_employee_days WHERE run_id = ? ORDER BY work_date", (run_id,)
        )]
        with tabs[0]:
            if all_dates:
                chosen_date = st.selectbox("Select date", all_dates, key="daily_roster_date")
                day_df = df_query(
                    """SELECT d.employee_id AS employee_id, e.employee_code AS Code, e.name AS Employee,
                              COALESCE(p.name, 'Unassigned') AS Pod, d.status AS Status, d.notes AS Notes
                       FROM roster_employee_days d JOIN employees e ON e.id = d.employee_id
                       LEFT JOIN pods p ON p.id = e.pod_id
                       WHERE d.run_id = ? AND d.work_date = ? ORDER BY e.name""",
                    (run_id, chosen_date),
                )
                task_df = df_query(
                    """SELECT e.id AS employee_id, b.name || ' / ' || pr.name AS Responsibility
                       FROM roster_entries r JOIN employees e ON e.id = r.employee_id
                       JOIN brands b ON b.id = r.brand_id JOIN processes pr ON pr.id = r.process_id
                       WHERE r.run_id = ? AND r.work_date = ? ORDER BY e.name, b.name, pr.name""",
                    (run_id, chosen_date),
                )
                if not task_df.empty:
                    task_map = task_df.groupby("employee_id")["Responsibility"].apply(lambda x: "; ".join(x)).to_dict()
                    day_df["Responsibilities"] = day_df["employee_id"].map(task_map).fillna("")
                else:
                    day_df["Responsibilities"] = ""
                st.dataframe(day_df.drop(columns=["employee_id"]), use_container_width=True, hide_index=True)
                st.download_button("Download this day's roster (CSV)", day_df.drop(columns=["employee_id"]).to_csv(index=False).encode("utf-8"),
                                   file_name=f"roster_{chosen_date}.csv", mime="text/csv")
        with tabs[1]:
            if all_dates:
                pod_date = st.selectbox("Date", all_dates, key="pod_view_date")
                pod_rows = fetch_all("SELECT id, name FROM pods WHERE active = 1 ORDER BY name")
                pod_options = ["All pods"] + [str(r["name"]) for r in pod_rows]
                chosen_pod = st.selectbox("Pod", pod_options, key="pod_view_filter")
                params = [run_id, pod_date]
                pod_filter = ""
                if chosen_pod != "All pods":
                    pod_filter = " AND p.name = ?"
                    params.append(chosen_pod)
                pod_df = df_query(
                    f"""SELECT COALESCE(p.name, 'Unassigned') AS Pod, e.employee_code AS Code,
                               e.name AS Employee, d.status AS Status,
                               COALESCE(GROUP_CONCAT(b.name || ' / ' || pr.name, '; '), '') AS Responsibilities
                        FROM roster_employee_days d JOIN employees e ON e.id = d.employee_id
                        LEFT JOIN pods p ON p.id = e.pod_id
                        LEFT JOIN roster_entries r ON r.run_id = d.run_id AND r.work_date = d.work_date AND r.employee_id = d.employee_id
                        LEFT JOIN brands b ON b.id = r.brand_id LEFT JOIN processes pr ON pr.id = r.process_id
                        WHERE d.run_id = ? AND d.work_date = ? {pod_filter}
                        GROUP BY p.name, e.id, e.employee_code, e.name, d.status ORDER BY Pod, Employee""",
                    tuple(params),
                )
                st.dataframe(pod_df, use_container_width=True, hide_index=True)
        with tabs[2]:
            brand_rows = fetch_all("SELECT id, name FROM brands WHERE active = 1 ORDER BY name")
            if brand_rows and all_dates:
                brand_view_map = {str(r["name"]): int(r["id"]) for r in brand_rows}
                chosen_brand = st.selectbox("Brand", list(brand_view_map), key="brand_roster_view")
                brand_df = df_query(
                    """SELECT r.work_date AS Date, pr.name AS Process,
                              GROUP_CONCAT(e.name, ', ') AS Employees,
                              COUNT(DISTINCT e.id) AS 'Scheduled staff', bp.min_staff AS 'Required staff'
                       FROM roster_entries r JOIN employees e ON e.id = r.employee_id
                       JOIN processes pr ON pr.id = r.process_id
                       JOIN brand_processes bp ON bp.brand_id = r.brand_id AND bp.process_id = r.process_id
                       WHERE r.run_id = ? AND r.brand_id = ?
                       GROUP BY r.work_date, r.process_id, pr.name, bp.min_staff
                       ORDER BY r.work_date, pr.name""",
                    (run_id, brand_view_map[chosen_brand]),
                )
                st.dataframe(brand_df, use_container_width=True, hide_index=True)
                if brand_df.empty:
                    st.info("No roster assignments for this brand in the selected month.")
        with tabs[3]:
            process_rows = fetch_all("SELECT id, name FROM processes WHERE active = 1 ORDER BY name")
            if process_rows and all_dates:
                process_view_map = {str(r["name"]): int(r["id"]) for r in process_rows}
                chosen_process = st.selectbox("Process", list(process_view_map), key="process_roster_view")
                process_df = df_query(
                    """SELECT r.work_date AS Date, b.name AS Brand,
                              GROUP_CONCAT(e.name, ', ') AS Employees,
                              COUNT(DISTINCT e.id) AS 'Scheduled staff', bp.min_staff AS 'Required staff'
                       FROM roster_entries r JOIN employees e ON e.id = r.employee_id
                       JOIN brands b ON b.id = r.brand_id
                       JOIN brand_processes bp ON bp.brand_id = r.brand_id AND bp.process_id = r.process_id
                       WHERE r.run_id = ? AND r.process_id = ?
                       GROUP BY r.work_date, r.brand_id, b.name, bp.min_staff
                       ORDER BY r.work_date, b.name""",
                    (run_id, process_view_map[chosen_process]),
                )
                st.dataframe(process_df, use_container_width=True, hide_index=True)
                if process_df.empty:
                    st.info("No roster assignments for this process in the selected month.")
        with tabs[4]:
            all_employee_rows = fetch_all(
                """SELECT DISTINCT e.id, e.employee_code, e.name FROM roster_employee_days d
                   JOIN employees e ON e.id = d.employee_id WHERE d.run_id = ? ORDER BY e.name""", (run_id,)
            )
            if all_employee_rows:
                emp_view_map = {f"{r['employee_code']} – {r['name']}": int(r["id"]) for r in all_employee_rows}
                chosen_emp_view = st.selectbox("Select employee", list(emp_view_map), key="employee_roster_view")
                emp_view_df = df_query(
                    """SELECT d.work_date AS Date, d.status AS Status, d.notes AS Notes,
                              COALESCE(GROUP_CONCAT(b.name || ' / ' || pr.name, '; '), '') AS Responsibilities
                       FROM roster_employee_days d
                       LEFT JOIN roster_entries r ON r.run_id = d.run_id AND r.work_date = d.work_date AND r.employee_id = d.employee_id
                       LEFT JOIN brands b ON b.id = r.brand_id
                       LEFT JOIN processes pr ON pr.id = r.process_id
                       WHERE d.run_id = ? AND d.employee_id = ?
                       GROUP BY d.work_date, d.status, d.notes ORDER BY d.work_date""",
                    (run_id, emp_view_map[chosen_emp_view]),
                )
                emp_view_df["Day"] = pd.to_datetime(emp_view_df["Date"]).dt.day_name()
                st.dataframe(emp_view_df[["Date", "Day", "Status", "Responsibilities", "Notes"]],
                             use_container_width=True, hide_index=True)
        with tabs[5]:
            coverage_df = df_query(
                """SELECT r.work_date AS Date, b.name AS Brand, p.name AS Process,
                          COUNT(DISTINCT r.employee_id) AS 'Scheduled staff', bp.min_staff AS 'Required staff'
                   FROM roster_entries r JOIN brands b ON b.id = r.brand_id
                   JOIN processes p ON p.id = r.process_id
                   JOIN brand_processes bp ON bp.brand_id = r.brand_id AND bp.process_id = r.process_id
                   WHERE r.run_id = ?
                   GROUP BY r.work_date, r.brand_id, r.process_id, b.name, p.name, bp.min_staff
                   ORDER BY r.work_date, b.name, p.name""",
                (run_id,),
            )
            if coverage_df.empty:
                show_empty("No process assignments were scheduled for this run.")
            else:
                st.dataframe(coverage_df, use_container_width=True, hide_index=True)
                st.download_button("Download scheduled coverage (CSV)", coverage_df.to_csv(index=False).encode("utf-8"),
                                   file_name=f"roster_coverage_{selected_year}_{selected_month:02d}.csv", mime="text/csv")

elif page == "Roster Review & Editing":
    st.header("Roster review and manual editing")
    st.caption("Revalidate a generated roster, add or remove an assigned employee on a specific date, and publish only after all mandatory issues are resolved.")
    run_rows = fetch_all("SELECT * FROM roster_runs ORDER BY roster_year DESC, roster_month DESC, id DESC")
    if not run_rows:
        st.info("Generate a roster first in the Roster Generator section.")
    else:
        run_labels = {f"Run #{int(r['id'])} · {int(r['roster_year'])}-{int(r['roster_month']):02d} · {r['status']} · {r['generated_at']}": int(r["id"]) for r in run_rows}
        chosen_run_label = st.selectbox("Roster run", list(run_labels), key="review_run_selector")
        chosen_run_id = run_labels[chosen_run_label]
        chosen_run = next(r for r in run_rows if int(r["id"]) == chosen_run_id)
        before_issues = int(chosen_run["issue_count"])
        rr1, rr2, rr3 = st.columns(3)
        rr1.metric("Saved status", str(chosen_run["status"]))
        rr2.metric("Recorded issues", before_issues)
        rr3.metric("Scheduled assignments", int(fetch_all("SELECT COUNT(*) AS n FROM roster_entries WHERE run_id = ?", (chosen_run_id,))[0]["n"]))
        if st.button("🔎 Revalidate roster against current rules", type="primary"):
            result = revalidate_roster(chosen_run_id)
            st.success(f"Validation complete: {result['issue_count']} issue(s). Status: {result['status']}.")
            st.rerun()

        chosen_year, chosen_month = int(chosen_run["roster_year"]), int(chosen_run["roster_month"])
        first_date = date(chosen_year, chosen_month, 1)
        last_date = date(chosen_year, chosen_month, calendar.monthrange(chosen_year, chosen_month)[1])
        st.subheader("Manual schedule editor")
        if chosen_run["status"] == "PUBLISHED":
            st.info("This roster is published and locked. Make changes in a new generated draft.")
        else:
            edit_date = st.date_input("Work date", value=first_date, min_value=first_date, max_value=last_date, key="manual_edit_date")
            rule_rows = fetch_all(
                """SELECT bp.brand_id, bp.process_id, b.name AS brand_name, p.name AS process_name
                   FROM brand_processes bp JOIN brands b ON b.id = bp.brand_id
                   JOIN processes p ON p.id = bp.process_id
                   WHERE b.active = 1 AND p.active = 1 ORDER BY b.name, p.name"""
            )
            rule_map = {f"{r['brand_name']} — {r['process_name']}": (int(r["brand_id"]), int(r["process_id"])) for r in rule_rows}
            if rule_map:
                chosen_pair_label = st.selectbox("Brand / process", list(rule_map), key="manual_edit_pair")
                edit_brand_id, edit_process_id = rule_map[chosen_pair_label]
                current_entry_df = df_query(
                    """SELECT r.id AS EntryID, e.employee_code AS Code, e.name AS Employee, r.allocation_pct AS 'Allocation %'
                       FROM roster_entries r JOIN employees e ON e.id = r.employee_id
                       WHERE r.run_id = ? AND r.work_date = ? AND r.brand_id = ? AND r.process_id = ?
                       ORDER BY e.name""",
                    (chosen_run_id, edit_date.isoformat(), edit_brand_id, edit_process_id),
                )
                st.markdown("**Currently scheduled employees**")
                if current_entry_df.empty:
                    st.info("No employee is currently scheduled for this brand/process on this date.")
                else:
                    st.dataframe(current_entry_df.drop(columns=["EntryID"]), use_container_width=True, hide_index=True)
                    remove_map = {f"{r['Code']} — {r['Employee']} (entry {int(r['EntryID'])})": int(r["EntryID"])
                                  for _, r in current_entry_df.iterrows()}
                    with st.form("remove_roster_entry_form"):
                        remove_label = st.selectbox("Remove scheduled responsibility", list(remove_map))
                        remove_clicked = st.form_submit_button("Remove selected responsibility")
                    if remove_clicked:
                        try:
                            remove_roster_assignment(chosen_run_id, remove_map[remove_label])
                            result = revalidate_roster(chosen_run_id)
                            st.warning(f"Responsibility removed. Revalidation found {result['issue_count']} issue(s).")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Could not remove responsibility: {exc}")

                candidate_rows = fetch_all(
                    """SELECT e.id, e.employee_code, e.name
                       FROM assignments a JOIN employees e ON e.id = a.employee_id
                       WHERE a.brand_id = ? AND a.process_id = ? AND e.active = 1
                         AND NOT EXISTS (
                           SELECT 1 FROM roster_entries r WHERE r.run_id = ? AND r.work_date = ?
                             AND r.brand_id = ? AND r.process_id = ? AND r.employee_id = e.id
                         )
                       ORDER BY e.name""",
                    (edit_brand_id, edit_process_id, chosen_run_id, edit_date.isoformat(), edit_brand_id, edit_process_id),
                )
                st.markdown("**Add an assigned employee**")
                if candidate_rows:
                    candidate_map = {f"{r['employee_code']} — {r['name']}": int(r["id"]) for r in candidate_rows}
                    with st.form("add_roster_entry_form"):
                        candidate_label = st.selectbox("Eligible master-data assignment", list(candidate_map))
                        add_clicked = st.form_submit_button("Add employee to this date")
                    if add_clicked:
                        try:
                            add_roster_assignment(chosen_run_id, edit_date.isoformat(), candidate_map[candidate_label], edit_brand_id, edit_process_id)
                            result = revalidate_roster(chosen_run_id)
                            st.success(f"Employee added. Revalidation found {result['issue_count']} issue(s).")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Could not add employee: {exc}")
                else:
                    st.caption("No other active master-data assignees are available to add for this date/process.")
            else:
                st.info("No active brand/process rules are available to edit.")

        latest_issues = df_query(
            """SELECT i.work_date AS Date, b.name AS Brand, p.name AS Process,
                      i.issue_type AS Type, i.message AS Issue
               FROM roster_issues i JOIN brands b ON b.id = i.brand_id
               JOIN processes p ON p.id = i.process_id
               WHERE i.run_id = ? ORDER BY i.work_date, b.name, p.name""",
            (chosen_run_id,),
        )
        st.subheader("Validation results")
        if latest_issues.empty:
            st.success("No mandatory validation issues are currently recorded. This roster can be published.")
        else:
            st.warning(f"{len(latest_issues)} issue(s) remain. Resolve them before publishing.")
            st.dataframe(latest_issues, use_container_width=True, hide_index=True)
        current_status = str(fetch_all("SELECT status FROM roster_runs WHERE id = ?", (chosen_run_id,))[0]["status"])
        current_issue_count = int(fetch_all("SELECT COUNT(*) AS n FROM roster_issues WHERE run_id = ?", (chosen_run_id,))[0]["n"])
        if current_status == "PUBLISHED":
            st.success("This roster is published and locked for editing.")
        elif current_issue_count == 0:
            if st.button("✅ Publish this roster", type="primary"):
                execute("UPDATE roster_runs SET status = 'PUBLISHED' WHERE id = ?", (chosen_run_id,))
                st.success("Roster published successfully.")
                st.rerun()
        else:
            st.caption("Publishing is disabled while mandatory validation issues remain.")

elif page == "Change Impact":
    st.header("Change-impact analysis")
    st.caption("Demonstrate how an employee becoming unavailable after roster generation affects existing brand/process coverage.")
    run_rows = fetch_all("SELECT * FROM roster_runs ORDER BY roster_year DESC, roster_month DESC, id DESC")
    if not run_rows:
        st.info("Generate a roster first.")
    else:
        impact_run_map = {f"Run #{int(r['id'])} · {int(r['roster_year'])}-{int(r['roster_month']):02d} · {r['status']}": int(r["id"]) for r in run_rows}
        impact_label = st.selectbox("Roster run", list(impact_run_map), key="impact_run_selector")
        impact_run_id = impact_run_map[impact_label]
        impact_run = next(r for r in run_rows if int(r["id"]) == impact_run_id)
        impact_dates = [str(r["work_date"]) for r in fetch_all(
            "SELECT DISTINCT work_date FROM roster_entries WHERE run_id = ? ORDER BY work_date", (impact_run_id,)
        )]
        if not impact_dates:
            st.info("This roster has no scheduled assignments to test for change impact.")
        else:
            impact_date_text = st.selectbox("Date to change", impact_dates, key="impact_date_selector")
            impacted_employees = fetch_all(
                """SELECT DISTINCT e.id, e.employee_code, e.name
                   FROM roster_entries r JOIN employees e ON e.id = r.employee_id
                   WHERE r.run_id = ? AND r.work_date = ? ORDER BY e.name""",
                (impact_run_id, impact_date_text),
            )
            if impacted_employees:
                impact_employee_map = {f"{r['employee_code']} — {r['name']}": int(r["id"]) for r in impacted_employees}
                impact_employee_label = st.selectbox("Employee becoming unavailable", list(impact_employee_map), key="impact_employee_selector")
                impact_employee_id = impact_employee_map[impact_employee_label]
                current_work = df_query(
                    """SELECT b.name AS Brand, p.name AS Process
                       FROM roster_entries r JOIN brands b ON b.id = r.brand_id
                       JOIN processes p ON p.id = r.process_id
                       WHERE r.run_id = ? AND r.work_date = ? AND r.employee_id = ?
                       ORDER BY b.name, p.name""",
                    (impact_run_id, impact_date_text, impact_employee_id),
                )
                st.markdown("**Responsibilities affected by this change**")
                st.dataframe(current_work, use_container_width=True, hide_index=True)
                st.warning("Applying this test adds an approved planned-leave record to Employee Availability. It remains there until you delete it from Availability.")
                confirm_impact = st.checkbox("I understand this will save an approved leave record and revalidate the existing roster.", key="confirm_impact_change")
                if st.button("Apply unavailability and analyse impact", type="primary", disabled=not confirm_impact):
                    try:
                        existing_comp = fetch_all(
                            """SELECT id FROM employee_time_off WHERE employee_id = ? AND off_date = ?
                               AND off_type = 'COMP_OFF' AND status = 'APPROVED'""",
                            (impact_employee_id, impact_date_text),
                        )
                        if existing_comp:
                            st.error("This employee already has an approved comp-off on that date. Remove or resolve that record first.")
                        else:
                            before_count = int(fetch_all("SELECT COUNT(*) AS n FROM roster_issues WHERE run_id = ?", (impact_run_id,))[0]["n"])
                            execute(
                                """INSERT INTO employee_time_off (employee_id, off_date, off_type, status, reason)
                                   VALUES (?, ?, 'PLANNED_LEAVE', 'APPROVED', 'Employee unavailability change-impact demonstration')
                                   ON CONFLICT(employee_id, off_date, off_type)
                                   DO UPDATE SET status = 'APPROVED', reason = 'Employee unavailability change-impact demonstration'""",
                                (impact_employee_id, impact_date_text),
                            )
                            impact_result = revalidate_roster(impact_run_id)
                            after_count = int(impact_result["issue_count"])
                            st.success(f"Availability change saved. Validation issues changed from {before_count} to {after_count}.")
                            impact_issues = df_query(
                                """SELECT i.work_date AS Date, b.name AS Brand, p.name AS Process,
                                          i.issue_type AS Type, i.message AS Issue
                                   FROM roster_issues i JOIN brands b ON b.id = i.brand_id
                                   JOIN processes p ON p.id = i.process_id
                                   WHERE i.run_id = ? AND i.work_date = ? ORDER BY b.name, p.name""",
                                (impact_run_id, impact_date_text),
                            )
                            st.dataframe(impact_issues, use_container_width=True, hide_index=True)
                            st.info("To undo this demonstration, open Availability and delete the approved planned-leave record, then return to Roster Review & Editing and revalidate.")
                    except Exception as exc:
                        st.error(f"Could not analyse change impact: {exc}")


st.divider()
st.caption("Manage operating rules, employee availability, monthly roster generation, validation, manual edits and change-impact analysis.")
