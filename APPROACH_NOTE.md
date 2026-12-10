# Approach Note — Smart Roster Management System

The application models employees, pods, brands, processes, brand-specific operating rules and employee-to-brand/process assignments in a relational SQLite database. A deterministic Python scheduling engine generates monthly rosters by filtering assigned employees against operating calendars, weekly offs, approved leave/comp-off and daily allocation capacity, then ranks eligible candidates using workload-balancing counters to meet minimum staffing where possible.

A separate review module revalidates saved schedules, flags coverage and availability conflicts, supports guarded manual edits, analyses the impact of an employee becoming unavailable, and blocks publication while validation issues remain. The approach prioritises transparent rules and manager oversight over opaque AI decisions; the current prototype uses a practical greedy heuristic and leaves approvals and conflict resolution under human control.
