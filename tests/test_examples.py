"""Example toolkits under examples/: core logic for the five bill, spending,
and schema drift examples.

All data here is synthetic (Example Utility, 45.00, 2026-01-15, example-bill-1).
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from unittest import mock

EXAMPLES = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "examples"))


def load(folder, filename):
    """Load one example script with that folder's own common.py.

    Each example folder ships a module named common. Drop any cached common
    while the script imports, then put the previous one back so other test
    modules (receipt-sync) still see the common they imported.
    """
    path = os.path.join(EXAMPLES, folder, filename)
    sys.path.insert(0, os.path.join(EXAMPLES, folder))
    previous = sys.modules.pop("common", None)
    try:
        spec = importlib.util.spec_from_file_location(f"{folder.replace('-', '_')}_{filename[:-3]}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.pop(0)
        sys.modules.pop("common", None)
        if previous is not None:
            sys.modules["common"] = previous


audit = load("bill-card-audit", "audit.py")
matcher = load("bill-matcher", "match_bills.py")
spending = load("spending-export", "export_spending.py")
cleanup = load("bill-cleanup", "find_stale_bills.py")
drift = load("schema-drift", "check_drift.py")


def bill(bid, name, amount=4500, card=None, rule=None, **kw):
    r = {"id": "rule-" + bid, "debitCard": {"id": card, "status": "ACTIVATED"} if card else None}
    if rule is not None:
        r.update(rule)
    b = {"id": bid, "name": name, "amount": amount, "status": "ACTIVATED", "rule": r,
         "frequency": "MONTHLY", "interval": 1, "next_due": "2026-01-15", "anchor": "2026-01-15"}
    b.update(kw)
    return b


def card(cid, name="Example Card", pocket="Bill Reserve", pocket_id="p-reserve",
         status="ACTIVATED", frozen="UNFROZEN", form="virtual", bills=None):
    return {"id": cid, "name": name, "last_four": "0000", "status": status, "frozen_status": frozen,
            "form_factor": form, "pocket": pocket, "pocket_id": pocket_id, "bills": bills or []}


POCKETS = {
    "accounts": [{"id": "a-checking", "name": "Checking", "type": "SPEND", "balance": 10000, "external": False}],
    "pockets": [
        {"id": "p-main", "name": "Checking", "type": "SAVINGS", "balance": -5000, "primary": True,
         "account_id": "a-checking", "account": "Checking"},
        {"id": "p-reserve", "name": "Bill Reserve", "type": "BILL_RESERVE", "balance": 9000,
         "primary": False, "account_id": "a-checking", "account": "Checking"},
        {"id": "p-spending", "name": "Spending", "type": "SAVINGS", "balance": 6000, "primary": False,
         "account_id": "a-checking", "account": "Checking"},
    ],
}


def txn(tid, day, amount, title, typ="CARD", card_id=None, bill_id=None, account="Checking"):
    t = {"id": tid, "occurredAt": day + "T12:00:00Z", "amount": amount, "title": title, "type": typ,
         "status": "CLEARED", "account": {"displayName": account, "type": "SPEND"},
         "subaccount": {"displayName": "Spending"}}
    if typ in ("SUBACCOUNT", "BOOK", "ALLOWANCE"):
        t["transfer"] = {"type": typ}
    if card_id:
        t["debitCard"] = {"id": card_id}
    if bill_id is not None:
        t["bill"] = {"id": bill_id, "name": "linked"} if bill_id else None
    elif bill_id is None and "bill" not in t:
        t["bill"] = None
    return t


class AuditTests(unittest.TestCase):
    def run_audit(self, bills, cards, txns):
        return audit.audit(bills, cards, POCKETS, txns, stale_days=60, today=date(2026, 1, 31))

    def test_card_on_spending_is_flagged(self):
        bills = [bill("example-bill-1", "Example Utility", card="card-1",
                      rule={"match": "example utility", "minAmount": 1000, "maxAmount": 9000})]
        cards = [card("card-1", pocket="Spending", pocket_id="p-spending")]
        rep = self.run_audit(bills, cards, [])
        self.assertEqual([f["check"] for f in rep["findings"] if f["check"] == "card_not_on_reserve"],
                         ["card_not_on_reserve"])

    def test_card_on_reserve_is_ok(self):
        bills = [bill("example-bill-1", "Example Utility", card="card-1",
                      rule={"match": "example utility", "minAmount": 1000, "maxAmount": 9000})]
        rep = self.run_audit(bills, [card("card-1")], [])
        self.assertNotIn("card_not_on_reserve", rep["summary"])

    def test_wiped_rule_after_attach(self):
        bills = [bill("example-bill-1", "Example Utility", card="card-1",
                      rule={"match": None, "minAmount": None, "maxAmount": None})]
        rep = self.run_audit(bills, [card("card-1")], [])
        wiped = [f for f in rep["findings"] if f["check"] == "rule_wiped"]
        self.assertEqual(len(wiped), 1)
        self.assertEqual(wiped[0]["missing"], ["match", "minAmount", "maxAmount"])

    def test_unknown_rule_is_not_called_wiped(self):
        bills = [bill("example-bill-1", "Example Utility", card="card-1")]
        rep = self.run_audit(bills, [card("card-1")], [])
        self.assertEqual(rep["summary"].get("rule_unknown"), 1)
        self.assertNotIn("rule_wiped", rep["summary"])
        self.assertNotIn("no_card_or_rule", rep["summary"])

    def test_bill_without_card_or_rule(self):
        bills = [bill("example-bill-2", "Example Streaming", rule={"match": None, "minAmount": None, "maxAmount": None}),
                 bill("example-bill-3", "Example Phone", rule={"match": "example phone", "minAmount": None,
                                                               "maxAmount": None})]
        rep = self.run_audit(bills, [], [])
        flagged = [f["bill"] for f in rep["findings"] if f["check"] == "no_card_or_rule"]
        self.assertEqual(flagged, ["Example Streaming"])

    def test_stale_virtual_card(self):
        cards = [card("card-old"), card("card-new"), card("card-physical", form="physical"),
                 card("card-dead", status="DEACTIVATED")]
        txns = [txn("t1", "2026-01-20", -1200, "Example Store", card_id="card-new"),
                txn("t2", "2025-10-01", -1200, "Example Store", card_id="card-old")]
        rep = self.run_audit([], cards, txns)
        stale = sorted(f["card_id"] for f in rep["findings"] if f["check"] == "stale_card")
        self.assertEqual(stale, ["card-old"])

    def test_cli_offline_json(self):
        with tempfile.TemporaryDirectory() as d:
            paths = {}
            for name, data in (("bills", {"bills": [bill("example-bill-1", "Example Utility")]}),
                               ("cards", {"cards": [card("card-1")]}), ("pockets", POCKETS),
                               ("transactions", {"transactions": []})):
                paths[name] = os.path.join(d, name + ".json")
                with open(paths[name], "w", encoding="utf-8") as f:
                    json.dump(data, f)
            out = io.StringIO()
            with redirect_stdout(out):
                rc = audit.main(["--json", "--input-bills", paths["bills"], "--input-cards", paths["cards"],
                                 "--input-pockets", paths["pockets"], "--input-transactions", paths["transactions"]])
            self.assertEqual(rc, 0)
            self.assertIn("findings", json.loads(out.getvalue()))


class MatcherTests(unittest.TestCase):
    bills = (
        bill("example-bill-1", "Example Utility", amount=4500,
             rule={"match": "example utility", "minAmount": 4000, "maxAmount": 5000}),
        bill("example-bill-2", "Example Streaming", amount=1599,
             rule={"match": "example streaming", "minAmount": 1599, "maxAmount": 1599}),
    )

    def plan(self, txns, bills=None):
        return matcher.build_plan(bills or self.bills, txns, crew_bin=None, since="2026-01-01")

    def test_matches_by_rule_and_amount(self):
        res = self.plan([txn("t1", "2026-01-14", -4550, "EXAMPLE UTILITY CO", "ACH", bill_id=None)])
        self.assertEqual(len(res["plan"]), 1)
        row = res["plan"][0]
        self.assertEqual(row["bill"], "Example Utility")
        self.assertIn("crew bills pay-occurrence", row["command"])
        self.assertIn("--date 2026-01-15", row["command"])
        self.assertEqual(row["amount"], -4550)

    def test_linked_and_internal_are_skipped(self):
        res = self.plan([
            txn("t1", "2026-01-14", -4500, "EXAMPLE UTILITY", "ACH", bill_id="example-bill-1"),
            txn("t2", "2026-01-14", -4500, "Pocket move", "SUBACCOUNT", bill_id=None),
            txn("t3", "2026-01-14", 4500, "EXAMPLE UTILITY refund", "ACH", bill_id=None),
        ])
        self.assertEqual(res["plan"], [])
        self.assertEqual(res["skipped"]["linked"], 1)
        self.assertEqual(res["skipped"]["not_external_debit"], 2)

    def test_amount_outside_rule_does_not_match(self):
        res = self.plan([txn("t1", "2026-01-14", -9900, "EXAMPLE UTILITY", "ACH", bill_id=None)])
        self.assertEqual(res["plan"], [])
        self.assertEqual(len(res["unmatched"]), 1)

    def test_similar_word_is_not_a_merchant_match(self):
        bills = [bill("example-bill-4", "Example Daily Grace", amount=619,
                      rule={"match": None, "minAmount": None, "maxAmount": None})]
        res = self.plan([txn("t1", "2026-01-14", -619, "Example Dairy Queen", bill_id=None)], bills)
        self.assertEqual(res["plan"], [])

    def test_substring_inside_word_is_not_a_match(self):
        bills = [bill("example-bill-5", "Example Alarm", amount=500, rule={"match": None, "minAmount": None, "maxAmount": 2500})]
        res = self.plan([txn("t1", "2026-01-14", -500, "Example Grocery AUTHORIZATION COUNTEREXAMPLE", bill_id=None)], bills)
        self.assertEqual(res["plan"], [])

    def test_single_bound_still_needs_close_amount(self):
        bills = [bill("example-bill-6", "Example Market", amount=7600,
                      rule={"match": "example market", "minAmount": None, "maxAmount": 16000})]
        res = self.plan([txn("t1", "2026-01-14", -3100, "Example Market", bill_id=None)], bills)
        self.assertEqual(res["plan"], [])

    def test_ambiguous_when_two_bills_fit(self):
        bills = [
            bill("example-bill-7", "Example Phone", amount=5000, rule={"match": "example phone", "minAmount": None,
                                                                      "maxAmount": None}),
            bill("example-bill-8", "Example Phone", amount=5000, rule={"match": "example phone", "minAmount": None,
                                                                      "maxAmount": None}),
        ]
        res = self.plan([txn("t1", "2026-01-14", -5000, "Example Phone", bill_id=None)], bills)
        self.assertEqual(res["plan"], [])
        self.assertEqual(len(res["ambiguous"]), 1)

    def test_dry_run_never_links(self):
        with tempfile.TemporaryDirectory() as d:
            bp, tp = os.path.join(d, "b.json"), os.path.join(d, "t.json")
            with open(bp, "w", encoding="utf-8") as f:
                json.dump({"bills": self.bills}, f)
            with open(tp, "w", encoding="utf-8") as f:
                json.dump({"transactions": [txn("t1", "2026-01-14", -4500, "EXAMPLE UTILITY", "ACH", bill_id=None)]}, f)
            out = io.StringIO()
            with mock.patch.object(matcher, "execute_plan") as ex, redirect_stdout(out):                rc = matcher.main(["--input-bills", bp, "--input-transactions", tp, "--json", "--days", "36500"])
            self.assertEqual(rc, 0)
            self.assertEqual(len(json.loads(out.getvalue())["plan"]), 1)
            ex.assert_not_called()

    def test_unknown_link_status_is_not_planned(self):
        t = txn("t1", "2026-01-14", -4550, "EXAMPLE UTILITY CO", "ACH")
        t.pop("bill", None)
        res = self.plan([t])
        self.assertEqual(res["plan"], [])
        self.assertEqual(len(res["unknown_link"]), 1)

    def test_abbreviated_yes_is_rejected(self):
        with self.assertRaises(SystemExit), mock.patch.object(matcher, "execute_plan") as ex:
            matcher.main(["--y"])
        ex.assert_not_called()

    def test_yes_with_saved_inputs_is_rejected(self):
        with self.assertRaises(SystemExit), mock.patch.object(matcher, "execute_plan") as ex:
            matcher.main(["--yes", "--input-bills", "bills.json"])
        ex.assert_not_called()

    def test_two_equal_transactions_for_one_bill_are_ambiguous(self):
        res = self.plan([
            txn("t1", "2026-01-14", -4500, "EXAMPLE UTILITY", "ACH"),
            txn("t2", "2026-01-16", -4500, "EXAMPLE UTILITY", "ACH"),
        ])
        self.assertEqual(res["plan"], [])
        self.assertEqual(len(res["ambiguous"]), 2)

    def test_occurrence_is_closest_known_date(self):
        b = bill("example-bill-1", "Example Utility", overdue_date="2025-11-15")
        self.assertEqual(matcher.occurrence_date(b, "2026-01-14"), "2026-01-15")


class SpendingTests(unittest.TestCase):
    def test_filters_internal_rows(self):
        rows, excluded = spending.select_spending([
            txn("t1", "2026-01-10", -2500, "Example Store"),
            txn("t2", "2026-01-10", -1000, "Pocket move", "SUBACCOUNT"),
            txn("t3", "2026-01-10", -1000, "Book transfer", "BOOK"),
            txn("t4", "2026-01-10", -500, "Allowance", "ALLOWANCE"),
            txn("t5", "2026-01-11", 3000, "Paycheck", "ACH"),
            txn("t6", "2026-01-11", -700, "Example Utility", "ACH"),
            txn("t7", "2025-12-01", -700, "Old", "ACH"),
        ], "2026-01-01")
        self.assertEqual([r["transaction_id"] for r in rows], ["t1", "t6"])
        self.assertEqual(excluded["internal_subaccount"], 1)
        self.assertEqual(excluded["credits_deposits_refunds"], 1)

    def test_group_sum(self):
        rows, _ = spending.select_spending([
            txn("t1", "2026-01-10", -2500, "Example Store"),
            txn("t2", "2026-01-12", -1500, "Example Store"),
        ], "2026-01-01")
        g = spending.group_sum(rows, "merchant")
        self.assertEqual(g, [{"merchant": "Example Store", "total": 4000, "count": 2}])

    def test_negative_primary_pocket_warning(self):
        c = spending.cash_check(POCKETS, "Checking")
        self.assertTrue(c["warning"])
        self.assertEqual(c["real_cash"], 10000)
        self.assertEqual(c["positive_pockets_sum"], 15000)
        self.assertEqual(c["overstated_by"], 5000)
        self.assertTrue(any(n["primary"] for n in c["negative_pockets"]))

    def test_no_warning_when_no_negative_pocket(self):
        doc = json.loads(json.dumps(POCKETS))
        doc["accounts"][0]["balance"] = 15000
        doc["pockets"][0]["balance"] = 0
        c = spending.cash_check(doc, "Checking")
        self.assertFalse(c["warning"])

    def test_csv_output(self):
        with tempfile.TemporaryDirectory() as d:
            tp, pp, cp = (os.path.join(d, n) for n in ("t.json", "p.json", "out.csv"))
            with open(tp, "w", encoding="utf-8") as f:
                json.dump({"transactions": [txn("t1", "2026-01-10", -2500, "Example Store")]}, f)
            with open(pp, "w", encoding="utf-8") as f:
                json.dump(POCKETS, f)
            out = io.StringIO()
            with redirect_stdout(out):
                rc = spending.main(["--input-transactions", tp, "--input-pockets", pp, "--csv", cp,
                                    "--days", "3650"])
            self.assertEqual(rc, 0)
            with open(cp, encoding="utf-8") as f:
                lines = f.read().splitlines()
            self.assertEqual(lines[0].split(",")[0], "date")
            self.assertIn("25.00", lines[1])
            self.assertIn("WARNING", out.getvalue())


class CleanupTests(unittest.TestCase):
    def test_flags_no_charges_and_canceled_card(self):
        bills = [
            bill("example-bill-1", "Example Utility", rule={"match": "example utility", "minAmount": None,
                                                            "maxAmount": None}),
            bill("example-bill-2", "Example Streaming", amount=1599, card="card-dead",
                 rule={"match": "example streaming", "minAmount": None, "maxAmount": None}),
            bill("example-bill-3", "Example Phone", amount=3000, card="card-frozen",
                 rule={"match": "example phone", "minAmount": None, "maxAmount": None}),
        ]
        cards = [card("card-dead", status="DEACTIVATED"), card("card-frozen", frozen="FROZEN")]
        txns = [
            txn("t1", "2026-01-10", -1599, "EXAMPLE STREAMING", card_id="card-dead", bill_id=None),
            txn("t2", "2026-01-10", -3000, "EXAMPLE PHONE", card_id="card-frozen", bill_id=None),
        ]
        res = cleanup.find_stale(bills, cards, txns, days=90, since="2025-11-01")
        by_bill = {f["bill"]: f for f in res["flagged"]}
        self.assertEqual(by_bill["Example Utility"]["reasons"], ["no_charges"])
        self.assertIn("card_canceled", by_bill["Example Streaming"]["reasons"])
        self.assertEqual(by_bill["Example Phone"]["reasons"], ["card_frozen"])
        plan = sorted(f["bill"] for f in res["archive_plan"])
        self.assertEqual(plan, ["Example Streaming", "Example Utility"])
        self.assertTrue(all("crew bills delete" in f["command"] for f in res["archive_plan"]))

    def test_linked_charge_counts(self):
        bills = [bill("example-bill-1", "Example Utility", rule={"match": None, "minAmount": None, "maxAmount": None})]
        txns = [txn("t1", "2026-01-10", -4500, "Unrelated descriptor", "ACH", bill_id="example-bill-1")]
        res = cleanup.find_stale(bills, [], txns, days=90, since="2025-11-01")
        self.assertEqual(res["flagged"], [])

    def test_yearly_bill_not_archived(self):
        bills = [bill("example-bill-9", "Example Annual", interval=12,
                      rule={"match": "example annual", "minAmount": None, "maxAmount": None})]
        res = cleanup.find_stale(bills, [], [], days=90, since="2025-11-01")
        self.assertIn("infrequent_schedule", res["flagged"][0]["reasons"])
        self.assertEqual(res["archive_plan"], [])

    def test_dry_run_never_archives(self):
        with tempfile.TemporaryDirectory() as d:
            paths = {}
            for name, data in (("bills", {"bills": [bill("example-bill-1", "Example Utility")]}),
                               ("cards", {"cards": []}), ("transactions", {"transactions": []})):
                paths[name] = os.path.join(d, name + ".json")
                with open(paths[name], "w", encoding="utf-8") as f:
                    json.dump(data, f)
            out = io.StringIO()
            with mock.patch.object(cleanup, "execute_archive") as ex, redirect_stdout(out):                rc = cleanup.main(["--input-bills", paths["bills"], "--input-cards", paths["cards"],
                                   "--input-transactions", paths["transactions"], "--json"])
            self.assertEqual(rc, 0)
            self.assertEqual(len(json.loads(out.getvalue())["archive_plan"]), 1)
            ex.assert_not_called()

    def test_yearly_bill_on_canceled_card_not_archived(self):
        bills = [bill("example-bill-9", "Example Annual", interval=12, card="card-dead",
                      rule={"match": "example annual", "minAmount": None, "maxAmount": None})]
        res = cleanup.find_stale(bills, [card("card-dead", status="DEACTIVATED")], [], days=90, since="2025-11-01")
        self.assertEqual(res["archive_plan"], [])

    def test_unknown_card_status_is_not_canceled(self):
        bills = [bill("example-bill-3", "Example Phone", amount=3000, card="card-x",
                      rule={"match": "example phone", "minAmount": None, "maxAmount": None})]
        txns = [txn("t1", "2026-01-10", -3000, "EXAMPLE PHONE", card_id="card-x")]
        res = cleanup.find_stale(bills, [card("card-x", status="PENDING")], txns, days=90, since="2025-11-01")
        self.assertEqual(res["flagged"], [])

    def test_abbreviated_yes_is_rejected(self):
        with self.assertRaises(SystemExit), mock.patch.object(cleanup, "execute_archive") as ex:
            cleanup.main(["--ye"])
        ex.assert_not_called()


DOCS_HTML = """
<html><body>
<div>Version: <code>1.0.0</code></div>
<section id="query-currentUser" class="operation operation-query">
  <h2 class="operation-heading"><code>currentUser</code></h2>
  <div class="operation-response doc-copy-section"><p>Returns a <a href="#definition-User"><code>User</code></a></p></div>
</section>
<section id="mutation-deleteBill" class="operation operation-mutation">
  <h2 class="operation-heading"><code>deleteBill</code></h2>
  <div class="operation-arguments"><table><tbody><tr>
    <td><span class="property-name"><code>input</code></span> - <span class="property-type"><code>DeleteBillInput!</code></span></td>
  </tr></tbody></table></div>
  <div class="operation-response doc-copy-section"><p>Returns a <code>DeleteBillPayload</code></p></div>
</section>
<section id="mutation-muteExample" class="operation operation-mutation">
  <h2 class="operation-heading operation-deprecated"><code>muteExample</code></h2>
  <div class="deprecation-reason"> No longer used. </div>
  <div class="operation-response doc-copy-section"><p>Returns a <code>Boolean</code></p></div>
</section>
<section id="definition-Bill" class="definition definition-object">
  <div class="definition-properties"><table>
    <thead><tr><th>Field Name</th><th>Description</th></tr></thead>
    <tbody>
      <tr><td><span class="property-name"><code>amount</code></span> - <span class="property-type"><code>Int</code></span></td><td></td></tr>
      <tr><td class="definition-deprecated"><span class="property-name"><code>oldName</code></span> - <span class="property-type"><code>String</code></span></td><td><span class="deprecation-reason">Old.</span></td></tr>
    </tbody>
  </table></div>
</section>
<section id="definition-ExampleStatus" class="definition definition-enum">
  <div class="definition-properties"><table>
    <thead><tr><th>Enum Value</th><th>Description</th></tr></thead>
    <tbody><tr><td><p><code>ON</code></p></td><td></td></tr><tr><td><p><code>OFF</code></p></td><td></td></tr></tbody>
  </table></div>
</section>
</body></html>
"""


class DriftTests(unittest.TestCase):
    def test_parse_docs(self):
        snap = drift.parse_docs(DOCS_HTML)
        self.assertEqual(snap["version"], "1.0.0")
        self.assertEqual(list(snap["queries"]), ["currentUser"])
        self.assertEqual(snap["queries"]["currentUser"]["returns"], "User")
        self.assertEqual(sorted(snap["mutations"]), ["deleteBill", "muteExample"])
        self.assertTrue(snap["mutations"]["muteExample"]["deprecated"])
        self.assertEqual(snap["mutations"]["deleteBill"]["args"][0]["name"], "input")
        self.assertEqual(sorted(snap["types"]["Bill"]["fields"]), ["amount", "oldName"])
        self.assertTrue(snap["types"]["Bill"]["fields"]["oldName"]["deprecated"])
        self.assertEqual(sorted(snap["types"]["ExampleStatus"]["fields"]), ["OFF", "ON"])

    def test_diff_detects_removals_and_changes(self):
        base = drift.normalize_snapshot(drift.parse_docs(DOCS_HTML))
        live_html = DOCS_HTML.replace('<section id="mutation-deleteBill"', '<section id="mutation-goneBill"')
        live_html = live_html.replace("<code>Int</code>", "<code>Int!</code>")
        live_html = live_html.replace('<code>oldName</code>', '<code>olderName</code>')
        live = drift.normalize_snapshot(drift.parse_docs(live_html))
        d = drift.diff_snapshots(base, live)
        self.assertEqual(d["mutations_removed"], ["deleteBill"])
        self.assertEqual(d["mutations_added"], ["goneBill"])
        self.assertEqual(d["fields_removed"], ["Bill.oldName"])
        self.assertEqual(d["fields_changed"], [{"field": "Bill.amount", "from": "Int", "to": "Int!"}])
        self.assertTrue(d["breaking"])

    def test_no_drift_against_itself(self):
        snap = drift.normalize_snapshot(drift.parse_docs(DOCS_HTML))
        self.assertFalse(drift.diff_snapshots(snap, snap)["has_drift"])

    def test_cli_documents_checked(self):
        live = drift.normalize_snapshot(drift.parse_docs(DOCS_HTML))
        live["types"]["User"] = {"kind": "object", "fields": {"id": {"type": "ID"}}}
        live["types"]["DeleteBillPayload"] = {"kind": "object", "fields": {"result": {"type": "Bill"}}}
        docs = [
            "query Me { currentUser { id missingField } }",
            ("mutation DeleteBill($input: DeleteBillInput!) { deleteBill(input: $input) { result { ...BillBits } } }\n"
             "fragment BillBits on Bill { amount }"),
            "query Hidden { node { id } }",
        ]
        res = drift.check_cli_documents(docs, live)
        self.assertEqual([(p["type"], p["field"]) for p in res["missing_fields"]], [("User", "missingField")])
        self.assertEqual(res["roots_not_published"], ["query node"])

    def test_main_exit_codes_and_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            html = os.path.join(d, "live.html")
            base = os.path.join(d, "baseline.json")
            with open(html, "w", encoding="utf-8") as f:
                f.write(DOCS_HTML)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(drift.main(["--live-file", html, "--save-snapshot", base]), 0)
                self.assertEqual(drift.main(["--live-file", html, "--baseline", base, "--json"]), 0)
                with open(html, "w", encoding="utf-8") as f:
                    f.write(DOCS_HTML.replace('id="mutation-deleteBill"', 'id="mutation-removedBill"'))
                self.assertEqual(drift.main(["--live-file", html, "--baseline", base]), 1)

    def test_inline_fragment_fields_checked(self):
        live = drift.normalize_snapshot(drift.parse_docs(DOCS_HTML))
        res = drift.check_cli_documents(["query Q { currentUser { ... on Bill { missing } } }"], live)
        self.assertEqual([(p["type"], p["field"]) for p in res["missing_fields"]], [("Bill", "missing")])

    def test_operation_signature_change_is_drift(self):
        base = drift.normalize_snapshot(drift.parse_docs(DOCS_HTML))
        live = drift.normalize_snapshot(drift.parse_docs(DOCS_HTML.replace("DeleteBillInput!", "DeleteBillInput")))
        d = drift.diff_snapshots(base, live)
        self.assertEqual([c["operation"] for c in d["operations_changed"]], ["mutation deleteBill"])


if __name__ == "__main__":
    unittest.main()
