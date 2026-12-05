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
