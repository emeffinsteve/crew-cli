#!/usr/bin/env python3
"""Fetch Crew Checking transactions for a date window and summarize receipt status."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections import Counter
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (
    add_crew_bin_arg,
    add_data_dir_arg,
    resolve_crew_bin,
    resolve_data_dir,
)


def filter_transactions(txns: list[dict], since: str, until: str, account_name: str) -> list[dict]:
    """Keep rows on the named spending account inside the date window."""
    out = []
    for t in txns:
        acct = t.get("account") or {}
        if (acct.get("displayName") or "") != account_name:
            continue
        if (acct.get("type") or "").upper() not in ("SPEND", "SPENDING"):
            continue
        dt = (t.get("occurredAt") or "")[:10]
        if dt < since or dt > until:
            continue
        out.append(t)
    return out


def main() -> int:
    today = date.today()
    ap = argparse.ArgumentParser(description="Fetch Crew transactions and summarize receipt status.")
    ap.add_argument("--since", default=(today - timedelta(days=90)).isoformat(), help="Start date YYYY-MM-DD (default: 90 days ago)")
    ap.add_argument("--until", default=today.isoformat(), help="End date YYYY-MM-DD inclusive (default: today)")
    ap.add_argument("--limit", type=int, default=2000, help="Max transactions to fetch")
    ap.add_argument("--account-name", default="Checking", help="Spending account display name to keep (default: Checking)")
    ap.add_argument("--out", default=None, help="Output JSON path (default: <data-dir>/txns.json)")
    ap.add_argument("--input", default=None, help="Read a saved 'crew transactions list --json' file instead of calling crew")
    ap.add_argument("--sample-eligibility", action="store_true", help="Sample one txn per (type, sign) via crew transactions show")
    add_data_dir_arg(ap)
    add_crew_bin_arg(ap)
    args = ap.parse_args()

    data_dir = resolve_data_dir(args.data_dir)
    crew_bin = resolve_crew_bin(args.crew_bin)
    out_path = args.out or os.path.join(data_dir, "txns.json")

    if args.input:
        with open(args.input, encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = json.loads(subprocess.check_output(
            [crew_bin, "transactions", "list", "--since", args.since, "--limit", str(args.limit), "--json"],
            text=True, timeout=180,
        ))
    txns = data.get("transactions", data) if isinstance(data, dict) else data
    filtered = filter_transactions(txns, args.since, args.until, args.account_name)
    if not args.input and len(txns) >= args.limit:
        oldest = min(((t.get("occurredAt") or "")[:10] for t in txns if t.get("occurredAt")), default="")
        if oldest and oldest >= args.since:
            print(f"ERROR: crew returned the --limit of {args.limit} transactions and the oldest is {oldest}, "
                  f"not before --since {args.since}. The window may be incomplete; rerun with a higher --limit.",
                  file=sys.stderr)
            return 3

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"since": args.since, "until": args.until, "total": len(filtered), "transactions": filtered}, f, indent=2)

    counts = Counter((t.get("type"), "neg" if (t.get("amount") or 0) < 0 else "pos") for t in filtered)
    print(f"Saved {len(filtered)} {args.account_name} transactions ({args.since}..{args.until}) to {out_path}")
    print("Counts by (type, sign):")
    for k, c in sorted(counts.items(), key=lambda kv: str(kv[0])):
        print(f"  {k}: {c}")

    already = [t for t in filtered if t.get("receiptImageUrl")]
    print(f"Already has a receipt: {len(already)}")
    for t in already:
        print(f"  {t['occurredAt'][:10]}  {t['amount'] / 100:.2f}  {t.get('title')}  ({t.get('receiptFileType')})")

    if args.sample_eligibility:
        samples: dict = {}
        for t in filtered:
            k = (t.get("type"), "neg" if (t.get("amount") or 0) < 0 else "pos")
            samples.setdefault(k, t)
        print("Eligibility sample via crew transactions show:")
        for k, t in sorted(samples.items(), key=lambda kv: str(kv[0])):
            r = json.loads(subprocess.check_output([crew_bin, "transactions", "show", t["id"], "--json"], text=True, timeout=60))["receipt"]
            print(f"  {k}: can_upload={r['can_upload_receipt']} can_delete={r['can_delete_receipt']} "
                  f"title={t.get('title')!r} amt={t.get('amount') / 100:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
