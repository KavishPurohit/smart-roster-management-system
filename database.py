"""SQLite database setup for the DataStraw Smart Roster Management System."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

DB_PATH = Path(os.environ.get("ROSTER_DB_PATH", Path(__file__).with_name("roster.db")))


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def execute(sql: str, params: tuple[Any, ...] = ()) -> None:
    with get_connection() as conn:
        conn.execute(sql, params)
        conn.commit()


def execute_many(sql: str, rows: list[tuple[Any, ...]]) -> None:
    with get_connection() as conn:
        conn.executemany(sql, rows)
        conn.commit()


def fetch_all(sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    with get_connection() as conn:
        return conn.execute(sql, params).fetchall()


def init_db() -> None:
    """Create Day 1 + Day 2 tables while preserving an existing roster.db."""
    schema = """
    CREATE TABLE IF NOT EXISTS pods (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        lead_employee_id INTEGER,
        active INTEGER NOT NULL DEFAULT 1,
        FOREIGN KEY (lead_employee_id) REFERENCES employees(id) ON DELETE SET NULL
    );

    CREATE TABLE IF NOT EXISTS employees (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        employee_code TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        email TEXT NOT NULL UNIQUE,
        pod_id INTEGER,
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (pod_id) REFERENCES pods(id) ON DELETE SET NULL
    );

    CREATE TABLE IF NOT EXISTS brands (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        description TEXT DEFAULT '',
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS processes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        description TEXT DEFAULT '',
        active INTEGER NOT NULL DEFAULT 1
    );

    CREATE TABLE IF NOT EXISTS brand_processes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        brand_id INTEGER NOT NULL,
        process_id INTEGER NOT NULL,
        operates_sundays INTEGER NOT NULL DEFAULT 1,
        operates_public_holidays INTEGER NOT NULL DEFAULT 1,
        min_staff INTEGER NOT NULL DEFAULT 1,
        UNIQUE (brand_id, process_id),
        FOREIGN KEY (brand_id) REFERENCES brands(id) ON DELETE CASCADE,
        FOREIGN KEY (process_id) REFERENCES processes(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS assignments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        employee_id INTEGER NOT NULL,
        brand_id INTEGER NOT NULL,
        process_id INTEGER NOT NULL,
        allocation_pct INTEGER NOT NULL DEFAULT 100 CHECK (allocation_pct BETWEEN 1 AND 100),
        is_primary INTEGER NOT NULL DEFAULT 0,
        UNIQUE (employee_id, brand_id, process_id),
        FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE,
        FOREIGN KEY (brand_id, process_id)
            REFERENCES brand_processes(brand_id, process_id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS employee_weekly_offs (
        employee_id INTEGER NOT NULL,
        weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
        PRIMARY KEY (employee_id, weekday),
        FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS employee_time_off (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        employee_id INTEGER NOT NULL,
        off_date TEXT NOT NULL,
        off_type TEXT NOT NULL CHECK (off_type IN ('PLANNED_LEAVE', 'COMP_OFF')),
        status TEXT NOT NULL DEFAULT 'APPROVED' CHECK (status IN ('APPROVED', 'PENDING', 'REJECTED')),
        reason TEXT DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (employee_id, off_date, off_type),
        FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS public_holidays (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        holiday_date TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS roster_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        roster_year INTEGER NOT NULL,
        roster_month INTEGER NOT NULL CHECK (roster_month BETWEEN 1 AND 12),
        generated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        status TEXT NOT NULL,
        issue_count INTEGER NOT NULL DEFAULT 0,
        UNIQUE (roster_year, roster_month, id)
    );

    CREATE TABLE IF NOT EXISTS roster_employee_days (
        run_id INTEGER NOT NULL,
        work_date TEXT NOT NULL,
        employee_id INTEGER NOT NULL,
        status TEXT NOT NULL,
        notes TEXT DEFAULT '',
        PRIMARY KEY (run_id, work_date, employee_id),
        FOREIGN KEY (run_id) REFERENCES roster_runs(id) ON DELETE CASCADE,
        FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS roster_entries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id INTEGER NOT NULL,
        work_date TEXT NOT NULL,
        employee_id INTEGER NOT NULL,
        brand_id INTEGER NOT NULL,
        process_id INTEGER NOT NULL,
        allocation_pct INTEGER NOT NULL,
        FOREIGN KEY (run_id) REFERENCES roster_runs(id) ON DELETE CASCADE,
        FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE,
        FOREIGN KEY (brand_id) REFERENCES brands(id) ON DELETE CASCADE,
        FOREIGN KEY (process_id) REFERENCES processes(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS roster_issues (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id INTEGER NOT NULL,
        work_date TEXT NOT NULL,
        brand_id INTEGER NOT NULL,
        process_id INTEGER NOT NULL,
        issue_type TEXT NOT NULL,
        message TEXT NOT NULL,
        FOREIGN KEY (run_id) REFERENCES roster_runs(id) ON DELETE CASCADE,
        FOREIGN KEY (brand_id) REFERENCES brands(id) ON DELETE CASCADE,
        FOREIGN KEY (process_id) REFERENCES processes(id) ON DELETE CASCADE
    );

    CREATE INDEX IF NOT EXISTS idx_assignments_employee ON assignments(employee_id);
    CREATE INDEX IF NOT EXISTS idx_time_off_date ON employee_time_off(off_date, status);
    CREATE INDEX IF NOT EXISTS idx_roster_entries_run_date ON roster_entries(run_id, work_date);
    CREATE INDEX IF NOT EXISTS idx_roster_issues_run_date ON roster_issues(run_id, work_date);
    """
    with get_connection() as conn:
        conn.executescript(schema)
        conn.commit()
    seed_demo_data()
    seed_default_weekly_offs()


def seed_demo_data() -> None:
    """Seed the Day 1 sample dataset only when no employees exist."""
    with get_connection() as conn:
        employee_count = conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0]
        if employee_count:
            return

        process_names = [
            ("Customer Support", "Customer queries and issue resolution"),
            ("Abandoned Cart Conversions", "Follow-up for abandoned shopping carts"),
            ("Retention", "Customer retention and repeat purchases"),
            ("NDR Management", "Non-Delivery Report follow-up and resolution"),
        ]
        conn.executemany("INSERT INTO processes (name, description) VALUES (?, ?)", process_names)
        pod_names = ["Alpha Pod", "Bravo Pod", "Charlie Pod", "Delta Pod", "Echo Pod"]
        conn.executemany("INSERT INTO pods (name) VALUES (?)", [(p,) for p in pod_names])

        first_names = [
            "Aarav", "Ishita", "Rohan", "Ananya", "Vihaan", "Diya", "Arjun", "Meera",
            "Kabir", "Saanvi", "Aditya", "Aanya", "Reyansh", "Myra", "Dev", "Kiara",
            "Ishaan", "Sara", "Atharv", "Prisha", "Advait", "Tara", "Krish", "Naira",
            "Yuvaan", "Riya", "Ayaan", "Navya", "Dhruv", "Mira",
        ]
        last_names = ["Shah", "Mehta", "Patel", "Joshi", "Rao", "Kapoor", "Nair", "Desai", "Iyer", "Malhotra"]
        employees = []
        for i, first in enumerate(first_names, start=1):
            last = last_names[(i - 1) % len(last_names)]
            pod_id = ((i - 1) // 6) + 1
            employees.append((f"DS{i:03d}", f"{first} {last}", f"{first.lower()}.{last.lower()}{i}@example.com", pod_id))
        conn.executemany(
            "INSERT INTO employees (employee_code, name, email, pod_id) VALUES (?, ?, ?, ?)", employees
        )
        for pod_id, employee_id in enumerate([1, 7, 13, 19, 25], start=1):
            conn.execute("UPDATE pods SET lead_employee_id = ? WHERE id = ?", (employee_id, pod_id))

        brand_names = [f"Brand {chr(65 + i)}" for i in range(22)]
        conn.executemany(
            "INSERT INTO brands (name, description) VALUES (?, ?)",
            [(name, "Demo D2C brand – replace with real client details") for name in brand_names],
        )
        single_brand_processes = [
            [1, 2], [1, 3], [1, 4], [1, 2, 3], [1, 2], [1, 3, 4],
            [1, 2], [1, 4], [1, 2, 3], [1, 3], [1, 2, 4], [1, 2],
            [1, 3], [1, 2, 3, 4], [1, 4], [1, 2], [1, 3, 4], [1, 2, 3],
        ]
        for brand_idx, process_ids in enumerate(single_brand_processes, start=1):
            for process_id in process_ids:
                conn.execute(
                    "INSERT INTO brand_processes (brand_id, process_id) VALUES (?, ?)",
                    (brand_idx, process_id),
                )
                conn.execute(
                    "INSERT INTO assignments (employee_id, brand_id, process_id, allocation_pct, is_primary) VALUES (?, ?, ?, 100, 1)",
                    (brand_idx, brand_idx, process_id),
                )
        multi_brand_assignments = {
            19: [(19, 1), (20, 2), (21, 4)],
            20: [(22, 1), (23, 3), (24, 4)],
            21: [(25, 1), (26, 2), (27, 2), (27, 4)],
            22: [(28, 1), (29, 2), (30, 1)],
        }
        for brand_id, employee_process_pairs in multi_brand_assignments.items():
            process_ids = sorted({process_id for _, process_id in employee_process_pairs})
            for process_id in process_ids:
                conn.execute(
                    "INSERT INTO brand_processes (brand_id, process_id) VALUES (?, ?)",
                    (brand_id, process_id),
                )
            for employee_id, process_id in employee_process_pairs:
                conn.execute(
                    "INSERT INTO assignments (employee_id, brand_id, process_id, allocation_pct, is_primary) VALUES (?, ?, ?, 100, 1)",
                    (employee_id, brand_id, process_id),
                )
        conn.commit()


def seed_default_weekly_offs() -> None:
    """Give the original demo employees one staggered weekly off, only on first setup."""
    with get_connection() as conn:
        existing = conn.execute("SELECT COUNT(*) FROM employee_weekly_offs").fetchone()[0]
        if existing:
            return
        employees = conn.execute("SELECT id FROM employees WHERE active = 1 ORDER BY id").fetchall()
        rows = [(int(row["id"]), (int(row["id"]) - 1) % 7) for row in employees]
        conn.executemany(
            "INSERT OR IGNORE INTO employee_weekly_offs (employee_id, weekday) VALUES (?, ?)", rows
        )
        conn.commit()
