# CLAUDE.md — pool_bro

This repository uses [AGENTS.md](./AGENTS.md) as its primary agent operating contract. Read and follow **every invariant and workflow in `AGENTS.md`** and the modular skills under `skills/`:

- `skills/pool-onboarding/SKILL.md`
- `skills/pool-strip-reading/SKILL.md`
- `skills/pool-chemistry-dosing/SKILL.md`
- `skills/pool-ledger-and-costs/SKILL.md`
- `skills/pool-purchasing-and-accounting/SKILL.md`

Summary of mandatory rules:
1. Always run `tools/strip_reader.py`, `tools/chemistry.py`, and `tools/ledger.py` — never eyeball strip colours or do manual dosing/cost math.
2. Treat `config/pool_config.json`, `data/*.csv`, and `manuals/` as the single source of truth.
3. Never purchase, order, or book anything without explicit human approval, and always report purchases to the user's accounting workflow.
