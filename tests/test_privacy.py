"""Generic privacy patterns. Account-specific words are not stored here."""
import importlib.util
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "privacy_sweep", os.path.join(ROOT, "scripts", "privacy_sweep.py"))
sweep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sweep)


class TestGenericPatterns(unittest.TestCase):
    def test_workspace_path_pattern_matches_without_a_literal_in_source(self):
        sample = chr(47) + "workspace" + chr(47) + "proj"
        self.assertTrue(any(item.endswith("path") for item in sweep.generic_hits(sample)))
        relative = "tests/projects" + chr(47) + "workspace" + chr(47) + "packages"
        self.assertFalse(any(item.endswith("path") for item in sweep.generic_hits(relative)))

    def test_placeholders_are_allowed(self):
        text = "\n".join([
            "crew login --phone +15551234567 --email you@example.com",
            "555-123-4567",
            "Bearer short",
        ])
        self.assertEqual(sweep.generic_hits(text), [])

    def test_flags_real_looking_values_without_echoing_them(self):
        email = "person" + "@" + "real-domain.test"
        phone = "+1" + "9995550199"
        hits = sweep.generic_hits(f"reach me at {email} or {phone}")
        self.assertTrue(any(item.endswith("email") for item in hits))
        self.assertTrue(any(item.endswith("phone") for item in hits))
        blob = " ".join(hits)
        self.assertNotIn(email, blob)
        self.assertNotIn(phone, blob)

    def test_user_home_paths(self):
        slash = chr(47)
        back = chr(92)
        mac = slash + "Users" + slash + "ada" + slash + "proj"
        win = "C:" + back + "Users" + back + "ada" + back + "docs"
        win_fwd = "C:" + slash + "Users" + slash + "ada" + slash
        self.assertTrue(any(item.endswith("path") for item in sweep.generic_hits(mac)))
        self.assertTrue(any(item.endswith("path") for item in sweep.generic_hits(win)))
        self.assertTrue(any(item.endswith("path") for item in sweep.generic_hits(win.lower())))
        self.assertTrue(any(item.endswith("path") for item in sweep.generic_hits(win_fwd)))
        shared = slash + "Users" + slash + "Shared" + slash + "docs"
        public = "C:" + back + "Users" + back + "Public" + back
        self.assertEqual(sweep.generic_hits(shared + " " + public), [])
        blob = " ".join(sweep.generic_hits(mac + " " + win))
        self.assertNotIn("ada", blob)

    def test_last_four_patterns_and_false_positives(self):
        digits = "4821"
        ending = "end" + "ing " + digits
        masked = "xx" + "xx" + digits
        bullets = (chr(0x2022) * 4) + " " + digits
        star = "*" + digits
        hits = sweep.generic_hits("\n".join([
            "acct " + ending,
            "ref " + masked,
            "card " + bullets,
            "account " + star,
        ]))
        last4 = [item for item in hits if item.endswith("last four")]
        self.assertGreaterEqual(len(last4), 4)
        blob = " ".join(hits)
        self.assertNotIn(digits, blob)
        self.assertNotIn(masked, blob)
        quiet = "\n".join([
            "balance " + digits,
            "see " + star,
            "the year ending 2030 was long",
            "week ending 2030-01-06",
            "file ending 2030",
            "$123.45",
            "555-123-4567",
        ])
        self.assertEqual(
            [item for item in sweep.generic_hits(quiet) if item.endswith("last four")],
            [],
        )

    def test_private_terms_come_only_from_the_environment(self,):
        os.environ.pop("PRIVACY_DENYLIST", None)
        self.assertEqual(sweep.load_private_terms(), [])
        os.environ["PRIVACY_DENYLIST"] = "# comment\n\nalpha-token\n"
        try:
            self.assertEqual(sweep.load_private_terms(), ["alpha-token"])
        finally:
            os.environ.pop("PRIVACY_DENYLIST", None)


if __name__ == "__main__":
    unittest.main()
