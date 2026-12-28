#!/usr/bin/env python3
"""Find active Crew bills that look stale or canceled (example).

Flags an active bill when:
  no_charges        no matching debit in the last --days (linked to the bill,
                    charged on the bill's card, or matching its merchant and amount)
  card_canceled     the bill's attached card is deactivated or deactivating
  card_frozen       the bill's attached card is frozen

Prints a dry-run archive plan using 'crew bills delete' (Crew's archive).
Bills are only archived when --yes is passed. Bills flagged only as
card_frozen, and bills whose schedule is longer than --days (yearly bills,
for example), are never archived automatically.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (
    CrewError,
    add_crew_bin_arg,
    amount_fits,
    bill_active,
    bill_card_id,
    bill_rule,
    card_frozen,
    card_label,
    days_ago,
    in_window,
    is_external_debit,
    load_bills,
    load_cards,
    load_transactions,
    money,
    name_similarity,
    phrase_in,
    probe_bill_rule,
    resolve_crew_bin,
    rule_fields_known,
    run_crew_json,
    sh_quote,
    txn_amount,
    txn_bill,
    txn_card_id,
    txn_date,
    txn_text,
)


def enrich_rules(bills, crew_bin):
    for b in bills:
        if not bill_active(b) or rule_fields_known(bill_rule(b)) or not b.get("id"):
            continue
        rule = probe_bill_rule(crew_bin, b["id"])
        if rule is None:
            continue
        merged = dict(bill_rule(b))
        for k in ("match", "minAmount", "maxAmount"):
            merged[k] = rule.get(k)
        b["rule"] = merged


def add_link_details(txns, crew_bin):
    """Read each debit's bill link with 'crew transactions show' (read-only)."""
    for t in txns:
        if "bill" in t or not t.get("id") or not is_external_debit(t):
            continue
        data = run_crew_json(crew_bin, ["transactions", "show", t["id"]], timeout=60)
        detail = data.get("transaction", data) if isinstance(data, dict) else {}
        if isinstance(detail, dict):
            t["bill"] = detail.get("bill")


def merchant_matches(bill, txn, min_similarity):
    text = txn_text(txn)
    rule_match = bill_rule(bill).get("match")
    if rule_match and phrase_in(rule_match, text):
        return True
    return name_similarity(bill.get("name"), text) >= min_similarity


def charges_for(bill, debits, min_similarity, tolerance_pct, tolerance_abs):
    cid = bill_card_id(bill)
    hits = []
    for t in debits:
        linked = txn_bill(t)
        if linked and linked.get("id") == bill.get("id"):
            hits.append((t, "linked to bill"))
            continue
        if cid and txn_card_id(t) == cid:
            hits.append((t, "charged on bill card"))
            continue
        if merchant_matches(bill, t, min_similarity) and amount_fits(bill, txn_amount(t), tolerance_pct, tolerance_abs)[0]:
            hits.append((t, "merchant and amount"))
    return hits


def schedule_days(bill) -> float:
    """Approximate days between bill occurrences."""
    freq = (bill.get("frequency") or "MONTHLY").upper()
    interval = bill.get("interval") or 1
    base = {"DAILY": 1, "WEEKLY": 7, "BIMONTHLY": 15, "MONTHLY": 30.4}.get(freq, 30.4)
    try:
        return base * float(interval)
    except (TypeError, ValueError):
        return base


def find_stale(bills, cards, txns, *, days=90, since="", min_similarity=0.75,
               tolerance_pct=10.0, tolerance_abs=500):
    cards_by_id = {c["id"]: c for c in cards if c.get("id")}
    debits = [t for t in txns if in_window(t, since) and is_external_debit(t)]
    active = [b for b in bills if bill_active(b)]
    flagged = []
    for b in active:
        reasons = []
        hits = charges_for(b, debits, min_similarity, tolerance_pct, tolerance_abs)
        if not hits:
            reasons.append("no_charges")
        cid = bill_card_id(b)
        card = cards_by_id.get(cid) if cid else None
        if card:
            status = (card.get("status") or "").upper()
            if status in ("DEACTIVATED", "DEACTIVATING"):
                reasons.append("card_canceled")
            elif card_frozen(card):
                reasons.append("card_frozen")
        if not reasons:
            continue
        last = max((txn_date(t) for t in txns if txn_bill(t) and txn_bill(t).get("id") == b.get("id")), default=None)
        # A yearly or twice-yearly bill can have no charge in a short window
        # and still be active, so keep it out of the archive plan.
        period = schedule_days(b)
        infrequent = period > days
        if infrequent:
            reasons.append("infrequent_schedule")
        archive_ok = ("no_charges" in reasons or "card_canceled" in reasons) and not infrequent
        flagged.append({
            "bill": b.get("name"),
            "bill_id": b.get("id"),
            "amount": b.get("amount"),
            "reasons": reasons,
            "card": card_label(card) if card else None,
            "card_status": (card.get("status") if card else None),
            "last_linked_charge": last,
            "archive_candidate": archive_ok,
            "command": f"crew bills delete --bill {sh_quote('id:' + str(b.get('id')))} --yes" if archive_ok else None,
        })
    flagged.sort(key=lambda r: (r["bill"] or ""))
    return {
        "since": since,
        "days": days,
        "active_bills": len(active),
        "debits_in_window": len(debits),
        "flagged": flagged,
        "archive_plan": [f for f in flagged if f["archive_candidate"]],
    }


def execute_archive(plan, crew_bin):
    failures = 0
    for i, row in enumerate(plan):
        cmd = [crew_bin, "bills", "delete", "--bill", "id:" + str(row["bill_id"]), "--yes", "--json"]
        try:
            proc = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=120)
        except (subprocess.TimeoutExpired, OSError) as e:
            row["executed"] = False
            row["error"] = f"outcome unknown ({type(e).__name__}); check the bill in Crew before retrying"
            for later in plan[i + 1:]:
                later["executed"] = False
                later["error"] = "not attempted after an earlier failure"
            return failures + 1
        row["executed"] = proc.returncode == 0
        if proc.returncode != 0:
            failures += 1
            row["error"] = (proc.stderr or proc.stdout or "").strip()[-300:]
    return failures


def print_report(result, executed):
    print(f"Stale bill check: {result['active_bills']} active bills, "
          f"{result['debits_in_window']} external debits since {result['since']} ({result['days']} days)")
    print(f"\nFlagged bills: {len(result['flagged'])}")
    for f in result["flagged"]:
        card = f"  card {f['card']} {f['card_status'] or ''}".rstrip() if f["card"] else ""
        print(f"  - {f['bill']}  {money(f['amount'])}  [{', '.join(f['reasons'])}]{card}")
    print(f"\nArchive plan ({'executed' if executed else 'dry run'}): {len(result['archive_plan'])}")
    for f in result["archive_plan"]:
        status = ""
        if executed:
            status = "  [archived]" if f.get("executed") else f"  [FAILED: {f.get('error', '')}]"
        print(f"  - {f['bill']}{status}")
        if not executed:
            print(f"      {f['command']}")
    held_back = [f for f in result["flagged"] if not f["archive_candidate"]]
    if held_back:
        print(f"\nFlagged but not in the archive plan (frozen card or infrequent schedule): {len(held_back)}")
    if not executed and result["archive_plan"]:
        print("\nDry run. Nothing was archived. Review the list, then rerun with --yes to archive it.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Find stale or canceled Crew bills (dry run unless --yes).",
                                 allow_abbrev=False)
    ap.add_argument("--days", type=int, default=90, help="Look back this many days (default 90)")
    ap.add_argument("--min-similarity", type=float, default=0.75, help="Minimum merchant name similarity 0-1 (default 0.75)")
    ap.add_argument("--amount-tolerance-pct", type=float, default=10.0, help="Amount tolerance percent (default 10)")
    ap.add_argument("--amount-tolerance", type=float, default=5.0, help="Minimum amount tolerance in dollars (default 5.00)")
    ap.add_argument("--limit", type=int, default=5000, help="Max transactions to fetch (default 5000)")
    ap.add_argument("--no-probe-rules", action="store_true", help="Do not read match rules with a dry-run 'crew bills update'")
    ap.add_argument("--no-links", action="store_true", help="Do not read bill links with 'crew transactions show'")
    ap.add_argument("--yes", action="store_true", help="Archive the bills in the plan (default is a dry run)")
    ap.add_argument("--json", action="store_true", help="Print the result as JSON")
    ap.add_argument("--input-bills", help="Saved 'crew bills list --json' output")
    ap.add_argument("--input-cards", help="Saved 'crew cards list --all --json' output")
    ap.add_argument("--input-transactions", help="Saved transactions JSON; include 'bill' on rows to use bill links")
    add_crew_bin_arg(ap)
    args = ap.parse_args(argv)
    if args.days < 1:
        ap.error("--days must be >= 1")
    if args.yes and (args.input_bills or args.input_cards or args.input_transactions):
        ap.error("--yes only works with live Crew data; saved --input-* files are for dry runs")
    crew_bin = resolve_crew_bin(args.crew_bin)
    since = days_ago(args.days)
    try:
        bills = load_bills(args, crew_bin)
        cards = load_cards(args, crew_bin, include_inactive=True)
        txns = load_transactions(args, crew_bin, since, args.limit)
        if not args.input_bills and not args.no_probe_rules:
            enrich_rules(bills, crew_bin)
        if not args.input_transactions and not args.no_links:
            add_link_details(txns, crew_bin)
    except CrewError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    result = find_stale(bills, cards, txns, days=args.days, since=since, min_similarity=args.min_similarity,
                        tolerance_pct=args.amount_tolerance_pct,
                        tolerance_abs=round(args.amount_tolerance * 100))
    result["dry_run"] = not args.yes
    failures = 0
    if args.yes and result["archive_plan"]:
        failures = execute_archive(result["archive_plan"], crew_bin)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print_report(result, executed=bool(args.yes))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
