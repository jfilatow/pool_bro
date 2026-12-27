---
name: pool-strip-reading
description: Read pool water test-strip photos deterministically in CIE Lab / CIEDE2000 colour space against in-photo reference chart swatches.
---

# Pool Test-Strip Reading Skill

**Core Invariant:** NEVER eyeball test-strip colours from an image alone. Always run `tools/strip_reader.py` so pad colours are matched in CIE Lab / CIEDE2000 against the printed swatches in the *same photo* (cancelling lighting and camera white-balance shifts).

## Workflow
1. **Run the deterministic reader** on the user's photo:
   ```bash
   python3 tools/strip_reader.py /path/to/strip_photo.jpg --strip-type baracuda --debug-out ./debug_strip.jpg
   ```
   Supported built-in charts: `baracuda` (6-in-1), `aquachek` (4-in-1), or any custom brand added to `config/strip_charts.json`.
2. **Inspect the JSON output and warnings**:
   - Check `delta_e_best` and `confidence` (`high` <= 6.5, `medium` <= 12.0, `low` > 12.0).
   - If any pad shows `low` confidence, inspect the generated `debug_image` to verify the cyan pad boxes and green/yellow swatch boxes landed cleanly. If the photo was cropped or angled awkwardly, pass `--roi-json` or ask the user for a straight-on photo in even light.
   - Respect chemistry validity warnings (e.g., CyA readings on strips are unreliable when pH > 8.4 or pH < 7.0; high FCl >= 10 ppm can bleach/shift the pH pad).
3. **Pass the extracted numeric readings directly to `tools/chemistry.py` and `tools/ledger.py log-test`** (do not round away precision before computing LSI).
