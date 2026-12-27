---
name: pool-onboarding
description: Onboard a new pool owner into pool_bro — gather pool specs, equipment, tariffs, and initial stock, then initialize config/pool_config.json and CSV ledger tables.
---

# Pool Onboarding Skill

Use this skill when a user points you at `pool_bro` for the first time or when `config/pool_config.json` does not exist yet.

## Workflow
1. **Bootstrap the workspace safely** (never overwrites existing data):
   ```bash
   python3 tools/ledger.py init
   ```
2. **Gather core pool parameters** from the user (ask concisely in one message; mark unknown values as `TBD` rather than inventing them):
   - **Pool volume** (litres or US gallons) and **surface type** (`quartz_render`, `plaster`, `fibreglass`, or `vinyl`).
   - **Plumbing layout** (where the skimmer is vs where the return jets are, so liquid dosing instructions stay safe).
   - **Primary sanitiser system** (`chlorine`, `saltwater`, `copper_silver_ioniser`, or `bromine`) and any **manufacturer-banned chemicals** (e.g. soda ash, calcium hypochlorite, aluminium floc).
   - **Equipment list** (pump, filter, sanitiser, heater/heat pump, doser): brand/model, rated `power_watts`, `daily_runtime_hrs`, purchase date, warranty expiry, and manual PDF/URL.
   - **Finance inputs**: local currency code/symbol, residential `electricity_tariff_per_kwh`, annual budget caps (optional), and who should be notified for purchase accounting.
   - **Current chemical & test-strip stock** on hand.
3. **Write the verified answers** into `config/pool_config.json`, `data/equipment_accessories.csv`, `data/supplies_inventory.csv`, `data/budgets.csv`, `data/contacts.csv`, and `manuals/INDEX.md`.
4. **Verify setup** by running:
   ```bash
   python3 tools/ledger.py running-costs
   python3 tools/ledger.py check-maintenance
   python3 tools/ledger.py render-md
   ```
5. **Confirm next step** to the user and list any `TBD` items needed to unlock full inferred electricity cost or warranty alerts.
