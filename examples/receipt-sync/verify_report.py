#!/usr/bin/env python3
"""Report receipt coverage from a saved transactions file (or live crew) plus state.json."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (
    add_crew_bin_arg,
    add_data_dir_arg,
    resolve_crew_bin,
    resolve_data_dir,
)
from fetch_crew_txns import filter_transactions
from summarize_purchases import is_purchase

DONE_STATUSES = ("uploaded", "already_had_receipt")


def pct(n: int, d: int) -> str:
    return f"{(n / d * 100) if d else 0:.1f}%"


def main() -> int:
    ap = argparse.ArgumentParser(description="Report receipt coverage for a date window.")
    ap.add_argument("--since", required=True, help="Start date YYYY-MM-DD")
    ap.add_argument("--until", required=True, help="End date YYYY-MM-DD inclusive")
    ap.add_argument("--input", default=None, help="Use a saved transactions JSON instead of calling crew (for example <data-dir>/txns.json)")
    ap.add_argument("--live", action="store_true", help="Re-read transactions from crew (the default; kept for compatibility)")
    ap.add_argument("--account-name", default="Checking", help="Spending account display name (default: Checking)")
    ap.add_argument("--limit", type=int, default=2000, help="Max transactions to fetch when calling crew")
    add_data_dir_arg(ap)
    add_crew_bin_arg(ap)
    args = ap.parse_args()

    data_dir = resolve_data_dir(args.data_dir)
    # Default to a live read so receipts uploaded after the last fetch are counted.
    if args.input and not args.live:
        with open(args.input, encoding="utf-8") as f:
            d = json.load(f)
    else:
        crew_bin = resolve_crew_bin(args.crew_bin)
        d = json.loads(subprocess.check_output(
            [crew_bin, "transactions", "list", "--since", args.since, "--limit", str(args.limit), "--json"],
            text=True, timeout=180,
        ))
    txns = d.get("transactions", d) if isinstance(d, dict) else d
    all_txns = filter_transactions(txns, args.since, args.until, args.account_name)
    live_read = not (args.input and not args.live)
    if live_read and len(txns) >= args.limit:
        oldest = min(((t.get("occurredAt") or "")[:10] for t in txns if t.get("occurredAt")), default="")
        if oldest and oldest >= args.since:
            print(f"ERROR: crew returned the --limit of {args.limit} transactions and the oldest is {oldest}, "
                  f"not before --since {args.since}. The window may be incomplete; rerun with a higher --limit.",
                  file=sys.stderr)
            return 3

    purchases = [t for t in all_txns if is_purchase(t)]
    non_purchases = [t for t in all_txns if not is_purchase(t)]
    with_rcpt_all = [t for t in all_txns if t.get("receiptImageUrl")]
    with_rcpt_purch = [t for t in purchases if t.get("receiptImageUrl")]

    state_path = os.path.join(data_dir, "state.json")
    st: dict = {}
    if os.path.exists(state_path):
        with open(state_path, encoding="utf-8") as f:
            st = json.load(f).get("transactions", {})

    # Only count state rows for transactions in this window and account.
    window_ids = {t.get("id") for t in all_txns}
    st = {k: v for k, v in st.items() if k in window_ids}

    status_counts = Counter(v.get("status") for v in st.values())
    matched = Counter(v.get("title") for v in st.values() if v.get("status") in DONE_STATUSES)
    unmatched = Counter(v.get("title") for v in st.values() if v.get("status") == "no_receipt_found")

    print(f"=== RECEIPT COVERAGE ({args.since} to {args.until}) ===")
    print(f"Total {args.account_name} transactions (all types): {len(all_txns)}")
    print(f"  External debits (CARD + CREDIT_EARMARK + ACH negative): {len(purchases)}")
    print(f"  Other rows (transfers/deposits/refunds/interest): {len(non_purchases)}")
    print(f"Transactions with a receipt: {len(with_rcpt_all)} / {len(all_txns)} ({pct(len(with_rcpt_all), len(all_txns))})")
    print(f"External debits with a receipt: {len(with_rcpt_purch)} / {len(purchases)} ({pct(len(with_rcpt_purch), len(purchases))})")
    print("State counts:", dict(status_counts))
    print(); print("State: top merchants with receipts:")
    for m, c in matched.most_common(15):
        print(f"  {c:2d}x {m}")
    print(); print("State: top merchants with no email receipt found:")
    for m, c in unmatched.most_common(12):
        print(f"  {c:2d}x {m}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
