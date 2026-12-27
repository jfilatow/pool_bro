---
name: pool-purchasing-and-accounting
description: Enforce strict human-approval gates before any pool purchase or booking, log approved spend, update stock/assets, and notify the user's accounting/finance workflow.
---

# Pool Purchasing & Accounting Skill

**Core Invariant:** NEVER buy, order, submit a cart, book a technician, or contact a seller without the user's **explicit approval** (approval card or explicit written confirmation naming item, supplier, and price).

## Workflow
1. **Before purchasing**:
   - Check `data/supplies_inventory.csv`, `data/budgets.csv`, and `config/pool_config.json` banned chemicals.
   - Present exact product, pack size, unit price, supplier, and budget impact to the user and request explicit approval.
2. **After an approved purchase is completed**:
   - Record it deterministically (updates `running_costs.csv` with `reported_to_accountant=no` and increments stock or updates equipment asset):
     ```bash
     python3 tools/ledger.py log-purchase \
       --category chemicals \
       --description "Liquid Chlorine 12.5% 15L drum" \
       --amount 18.00 \
       --supplier "Example Pool Shop" \
       --quantity 1 --unit drum --item-id SUP-001 --approved
     ```
3. **Notify Finance / Accountant**:
   - Forward the emitted `accounting_summary` to the user's finance/accounting agent, ledger, or email workflow.
   - Once reported, mark it complete:
     ```bash
     python3 tools/ledger.py mark-reported --cost-id RC-0005 --ref "FIN-2026-060"
     ```
4. **Refresh the dashboard**:
   ```bash
   python3 tools/ledger.py render-md
   ```
