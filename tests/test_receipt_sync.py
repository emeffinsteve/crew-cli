"""Receipt-sync example scripts: matching, exclusions, dedupe, and idempotent state.

All data here is synthetic (Example Store, 12.34, 2026-01-15).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SYNC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "examples", "receipt-sync")
sys.path.insert(0, os.path.abspath(SYNC_DIR))

import common
import fetch_crew_txns
import find_candidates
import match_and_upload as mu
import summarize_purchases


def purchase(pid="txn-1", date="2026-01-15", amount=12.34, title="Example Store", typ="CARD", has_receipt=False):
    return {"id": pid, "date": date, "amount": amount, "title": title, "type": typ, "has_receipt": has_receipt}


def thread_file(tmpdir, name, threads):
    path = os.path.join(tmpdir, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(threads, f)
    return path


def message(mid, sent_at, subject, frm="Example Store <receipts@example.com>", body="", html="", attachments=None):
    return {
        "message_id": mid,
        "sent_at": sent_at,
        "subject": subject,
        "from": frm,
        "to": ["buyer@example.com"],
        "body": body,
        "raw_html": html,
        "attachments": attachments or [],
    }


ALIASES = {"example store": ["example store", "examplestore"]}


class AmountTests(unittest.TestCase):
    def test_exact_amount(self):
        self.assertTrue(mu.amount_matches(12.34, "Total: $12.34"))
        self.assertTrue(mu.amount_matches(12.34, "charged USD 12.34 today"))
        self.assertTrue(mu.amount_matches(12.34, "amount 12.34."))

    def test_partial_or_other_amounts_do_not_match(self):
        self.assertFalse(mu.amount_matches(12.34, "Total: $112.34"))
        self.assertFalse(mu.amount_matches(12.34, "Total: $12.345"))
        self.assertFalse(mu.amount_matches(12.34, "Total: $12.35"))
        self.assertFalse(mu.amount_matches(2.34, "Total: $12.34"))

    def test_comma_amounts(self):
        self.assertTrue(mu.amount_matches(1234.50, "Total $1,234.50"))
        self.assertTrue(mu.amount_matches(1234.50, "Total $1234.50"))


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def load(self, threads):
        return mu.load_fetched_messages([thread_file(self.dir, "fetched_threads_a.json", threads)])

    def test_merchant_amount_date_match(self):
        msgs = self.load({"t1": {"messages": [message("m1", "2026-01-14T10:00:00Z", "Your receipt", body="Total $12.34")]}})
        m = mu.find_best_match(purchase(), msgs, set(), ALIASES)
        self.assertIsNotNone(m)
        self.assertEqual(m["message_id"], "m1")

    def test_amount_in_html_body_matches(self):
        msgs = self.load({"t1": {"messages": [message("m1", "2026-01-15", "Order confirmation", html="<p>Total <b>$12.34</b></p>")]}})
        self.assertIsNotNone(mu.find_best_match(purchase(), msgs, set(), ALIASES))

    def test_wrong_merchant_does_not_match(self):
        msgs = self.load({"t1": {"messages": [message("m1", "2026-01-15", "Your receipt", frm="Other Shop <hi@example.org>", body="$12.34")]}})
        self.assertIsNone(mu.find_best_match(purchase(), msgs, set(), ALIASES))

    def test_wrong_amount_does_not_match(self):
        msgs = self.load({"t1": {"messages": [message("m1", "2026-01-15", "Your receipt", body="$99.99")]}})
        self.assertIsNone(mu.find_best_match(purchase(), msgs, set(), ALIASES))

    def test_outside_date_window_does_not_match(self):
        msgs = self.load({"t1": {"messages": [message("m1", "2026-01-01", "Your receipt", body="$12.34")]}})
        self.assertIsNone(mu.find_best_match(purchase(), msgs, set(), ALIASES))
        late = self.load({"t2": {"messages": [message("m2", "2026-01-25", "Your receipt", body="$12.34")]}})
        self.assertIsNone(mu.find_best_match(purchase(), late, set(), ALIASES))

    def test_long_ship_window_from_aliases(self):
        msgs = self.load({"t1": {"messages": [message("m1", "2026-01-07", "Your receipt", body="$12.34")]}})
        self.assertIsNone(mu.find_best_match(purchase(), msgs, set(), ALIASES, set()))
        self.assertIsNotNone(mu.find_best_match(purchase(), msgs, set(), ALIASES, {"example store"}))

    def test_statement_and_reminder_subjects_excluded(self):
        for subj in (
            "Your statement is ready",
            "Payment reminder: $12.34",
            "Upcoming payment of $12.34",
            "Your package has shipped",
            "Refund confirmation $12.34",
            "Your order was cancelled",
        ):
            with self.subTest(subject=subj):
                msgs = self.load({"t1": {"messages": [message("m-" + subj[:6], "2026-01-15", subj, body="$12.34")]}})
                self.assertIsNone(mu.find_best_match(purchase(), msgs, set(), ALIASES))

    def test_prefers_receipt_subject_over_plain(self):
        msgs = self.load({"t1": {"messages": [
            message("plain", "2026-01-15", "Example Store update", body="$12.34"),
            message("receipt", "2026-01-15", "Your receipt from Example Store", body="$12.34"),
        ]}})
        self.assertEqual(mu.find_best_match(purchase(), msgs, set(), ALIASES)["message_id"], "receipt")

    def test_used_message_is_skipped(self):
        msgs = self.load({"t1": {"messages": [message("m1", "2026-01-15", "Your receipt", body="$12.34")]}})
        self.assertIsNone(mu.find_best_match(purchase(), msgs, {"m1"}, ALIASES))

    def test_duplicate_messages_across_files_loaded_once(self):
        a = thread_file(self.dir, "fetched_threads_a.json", {"t1": {"messages": [message("m1", "2026-01-15", "Your receipt", body="$12.34")]}})
        b = thread_file(self.dir, "fetched_threads_b.json", {"t1": {"messages": [message("m1", "2026-01-15", "Your receipt", body="$12.34")]}})
        self.assertEqual(len(mu.load_fetched_messages([a, b])), 1)


class OneToOneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_one_message_matches_only_one_transaction(self):
        path = thread_file(self.dir, "fetched_threads_a.json", {"t1": {"messages": [
            message("m1", "2026-01-15", "Your receipt", body="$12.34"),
        ]}})
        msgs = mu.load_fetched_messages([path])
        purchases = [purchase("txn-1"), purchase("txn-2", date="2026-01-16")]
        state = {"transactions": {}, "used_messages": {}}
        matches = mu.plan_matches(purchases, msgs, state, ALIASES, set())
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0][0]["id"], "txn-1")

    def test_message_used_in_earlier_run_is_not_reused(self):
        path = thread_file(self.dir, "fetched_threads_a.json", {"t1": {"messages": [
            message("m1", "2026-01-15", "Your receipt", body="$12.34"),
        ]}})
        msgs = mu.load_fetched_messages([path])
        state = {"transactions": {"txn-1": {"status": "uploaded"}}, "used_messages": {"m1": "txn-1"}}
        matches = mu.plan_matches([purchase("txn-2")], msgs, state, ALIASES, set())
        self.assertEqual(matches, [])

    def test_done_and_existing_receipts_are_skipped(self):
        path = thread_file(self.dir, "fetched_threads_a.json", {"t1": {"messages": [
            message("m1", "2026-01-15", "Your receipt", body="$12.34"),
            message("m2", "2026-01-15", "Your receipt", body="$12.34"),
            message("m3", "2026-01-15", "Your receipt", body="$12.34"),
        ]}})
        msgs = mu.load_fetched_messages([path])
        state = {"transactions": {"txn-1": {"status": "already_had_receipt"}}, "used_messages": {}}
        purchases = [purchase("txn-1"), purchase("txn-2", has_receipt=True), purchase("txn-3")]
        matches = mu.plan_matches(purchases, msgs, state, ALIASES, set())
        self.assertEqual([p["id"] for p, _ in matches], ["txn-3"])


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.state_path = os.path.join(self.dir, "state.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_state_is_empty(self):
        self.assertEqual(mu.load_state(self.state_path), {"transactions": {}, "used_messages": {}})

    def test_roundtrip(self):
        st = {"transactions": {"txn-1": {"status": "uploaded"}}, "used_messages": {"m1": "txn-1"}}
        mu.save_state(self.state_path, st)
        self.assertEqual(mu.load_state(self.state_path), st)
        self.assertFalse(os.path.exists(self.state_path + ".tmp"))

    def test_existing_receipts_recorded_once(self):
        st = {"transactions": {}, "used_messages": {}}
        mu.record_existing_receipts([purchase("txn-1", has_receipt=True)], st)
        self.assertEqual(st["transactions"]["txn-1"]["status"], "already_had_receipt")
        st["transactions"]["txn-1"]["status"] = "uploaded"
        mu.record_existing_receipts([purchase("txn-1", has_receipt=True)], st)
        self.assertEqual(st["transactions"]["txn-1"]["status"], "uploaded")

    def _run_main(self, extra_args, upload_ok=True):
        with open(os.path.join(self.dir, "purchases.json"), "w", encoding="utf-8") as f:
            json.dump({"purchases": [purchase("txn-1"), purchase("txn-2", amount=55.00, title="Other Shop")]}, f)
        thread_file(self.dir, "fetched_threads_a.json", {"t1": {"messages": [
            message("m1", "2026-01-15", "Your receipt", body="$12.34"),
        ]}})
        calls = []

        def fake_upload(crew_bin, txn_id, path):
            calls.append((txn_id, path))
            if not upload_ok:
                raise RuntimeError("upload failed")

        def fake_render(meta, out_pdf, chrome_bin=None):
            with open(out_pdf, "wb") as f:
                f.write(b"%PDF-1.4 test")
            return os.path.getsize(out_pdf)

        argv = ["match_and_upload.py", "--data-dir", self.dir, "--aliases", self._alias_file()] + extra_args
        with (
            mock.patch.object(sys, "argv", argv),
            mock.patch.object(mu, "upload_receipt", side_effect=fake_upload),
            mock.patch.object(mu, "render_to_pdf", side_effect=fake_render),
        ):
            rc = mu.main()
        return rc, calls

    def _alias_file(self):
        path = os.path.join(self.dir, "aliases.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"aliases": ALIASES}, f)
        return path

    def test_dry_run_uploads_nothing_and_writes_no_state(self):
        rc, calls = self._run_main([])
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [])
        self.assertFalse(os.path.exists(self.state_path))

    def test_upload_then_rerun_is_idempotent(self):
        rc, calls = self._run_main(["--yes"])
        self.assertEqual(rc, 0)
        self.assertEqual([c[0] for c in calls], ["txn-1"])
        st = mu.load_state(self.state_path)
        self.assertEqual(st["transactions"]["txn-1"]["status"], "uploaded")
        self.assertEqual(st["used_messages"], {"m1": "txn-1"})

        rc, calls = self._run_main(["--yes"])
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [])
        st = mu.load_state(self.state_path)
        self.assertEqual(st["used_messages"], {"m1": "txn-1"})

    def test_failed_upload_is_not_recorded(self):
        rc, calls = self._run_main(["--yes"], upload_ok=False)
        self.assertEqual(rc, 1)
        self.assertEqual(len(calls), 1)
        st = mu.load_state(self.state_path)
        self.assertNotIn("txn-1", st["transactions"])
        self.assertEqual(st["used_messages"], {})

    def test_finalize_missing_marks_unmatched(self):
        rc, _ = self._run_main(["--yes", "--finalize-missing"])
        self.assertEqual(rc, 0)
        st = mu.load_state(self.state_path)
        self.assertEqual(st["transactions"]["txn-2"]["status"], "no_receipt_found")

    def test_finalize_after_upload_keeps_uploaded(self):
        self._run_main(["--yes"])
        rc, _ = self._run_main(["--yes", "--finalize-missing"])
        self.assertEqual(rc, 0)
        st = mu.load_state(self.state_path)
        self.assertEqual(st["transactions"]["txn-1"]["status"], "uploaded")
        self.assertEqual(st["transactions"]["txn-2"]["status"], "no_receipt_found")


class AliasTests(unittest.TestCase):
    def test_defaults_are_generic_brands_only(self):
        self.assertEqual(set(common.DEFAULT_ALIASES) - {
            "amazon", "amazon prime", "prime video", "walmart", "apple", "apple wallet", "uber", "target",
        }, set())

    def test_user_aliases_merge(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "aliases.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"aliases": {"Example Store": ["Example Store", "examplestore"]},
                           "long_ship_merchants": ["Example Store"]}, f)
            aliases, long_ship = common.load_aliases(path)
        self.assertEqual(aliases["example store"], ["example store", "examplestore"])
        self.assertIn("amazon", aliases)
        self.assertIn("example store", long_ship)

    def test_plain_alias_object(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "aliases.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"example store": "examplestore"}, f)
            aliases, _ = common.load_aliases(path)
        self.assertEqual(aliases["example store"], ["examplestore"])

    def test_fallback_to_first_word(self):
        self.assertEqual(common.keywords_for("Example Store", {}), ["example"])
        self.assertEqual(common.keywords_for("", {}), [])

    def test_example_alias_file_parses(self):
        aliases, long_ship = common.load_aliases(os.path.join(SYNC_DIR, "aliases.example.json"))
        self.assertIn("example store", aliases)
        self.assertIn("example store", long_ship)


class DataDirTests(unittest.TestCase):
    def test_env_and_default(self):
        with mock.patch.dict(os.environ, {"CREW_RECEIPT_SYNC_DIR": "custom-dir"}):
            self.assertEqual(common.default_data_dir(), "custom-dir")
        env = dict(os.environ)
        env.pop("CREW_RECEIPT_SYNC_DIR", None)
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(common.default_data_dir(), os.path.join(os.getcwd(), "receipt-sync-data"))

    def test_crew_bin_override_and_fallback(self):
        self.assertEqual(common.resolve_crew_bin("/opt/tools/crew"), "/opt/tools/crew")
        with mock.patch.object(common.shutil, "which", return_value=None):
            self.assertEqual(common.resolve_crew_bin(None), "crew")


class PurchaseFilterTests(unittest.TestCase):
    def test_only_external_debits(self):
        txns = [
            {"id": "a", "type": "CARD", "amount": -1234},
            {"id": "b", "type": "CARD", "amount": 500},
            {"id": "c", "type": "TRANSFER", "amount": -100},
            {"id": "d", "type": "ACH", "amount": -2000},
        ]
        out = summarize_purchases.extract_purchases(txns)
        self.assertEqual([p["id"] for p in out], ["a", "d"])
        self.assertEqual(out[0]["amount"], 12.34)

    def test_account_and_date_filter(self):
        txns = [
            {"id": "a", "occurredAt": "2026-01-15T12:00:00Z", "account": {"displayName": "Checking", "type": "SPEND"}},
            {"id": "b", "occurredAt": "2026-01-15T12:00:00Z", "account": {"displayName": "Savings", "type": "SAVE"}},
            {"id": "c", "occurredAt": "2025-12-01T12:00:00Z", "account": {"displayName": "Checking", "type": "SPEND"}},
            {"id": "d", "occurredAt": "2026-01-15T12:00:00Z", "account": {"displayName": "Checking", "type": "SAVE"}},
        ]
        out = fetch_crew_txns.filter_transactions(txns, "2026-01-01", "2026-01-31", "Checking")
        self.assertEqual([t["id"] for t in out], ["a"])


class CandidateTests(unittest.TestCase):
    def test_candidates_by_alias_and_date(self):
        threads = [
            {"thread_id": "t1", "subject": "Your receipt", "snippet": "Total $12.34", "participants": ["Example Store"], "last_message_at": "2026-01-15"},
            {"thread_id": "t2", "subject": "Weekly ad", "snippet": "deals", "participants": ["Example Store"], "last_message_at": "2026-01-15"},
            {"thread_id": "t3", "subject": "Your receipt", "snippet": "Total $12.34", "participants": ["Other Shop"], "last_message_at": "2026-01-15"},
            {"thread_id": "t4", "subject": "Your receipt", "snippet": "Total $12.34", "participants": ["Example Store"], "last_message_at": "2025-12-01"},
        ]
        cands, tids, hits = find_candidates.find_candidates([purchase(), purchase("txn-2", has_receipt=True)], threads, ALIASES)
        self.assertEqual(list(cands), ["txn-1"])
        self.assertEqual(tids, {"t1", "t2"})  # promo-titled threads stay as fallbacks
        self.assertEqual(hits, 1)



class ReviewRegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def load(self, threads):
        return mu.load_fetched_messages([thread_file(self.dir, "fetched_threads_a.json", threads)])

    def test_comma_suffix_is_not_an_exact_amount(self):
        self.assertFalse(mu.amount_matches(234.50, "Total $1,234.50"))
        self.assertFalse(mu.amount_matches(234.50, "Total 1,234.50"))
        self.assertTrue(mu.amount_matches(1234.50, "Total $1,234.50"))

    def test_candidate_amount_uses_same_boundaries(self):
        threads = [
            {"thread_id": "big", "subject": "Your receipt", "snippet": "Total $112.34", "participants": ["Example Store"], "last_message_at": "2026-01-15"},
            {"thread_id": "comma", "subject": "Your receipt", "snippet": "Total $1,234.50", "participants": ["Example Store"], "last_message_at": "2026-01-15"},
        ]
        cands, _, hits = find_candidates.find_candidates([purchase()], threads, ALIASES)
        flagged = {c["thread_id"] for v in cands.values() for c in v["candidates"] if c["amt_in_snip"]}
        self.assertEqual(flagged, set())
        # Neither thread shows the exact amount, so both stay as plain candidates.
        self.assertEqual(hits, 0)
        _, tids, hits = find_candidates.find_candidates([purchase(amount=1234.50)], threads, ALIASES)
        self.assertIn("comma", tids)
        self.assertEqual(hits, 1)

    def test_candidate_window_includes_sixth_day_after(self):
        threads = [{"thread_id": "t6", "subject": "Payment confirmation", "snippet": "", "participants": ["Example Store"], "last_message_at": "2026-01-21"}]
        _, tids, _ = find_candidates.find_candidates([purchase(typ="ACH")], threads, ALIASES)
        self.assertEqual(tids, {"t6"})

    def test_single_receipt_goes_to_best_scoring_transaction(self):
        # One receipt dated 2026-01-15. txn-late posted 2026-01-18 (3 days later),
        # txn-same posted 2026-01-15. The same-day transaction should win even
        # though it comes second in the input.
        msgs = self.load({"t1": {"messages": [message("m1", "2026-01-15", "Your receipt", body="$12.34")]}})
        purchases = [purchase("txn-late", date="2026-01-18"), purchase("txn-same", date="2026-01-15")]
        state = {"transactions": {}, "used_messages": {}}
        matches = mu.plan_matches(purchases, msgs, state, ALIASES, set())
        self.assertEqual([(p["id"], m["message_id"]) for p, m in matches], [("txn-same", "m1")])
        rev = mu.plan_matches(list(reversed(purchases)), msgs, {"transactions": {}, "used_messages": {}}, ALIASES, set())
        self.assertEqual([(p["id"], m["message_id"]) for p, m in rev], [("txn-same", "m1")])

    def test_maximum_matching_does_not_strand_a_purchase(self):
        # Receipts dated Jan 10 and Jan 15; purchases dated Jan 15 and Jan 20.
        # The Jan 15 receipt fits both purchases, the Jan 10 receipt fits only
        # the Jan 15 purchase (within 6 days). Both purchases can be matched.
        msgs = self.load({"t1": {"messages": [
            message("early", "2026-01-10", "Your receipt", body="$12.34"),
            message("mid", "2026-01-15", "Your receipt", body="$12.34"),
        ]}})
        purchases = [purchase("txn-15", date="2026-01-15"), purchase("txn-20", date="2026-01-20")]
        matches = mu.plan_matches(purchases, msgs, {"transactions": {}, "used_messages": {}}, ALIASES, set())
        self.assertEqual(sorted((p["id"], m["message_id"]) for p, m in matches), [("txn-15", "early"), ("txn-20", "mid")])
        matches_rev = mu.plan_matches(list(reversed(purchases)), msgs, {"transactions": {}, "used_messages": {}}, ALIASES, set())
        self.assertEqual(len(matches_rev), 2)

    def test_duplicate_transaction_ids_planned_once(self):
        msgs = self.load({"t1": {"messages": [message("m1", "2026-01-15", "Your receipt", body="$12.34")]}})
        matches = mu.plan_matches([purchase("txn-1"), purchase("txn-1")], msgs, {"transactions": {}, "used_messages": {}}, ALIASES, set())
        self.assertEqual(len(matches), 1)

    def test_amount_split_across_html_tags(self):
        msgs = self.load({"t1": {"messages": [message("m1", "2026-01-15", "Your receipt", html="<p>$1,<span>234.50</span></p>")]}})
        self.assertIsNone(mu.find_best_match(purchase(amount=234.50), msgs, set(), ALIASES))
        self.assertIsNotNone(mu.find_best_match(purchase(amount=1234.50), msgs, set(), ALIASES))

    def test_attachment_keys_are_lowercase_hashes(self):
        key = mu.message_file_key("ABC")
        self.assertRegex(key, r"^[0-9a-f]{16}$")
        self.assertNotEqual(key, mu.message_file_key("abc"))

    def test_two_receipts_two_purchases(self):
        msgs = self.load({"t1": {"messages": [
            message("m1", "2026-01-15", "Your receipt", body="$12.34"),
            message("m2", "2026-01-16", "Your receipt", body="$12.34"),
        ]}})
        purchases = [purchase("txn-1", date="2026-01-15"), purchase("txn-2", date="2026-01-16")]
        matches = mu.plan_matches(purchases, msgs, {"transactions": {}, "used_messages": {}}, ALIASES, set())
        self.assertEqual(len(matches), 2)
        self.assertEqual(len({m["message_id"] for _, m in matches}), 2)

    def test_existing_receipt_overrides_no_receipt_found(self):
        st = {"transactions": {"txn-1": {"status": "no_receipt_found"}}, "used_messages": {}}
        mu.record_existing_receipts([purchase("txn-1", has_receipt=True)], st)
        self.assertEqual(st["transactions"]["txn-1"]["status"], "already_had_receipt")

    def test_message_file_keys_do_not_collide(self):
        a = mu.message_file_key("abc/def")
        b = mu.message_file_key("abc_def")
        self.assertNotEqual(a, b)

    def test_saved_attachment_lookup(self):
        rdir = os.path.join(self.dir, "receipts")
        os.makedirs(rdir)
        self.assertIsNone(mu.find_saved_attachment(rdir, "m1"))
        keyed = os.path.join(rdir, "att_key_" + mu.message_file_key("m1") + ".pdf")
        with open(keyed, "wb") as f:
            f.write(b"%PDF-1.4")
        self.assertEqual(mu.find_saved_attachment(rdir, "m1"), keyed)
        # A raw-id filename is not used, so case variants cannot collide.
        with open(os.path.join(rdir, "att_id_zz.pdf"), "wb") as f:
            f.write(b"%PDF-1.4")
        self.assertIsNone(mu.find_saved_attachment(rdir, "zz"))
        weird = "a/b"
        with open(os.path.join(rdir, "att_key_" + mu.message_file_key(weird) + ".pdf"), "wb") as f:
            f.write(b"%PDF-1.4")
        self.assertIsNotNone(mu.find_saved_attachment(rdir, weird))
        self.assertIsNone(mu.find_saved_attachment(rdir, "a_b"))

    def test_upload_receipt_checks_exit_code_and_confirmation(self):
        ok = mock.Mock(returncode=0, stdout=json.dumps({"ok": True, "receipt": {"has_receipt": True}}), stderr="")
        with mock.patch.object(mu.subprocess, "run", return_value=ok) as run:
            mu.upload_receipt("crew", "txn-1", "r.pdf")
        self.assertIn("--yes", run.call_args[0][0])

        failed = mock.Mock(returncode=1, stdout="", stderr="nope")
        with mock.patch.object(mu.subprocess, "run", return_value=failed), self.assertRaises(RuntimeError):
            mu.upload_receipt("crew", "txn-1", "r.pdf")

        unconfirmed = mock.Mock(returncode=0, stdout=json.dumps({"ok": True, "receipt": {"has_receipt": False}}), stderr="")
        with mock.patch.object(mu.subprocess, "run", return_value=unconfirmed), self.assertRaises(RuntimeError):
            mu.upload_receipt("crew", "txn-1", "r.pdf")

        garbage = mock.Mock(returncode=0, stdout="not json", stderr="")
        with mock.patch.object(mu.subprocess, "run", return_value=garbage), self.assertRaises(ValueError):
            mu.upload_receipt("crew", "txn-1", "r.pdf")

    def test_renderer_blocks_scripts_and_network(self):
        import render_receipt
        doc = render_receipt.build_html({"subject": "s", "body_html": "<p>x</p>"})
        self.assertIn("Content-Security-Policy", doc)
        self.assertIn("default-src 'none'", doc)

        def fake_chrome(cmd, **kwargs):
            target = next(a.split("=", 1)[1] for a in cmd if a.startswith("--print-to-pdf="))
            with open(target, "wb") as f:
                f.write(b"%PDF-1.4 fresh")

        out = os.path.join(self.dir, "o.pdf")
        with mock.patch.object(render_receipt.subprocess, "run", side_effect=fake_chrome) as run:
            render_receipt.render_to_pdf({"body_text": "x"}, out, "/bin/true")
        cmd = run.call_args[0][0]
        self.assertIn("--disable-javascript", cmd)
        self.assertNotIn("--no-sandbox", cmd)
        with open(out, "rb") as f:
            self.assertEqual(f.read(), b"%PDF-1.4 fresh")

        # A stale PDF at the destination must not pass when Chrome writes nothing.
        with mock.patch.object(render_receipt.subprocess, "run"), self.assertRaises(RuntimeError):
            render_receipt.render_to_pdf({"body_text": "x"}, out, "/bin/true")

    def test_table_cells_do_not_merge_into_amounts(self):
        msgs = self.load({"t1": {"messages": [message("m1", "2026-01-15", "Your receipt", html="<table><tr><td>1</td><td>12.34</td></tr></table>")]}})
        self.assertIsNone(mu.find_best_match(purchase(amount=112.34), msgs, set(), ALIASES))
        self.assertIsNotNone(mu.find_best_match(purchase(amount=12.34), msgs, set(), ALIASES))

    def test_html_entity_comma_is_decoded(self):
        msgs = self.load({"t1": {"messages": [message("m1", "2026-01-15", "Your receipt", html="<p>$1&#44;<span>234.50</span></p>")]}})
        self.assertIsNone(mu.find_best_match(purchase(amount=234.50), msgs, set(), ALIASES))
        self.assertIsNotNone(mu.find_best_match(purchase(amount=1234.50), msgs, set(), ALIASES))

    def test_statement_subjects_excluded(self):
        for subj in ("Your monthly statement", "January statement", "Statements are ready"):
            with self.subTest(subject=subj):
                msgs = self.load({"t1": {"messages": [message("m-" + subj[:5], "2026-01-15", subj, body="$12.34")]}})
                self.assertIsNone(mu.find_best_match(purchase(), msgs, set(), ALIASES))

    def test_attachment_prefixes_do_not_overlap(self):
        rdir = os.path.join(self.dir, "receipts")
        os.makedirs(rdir)
        other_key = mu.message_file_key("some-other-message")
        with open(os.path.join(rdir, "att_key_" + other_key + ".pdf"), "wb") as f:
            f.write(b"%PDF-1.4")
        # A raw id that equals another message's key must not pick up that file.
        self.assertIsNone(mu.find_saved_attachment(rdir, other_key))

    def test_match_quality_is_independent_of_purchase_order(self):
        import itertools
        msgs = self.load({"t1": {"messages": [
            message("plain12", "2026-01-12", "Example Store update", body="$12.34"),
            message("rcpt15", "2026-01-15", "Your receipt", body="$12.34"),
            message("rcpt16", "2026-01-16", "Your receipt", body="$12.34"),
        ]}})
        base = [purchase("p11", date="2026-01-11"), purchase("p13", date="2026-01-13"), purchase("p15", date="2026-01-15")]
        results = set()
        for perm in itertools.permutations(base):
            matches = mu.plan_matches(list(perm), msgs, {"transactions": {}, "used_messages": {}}, ALIASES, set())
            results.add(tuple(sorted((p["id"], m["message_id"]) for p, m in matches)))
        self.assertEqual(len(results), 1, results)

    def test_statement_candidate_does_not_hide_receipt(self):
        threads = [
            {"thread_id": "stmt", "subject": "Your monthly statement", "snippet": "Total $12.34", "participants": ["Example Store"], "last_message_at": "2026-01-15"},
            {"thread_id": "rcpt", "subject": "Thanks for your order", "snippet": "Details inside", "participants": ["Example Store"], "last_message_at": "2026-01-15"},
        ]
        _, tids, _ = find_candidates.find_candidates([purchase()], threads, ALIASES)
        self.assertIn("rcpt", tids)

    def test_out_of_window_amount_candidate_does_not_hide_receipt(self):
        threads = [
            {"thread_id": "late", "subject": "Your receipt", "snippet": "Total $12.34", "participants": ["Example Store"], "last_message_at": "2026-01-21"},
            {"thread_id": "same", "subject": "Thanks for your order", "snippet": "Details inside", "participants": ["Example Store"], "last_message_at": "2026-01-15"},
        ]
        _, tids, _ = find_candidates.find_candidates([purchase(typ="CARD")], threads, ALIASES)
        self.assertIn("same", tids)

    def test_amount_hit_keeps_fallback_candidates(self):
        threads = [
            {"thread_id": "hit", "subject": "Your receipt", "snippet": "Total $12.34", "participants": ["Example Store"], "last_message_at": "2026-01-15"},
            {"thread_id": "other", "subject": "Thanks for your order", "snippet": "Details inside", "participants": ["Example Store"], "last_message_at": "2026-01-15"},
        ]
        _, tids, hits = find_candidates.find_candidates([purchase()], threads, ALIASES)
        self.assertEqual(tids, {"hit", "other"})
        self.assertEqual(hits, 1)

    def test_late_reply_thread_still_a_candidate(self):
        threads = [{"thread_id": "reply", "subject": "Your receipt", "snippet": "Details", "participants": ["Example Store"], "last_message_at": "2026-01-22"}]
        _, tids, _ = find_candidates.find_candidates([purchase()], threads, ALIASES)
        self.assertEqual(tids, {"reply"})

    def test_statement_amount_hits_do_not_fill_fallback_slots(self):
        threads = [
            {"thread_id": "s" + str(i), "subject": "Your monthly statement", "snippet": "Total $12.34", "participants": ["Example Store"], "last_message_at": "2026-01-15"}
            for i in range(4)
        ] + [{"thread_id": "real", "subject": "Thanks for your order", "snippet": "Details inside", "participants": ["Example Store"], "last_message_at": "2026-01-15"}]
        _, tids, _ = find_candidates.find_candidates([purchase()], threads, ALIASES)
        self.assertIn("real", tids)

    def test_form_wrapper_keeps_visible_content(self):
        import render_receipt
        out = render_receipt.sanitize_email_html("<form action='x'><p>Total</p></form>")
        self.assertIn("<p>Total</p>", out)
        self.assertNotIn("<form", out)


class SanitizeTests(unittest.TestCase):
    def test_active_content_removed(self):
        import render_receipt
        src = ('<meta http-equiv="refresh" content="0;url=https://example.com"><script>bad()</script>'
               '<p onclick="x()">Hi</p><a href="javascript:alert(1)">a</a><iframe src="x"></iframe><b>Total</b>')
        out = render_receipt.sanitize_email_html(src)
        for bad in ("<script", "refresh", "onclick", "javascript:", "<iframe"):
            self.assertNotIn(bad, out.lower())
        self.assertIn("<b>Total</b>", out)


class KeywordTests(unittest.TestCase):
    def test_word_boundaries(self):
        self.assertTrue(common.keyword_in("apple", "Apple Store <noreply>"))
        self.assertFalse(common.keyword_in("apple", "Pineapple Cafe"))
        self.assertTrue(common.keyword_in("amazon", "amazon.com order"))
        self.assertFalse(common.keyword_in("", "amazon"))

    def test_pineapple_does_not_match_apple_purchase(self):
        with tempfile.TemporaryDirectory() as d:
            path = thread_file(d, "fetched_threads_a.json", {"t1": {"messages": [
                message("m1", "2026-01-15", "Your receipt", frm="Pineapple Cafe <hi@example.org>", body="$12.34"),
            ]}})
            msgs = mu.load_fetched_messages([path])
        self.assertIsNone(mu.find_best_match(purchase(title="Apple"), msgs, set(), common.DEFAULT_ALIASES))

if __name__ == "__main__":
    unittest.main()
