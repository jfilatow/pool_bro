---
name: pool-ledger-and-costs
description: Maintain the 7 CSV single-source-of-truth pool tables, compute inferred electricity and chemical running costs, check maintenance/warranty alerts, and render DASHBOARD.md.
---

# Pool Ledger & Running Costs Skill

**Core Invariant:** The CSV files under `data/` and manuals under `manuals/` are the **single source of truth**. Keep only behavioural/process instructions in agent memory — never store readings, inventory counts, or equipment specs solely in memory.

## Daily & Weekly Commands
- **Log a water test** (auto-computes LSI):
  ```bash
  python3 tools/ledger.py log-test --ph 7.4 --ta 115 --ch 260 --fcl 2.0 --cya 40 --clarity clear
  ```
- **Log a chemical dose** (blocks banned chemicals, decrements `supplies_inventory.csv`, logs consumption cost to `running_costs.csv`):
  ```bash
  python3 tools/ledger.py log-dose --chemical-key dry_acid --amount 500 --unit g --notes "Staged pH drop"
  ```
- **Review running costs & inferred electricity**:
  ```bash
  python3 tools/ledger.py running-costs
  ```
  Electricity is inferred deterministically from `power_watts / 1000 * daily_runtime_hrs * electricity_tariff_per_kwh` for every active equipment row. Never invent missing wattages, runtimes, or tariffs — report `missing_specs_for_full_inference` to the user instead.
- **Check overdue tasks, 60-day warranty alerts, and low stock**:
  ```bash
  python3 tools/ledger.py check-maintenance
  ```
- **Regenerate the human-readable dashboard** after any update:
  ```bash
  python3 tools/ledger.py render-md
  ```
