# Smart Roster Management System

A browser-based roster management application for operations teams managing employees across multiple D2C brands, operational processes and pods. The application uses Streamlit for the interface, Python for roster generation and validation, and SQLite for data storage.

## Features

- **Master data management:** Create and manage employees, operational pods, pod leads, brands, processes and employee-to-brand/process assignments.
- **Configurable operating rules:** Set Sunday operations, public-holiday operations and minimum staffing for each brand/process combination.
- **Employee availability:** Maintain weekly offs, planned leave, comp-off and public-holiday dates. Leave and comp-off records have approval statuses.
- **Monthly roster generation:** Generate a roster for a selected month using active employee assignments, operating rules, availability and staffing requirements.
- **Coverage and capacity checks:** Flag unstaffed processes, unavailable employees, insufficient coverage and daily employee allocation overloads.
- **Roster review and editing:** Revalidate a saved roster, add or remove qualified assignments on an editable roster, and check the impact of employee unavailability.
- **Stakeholder views:** Review schedules at company, pod, brand, process and employee levels.
- **Controlled publishing:** A roster can be published only after validation reports no outstanding issues. Published rosters are locked against manual edits.

## Technology

- Python 3.10 or later
- Streamlit
- Pandas
- SQLite

## Project structure

```text
smart-roster-management-system/
├── app.py                 # Streamlit interface and application pages
├── database.py            # SQLite schema, connections and sample-data setup
├── roster_engine.py       # Deterministic monthly roster generation
├── roster_review.py       # Revalidation and safe manual roster edits
├── requirements.txt       # Python dependencies
├── README.md              # Project documentation
├── APPROACH_NOTE.md       # Short architecture and approach summary
├── .gitignore             # Excludes local data and environment files
└── .env.example           # Optional database-path setting example
```

## Run locally (Windows / VS Code)

1. Install Python 3.10 or later.
2. Clone this repository or download the source code.
3. Open the project folder in VS Code and open a terminal.
4. Create and activate a virtual environment:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

5. Install the dependencies:

   ```powershell
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```

6. Start the application:

   ```powershell
   streamlit run app.py
   ```

7. Open the local URL displayed by Streamlit, normally `http://localhost:8501`.

On first startup, the database module creates the SQLite schema and inserts fictional demonstration data when no employees are present. The default database file is `roster.db` beside `database.py`. To use a different location, set the `ROSTER_DB_PATH` environment variable before starting the application. The `.env.example` file documents this optional variable; it is not automatically loaded by Python.

## Suggested walkthrough

1. Review the sample employees, pods, brands, processes and assignments.
2. Configure operating rules for several brand/process combinations, including a 365-day process, a process with Sundays off and a process with public holidays off.
3. Review employee weekly offs and add an approved leave or comp-off record. Add the relevant public holiday dates.
4. Select a month and year in **Roster Generator** and generate the monthly roster.
5. Review the daily, employee, coverage and stakeholder views. Inspect any generated coverage warnings.
6. Open **Roster Review & Editing** and revalidate the roster. Review each issue and use the manual editor to remove an assignment or add an eligible backup employee.
7. Open **Change Impact** and demonstrate an employee becoming unavailable on a scheduled date. The application records an approved planned-leave change and revalidates the roster.
8. Resolve all validation issues before publishing. Published rosters are locked against manual edits.

## Data model

- `employees` stores employee identity, contact details, active status and the employee's pod.
- `pods` stores operational pods and an optional pod-lead employee.
- `brands` and `processes` store the client and work-process master records.
- `brand_processes` links a brand to a process and stores its operating-day flags and minimum staffing requirement.
- `assignments` links an employee to a brand/process pair and stores allocation percentage and primary-responsibility flag.
- `employee_weekly_offs`, `employee_time_off` and `public_holidays` store availability rules and approved absence/holiday dates.
- `roster_runs`, `roster_entries`, `roster_employee_days` and `roster_issues` store generated schedules, employee-day summaries and validation findings.

The relationships support one employee working across several brands or processes, multiple employees covering the same brand/process, and separate processes within one brand.

## Scheduling approach and assumptions

The generator uses deterministic, rule-based scheduling rather than a machine-learning model or a general-purpose optimisation solver. It iterates through the selected month and each configured active brand/process pair. Non-operating Sundays and public holidays are skipped according to that pair's settings. Eligible assigned employees are filtered by active status, weekly offs, approved leave/comp-off and remaining daily allocation capacity.

When multiple eligible employees can cover a requirement, candidates are ordered using month-to-date process workload, total employee workdays, current daily load and employee ID. The engine then selects up to the configured minimum staffing requirement. This rotation heuristic helps distribute shared work, but it is not a globally optimal fairness or preference solver.

Only **approved** planned leave and comp-off block scheduling; pending and rejected requests do not. Monday through Saturday are treated as normal operating days in this version. Sunday and public-holiday rules are configurable per brand/process. A person may cover multiple responsibilities on the same date only while their effective combined allocation remains at or below 100%.

The original demonstration assignments may contain 100% on several responsibilities for the same employee. For scheduling capacity calculations, the engine proportionally normalises that employee's assignment weights to a combined 100% when their total exceeds 100%; it does not modify the saved master assignment percentages.

If staffing or availability rules cannot be met, the system records an issue rather than silently treating the roster as valid. Revalidation checks scheduled assignments against current rules, approved absences, weekly offs, active master assignments, minimum coverage, duplicate entries and the 100% daily capacity limit. Manual additions are checked against hard availability and allocation constraints. Publishing is blocked while validation issues remain.

## Assessment questions: design decisions

### 1. How are employees, brands, processes, pods and their relationships modelled?

Employees and pods are separate entities, with an optional pod-lead reference from each pod to an employee and a pod reference from each employee. Brands and processes are independent master entities. `brand_processes` defines which processes operate for each brand and stores the operating calendar and minimum staffing. `assignments` connects employees to a brand/process pair, allowing many-to-many staffing and multiple responsibilities per employee.

### 2. How does the system generate a roster and check constraints?

For each date in the selected month, the engine iterates over configured active brand/process pairs, checks whether the process operates that day, filters assigned employees by availability and remaining daily capacity, ranks eligible candidates with a deterministic workload-balancing heuristic, and schedules up to the required minimum staff. It records coverage and capacity issues when the constraints cannot be met. The review module independently revalidates saved roster entries against current rules.

### 3. How are single-resource brands handled differently from multi-employee brands?

The same assignment model handles both cases. A single-resource brand/process has one eligible employee; if that person is unavailable on an operating day, the generator records a coverage issue. A multi-employee brand/process has several eligible candidates, so the engine can select an available person or people up to the minimum staffing requirement. Multiple processes within one brand are represented as separate brand/process pairs.

### 4. What happens if an employee managing all processes for a brand is unavailable on a required working day?

The employee is filtered out for an approved leave, approved comp-off or configured weekly off. If no other qualified employee is assigned to the affected brand/process, the generator records a no-available-employee or missing-coverage issue. The manager can add a qualified backup through master assignments and the roster editor, then revalidate the roster.

### 5. How are conflicting requirements or insufficient staffing handled?

The generator records issues when no employee is assigned, assigned employees are unavailable, staffing is below the required minimum or daily allocation capacity is exceeded. Revalidation additionally detects non-operating-day assignments, inactive or no-longer-qualified employees, weekly-off/leave conflicts, duplicate responsibilities and coverage gaps. The application surfaces these issues for manager review and blocks publishing while validation issues remain.

### 6. Which parts are automated and which remain under human control?

Roster generation, availability filtering, candidate ranking, coverage checks and revalidation are automated. Managers configure operating rules, approve or reject leave and comp-off requests, review warnings, choose how to resolve exceptions, make manual edits and decide when a clean roster is ready to publish. Human approval remains important where business context or staffing trade-offs cannot be inferred from the stored rules.

### 7. What would change if the team and brand count doubled?

I would first move from a local SQLite file to a managed relational database, add authentication and role-based access, and separate the scheduling/validation logic from the Streamlit presentation layer behind tested service interfaces. I would add database migrations, automated tests, structured logging, background job handling for large roster runs, and indexes/monitoring based on real query patterns. For complex constraints and larger schedules, I would evaluate a constraint-programming solver while preserving explicit hard constraints and human review.

### 8. What would be improved with one additional week?

I would prioritise automated tests for scheduling edge cases, a more complete weekday/shift calendar, stronger fairness and preference handling, backup-resource recommendations, and better audit history for roster changes. I would also improve deployment persistence and access control before using the application with real employee data.

## Security and deployment notes

This is an internship-assessment prototype. It does not implement user authentication or role-based access control, so it should be deployed with fictional/sample data only unless access control is added. Do not commit `roster.db`, database backups, real employee personal information, credentials or Streamlit secrets to GitHub.

The application currently uses SQLite and expects a writable local database file. Before using a hosted deployment for persistent real data, configure storage that survives app restarts or migrate the database layer to a managed persistent database. Confirm data persistence and the deployed app's behaviour after a restart before relying on it.
