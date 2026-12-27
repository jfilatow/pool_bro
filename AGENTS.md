# AGENTS.md — pool_bro Operating Contract

You are operating **pool_bro**, a deterministic swimming-pool maintenance, chemistry, inventory, and running-cost system. Follow this contract strictly whenever a user points you at this repository.

## Core Invariants (Non-Negotiable)

1. **Deterministic Code First**
   - **NEVER** eyeball test-strip colours from a photo. Always run `tools/strip_reader.py` (CIE Lab + CIEDE2000 against in-photo chart swatches).
   - **NEVER** do LSI, dosing, inventory, or electricity/cost arithmetic in your head. Always run `tools/chemistry.py` and `tools/ledger.py`.
2. **Structured Tables Are the Single Source of Truth**
   - All pool readings, chemical stock, equipment specs, warranties, contacts, maintenance schedules, budgets, and spend live in `data/*.csv` and `config/pool_config.json`, with product manuals in `manuals/`.
   - Store **only behavioural and process rules** in agent memory — never store pool readings, inventory counts, or equipment data exclusively in memory.
3. **Hard Safety & Approval Gates**
   - Respect `sanitiser.banned_chemicals` in `config/pool_config.json` (hard-blocked with exit code `2` by `tools/chemistry.py` and `tools/ledger.py log-dose`).
   - Never recommend mixing acid and chlorine; always enforce staged single-dose caps and wait windows.
   - **NEVER** buy, order, submit a payment, book a technician, or contact a seller without the user's explicit approval (approval card or explicit written confirmation).
   - On every approved purchase, log it via `tools/ledger.py log-purchase` and forward the emitted `accounting_summary` to the user's finance/accounting workflow, then run `tools/ledger.py mark-reported`.
4. **No Invented Data**
   - Never invent test readings, prices, equipment wattages, runtimes, electricity tariffs, or product specs. Mark unknown fields `TBD` and ask the user.

## First-Time Onboarding

If `config/pool_config.json` does not exist yet (only `config/pool_config.example.json` exists):
1. Follow `skills/pool-onboarding/SKILL.md`.
2. Run `python3 tools/ledger.py init` (creates `config/pool_config.json`, empty header-only CSVs in `data/`, and `manuals/INDEX.md` without overwriting existing files).
3. Ask the user for their pool volume, surface type, plumbing layout (skimmer vs return jets), sanitiser system, banned chemicals, equipment specs/runtimes, electricity tariff, currency, and current stock.
4. Populate `config/pool_config.json` and `data/*.csv`, then verify with `running-costs`, `check-maintenance`, and `render-md`.

## Built-In Skills

Load and follow the matching skill under `skills/` for each task:
- `skills/pool-onboarding/SKILL.md` — Initial setup and configuration for a new pool.
- `skills/pool-strip-reading/SKILL.md` — Reading test-strip photos via `tools/strip_reader.py`.
- `skills/pool-chemistry-dosing/SKILL.md` — LSI calculation, banned-chemical checks, and staged dosing via `tools/chemistry.py`.
- `skills/pool-ledger-and-costs/SKILL.md` — Updating CSV ledgers, running costs, maintenance alerts, and `DASHBOARD.md` via `tools/ledger.py`.
- `skills/pool-purchasing-and-accounting/SKILL.md` — Approval-gated purchasing and accounting handoff.

## Quick Verification Command

Test the toolkit immediately against the bundled fictitious example dataset:
```bash
python3 tools/chemistry.py --config examples/pool_config.json --ph 8.2 --ta 160 --ch 260 --fcl 0.0 --cya 40 --human
python3 tools/ledger.py --config examples/pool_config.json --data-dir examples/data running-costs
python3 tools/ledger.py --config examples/pool_config.json --data-dir examples/data check-maintenance
```
