#!/usr/bin/env python3
"""Deterministic CSV single-source-of-truth ledger, inventory, maintenance, and running-cost CLI."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chemistry  # noqa: E402

CSV_SCHEMAS: Dict[str, List[str]] = {
    "water_log.csv": [
        "entry_id", "timestamp_iso", "entry_type", "test_method",
        "tcl_ppm", "fcl_ppm", "ph", "ta_ppm", "ch_ppm", "cya_ppm", "cu_ppm", "lsi",
        "chemical_key", "dose_amount", "dose_unit", "water_clarity", "photo_path", "notes",
    ],
    "supplies_inventory.csv": [
        "item_id", "name", "chemical_key", "category", "brand", "pack_size", "unit",
        "qty_on_hand", "reorder_threshold", "unit_cost", "cost_per_unit_measure",
        "preferred_supplier", "sku_or_url", "system_compatible", "expiry_date", "notes",
    ],
    "equipment_accessories.csv": [
        "asset_id", "asset_type", "name", "manufacturer", "model", "serial_number",
        "status", "power_watts", "daily_runtime_hrs", "purchase_date", "warranty_expiry",
        "replacement_cost", "manual_path", "notes",
    ],
    "running_costs.csv": [
        "cost_id", "date", "category", "cost_type", "item_id", "description",
        "quantity", "unit", "amount", "supplier", "approved_by_user",
        "reported_to_accountant", "accounting_ref", "notes",
    ],
    "budgets.csv": [
        "budget_id", "category", "period", "budget_cap", "quote_benchmark", "status", "notes",
    ],
    "contacts.csv": [
        "contact_id", "role", "name", "location", "phone", "email", "website", "notes",
    ],
    "maintenance_schedule.csv": [
        "task_id", "task_name", "asset_id", "frequency_days",
        "last_completed_date", "next_due_date", "priority", "instructions", "notes",
    ],
}


def resolve_data_dir(data_dir_arg: Optional[str] = None) -> Path:
    if data_dir_arg:
        return Path(data_dir_arg)
    env_d = os.environ.get("POOL_AGENT_DATA_DIR")
    if env_d:
        return Path(env_d)
    return Path.cwd() / "data"


def load_csv(path: Path) -> List[Dict[str, str]]:
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def save_csv(path: Path, fieldnames: List[str], rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fieldnames})


def get_fieldnames(path: Path, default_name: str) -> List[str]:
    if path.exists():
        with open(path, "r", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            header = next(reader, None)
            if header:
                return header
    return CSV_SCHEMAS[default_name]


def next_id(rows: List[Dict[str, str]], col: str, prefix: str, width: int = 3) -> str:
    max_n = 0
    for r in rows:
        val = r.get(col, "")
        if val.startswith(prefix):
            tail = val[len(prefix):]
            if tail.isdigit():
                max_n = max(max_n, int(tail))
    return f"{prefix}{max_n + 1:0{width}d}"


def parse_float(val: Optional[str]) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.upper() in ("TBD", "N/A", "NONE", "NULL"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def now_local_iso() -> str:
    return dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


def today_local() -> dt.date:
    return dt.datetime.now().astimezone().date()


def cmd_init(args: argparse.Namespace, data_dir: Path) -> Dict[str, Any]:
    """Bootstrap pool_config.json, header-only CSV tables, and manuals/INDEX.md without overwriting existing data."""
    root = Path(args.root).resolve() if args.root else Path.cwd()
    cfg_dst = Path(args.config) if args.config else (root / "config" / "pool_config.json")
    cfg_src = REPO_ROOT / "config" / "pool_config.example.json"
    manuals_dst = root / "manuals" / "INDEX.md"
    manuals_src = REPO_ROOT / "manuals" / "INDEX.md"

    created: List[str] = []
    skipped: List[str] = []

    cfg_dst.parent.mkdir(parents=True, exist_ok=True)
    if not cfg_dst.exists() or args.force:
        if cfg_src.exists():
            shutil.copyfile(cfg_src, cfg_dst)
            created.append(str(cfg_dst))
    else:
        skipped.append(str(cfg_dst))

    data_dir.mkdir(parents=True, exist_ok=True)
    for fname, headers in CSV_SCHEMAS.items():
        p = data_dir / fname
        if not p.exists() or args.force:
            save_csv(p, headers, [])
            created.append(str(p))
        else:
            skipped.append(str(p))

    manuals_dst.parent.mkdir(parents=True, exist_ok=True)
    if not manuals_dst.exists() or args.force:
        if manuals_src.exists() and manuals_src.resolve() != manuals_dst.resolve():
            shutil.copyfile(manuals_src, manuals_dst)
            created.append(str(manuals_dst))
        elif not manuals_dst.exists():
            manuals_dst.write_text("# Pool Equipment & Supplies Manuals Index\n", encoding="utf-8")
            created.append(str(manuals_dst))
    else:
        skipped.append(str(manuals_dst))

    return {"status": "initialized", "created": created, "skipped": skipped}


def cmd_log_test(args: argparse.Namespace, data_dir: Path, cfg: Dict[str, Any]) -> Dict[str, Any]:
    wl_path = data_dir / "water_log.csv"
    fields = get_fieldnames(wl_path, "water_log.csv")
    rows = load_csv(wl_path)
    eid = next_id(rows, "entry_id", "WL-", 4)

    lsi_val = ""
    lsi_info = None
    if args.ph is not None and args.ta is not None and args.ch is not None and args.ch > 0 and args.ta > 0:
        lsi_info = chemistry.calculate_lsi(
            ph=args.ph,
            ta_ppm=args.ta,
            ch_ppm=args.ch,
            temp_c=args.temp_c if args.temp_c is not None else cfg["chemistry_defaults"]["water_temp_c"],
            cya_ppm=args.cya or 0.0,
            tds_ppm=cfg["chemistry_defaults"]["tds_ppm"],
            surface_type=cfg["pool"].get("surface_type", "quartz_render"),
        )
        lsi_val = f"{lsi_info['lsi']:.2f}"

    row = {
        "entry_id": eid,
        "timestamp_iso": args.timestamp or now_local_iso(),
        "entry_type": "test",
        "test_method": args.method or "strip_reader",
        "tcl_ppm": "" if args.tcl is None else args.tcl,
        "fcl_ppm": "" if args.fcl is None else args.fcl,
        "ph": "" if args.ph is None else args.ph,
        "ta_ppm": "" if args.ta is None else args.ta,
        "ch_ppm": "" if args.ch is None else args.ch,
        "cya_ppm": "" if args.cya is None else args.cya,
        "cu_ppm": "" if args.cu is None else args.cu,
        "lsi": lsi_val,
        "chemical_key": "",
        "dose_amount": "",
        "dose_unit": "",
        "water_clarity": args.clarity or "",
        "photo_path": args.photo or "",
        "notes": args.notes or "",
    }
    rows.append(row)
    save_csv(wl_path, fields, rows)
    return {"status": "logged", "entry": row, "lsi_detail": lsi_info}


def cmd_log_dose(args: argparse.Namespace, data_dir: Path, cfg: Dict[str, Any]) -> Dict[str, Any]:
    chk = chemistry.check_chemical_allowed(args.chemical_key, cfg=cfg)
    if not chk["allowed"]:
        return {"status": "BLOCKED", "reason": chk["reason"]}

    wl_path = data_dir / "water_log.csv"
    wl_fields = get_fieldnames(wl_path, "water_log.csv")
    wl_rows = load_csv(wl_path)
    eid = next_id(wl_rows, "entry_id", "WL-", 4)

    ts = args.timestamp or now_local_iso()
    wl_row = {
        "entry_id": eid,
        "timestamp_iso": ts,
        "entry_type": "dose",
        "test_method": "manual_dose",
        "tcl_ppm": "", "fcl_ppm": "", "ph": "", "ta_ppm": "", "ch_ppm": "", "cya_ppm": "", "cu_ppm": "", "lsi": "",
        "chemical_key": args.chemical_key,
        "dose_amount": args.amount,
        "dose_unit": args.unit,
        "water_clarity": "",
        "photo_path": "",
        "notes": args.notes or "",
    }
    wl_rows.append(wl_row)
    save_csv(wl_path, wl_fields, wl_rows)

    sup_path = data_dir / "supplies_inventory.csv"
    sup_fields = get_fieldnames(sup_path, "supplies_inventory.csv")
    sup_rows = load_csv(sup_path)

    matched_item = None
    for r in sup_rows:
        if r.get("chemical_key", "").strip().lower() == args.chemical_key.strip().lower():
            matched_item = r
            break

    consumption_cost = None
    inv_update = None
    if matched_item:
        inv_unit = matched_item.get("unit", "").strip().lower()
        dose_unit = args.unit.strip().lower()
        amt_in_inv_unit = args.amount
        if inv_unit == "kg" and dose_unit == "g":
            amt_in_inv_unit = args.amount / 1000.0
        elif inv_unit == "l" and dose_unit == "ml":
            amt_in_inv_unit = args.amount / 1000.0
        elif inv_unit == "g" and dose_unit == "kg":
            amt_in_inv_unit = args.amount * 1000.0
        elif inv_unit == "ml" and dose_unit == "l":
            amt_in_inv_unit = args.amount * 1000.0

        cur_qty = parse_float(matched_item.get("qty_on_hand"))
        if cur_qty is not None:
            new_qty = max(0.0, round(cur_qty - amt_in_inv_unit, 3))
            matched_item["qty_on_hand"] = str(new_qty)
            inv_update = {"item_id": matched_item["item_id"], "old_qty": cur_qty, "new_qty": new_qty, "unit": matched_item["unit"]}
            save_csv(sup_path, sup_fields, sup_rows)

        cpu = parse_float(matched_item.get("cost_per_unit_measure"))
        if cpu is not None:
            consumption_cost = round(amt_in_inv_unit * cpu, 2)

    rc_entry = None
    if consumption_cost is not None:
        rc_path = data_dir / "running_costs.csv"
        rc_fields = get_fieldnames(rc_path, "running_costs.csv")
        rc_rows = load_csv(rc_path)
        cid = next_id(rc_rows, "cost_id", "RC-", 4)
        rc_entry = {
            "cost_id": cid,
            "date": ts[:10],
            "category": "chemicals",
            "cost_type": "consumption",
            "item_id": matched_item["item_id"] if matched_item else "",
            "description": f"Chemical consumption: {args.chemical_key} ({args.amount} {args.unit})",
            "quantity": args.amount,
            "unit": args.unit,
            "amount": f"{consumption_cost:.2f}",
            "supplier": matched_item.get("preferred_supplier", "") if matched_item else "",
            "approved_by_user": "n/a",
            "reported_to_accountant": "n/a",
            "accounting_ref": "",
            "notes": f"Auto-logged from {eid}",
        }
        rc_rows.append(rc_entry)
        save_csv(rc_path, rc_fields, rc_rows)

    return {"status": "logged", "water_log_entry": wl_row, "inventory_update": inv_update, "consumption_cost_entry": rc_entry}


def cmd_log_purchase(args: argparse.Namespace, data_dir: Path, cfg: Dict[str, Any]) -> Dict[str, Any]:
    rc_path = data_dir / "running_costs.csv"
    rc_fields = get_fieldnames(rc_path, "running_costs.csv")
    rc_rows = load_csv(rc_path)
    cid = next_id(rc_rows, "cost_id", "RC-", 4)

    pdate = args.date or today_local().isoformat()
    rc_row = {
        "cost_id": cid,
        "date": pdate,
        "category": args.category,
        "cost_type": "purchase",
        "item_id": args.item_id or "",
        "description": args.description,
        "quantity": args.quantity,
        "unit": args.unit,
        "amount": f"{args.amount:.2f}",
        "supplier": args.supplier,
        "approved_by_user": "yes" if args.approved else "no",
        "reported_to_accountant": "no",
        "accounting_ref": "",
        "notes": args.notes or "",
    }
    rc_rows.append(rc_row)
    save_csv(rc_path, rc_fields, rc_rows)

    inv_update = None
    if args.item_id and args.item_id.startswith("SUP-"):
        sup_path = data_dir / "supplies_inventory.csv"
        sup_fields = get_fieldnames(sup_path, "supplies_inventory.csv")
        sup_rows = load_csv(sup_path)
        for r in sup_rows:
            if r.get("item_id") == args.item_id:
                cur = parse_float(r.get("qty_on_hand")) or 0.0
                pack = parse_float(r.get("pack_size")) or 1.0
                added = args.quantity * pack if args.unit.lower() in ("pack", "packs", "drum", "drums", "bottle", "bottles", "tub", "tubs", "unit", "units") else args.quantity
                new_q = round(cur + added, 3)
                r["qty_on_hand"] = str(new_q)
                if args.quantity > 0:
                    r["unit_cost"] = f"{args.amount / args.quantity:.2f}"
                save_csv(sup_path, sup_fields, sup_rows)
                inv_update = {"item_id": args.item_id, "old_qty": cur, "added": added, "new_qty": new_q, "unit": r.get("unit")}
                break

    if args.item_id and args.item_id.startswith(("EQ-", "ACC-")):
        eq_path = data_dir / "equipment_accessories.csv"
        eq_fields = get_fieldnames(eq_path, "equipment_accessories.csv")
        eq_rows = load_csv(eq_path)
        for r in eq_rows:
            if r.get("asset_id") == args.item_id:
                r["purchase_date"] = pdate
                r["replacement_cost"] = f"{args.amount:.2f}"
                save_csv(eq_path, eq_fields, eq_rows)
                inv_update = {"asset_id": args.item_id, "purchase_date": pdate, "cost": args.amount}
                break

    fin = cfg.get("finance", {})
    ccy = fin.get("currency_code", "USD")
    sym = fin.get("currency_symbol", "$")
    acct_label = fin.get("accountant_label", "Finance / Accountant")

    accounting_summary = (
        f"Pool Purchase Recorded ({cid}) -> Notify {acct_label}: "
        f"{pdate} | {args.category} | {args.description} "
        f"(qty {args.quantity:g} {args.unit}) | {sym}{args.amount:.2f} {ccy} | "
        f"supplier: {args.supplier} | approved_by_user: {rc_row['approved_by_user']}"
    )

    return {
        "status": "logged",
        "cost_entry": rc_row,
        "inventory_or_asset_update": inv_update,
        "accounting_summary": accounting_summary,
    }


def cmd_mark_reported(args: argparse.Namespace, data_dir: Path) -> Dict[str, Any]:
    rc_path = data_dir / "running_costs.csv"
    rc_fields = get_fieldnames(rc_path, "running_costs.csv")
    rc_rows = load_csv(rc_path)
    for r in rc_rows:
        if r.get("cost_id") == args.cost_id:
            r["reported_to_accountant"] = "yes"
            r["accounting_ref"] = args.ref or ""
            save_csv(rc_path, rc_fields, rc_rows)
            return {"status": "updated", "cost_id": args.cost_id, "reported_to_accountant": "yes", "accounting_ref": r["accounting_ref"]}
    return {"status": "not_found", "cost_id": args.cost_id}


def cmd_running_costs(args: argparse.Namespace, data_dir: Path, cfg: Dict[str, Any]) -> Dict[str, Any]:
    rc_rows = load_csv(data_dir / "running_costs.csv")
    eq_rows = load_csv(data_dir / "equipment_accessories.csv")
    b_rows = load_csv(data_dir / "budgets.csv")

    fin = cfg.get("finance", {})
    ccy = fin.get("currency_code", "USD")
    tariff = args.tariff if args.tariff is not None else fin.get("electricity_tariff_per_kwh")

    recorded_purchases = 0.0
    recorded_consumption = 0.0
    quotes_benchmark = 0.0
    unreported_purchases: List[Dict[str, str]] = []
    by_category: Dict[str, float] = {}

    for r in rc_rows:
        amt = parse_float(r.get("amount")) or 0.0
        ctype = r.get("cost_type", "").strip().lower()
        cat = r.get("category", "other").strip().lower()
        if ctype == "purchase":
            recorded_purchases += amt
            by_category[cat] = round(by_category.get(cat, 0.0) + amt, 2)
            if r.get("reported_to_accountant", "").strip().lower() == "no":
                unreported_purchases.append({"cost_id": r["cost_id"], "date": r["date"], "description": r["description"], "amount": r["amount"]})
        elif ctype == "consumption":
            recorded_consumption += amt
        elif ctype == "quote_benchmark":
            quotes_benchmark += amt

    elec_items = []
    total_daily_kwh = 0.0
    missing_power_or_runtime: List[str] = []
    total_replacement_value = 0.0

    for eq in eq_rows:
        rep = parse_float(eq.get("replacement_cost"))
        if rep:
            total_replacement_value += rep
        if eq.get("asset_type") != "equipment":
            continue
        watts = parse_float(eq.get("power_watts"))
        hrs = parse_float(eq.get("daily_runtime_hrs"))
        status = eq.get("status", "")
        if status.startswith("active"):
            if watts is not None and hrs is not None:
                daily_kwh = (watts / 1000.0) * hrs
                total_daily_kwh += daily_kwh
                elec_items.append({
                    "asset_id": eq["asset_id"],
                    "name": eq["name"],
                    "power_watts": watts,
                    "daily_runtime_hrs": hrs,
                    "daily_kwh": round(daily_kwh, 3),
                    "monthly_kwh": round(daily_kwh * 30.4, 1),
                    "annual_kwh": round(daily_kwh * 365.0, 1),
                    "monthly_cost": round(daily_kwh * 30.4 * tariff, 2) if tariff is not None else None,
                    "annual_cost": round(daily_kwh * 365.0 * tariff, 2) if tariff is not None else None,
                })
            else:
                missing_power_or_runtime.append(f"{eq['asset_id']} ({eq['name']}): power_watts={eq.get('power_watts')}, daily_runtime_hrs={eq.get('daily_runtime_hrs')}")

    inferred_electricity = {
        "currency": ccy,
        "tariff_per_kwh": tariff,
        "known_active_daily_kwh": round(total_daily_kwh, 3),
        "known_active_monthly_kwh": round(total_daily_kwh * 30.4, 1),
        "known_active_annual_kwh": round(total_daily_kwh * 365.0, 1),
        "inferred_daily_cost": round(total_daily_kwh * tariff, 2) if tariff is not None else None,
        "inferred_monthly_cost": round(total_daily_kwh * 30.4 * tariff, 2) if tariff is not None else None,
        "inferred_annual_cost": round(total_daily_kwh * 365.0 * tariff, 2) if tariff is not None else None,
        "equipment_breakdown": elec_items,
        "missing_specs_for_full_inference": missing_power_or_runtime + (["electricity_tariff_per_kwh in pool_config.json"] if tariff is None else []),
    }

    budget_summary = []
    for b in b_rows:
        cat = b.get("category", "")
        cap = parse_float(b.get("budget_cap"))
        spent = by_category.get(cat, 0.0)
        budget_summary.append({
            "budget_id": b.get("budget_id"),
            "category": cat,
            "period": b.get("period"),
            "budget_cap": cap,
            "recorded_spend": spent,
            "variance": round(cap - spent, 2) if cap is not None else None,
            "status": b.get("status"),
        })

    return {
        "currency": ccy,
        "recorded_purchases_total": round(recorded_purchases, 2),
        "recorded_chemical_consumption_total": round(recorded_consumption, 2),
        "quote_benchmarks_total": round(quotes_benchmark, 2),
        "known_equipment_replacement_value": round(total_replacement_value, 2),
        "unreported_purchases_for_accountant": unreported_purchases,
        "inferred_electricity": inferred_electricity,
        "budgets": budget_summary,
    }


def cmd_check_maintenance(args: argparse.Namespace, data_dir: Path) -> Dict[str, Any]:
    today = dt.date.fromisoformat(args.as_of) if args.as_of else today_local()
    m_rows = load_csv(data_dir / "maintenance_schedule.csv")
    eq_rows = load_csv(data_dir / "equipment_accessories.csv")
    sup_rows = load_csv(data_dir / "supplies_inventory.csv")

    overdue = []
    due_soon = []
    for m in m_rows:
        nd = m.get("next_due_date", "").strip()
        if not nd or nd.upper() == "TBD":
            continue
        try:
            d = dt.date.fromisoformat(nd)
        except ValueError:
            continue
        delta = (d - today).days
        item = {"task_id": m["task_id"], "task_name": m["task_name"], "next_due_date": nd, "days_until_due": delta, "priority": m["priority"]}
        if delta < 0:
            overdue.append(item)
        elif delta <= 14:
            due_soon.append(item)

    warranty_alerts = []
    for eq in eq_rows:
        we = eq.get("warranty_expiry", "").strip()
        if not we or we.upper() in ("TBD", "N/A"):
            continue
        try:
            d = dt.date.fromisoformat(we)
        except ValueError:
            continue
        delta = (d - today).days
        if delta <= 60:
            warranty_alerts.append({
                "asset_id": eq["asset_id"],
                "name": eq["name"],
                "warranty_expiry": we,
                "days_remaining": delta,
                "status": "expired" if delta < 0 else "expiring_soon",
            })

    low_stock = []
    tbd_stock = []
    for s in sup_rows:
        q = parse_float(s.get("qty_on_hand"))
        thr = parse_float(s.get("reorder_threshold"))
        if q is None:
            tbd_stock.append({"item_id": s["item_id"], "name": s["name"], "qty_on_hand": s.get("qty_on_hand")})
        elif thr is not None and q <= thr:
            low_stock.append({"item_id": s["item_id"], "name": s["name"], "qty_on_hand": q, "reorder_threshold": thr, "unit": s.get("unit")})

    return {
        "as_of_date": today.isoformat(),
        "overdue_maintenance": overdue,
        "due_within_14_days": due_soon,
        "warranty_alerts_60d": warranty_alerts,
        "low_stock_supplies": low_stock,
        "tbd_stock_items_count": len(tbd_stock),
    }


def md_table(headers: List[str], rows: List[List[str]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for r in rows:
        lines.append("| " + " | ".join(str(x).replace("|", "\\|") for x in r) + " |")
    return "\n".join(lines)


def cmd_render_md(args: argparse.Namespace, data_dir: Path, cfg: Dict[str, Any], out_path: Path) -> Dict[str, Any]:
    wl = load_csv(data_dir / "water_log.csv")
    sup = load_csv(data_dir / "supplies_inventory.csv")
    eq = load_csv(data_dir / "equipment_accessories.csv")
    maint = load_csv(data_dir / "maintenance_schedule.csv")
    contacts = load_csv(data_dir / "contacts.csv")

    costs = cmd_running_costs(argparse.Namespace(tariff=None), data_dir, cfg)
    alerts = cmd_check_maintenance(argparse.Namespace(as_of=None), data_dir)

    fin = cfg.get("finance", {})
    ccy = fin.get("currency_code", "USD")
    sym = fin.get("currency_symbol", "$")
    pool = cfg.get("pool", {})

    lines: List[str] = [
        f"# {pool.get('name', 'Pool')} - Operations Dashboard",
        f"_Auto-generated from CSV source-of-truth tables on {now_local_iso()}. Do not hand-edit; run python3 tools/ledger.py render-md._",
        "",
        "## 1. Latest Water Readings & Doses (last 10 entries)",
    ]
    recent_wl = wl[-10:]
    lines.append(md_table(
        ["ID", "Timestamp", "Type", "FCl", "pH", "TA", "CH", "CyA", "LSI", "Dose / Notes"],
        [
            [
                r["entry_id"], r["timestamp_iso"][:16], r["entry_type"],
                r["fcl_ppm"], r["ph"], r["ta_ppm"], r["ch_ppm"], r["cya_ppm"], r["lsi"],
                (f"{r['chemical_key']} {r['dose_amount']}{r['dose_unit']}" if r["chemical_key"] else r["notes"][:60]),
            ]
            for r in recent_wl
        ],
    ))

    lines += ["", "## 2. Supplies Inventory"]
    lines.append(md_table(
        ["ID", "Name", "Qty", "Unit", f"Unit Cost ({ccy})", "Compatible", "Supplier"],
        [[r["item_id"], r["name"], r["qty_on_hand"], r["unit"], r["unit_cost"], r["system_compatible"], r["preferred_supplier"]] for r in sup],
    ))

    lines += ["", "## 3. Equipment & Accessories"]
    lines.append(md_table(
        ["ID", "Type", "Name", "Status", "Watts", "Hrs/day", "Warranty", "Manual"],
        [[r["asset_id"], r["asset_type"], r["name"], r["status"], r["power_watts"], r["daily_runtime_hrs"], r["warranty_expiry"], r["manual_path"]] for r in eq],
    ))

    ie = costs["inferred_electricity"]
    monthly_elec_str = f"{sym}{ie['inferred_monthly_cost']:.2f} {ccy}" if ie["inferred_monthly_cost"] is not None else "TBD (set tariff & equipment specs)"
    lines += [
        "",
        "## 4. Running Costs & Inferred Electricity",
        f"- **Recorded purchases:** {sym}{costs['recorded_purchases_total']:.2f} {ccy}",
        f"- **Recorded chemical consumption:** {sym}{costs['recorded_chemical_consumption_total']:.2f} {ccy}",
        f"- **Known active electricity:** {ie['known_active_daily_kwh']} kWh/day ({ie['known_active_monthly_kwh']} kWh/month) -> **{monthly_elec_str}/month**",
        f"- **Unreported purchases for accountant:** {len(costs['unreported_purchases_for_accountant'])}",
    ]
    if ie["missing_specs_for_full_inference"]:
        lines.append("- **Missing inputs for full electricity inference:** " + "; ".join(ie["missing_specs_for_full_inference"]))

    lines += [
        "",
        "## 5. Maintenance & Alerts",
        f"- **Overdue tasks:** {len(alerts['overdue_maintenance'])} | **Due within 14d:** {len(alerts['due_within_14_days'])} | **Warranty alerts (60d):** {len(alerts['warranty_alerts_60d'])} | **Low stock:** {len(alerts['low_stock_supplies'])}",
        "",
    ]
    lines.append(md_table(
        ["Task ID", "Task", "Asset", "Freq (d)", "Last Done", "Next Due", "Priority"],
        [[r["task_id"], r["task_name"], r["asset_id"], r["frequency_days"], r["last_completed_date"], r["next_due_date"], r["priority"]] for r in maint],
    ))

    lines += ["", "## 6. Key Contacts"]
    lines.append(md_table(
        ["ID", "Role", "Name", "Location", "Phone", "Website"],
        [[r["contact_id"], r["role"], r["name"], r["location"], r["phone"], r["website"]] for r in contacts],
    ))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"status": "rendered", "path": str(out_path), "bytes": out_path.stat().st_size}


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministic pool CSV ledger, inventory, maintenance, and running-cost CLI")
    parser.add_argument("--config", type=str, default=None, help="Path to pool_config.json (or set POOL_AGENT_CONFIG)")
    parser.add_argument("--data-dir", type=str, default=None, help="Directory holding CSV ledger tables (or set POOL_AGENT_DATA_DIR)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Bootstrap config/pool_config.json, empty CSV tables, and manuals/INDEX.md")
    p_init.add_argument("--root", type=str, default=None, help="Target root directory (default: current working directory)")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing config/CSVs")

    p_test = sub.add_parser("log-test", help="Append a water test reading + computed LSI to water_log.csv")
    p_test.add_argument("--method", default="strip_reader")
    p_test.add_argument("--timestamp", default=None)
    p_test.add_argument("--tcl", type=float, default=None)
    p_test.add_argument("--fcl", type=float, default=None)
    p_test.add_argument("--ph", type=float, default=None)
    p_test.add_argument("--ta", type=float, default=None)
    p_test.add_argument("--ch", type=float, default=None)
    p_test.add_argument("--cya", type=float, default=None)
    p_test.add_argument("--cu", type=float, default=None)
    p_test.add_argument("--temp-c", type=float, default=None)
    p_test.add_argument("--clarity", default="")
    p_test.add_argument("--photo", default="")
    p_test.add_argument("--notes", default="")

    p_dose = sub.add_parser("log-dose", help="Log chemical dose, block banned chemicals, decrement stock, log consumption cost")
    p_dose.add_argument("--chemical-key", required=True)
    p_dose.add_argument("--amount", type=float, required=True)
    p_dose.add_argument("--unit", required=True, help="g, kg, mL, L")
    p_dose.add_argument("--timestamp", default=None)
    p_dose.add_argument("--notes", default="")

    p_purch = sub.add_parser("log-purchase", help="Record purchase spend, update stock/asset, emit accounting summary")
    p_purch.add_argument("--category", required=True, choices=["chemicals", "equipment", "accessories", "parts", "service", "testing"])
    p_purch.add_argument("--description", required=True)
    p_purch.add_argument("--amount", type=float, required=True)
    p_purch.add_argument("--supplier", required=True)
    p_purch.add_argument("--quantity", type=float, default=1.0)
    p_purch.add_argument("--unit", default="unit")
    p_purch.add_argument("--item-id", default="")
    p_purch.add_argument("--date", default=None)
    p_purch.add_argument("--approved", action="store_true", help="Mark approved_by_user=yes")
    p_purch.add_argument("--notes", default="")

    p_rep = sub.add_parser("mark-reported", help="Mark a purchase as reported_to_accountant=yes")
    p_rep.add_argument("--cost-id", required=True)
    p_rep.add_argument("--ref", default="", help="Optional accounting reference / ticket / message ID")

    p_rc = sub.add_parser("running-costs", help="Compute recorded spend, chemical consumption, inferred electricity, and budget variance")
    p_rc.add_argument("--tariff", type=float, default=None, help="Override electricity tariff per kWh")

    p_m = sub.add_parser("check-maintenance", help="Check overdue/upcoming maintenance, 60d warranty expiry, and low stock")
    p_m.add_argument("--as-of", type=str, default=None, help="ISO date YYYY-MM-DD (default: today)")

    p_md = sub.add_parser("render-md", help="Regenerate DASHBOARD.md from CSV tables")
    p_md.add_argument("--out", type=str, default=None, help="Output markdown path (default: <data-dir>/../DASHBOARD.md)")

    args = parser.parse_args()
    data_dir = resolve_data_dir(args.data_dir)

    if args.cmd == "init":
        res = cmd_init(args, data_dir)
        print(json.dumps(res, indent=2))
        return 0

    cfg = chemistry.load_config(chemistry.resolve_config_path(args.config))

    if args.cmd == "log-test":
        res = cmd_log_test(args, data_dir, cfg)
    elif args.cmd == "log-dose":
        res = cmd_log_dose(args, data_dir, cfg)
        if res.get("status") == "BLOCKED":
            print(json.dumps(res, indent=2))
            return 2
    elif args.cmd == "log-purchase":
        res = cmd_log_purchase(args, data_dir, cfg)
    elif args.cmd == "mark-reported":
        res = cmd_mark_reported(args, data_dir)
    elif args.cmd == "running-costs":
        res = cmd_running_costs(args, data_dir, cfg)
    elif args.cmd == "check-maintenance":
        res = cmd_check_maintenance(args, data_dir)
    elif args.cmd == "render-md":
        out_path = Path(args.out) if args.out else (data_dir.parent / "DASHBOARD.md")
        res = cmd_render_md(args, data_dir, cfg, out_path)
    else:
        parser.error("Unknown command")
        return 1

    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
