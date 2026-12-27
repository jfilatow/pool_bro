#!/usr/bin/env python3
"""Deterministic pool water chemistry, Langelier Saturation Index (LSI), and staged dosing calculator."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
US_GALLON_TO_LITRES = 3.785411784


def resolve_config_path(config_arg: Optional[str] = None) -> Path:
    """Resolve pool_config.json via CLI flag, POOL_AGENT_CONFIG env var, ./config/pool_config.json, or example."""
    if config_arg:
        return Path(config_arg)
    env_cfg = os.environ.get("POOL_AGENT_CONFIG")
    if env_cfg:
        return Path(env_cfg)
    for cand in [
        Path.cwd() / "config" / "pool_config.json",
        REPO_ROOT / "config" / "pool_config.json",
        Path.cwd() / "config" / "pool_config.example.json",
        REPO_ROOT / "config" / "pool_config.example.json",
    ]:
        if cand.exists():
            return cand
    raise FileNotFoundError(
        "No pool_config.json found. Run 'python3 tools/ledger.py init' or pass --config <path>."
    )


def load_config(path: Optional[Path] = None) -> Dict[str, Any]:
    cfg_path = path if path is not None else resolve_config_path()
    with open(cfg_path, "r", encoding="utf-8") as f:
        return json.load(f)


def check_chemical_allowed(chemical_name: str, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Hard-block chemicals listed in sanitiser.banned_chemicals / banned_aliases."""
    cfg = cfg or load_config()
    norm = chemical_name.strip().lower().replace("-", " ").replace("_", " ")
    sanitiser = cfg.get("sanitiser", {})
    banned_aliases: Dict[str, List[str]] = sanitiser.get("banned_aliases", {})
    banned_keys = set(sanitiser.get("banned_chemicals", []))

    for canonical in banned_keys:
        aliases = banned_aliases.get(canonical, [])
        all_names = [canonical.replace("_", " ")] + [a.lower() for a in aliases]
        for alias in all_names:
            if alias in norm or (norm in alias and len(norm) >= 4):
                return {
                    "allowed": False,
                    "chemical": chemical_name,
                    "matched_banned_key": canonical,
                    "reason": (
                        f"BANNED: '{canonical}' is blocked by your pool_config.json "
                        f"(primary_system={sanitiser.get('primary_system', 'custom')})."
                    ),
                }
    return {
        "allowed": True,
        "chemical": chemical_name,
        "reason": "Permitted under current pool_config.json rules.",
    }


def temperature_factor(temp_c: float) -> float:
    """Piecewise-linear interpolation of the standard APSP/Taylor LSI temperature factor table."""
    table = [
        (0.0, 0.0), (3.0, 0.1), (8.0, 0.2), (12.0, 0.3), (16.0, 0.4),
        (19.0, 0.5), (24.0, 0.6), (29.0, 0.7), (34.0, 0.8), (41.0, 0.9), (53.0, 1.0),
    ]
    if temp_c <= table[0][0]:
        return table[0][1]
    if temp_c >= table[-1][0]:
        return table[-1][1]
    for i in range(len(table) - 1):
        t0, f0 = table[i]
        t1, f1 = table[i + 1]
        if t0 <= temp_c <= t1:
            return round(f0 + (f1 - f0) * (temp_c - t0) / (t1 - t0), 4)
    return 0.6


def cya_alkalinity_factor(ph: float) -> float:
    """Cyanurate alkalinity correction factor (Henderson-Hasselbalch, pKa=6.88)."""
    fraction_ionised = 1.0 / (1.0 + 10.0 ** (6.88 - ph))
    return round(fraction_ionised * (50.04 / 129.07), 4)


def calculate_lsi(
    ph: float,
    ta_ppm: float,
    ch_ppm: float,
    temp_c: float = 24.0,
    cya_ppm: float = 0.0,
    tds_ppm: float = 1000.0,
    surface_type: str = "quartz_render",
) -> Dict[str, Any]:
    """Calculate Langelier Saturation Index (LSI) with cyanurate alkalinity correction."""
    if ph <= 0 or ta_ppm <= 0 or ch_ppm <= 0:
        raise ValueError("pH, TA, and CH must be positive numbers to calculate LSI")

    cya_factor = cya_alkalinity_factor(ph)
    carbonate_alk = max(1.0, ta_ppm - cya_factor * max(0.0, cya_ppm))
    tf = temperature_factor(temp_c)
    cf = math.log10(ch_ppm) - 0.4
    af = math.log10(carbonate_alk)
    tdsf = 12.1 if tds_ppm <= 1000.0 else 12.1 + 0.1 * math.log10(tds_ppm / 1000.0)
    lsi = ph + tf + cf + af - tdsf

    surface_lbl = surface_type.replace("_", " ")
    if lsi < -0.5:
        status = "strongly_corrosive"
        note = f"Strongly corrosive / etching risk to {surface_lbl} surface and metal heat exchangers"
    elif lsi < -0.3:
        status = "corrosive"
        note = f"Slightly corrosive to {surface_lbl} surface"
    elif lsi <= 0.3:
        status = "balanced"
        note = "Balanced water (ideal -0.3 to +0.3)"
    elif lsi <= 0.5:
        status = "scale_forming"
        note = "Moderately scale-forming"
    else:
        status = "strongly_scale_forming"
        note = "Strongly scale-forming (cloudiness, calcium scale, or metal deposition risk)"

    return {
        "lsi": round(lsi, 2),
        "status": status,
        "note": note,
        "components": {
            "pH": round(ph, 2),
            "TF": round(tf, 3),
            "CF": round(cf, 3),
            "AF": round(af, 3),
            "TDSF": round(tdsf, 3),
            "carbonate_alkalinity_ppm": round(carbonate_alk, 1),
            "cya_correction_factor": cya_factor,
            "temp_c": temp_c,
            "tds_ppm": tds_ppm,
        },
    }


def evaluate_and_dose(
    ph: float,
    ta: float,
    ch: Optional[float] = None,
    fcl: Optional[float] = None,
    cya: float = 0.0,
    temp_c: Optional[float] = None,
    tds_ppm: Optional[float] = None,
    acid_choice: str = "dry_acid",
    hours_since_acid: Optional[float] = None,
    volume_litres_override: Optional[float] = None,
    cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate readings against pool_config.json targets and compute deterministic staged doses."""
    cfg = cfg or load_config()
    pool = cfg["pool"]
    vol = float(volume_litres_override if volume_litres_override is not None else pool["volume_litres"])
    scale_10k = vol / 10000.0
    surface_type = pool.get("surface_type", "quartz_render")
    plumbing = pool.get("plumbing", {})
    liquid_rule = plumbing.get("liquid_dosing_rule", "Pour slowly in front of return jets with pump running.")
    dry_rule = plumbing.get("dry_dosing_rule", "Pre-dissolve in a bucket of pool water and pour slowly in front of return jets.")

    targets = cfg["targets"]
    chem_defaults = cfg["chemistry_defaults"]
    rates = chem_defaults["dosing_rates_per_10000L"]
    temp_c = float(chem_defaults["water_temp_c"] if temp_c is None else temp_c)
    tds_ppm = float(chem_defaults["tds_ppm"] if tds_ppm is None else tds_ppm)

    lsi_result = (
        calculate_lsi(ph, ta, ch, temp_c=temp_c, cya_ppm=cya, tds_ppm=tds_ppm, surface_type=surface_type)
        if (ch is not None and ch > 0 and ta > 0)
        else None
    )

    statuses: Dict[str, str] = {}
    warnings: List[str] = []
    actions: List[Dict[str, Any]] = []

    statuses["pH"] = "low" if ph < targets["pH"]["min"] else ("high" if ph > targets["pH"]["max"] else "ok")
    statuses["TA"] = "low" if ta < targets["TA"]["min"] else ("high" if ta > targets["TA"]["max"] else "ok")

    if ch is not None:
        if ch < targets["CH"]["min"]:
            statuses["CH"] = "low"
        elif ch > targets["CH"]["max"]:
            statuses["CH"] = "high"
            warnings.append(
                f"Calcium/Total hardness ({ch:.0f} ppm) is above target ({targets['CH']['min']}-{targets['CH']['max']} ppm). "
                f"Keep pH strictly within {targets['pH']['min']}-{targets['pH']['max']} to prevent scaling."
            )
        else:
            statuses["CH"] = "ok"

    fcl_target = targets.get("FCl", {"min": 1.0, "max": 3.0, "ideal": 2.0})
    if fcl is not None:
        statuses["FCl"] = "low" if fcl < fcl_target["min"] else ("high" if fcl > fcl_target["max"] else "ok")

    statuses["CyA"] = "low" if cya < targets["CyA"]["min"] else ("high" if cya > targets["CyA"]["max"] else "ok")

    if ph > 8.4 or ph < 7.0:
        warnings.append("pH is outside 7.0-8.4: test-strip CyA reading may be unreliable.")

    if ph > targets["pH"]["max"] or ta > targets["TA"]["max"]:
        ta_drop_for_ta = max(0.0, ta - float(targets["TA"]["ideal"]))
        ph_excess = max(0.0, ph - float(targets["pH"]["ideal"]))
        est_steps_for_ph = max(1, math.ceil(ph_excess / 0.45))

        if acid_choice == "hcl_32pct":
            total_ml_ta = (ta_drop_for_ta / 10.0) * rates["hcl_32pct_ml_per_minus_10ppm_ta"] * scale_10k
            max_step = rates["hcl_32pct_max_step_ml"] * scale_10k
            est_total_ml = max(total_ml_ta, est_steps_for_ph * max_step)
            first_step_ml = min(max_step, max(100.0, round(est_total_ml / 50.0) * 50.0))
            if ph <= targets["pH"]["max"] + 0.2 and ta <= targets["TA"]["max"]:
                first_step_ml = min(first_step_ml, round(max_step * 0.5 / 50.0) * 50.0)
            steps = max(1, math.ceil(est_total_ml / max_step))
            actions.append({
                "priority": 1,
                "chemical": "Hydrochloric acid (32% HCl)",
                "chemical_key": "hcl_32pct",
                "first_step_dose": round(first_step_ml),
                "unit": "mL",
                "estimated_total_dose": round(est_total_ml),
                "estimated_steps": steps,
                "wait_hours_before_retest": rates["acid_step_wait_hours"],
                "dosing_location": liquid_rule,
                "safety": "Wear eye/skin PPE. Never mix acid with chlorine. Run pump 2-4 hours, then re-test.",
            })
        else:
            total_g_ta = (ta_drop_for_ta / 10.0) * rates["dry_acid_g_per_minus_10ppm_ta"] * scale_10k
            max_step = rates["dry_acid_max_step_g"] * scale_10k
            est_total_g = max(total_g_ta, est_steps_for_ph * max_step)
            first_step_g = min(max_step, max(100.0, round(est_total_g / 50.0) * 50.0))
            if ph <= targets["pH"]["max"] + 0.2 and ta <= targets["TA"]["max"]:
                first_step_g = min(first_step_g, round(max_step * 0.5 / 50.0) * 50.0)
            steps = max(1, math.ceil(est_total_g / max_step))
            actions.append({
                "priority": 1,
                "chemical": "Dry acid (sodium bisulphate)",
                "chemical_key": "dry_acid",
                "first_step_dose": round(first_step_g),
                "unit": "g",
                "estimated_total_dose": round(est_total_g),
                "estimated_steps": steps,
                "wait_hours_before_retest": rates["acid_step_wait_hours"],
                "dosing_location": dry_rule,
                "safety": "Never mix with chlorine. Run pump 2-4 hours before re-testing in the middle elbow-deep.",
            })

    elif ta < targets["TA"]["min"] or ph < targets["pH"]["min"]:
        ta_needed = max(20.0, float(targets["TA"]["ideal"]) - ta)
        total_g = round(((ta_needed / 10.0) * rates["bicarb_g_per_plus_10ppm_ta"] * scale_10k) / 50.0) * 50.0
        max_step = rates["bicarb_max_step_g"] * scale_10k
        first_step_g = min(max_step, total_g)
        steps = max(1, math.ceil(total_g / max_step))
        actions.append({
            "priority": 1,
            "chemical": "Sodium bicarbonate (alkalinity buffer)",
            "chemical_key": "sodium_bicarbonate",
            "first_step_dose": round(first_step_g),
            "unit": "g",
            "estimated_total_dose": round(total_g),
            "estimated_steps": steps,
            "wait_hours_before_retest": rates["bicarb_step_wait_hours"],
            "dosing_location": dry_rule,
            "safety": "Use sodium bicarbonate for safe alkalinity/pH lift; check banned_chemicals before using soda ash.",
        })

    if fcl is not None and fcl < float(fcl_target["ideal"]):
        ideal_fcl = float(fcl_target["ideal"])
        delta_fcl = max(0.0, ideal_fcl - fcl)
        exact_ml = delta_fcl * rates["liquid_chlorine_12_5pct_ml_per_plus_1ppm_fcl"] * scale_10k
        recommended_ml = max(200, int(round(exact_ml / 50.0) * 50))

        blocked_reasons: List[str] = []
        max_ph_for_cl = float(rates["liquid_chlorine_max_ph_for_dosing"])
        min_hrs_after_acid = float(rates["liquid_chlorine_min_hours_after_acid"])
        if ph > max_ph_for_cl:
            blocked_reasons.append(f"pH is {ph:.2f} (> {max_ph_for_cl}): lower pH first before chlorinating")
        if hours_since_acid is not None and hours_since_acid < min_hrs_after_acid:
            blocked_reasons.append(
                f"Only {hours_since_acid:.1f} h since acid dose (must wait at least {min_hrs_after_acid} h)"
            )

        actions.append({
            "priority": 2,
            "chemical": "Liquid chlorine (12.5% sodium hypochlorite)",
            "chemical_key": "liquid_chlorine_12_5pct",
            "recommended_dose": recommended_ml,
            "exact_stoichiometric_ml_for_target": round(exact_ml),
            "target_fcl_ppm": ideal_fcl,
            "unit": "mL",
            "gated_status": "HOLD" if blocked_reasons else "READY",
            "hold_reasons": blocked_reasons,
            "timing": "Evening (low UV), run pump 30-60 minutes after dosing.",
            "dosing_location": liquid_rule,
            "safety": "Never mix with acid. Verify sanitiser compatibility before using alternative chlorine forms.",
        })

    return {
        "pool_volume_litres": round(vol, 1),
        "pool_volume_us_gallons": round(vol / US_GALLON_TO_LITRES, 1),
        "surface_type": surface_type,
        "primary_system": cfg.get("sanitiser", {}).get("primary_system", "chlorine"),
        "inputs": {"pH": ph, "TA": ta, "CH": ch, "FCl": fcl, "CyA": cya, "temp_c": temp_c, "tds_ppm": tds_ppm},
        "statuses": statuses,
        "lsi": lsi_result,
        "warnings": warnings,
        "actions": actions,
    }


def format_human(data: Dict[str, Any]) -> str:
    lines = [
        f"Pool Chemistry Evaluation ({data['pool_volume_litres']:,.0f} L / {data['pool_volume_us_gallons']:,.0f} US gal, {data['surface_type']})",
        "Statuses: " + ", ".join(f"{k}={v}" for k, v in data["statuses"].items()),
    ]
    if data["lsi"]:
        lsi = data["lsi"]
        lines.append(f"LSI: {lsi['lsi']:+.2f} ({lsi['status']}) - {lsi['note']}")
    if data["warnings"]:
        lines.append("Warnings:")
        for w in data["warnings"]:
            lines.append(f"  ! {w}")
    if data["actions"]:
        lines.append("Recommended Actions:")
        for a in data["actions"]:
            if a["priority"] == 1:
                lines.append(
                    f"  1. {a['chemical']}: add {a['first_step_dose']} {a['unit']} "
                    f"(est. total {a['estimated_total_dose']} {a['unit']} over {a['estimated_steps']} step(s); "
                    f"wait {a['wait_hours_before_retest']} h & re-test)"
                )
            else:
                gate = a["gated_status"]
                extra = f" [{'; '.join(a['hold_reasons'])}]" if a["hold_reasons"] else ""
                lines.append(
                    f"  2. {a['chemical']}: {a['recommended_dose']} {a['unit']} -> {gate}{extra}"
                )
            lines.append(f"     Location: {a['dosing_location']}")
    else:
        lines.append("Recommended Actions: None - water is balanced.")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministic pool chemistry, LSI, and staged dosing calculator")
    parser.add_argument("--config", type=str, default=None, help="Path to pool_config.json (or set POOL_AGENT_CONFIG)")
    parser.add_argument("--volume-litres", type=float, default=None, help="Override pool volume in litres")
    parser.add_argument("--volume-gallons", type=float, default=None, help="Override pool volume in US gallons")
    parser.add_argument("--ph", type=float, help="pH reading")
    parser.add_argument("--ta", type=float, help="Total Alkalinity (ppm)")
    parser.add_argument("--ch", type=float, default=None, help="Calcium/Total Hardness (ppm)")
    parser.add_argument("--fcl", type=float, default=None, help="Free Chlorine (ppm)")
    parser.add_argument("--cya", type=float, default=0.0, help="Cyanuric Acid / Stabilizer (ppm)")
    parser.add_argument("--temp-c", type=float, default=None, help="Water temperature (C)")
    parser.add_argument("--tds", type=float, default=None, help="Total Dissolved Solids (ppm)")
    parser.add_argument("--acid", choices=["dry_acid", "hcl_32pct"], default="dry_acid", help="Preferred acid type")
    parser.add_argument("--hours-since-acid", type=float, default=None, help="Hours elapsed since last acid dose")
    parser.add_argument("--check-chemical", type=str, default=None, help="Verify if a chemical is permitted (exit 2 if banned)")
    parser.add_argument("--human", action="store_true", help="Print human-readable summary instead of JSON")
    args = parser.parse_args()

    cfg = load_config(resolve_config_path(args.config))

    if args.check_chemical:
        res = check_chemical_allowed(args.check_chemical, cfg=cfg)
        print(json.dumps(res, indent=2))
        return 0 if res["allowed"] else 2

    if args.ph is None or args.ta is None:
        parser.error("--ph and --ta are required unless --check-chemical is passed")

    vol_override = args.volume_litres
    if args.volume_gallons is not None:
        vol_override = args.volume_gallons * US_GALLON_TO_LITRES

    result = evaluate_and_dose(
        ph=args.ph,
        ta=args.ta,
        ch=args.ch,
        fcl=args.fcl,
        cya=args.cya,
        temp_c=args.temp_c,
        tds_ppm=args.tds,
        acid_choice=args.acid,
        hours_since_acid=args.hours_since_acid,
        volume_litres_override=vol_override,
        cfg=cfg,
    )
    if args.human:
        print(format_human(result))
    else:
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
