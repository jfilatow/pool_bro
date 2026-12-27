import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))
import chemistry  # noqa: E402

EXAMPLE_CFG_PATH = REPO_ROOT / "examples" / "pool_config.json"


class TestChemistry(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = chemistry.load_config(EXAMPLE_CFG_PATH)

    def test_lsi_balanced(self) -> None:
        res = chemistry.calculate_lsi(ph=7.4, ta_ppm=110, ch_ppm=250, temp_c=25.0, cya_ppm=40.0)
        self.assertEqual(res["status"], "balanced")
        self.assertGreaterEqual(res["lsi"], -0.3)
        self.assertLessEqual(res["lsi"], 0.3)

    def test_lsi_strongly_scale_forming(self) -> None:
        res = chemistry.calculate_lsi(ph=8.4, ta_ppm=180, ch_ppm=450, temp_c=25.0, cya_ppm=40.0)
        self.assertEqual(res["status"], "strongly_scale_forming")
        self.assertGreater(res["lsi"], 0.5)

    def test_lsi_corrosive(self) -> None:
        res = chemistry.calculate_lsi(ph=6.8, ta_ppm=50, ch_ppm=150, temp_c=20.0, cya_ppm=30.0)
        self.assertEqual(res["status"], "strongly_corrosive")
        self.assertLess(res["lsi"], -0.5)

    def test_banned_chemicals_blocked(self) -> None:
        for banned in ["soda ash", "Sodium Carbonate", "calcium hypochlorite", "cal-hypo", "aluminium floc", "alum"]:
            chk = chemistry.check_chemical_allowed(banned, cfg=self.cfg)
            self.assertFalse(chk["allowed"], f"Expected {banned} to be blocked")

        for allowed in ["dry_acid", "hcl_32pct", "sodium_bicarbonate", "liquid_chlorine_12_5pct"]:
            chk = chemistry.check_chemical_allowed(allowed, cfg=self.cfg)
            self.assertTrue(chk["allowed"], f"Expected {allowed} to be allowed")

    def test_cli_banned_chemical_exit_code_2(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "tools" / "chemistry.py"), "--config", str(EXAMPLE_CFG_PATH), "--check-chemical", "soda ash"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(proc.returncode, 2)
        out = json.loads(proc.stdout)
        self.assertFalse(out["allowed"])

    def test_staged_dosing_and_chlorine_hold_gate(self) -> None:
        res = chemistry.evaluate_and_dose(
            ph=8.2, ta=160, ch=260, fcl=0.0, cya=40, acid_choice="dry_acid", cfg=self.cfg
        )
        self.assertEqual(len(res["actions"]), 2)
        acid_action = res["actions"][0]
        cl_action = res["actions"][1]
        self.assertEqual(acid_action["chemical_key"], "dry_acid")
        self.assertLessEqual(acid_action["first_step_dose"], 600)
        self.assertEqual(cl_action["gated_status"], "HOLD")
        self.assertTrue(any("pH" in r for r in cl_action["hold_reasons"]))

        # When pH is 7.4 and hours_since_acid < 2.0, chlorine must still HOLD
        res_wait = chemistry.evaluate_and_dose(
            ph=7.4, ta=110, ch=260, fcl=0.0, cya=40, hours_since_acid=1.0, cfg=self.cfg
        )
        self.assertEqual(res_wait["actions"][0]["gated_status"], "HOLD")

        # When pH is 7.4 and hours_since_acid >= 2.0, chlorine is READY
        res_ready = chemistry.evaluate_and_dose(
            ph=7.4, ta=110, ch=260, fcl=0.0, cya=40, hours_since_acid=2.5, cfg=self.cfg
        )
        self.assertEqual(res_ready["actions"][0]["gated_status"], "READY")

    def test_us_gallons_override(self) -> None:
        proc = subprocess.run(
            [
                sys.executable, str(REPO_ROOT / "tools" / "chemistry.py"),
                "--config", str(EXAMPLE_CFG_PATH),
                "--volume-gallons", "10000",
                "--ph", "7.4", "--ta", "110", "--ch", "250", "--fcl", "2.0", "--cya", "40",
            ],
            capture_output=True, text=True, check=True,
        )
        data = json.loads(proc.stdout)
        self.assertAlmostEqual(data["pool_volume_us_gallons"], 10000.0, delta=1.0)
        self.assertAlmostEqual(data["pool_volume_litres"], 37854.1, delta=5.0)
        self.assertEqual(data["actions"], [])


if __name__ == "__main__":
    unittest.main()
