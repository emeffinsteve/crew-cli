#!/usr/bin/env python3
"""Audit Crew bills and virtual cards (read-only example).

Flags:
  card_not_on_reserve   a bill-linked card pinned to a pocket that is not the bill reserve
  rule_wiped            an active bill with an attached card whose match rule lost
                        match, minAmount or maxAmount (attaching a card can wipe them)
  rule_unknown          the match rule fields could not be read
  no_card_or_rule       an active bill with neither a linked card nor a match rule
  stale_card            an active virtual card with no charges in --stale-days

Nothing here writes to Crew.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (
    RESERVE_POCKET_TYPES,
    CrewError,
    add_crew_bin_arg,
    bill_active,
    bill_card_id,
    bill_rule,
    card_active,
    card_label,
    card_virtual,
    days_ago,
    is_external_debit,
    load_bills,
    load_cards,
    load_pockets_doc,
    load_transactions,
    missing_rule_fields,
    probe_bill_rule,
    resolve_crew_bin,
    rule_fields_known,
    txn_card_id,
    txn_date,
)


def pocket_index(pockets_doc: dict) -> dict[str, dict]:
    return {p["id"]: p for p in pockets_doc.get("pockets") or [] if isinstance(p, dict) and p.get("id")}


def card_on_reserve(card: dict, pockets: dict[str, dict], reserve_names: set[str]) -> bool | None:
    """True/False when the card's pocket can be classified, None when unknown."""
    pocket_id = card.get("pocket_id")
    if pocket_id and pocket_id in pockets and pockets[pocket_id].get("type"):
        return pockets[pocket_id]["type"].upper() in RESERVE_POCKET_TYPES
    name = card.get("pocket")
    if name in (None, "", "-"):
        return False  # spends from the account's main pocket
    return name.strip().lower() in reserve_names


def audit(bills, cards, pockets_doc, txns, *, stale_days=60, today=None, reserve_names=("bill reserve",)):
    today = today or date.today()
    since = days_ago(stale_days, today)
    pockets = pocket_index(pockets_doc)
    reserve_names = {n.strip().lower() for n in reserve_names}
    cards_by_id = {c["id"]: c for c in cards if c.get("id")}
    findings: list[dict] = []

    active_bills = [b for b in bills if bill_active(b)]
    bill_cards: dict[str, list[dict]] = {}
    for b in active_bills:
        cid = bill_card_id(b)
        if cid:
            bill_cards.setdefault(cid, []).append(b)
    for c in cards:
        if not c.get("id"):
            continue
        for linked in c.get("bills") or []:
            bid = linked.get("id") if isinstance(linked, dict) else linked
            for b in active_bills:
                if b.get("id") == bid and b not in bill_cards.setdefault(c["id"], []):
                    bill_cards[c["id"]].append(b)

    # (a) bill-linked cards pointed at a non-reserve pocket
    for cid, linked_bills in bill_cards.items():
        card = cards_by_id.get(cid)
        if not card or not card_active(card):
            continue
        on_reserve = card_on_reserve(card, pockets, reserve_names)
        if on_reserve is False:
            findings.append({
                "check": "card_not_on_reserve",
                "card": card_label(card),
                "card_id": cid,
                "pocket": card.get("pocket") or "(main pocket)",
                "bills": [b.get("name") for b in linked_bills],
                "detail": "bill card spends from a pocket other than the bill reserve",
            })

    # (b) and (c) bill rules
    for b in active_bills:
        rule = bill_rule(b)
        cid = bill_card_id(b)
        linked_by_card = any(b in lb for lb in bill_cards.values())
        has_card = bool(cid) or linked_by_card
        known = rule_fields_known(rule)
        if has_card:
            if not known:
                findings.append({
                    "check": "rule_unknown", "bill": b.get("name"), "bill_id": b.get("id"),
                    "detail": "match rule fields not present in the bill data",
                })
                continue
            missing = missing_rule_fields(rule)
            if missing:
                findings.append({
                    "check": "rule_wiped", "bill": b.get("name"), "bill_id": b.get("id"),
                    "missing": missing,
                    "detail": "card attached but rule is missing " + ", ".join(missing)
                    + "; re-apply with: crew bills update --bill <bill> --match <text> --min-amount <n> --max-amount <n>",
                })
        else:
            if not known:
                findings.append({
                    "check": "rule_unknown", "bill": b.get("name"), "bill_id": b.get("id"),
                    "detail": "no linked card; match rule fields not present in the bill data",
                })
                continue
            if not rule.get("match"):
                findings.append({
                    "check": "no_card_or_rule", "bill": b.get("name"), "bill_id": b.get("id"),
                    "detail": "no linked card and no match text",
                })

    # (d) stale virtual cards
    last_charge: dict[str, str] = {}
    for t in txns:
        cid = txn_card_id(t)
        if cid and is_external_debit(t):
            d = txn_date(t)
            if d > last_charge.get(cid, ""):
                last_charge[cid] = d
    for c in cards:
        if not card_virtual(c) or not card_active(c) or not c.get("id"):
            continue
        last = last_charge.get(c.get("id"))
        if last and last >= since:
            continue
        findings.append({
            "check": "stale_card", "card": card_label(c), "card_id": c.get("id"),
            "pocket": c.get("pocket") or "(main pocket)",
            "last_charge": last or None,
            "detail": f"no charges since {since}" + (f" (last charge {last})" if last else " (none in the fetched window)"),
        })

    summary = {}
    for f in findings:
        summary[f["check"]] = summary.get(f["check"], 0) + 1
    return {
        "as_of": today.isoformat(),
        "stale_days": stale_days,
        "stale_since": since,
        "active_bills": len(active_bills),
        "cards": len(cards),
        "summary": summary,
        "findings": findings,
    }


def enrich_rules(bills: list[dict], crew_bin: str) -> int:
    """Fill in match/minAmount/maxAmount for bills whose list output lacks them."""
    filled = 0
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
        filled += 1
    return filled


def print_report(report: dict) -> None:
    print(f"Bill and card audit as of {report['as_of']}: {report['active_bills']} active bills, {report['cards']} cards")
    titles = {
        "card_not_on_reserve": "Bill cards not on the bill reserve",
        "rule_wiped": "Bills with a card whose match rule is missing fields",
        "rule_unknown": "Bills whose match rule could not be read",
        "no_card_or_rule": "Active bills with no linked card and no match rule",
        "stale_card": f"Virtual cards with no charges in {report['stale_days']} days",
    }
    for check, title in titles.items():
        rows = [f for f in report["findings"] if f["check"] == check]
        print(f"\n{title}: {len(rows)}")
        for f in rows:
            who = f.get("bill") or f.get("card")
            extra = ""
            if check == "card_not_on_reserve":
                extra = f"  pocket {f['pocket']}  bills: {', '.join(x for x in f['bills'] if x)}"
            elif check == "stale_card":
                extra = f"  pocket {f['pocket']}  last charge {f['last_charge'] or '-'}"
            elif check == "rule_wiped":
                extra = "  missing " + ", ".join(f["missing"])
            print(f"  - {who}{extra}")
    if not report["findings"]:
        print("\nNo issues found.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Audit Crew bills and virtual cards (read-only).")
    ap.add_argument("--stale-days", type=int, default=60, help="Days without a charge before a virtual card is stale (default 60)")
    ap.add_argument("--reserve-pocket", action="append", default=None,
                    help="Bill reserve pocket name, used when pocket types are unavailable (repeatable; default 'Bill Reserve')")
    ap.add_argument("--limit", type=int, default=3000, help="Max transactions to fetch for card activity (default 3000)")
    ap.add_argument("--no-probe-rules", action="store_true",
                    help="Do not read missing match rules with a dry-run 'crew bills update'")
    ap.add_argument("--json", action="store_true", help="Print the report as JSON")
    ap.add_argument("--input-bills", help="Saved 'crew bills list --json' output")
    ap.add_argument("--input-cards", help="Saved 'crew cards list --all --json' output")
    ap.add_argument("--input-pockets", help="Saved 'crew pockets list --all --json' output")
    ap.add_argument("--input-transactions", help="Saved 'crew transactions list --json' output")
    add_crew_bin_arg(ap)
    args = ap.parse_args(argv)
    if args.stale_days < 1:
        ap.error("--stale-days must be >= 1")
    crew_bin = resolve_crew_bin(args.crew_bin)
    try:
        bills = load_bills(args, crew_bin)
        cards = load_cards(args, crew_bin, include_inactive=True)
        pockets = load_pockets_doc(args, crew_bin)
        txns = load_transactions(args, crew_bin, days_ago(args.stale_days), args.limit)
        if not args.input_bills and not args.no_probe_rules:
            enrich_rules(bills, crew_bin)
    except CrewError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    report = audit(bills, cards, pockets, txns, stale_days=args.stale_days,
                   reserve_names=tuple(args.reserve_pocket or ["bill reserve"]))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
