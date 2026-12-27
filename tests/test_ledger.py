import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LEDGER_CLI = str(REPO_ROOT / "tools" / "ledger.py")
EXAMPLE_CFG = REPO_ROOT / "examples" / "pool_config.json"
EXAMPLE_DATA = REPO_ROOT / "examples" / "data"


class TestLedger(unittest.TestCase):
    def run_cli(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, LEDGER_CLI, *args],
            cwd=str(cwd) if cwd else str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )

    def test_init_non_destructive_and_full_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_dir = root / "data"
            cfg_path = root / "config" / "pool_config.json"

            # 1. init
            p_init = self.run_cli("--data-dir", str(data_dir), "--config", str(cfg_path), "init", "--root", str(root))
            self.assertEqual(p_init.returncode, 0, p_init.stderr)
            init_out = json.loads(p_init.stdout)
            self.assertEqual(init_out["status"], "initialized")
            self.assertTrue(cfg_path.exists())
            self.assertTrue((data_dir / "water_log.csv").exists())
            self.assertTrue((root / "manuals" / "INDEX.md").exists())

            # 2. Second init without --force skips existing files
            p_init2 = self.run_cli("--data-dir", str(data_dir), "--config", str(cfg_path), "init", "--root", str(root))
            self.assertEqual(p_init2.returncode, 0)
            init2_out = json.loads(p_init2.stdout)
            self.assertEqual(len(init2_out["created"]), 0)
            self.assertGreaterEqual(len(init2_out["skipped"]), 8)

            # Seed supplies + equipment from examples for dosing/cost tests
            for fname in ["supplies_inventory.csv", "equipment_accessories.csv", "budgets.csv", "maintenance_schedule.csv", "contacts.csv"]:
                shutil.copyfile(EXAMPLE_DATA / fname, data_dir / fname)

            # 3. log-test
            p_test = self.run_cli(
                "--config", str(cfg_path), "--data-dir", str(data_dir),
                "log-test", "--ph", "7.5", "--ta", "110", "--ch", "250", "--fcl", "2.0", "--cya", "40", "--clarity", "clear"
            )
            self.assertEqual(p_test.returncode, 0, p_test.stderr)
            test_out = json.loads(p_test.stdout)
            self.assertEqual(test_out["entry"]["entry_id"], "WL-0001")
            self.assertNotEqual(test_out["entry"]["lsi"], "")

            # 4. log-dose banned chemical -> exit code 2
            p_ban = self.run_cli(
                "--config", str(cfg_path), "--data-dir", str(data_dir),
                "log-dose", "--chemical-key", "soda_ash", "--amount", "500", "--unit", "g"
            )
            self.assertEqual(p_ban.returncode, 2)
            self.assertEqual(json.loads(p_ban.stdout)["status"], "BLOCKED")

            # 5. log-dose allowed chemical -> decrements stock + logs consumption cost
            p_dose = self.run_cli(
                "--config", str(cfg_path), "--data-dir", str(data_dir),
                "log-dose", "--chemical-key", "dry_acid", "--amount", "500", "--unit", "g", "--notes", "unit test dose"
            )
            self.assertEqual(p_dose.returncode, 0, p_dose.stderr)
            dose_out = json.loads(p_dose.stdout)
            self.assertEqual(dose_out["inventory_update"]["old_qty"], 2.4)
            self.assertEqual(dose_out["inventory_update"]["new_qty"], 1.9)
            self.assertEqual(dose_out["consumption_cost_entry"]["amount"], "4.00")

            # 6. log-purchase -> reported_to_accountant=no + accounting summary
            p_buy = self.run_cli(
                "--config", str(cfg_path), "--data-dir", str(data_dir),
                "log-purchase", "--category", "chemicals", "--description", "Dry Acid 3kg tub",
                "--amount", "24.00", "--supplier", "Example Pool Shop",
                "--quantity", "1", "--unit", "tub", "--item-id", "SUP-002", "--approved"
            )
            self.assertEqual(p_buy.returncode, 0, p_buy.stderr)
            buy_out = json.loads(p_buy.stdout)
            cost_id = buy_out["cost_entry"]["cost_id"]
            self.assertEqual(buy_out["cost_entry"]["reported_to_accountant"], "no")
            self.assertEqual(buy_out["inventory_or_asset_update"]["new_qty"], 4.9)
            self.assertIn("Pool Purchase Recorded", buy_out["accounting_summary"])

            # 7. mark-reported
            p_rep = self.run_cli(
                "--config", str(cfg_path), "--data-dir", str(data_dir),
                "mark-reported", "--cost-id", cost_id, "--ref", "FIN-TEST-001"
            )
            self.assertEqual(p_rep.returncode, 0, p_rep.stderr)
            self.assertEqual(json.loads(p_rep.stdout)["reported_to_accountant"], "yes")

            # 8. running-costs & check-maintenance & render-md
            p_rc = self.run_cli("--config", str(cfg_path), "--data-dir", str(data_dir), "running-costs")
            self.assertEqual(p_rc.returncode, 0, p_rc.stderr)
            rc_out = json.loads(p_rc.stdout)
            self.assertEqual(rc_out["recorded_purchases_total"], 24.0)
            self.assertEqual(rc_out["recorded_chemical_consumption_total"], 4.0)
            self.assertAlmostEqual(rc_out["inferred_electricity"]["known_active_daily_kwh"], 6.87, places=2)
            self.assertEqual(len(rc_out["unreported_purchases_for_accountant"]), 0)

            p_mnt = self.run_cli("--config", str(cfg_path), "--data-dir", str(data_dir), "check-maintenance", "--as-of", "2026-06-03")
            self.assertEqual(p_mnt.returncode, 0, p_mnt.stderr)
            mnt_out = json.loads(p_mnt.stdout)
            self.assertGreaterEqual(len(mnt_out["overdue_maintenance"]), 1)
            self.assertGreaterEqual(len(mnt_out["warranty_alerts_60d"]), 1)
            self.assertGreaterEqual(len(mnt_out["low_stock_supplies"]), 1)

            dash_path = root / "DASHBOARD.md"
            p_md = self.run_cli("--config", str(cfg_path), "--data-dir", str(data_dir), "render-md", "--out", str(dash_path))
            self.assertEqual(p_md.returncode, 0, p_md.stderr)
            self.assertTrue(dash_path.exists())
            self.assertIn("Operations Dashboard", dash_path.read_text(encoding="utf-8"))

    def test_examples_dataset_valid(self) -> None:
        p_rc = self.run_cli("--config", str(EXAMPLE_CFG), "--data-dir", str(EXAMPLE_DATA), "running-costs")
        self.assertEqual(p_rc.returncode, 0, p_rc.stderr)
        data = json.loads(p_rc.stdout)
        self.assertEqual(data["recorded_purchases_total"], 42.0)
        self.assertEqual(data["recorded_chemical_consumption_total"], 5.4)
        self.assertAlmostEqual(data["inferred_electricity"]["known_active_daily_kwh"], 6.87, places=2)


if __name__ == "__main__":
    unittest.main()
