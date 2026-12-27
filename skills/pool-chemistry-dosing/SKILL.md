---
name: pool-chemistry-dosing
description: Compute Langelier Saturation Index (LSI), check banned chemicals, and calculate safe staged chemical doses deterministically.
---

# Pool Chemistry & Staged Dosing Skill

**Core Invariant:** NEVER do LSI or chemical dosing arithmetic in your head. Always run `tools/chemistry.py` with the user's `config/pool_config.json`.

## Workflow
1. **Check banned chemicals** before ever recommending or logging a product:
   ```bash
   python3 tools/chemistry.py --check-chemical "soda ash"
   ```
   Exit code `2` means **HARD BLOCK** — refuse to recommend or dose it and suggest the safe alternative from `pool_config.json`.
2. **Evaluate readings and calculate staged doses**:
   ```bash
   python3 tools/chemistry.py --ph 8.2 --ta 160 --ch 260 --fcl 0.0 --cya 40 --acid dry_acid --human
   ```
   Pass `--hours-since-acid <hours>` whenever acid was added recently so the tool enforces the minimum wait window before chlorinating.
3. **Follow safety guardrails**:
   - **Never mix acid and chlorine** (wait at least `liquid_chlorine_min_hours_after_acid`, typically 2+ hours, with the pump running).
   - **Always respect staged single-dose caps** — lower pH/TA in steps with 2–4 hours of circulation and a re-test between steps to prevent pH crash or surface etching.
   - **Always state the configured dosing location** from `pool_config.json` (e.g. slowly in front of return jets, away from the skimmer).
   - **Never give medical advice** beyond standard product-label PPE/safety instructions.
