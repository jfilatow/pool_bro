<p align="center">
  <img src="assets/pool_bro_mascot.png" alt="pool_bro mascot" width="260" />
</p>

<h1 align="center">pool_bro</h1>

<p align="center">
  <strong>Deterministic, agent-ready swimming pool operations: CIE Lab test-strip reading, LSI &amp; staged chemical dosing, CSV ledger single source of truth, inferred electricity &amp; chemical running costs, and built-in AI agent skills.</strong>
</p>

---

## Why `pool_bro`?

LLMs are great at guiding you through pool care, and terrible at eyeballing colour strips in weird sunlight or doing repeatable chemical/cost math in their head. `pool_bro` separates the two cleanly:

- **Deterministic Python tools (`tools/`)** handle every colour match (CIE Lab + CIEDE2000 against swatches *in the same photo*), Langelier Saturation Index (LSI) calculation, staged chemical dose, banned-chemical hard block, stock decrement, warranty/maintenance alert, and electricity cost inference.
- **Plain CSV tables (`data/`) + JSON config (`config/`)** act as the single source of truth — auditable, diffable, and independent of any agent's memory.
- **Built-in Agent Skills (`skills/` + `AGENTS.md` + `CLAUDE.md`)** let you point *any* AI agent (Grok Bot, Cursor, Claude Code, Codex, OpenClaw, etc.) at this repo and have it onboard your pool and run the whole workflow out of the box.

---

## Point Your Agent Here (Zero-Friction Setup)

Clone or fork this repository (keep your fork **private** once you add your own pool data!), then paste this prompt into your AI agent:

```text
Point yourself at this pool_bro repository. Read AGENTS.md and skills/pool-onboarding/SKILL.md, then onboard my swimming pool:
1. Run `python3 tools/ledger.py init` to create my local config/pool_config.json and data/*.csv tables.
2. Ask me for my pool volume, surface type, skimmer/return-jet layout, sanitiser type, banned chemicals, equipment specs/runtime, electricity tariff, currency, and current chemical stock.
3. From now on, ALWAYS run tools/strip_reader.py, tools/chemistry.py, and tools/ledger.py for every strip photo, dose calculation, inventory update, maintenance check, and running-cost report. Never purchase or order anything without my explicit approval.
```

---

## Architecture

```mermaid
flowchart TD
    U[Pool Owner + Test Strip Photo] --> A[AI Agent reading AGENTS.md & skills/]
    A -->|1. Colour match in CIE Lab / CIEDE2000| SR[tools/strip_reader.py]
    SR -->|Numeric readings + debug overlay| CH[tools/chemistry.py]
    CFG[config/pool_config.json] --> CH
    CH -->|LSI + staged doses + banned-chem hard block| LD[tools/ledger.py]
    CFG --> LD
    LD <-->|Single source of truth| CSV[(data/*.csv - 7 tables)]
    LD -->|Auto-generated summary| DASH[DASHBOARD.md]
    LD -->|On approved purchase| FIN[Accounting / Finance Handoff]
```

---

## Manual Quick-Start

### 1. Install dependencies (Python 3.10+)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Try it immediately on the bundled example dataset

```bash
# Evaluate water chemistry, LSI, and staged dosing (30,000 L example pool)
python3 tools/chemistry.py --config examples/pool_config.json \
  --ph 8.2 --ta 160 --ch 260 --fcl 0.0 --cya 40 --acid dry_acid --human

# Verify banned-chemical hard block (exits with code 2)
python3 tools/chemistry.py --config examples/pool_config.json --check-chemical "soda ash"

# Compute recorded spend, chemical consumption, inferred electricity, and budget variance
python3 tools/ledger.py --config examples/pool_config.json --data-dir examples/data running-costs

# Check overdue maintenance, 60-day warranty alerts, and low stock
python3 tools/ledger.py --config examples/pool_config.json --data-dir examples/data check-maintenance
```

### 3. Initialize your own pool workspace

```bash
python3 tools/ledger.py init
```

This creates `config/pool_config.json` from `config/pool_config.example.json`, ensures all 7 header-only CSV tables exist in `data/`, and creates `manuals/INDEX.md` without overwriting existing files.

> **Privacy note:** Keep your personal pool data in a **private** fork or local copy. You can also store your private config/data anywhere outside the repo and point the tools to them via `--config` / `--data-dir` or environment variables `POOL_AGENT_CONFIG` and `POOL_AGENT_DATA_DIR`.

---

## Full CLI Reference

### `tools/strip_reader.py` — Deterministic Test-Strip Colour Reader

```bash
python3 tools/strip_reader.py path/to/photo.jpg \
  --strip-type baracuda \
  --debug-out ./strip_debug.jpg \
  --human
```

- Compares each strip pad against the printed reference swatches **inside the same photograph** in CIE Lab (D65) using exact **CIEDE2000** distance + Lab-space projection interpolation.
- Built-in charts in `config/strip_charts.json`:
  - `baracuda` — Baracuda 6-in-1 (TCl, FCl, pH, Alk, CyA, TH)
  - `aquachek` — AquaChek 4-in-1 (pH, FCl, TA, CyA)
- **Adding a custom test-strip brand:** Add a new entry to `config/strip_charts.json` with normalized `x_rels`, `y_rel`, `swatch_w_rel`, `swatch_h_rel`, and `values` for each row, then pass `--strip-type <your_key>`.
- Automatically warns when `pH > 8.4` or `pH < 7.0` (strip CyA unreliable) or `FCl >= 10 ppm` (pH pad bleaching risk), and flags any pad with `Delta-E > 12` so you can inspect the annotated debug image.

### `tools/chemistry.py` — LSI & Staged Dosing Engine

```bash
python3 tools/chemistry.py --ph 7.8 --ta 130 --ch 250 --fcl 0.5 --cya 40 --acid hcl_32pct --human
python3 tools/chemistry.py --volume-gallons 10000 --ph 7.4 --ta 100 --ch 250 --fcl 1.5 --cya 40
python3 tools/chemistry.py --check-chemical "calcium hypochlorite"
```

- Supports litres (`--volume-litres`) and US gallons (`--volume-gallons`).
- Computes **Langelier Saturation Index (LSI)** with APSP/Taylor temperature-factor interpolation and Henderson-Hasselbalch cyanurate alkalinity correction (`pKa = 6.88`).
- **Safety guardrails:**
  - Hard-blocks every chemical listed in `sanitiser.banned_chemicals` (exit code `2`).
  - Caps single acid and buffer doses so pH/TA change in safe stages with 2–4 hour circulation and re-test windows.
  - Holds chlorine dosing (`gated_status: "HOLD"`) whenever `pH > 7.6` or `--hours-since-acid` is below the configured minimum wait window (never mix acid and chlorine).
  - Always prints your configured plumbing dosing location (e.g. slowly in front of return jets, away from skimmer).

### `tools/ledger.py` — Single-Source-of-Truth Ledger & Cost Engine

| Subcommand | What it does |
| --- | --- |
| `init` | Bootstraps `config/pool_config.json`, empty header-only CSVs in `data/`, and `manuals/INDEX.md` (safe, non-destructive unless `--force`). |
| `log-test` | Appends a water reading + auto-computed LSI to `data/water_log.csv`. |
| `log-dose` | Checks banned chemicals (exit `2` if banned), appends dose to `water_log.csv`, decrements `supplies_inventory.csv`, and logs chemical consumption cost to `running_costs.csv`. |
| `log-purchase` | Records spend in `running_costs.csv` (`reported_to_accountant=no`), updates supply stock or equipment asset cost, and emits a clean `accounting_summary`. |
| `mark-reported` | Marks a `cost_id` as `reported_to_accountant=yes` with an optional `--ref`. |
| `running-costs` | Aggregates recorded purchases, chemical consumption, inferred electricity (`power_watts / 1000 * daily_runtime_hrs * tariff_per_kwh`), replacement value, and budget variance. |
| `check-maintenance` | Flags overdue tasks, tasks due within 14 days, equipment warranties expiring within 60 days, and low/TBD stock. |
| `render-md` | Regenerates `DASHBOARD.md` directly from the 7 CSV tables. |

---

## Inferred Running-Cost Model

`tools/ledger.py running-costs` calculates total operating cost without guesswork:

1. **Inferred Electricity:** For every `active` equipment row in `data/equipment_accessories.csv` with verified `power_watts` and `daily_runtime_hrs`:
   `daily_kWh = (power_watts / 1000) * daily_runtime_hrs`
   Multiplied by `finance.electricity_tariff_per_kwh` in `config/pool_config.json` for daily, monthly (`30.4 d`), and annual (`365 d`) cost. Any missing wattage, runtime, or tariff is explicitly surfaced in `missing_specs_for_full_inference` instead of guessed.
2. **Chemical Consumption:** Every `log-dose` automatically computes consumption cost from `cost_per_unit_measure` in `data/supplies_inventory.csv`.
3. **Purchases & Budgets:** Tracks actual spend against annual caps in `data/budgets.csv` and flags any purchase not yet reported to your finance/accounting workflow.

---

## Repository Structure

```text
pool_bro/
├── AGENTS.md                          # Turnkey agent operating contract
├── CLAUDE.md                          # Claude Code / agent entrypoint
├── README.md
├── LICENSE                            # MIT
├── requirements.txt                   # Pillow, numpy
├── assets/
│   └── pool_bro_mascot.png
├── config/
│   ├── pool_config.example.json       # Configurable pool, targets, banned chems & tariff
│   └── strip_charts.json              # Baracuda 6-in-1, AquaChek 4-in-1 + custom schema
├── data/                              # 7 empty header-only CSV templates
├── examples/                          # Complete fictitious example dataset for smoke testing
├── manuals/
│   └── INDEX.md                       # Equipment & supplies manual index template
├── skills/
│   ├── pool-onboarding/SKILL.md
│   ├── pool-strip-reading/SKILL.md
│   ├── pool-chemistry-dosing/SKILL.md
│   ├── pool-ledger-and-costs/SKILL.md
│   └── pool-purchasing-and-accounting/SKILL.md
├── tools/
│   ├── strip_reader.py
│   ├── chemistry.py
│   └── ledger.py
└── tests/
    ├── test_chemistry.py
    ├── test_ledger.py
    ├── test_strip_reader.py
    └── test_privacy.py
```

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](./LICENSE).
