#!/usr/bin/env python3
"""Export real external spending from Crew Checking (read-only example).

Keeps debits that left the account (card, ACH, check) and drops internal
pocket transfers (SUBACCOUNT), book transfers, allowances, credit earmarks,
interest, deposits and refunds.

Writes a per-transaction CSV (--csv) and prints spending by merchant and by
category. Also checks the "negative primary pocket" trap: when the primary
Checking pocket is negative, the positive pockets add up to more than the
cash actually in the account. The script compares the two and warns.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (
    INTERNAL_TYPES,
    CrewError,
    add_crew_bin_arg,
    days_ago,
    in_window,
    is_external_debit,
    load_pockets_doc,
    load_transactions,
    money,
    resolve_crew_bin,
    txn_account_name,
    txn_amount,
    txn_date,
)


def category_of(txn: dict) -> str:
    for key in ("category", "merchantCategory", "enrichedCategory"):
        v = txn.get(key)
        if isinstance(v, dict):
            v = v.get("name")
        if v:
            return str(v)
    return (txn.get("type") or "OTHER").upper()


def pocket_of(txn: dict) -> str:
    sub = txn.get("subaccount")
    return (sub.get("displayName") or "") if isinstance(sub, dict) else ""


def select_spending(txns, since, until=None, account_name="Checking"):
    rows, excluded = [], defaultdict(int)
    for t in txns:
        if not in_window(t, since, until):
            continue
        if account_name and txn_account_name(t) != account_name:
            excluded["other_account" if txn_account_name(t) else "unknown_account"] += 1
            continue
        if not is_external_debit(t):
            typ = (t.get("type") or "OTHER").upper()
            if txn_amount(t) >= 0:
                excluded["credits_deposits_refunds"] += 1
            elif typ in INTERNAL_TYPES:
                excluded["internal_" + typ.lower()] += 1
            else:
                excluded["failed_or_other"] += 1
            continue
        rows.append({
            "date": txn_date(t),
            "amount": abs(txn_amount(t)),
            "merchant": t.get("title") or t.get("matchingName") or "",
            "category": category_of(t),
            "type": (t.get("type") or "").upper(),
            "pocket": pocket_of(t),
            "status": t.get("status") or "",
            "transaction_id": t.get("id") or "",
        })
    rows.sort(key=lambda r: (r["date"], r["merchant"]))
    return rows, dict(excluded)


def group_sum(rows, key):
    totals = defaultdict(lambda: {"total": 0, "count": 0})
    for r in rows:
        g = totals[r[key] or "(unknown)"]
        g["total"] += r["amount"]
        g["count"] += 1
    out = [{key: k, "total": v["total"], "count": v["count"]} for k, v in totals.items()]
    out.sort(key=lambda r: (-r["total"], r[key]))
    return out


def cash_check(pockets_doc: dict, account_name="Checking") -> dict:
    """Compare real account cash with the sum of positive pockets."""
    accounts = [a for a in pockets_doc.get("accounts") or [] if isinstance(a, dict)]
    pockets = [p for p in pockets_doc.get("pockets") or [] if isinstance(p, dict)]
    acct = None
    for a in accounts:
        if (a.get("name") or "") == account_name and not a.get("external"):
            acct = a
            break
    if acct is not None and acct.get("id") and any(p.get("account_id") == acct["id"] for p in pockets):
        mine = [p for p in pockets if p.get("account_id") == acct["id"]]
    elif acct is not None:
        mine = [p for p in pockets if (p.get("account") or "") == (acct.get("name") or "")]
    else:
        # No account with this name: only use pockets that name it, and never
        # fall back to a different spending account.
        mine = [p for p in pockets if (p.get("account") or "") == account_name]
    if acct is not None and acct.get("balance") is not None:
        real_cash = int(acct["balance"])
        source = "account balance"
    else:
        real_cash = sum(int(p.get("balance") or 0) for p in mine)
        source = "sum of all pockets including negative ones"
    positive = [p for p in mine if int(p.get("balance") or 0) > 0]
    positive_sum = sum(int(p.get("balance") or 0) for p in positive)
    negative = [{"pocket": p.get("name"), "type": p.get("type"), "primary": bool(p.get("primary")),
                 "balance": int(p.get("balance") or 0)} for p in mine if int(p.get("balance") or 0) < 0]
    primary = next((p for p in mine if p.get("primary")), None)
    overstated = positive_sum - real_cash
    return {
        "account": (acct or {}).get("name") or account_name,
        "real_cash": real_cash,
        "real_cash_source": source,
        "positive_pockets_sum": positive_sum,
        "positive_pockets": len(positive),
        "negative_pockets": negative,
        "primary_pocket": None if primary is None else {
            "pocket": primary.get("name"), "balance": int(primary.get("balance") or 0)},
        "overstated_by": overstated,
        "warning": overstated > 0,
    }


CSV_FIELDS = ["date", "amount", "merchant", "category", "type", "pocket", "status", "transaction_id"]


def write_csv(path: str, rows: list[dict]) -> None:
    path = os.path.abspath(os.path.expanduser(path))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        w.writeheader()
        for r in rows:
            out = dict(r)
            out["amount"] = f"{r['amount'] / 100:.2f}"
            w.writerow(out)


def print_report(result: dict) -> None:
    print(f"External spending {result['since']} to {result['until'] or 'today'} on {result['account']}: "
          f"{len(result['transactions'])} transactions, total {money(result['total'])}")
    if result["excluded"]:
        print("Excluded: " + ", ".join(f"{k} {v}" for k, v in sorted(result["excluded"].items())))
    print("\nBy merchant:")
    for g in result["by_merchant"][: result["top"]]:
        print(f"  {money(g['total']):>12}  {g['count']:>3}  {g['merchant']}")
    print("\nBy category (transaction type when Crew gives no category):")
    for g in result["by_category"]:
        print(f"  {money(g['total']):>12}  {g['count']:>3}  {g['category']}")
    c = result["cash_check"]
    print(f"\nCash check for {c['account']}: real cash {money(c['real_cash'])} ({c['real_cash_source']}), "
          f"positive pockets add up to {money(c['positive_pockets_sum'])}")
    if c["warning"]:
        print(f"WARNING: pocket balances overstate spendable cash by {money(c['overstated_by'])}.")
        for n in c["negative_pockets"]:
            print(f"  negative pocket: {n['pocket']} ({n['type']}{', primary' if n['primary'] else ''}) {money(n['balance'])}")
        print("  Do not add up positive pocket balances to decide what you can spend; use the real cash figure.")
    if result.get("csv"):
        print(f"\nCSV written to {result['csv']}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Export real external Crew spending (read-only).")
    ap.add_argument("--days", type=int, default=90, help="Look back this many days (default 90)")
    ap.add_argument("--account-name", default="Checking", help="Spending account display name (default Checking)")
    ap.add_argument("--csv", default=None, help="Write per-transaction CSV here (default: no CSV)")
    ap.add_argument("--top", type=int, default=25, help="Merchants to show in the summary (default 25)")
    ap.add_argument("--limit", type=int, default=5000, help="Max transactions to fetch (default 5000)")
    ap.add_argument("--json", action="store_true", help="Print the result as JSON (amounts in cents)")
    ap.add_argument("--input-transactions", help="Saved 'crew transactions list --json' output")
    ap.add_argument("--input-pockets", help="Saved 'crew pockets list --all --json' output")
    add_crew_bin_arg(ap)
    args = ap.parse_args(argv)
    if args.days < 1:
        ap.error("--days must be >= 1")
    crew_bin = resolve_crew_bin(args.crew_bin)
    since = days_ago(args.days)
    try:
        txns = load_transactions(args, crew_bin, since, args.limit)
        pockets = load_pockets_doc(args, crew_bin)
    except CrewError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    rows, excluded = select_spending(txns, since, None, args.account_name)
    result = {
        "since": since,
        "until": None,
        "account": args.account_name,
        "total": sum(r["amount"] for r in rows),
        "transactions": rows,
        "excluded": excluded,
        "by_merchant": group_sum(rows, "merchant"),
        "by_category": group_sum(rows, "category"),
        "cash_check": cash_check(pockets, args.account_name),
        "top": args.top,
    }
    if args.csv:
        write_csv(args.csv, rows)
        result["csv"] = args.csv
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print_report(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
