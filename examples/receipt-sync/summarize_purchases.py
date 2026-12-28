#!/usr/bin/env python3
"""Produce a compact purchases.json from txns.json and print a merchant breakdown."""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import add_data_dir_arg, resolve_data_dir

PURCHASE_TYPES = {"CARD", "CREDIT_EARMARK", "ACH"}


def is_purchase(t: dict) -> bool:
    """External debit: a card, credit-earmark, or ACH transaction with a negative amount."""
    return t.get("type") in PURCHASE_TYPES and (t.get("amount") or 0) < 0


def extract_purchases(txns: list[dict]) -> list[dict]:
    purchases = []
    for t in txns:
        if not is_purchase(t):
            continue
        purchases.append({
            "id": t["id"],
            "date": (t.get("occurredAt") or "")[:10],
            "occurredAt": t.get("occurredAt"),
            "clearedAt": t.get("clearedAt"),
            "amount_cents": t["amount"],
            "amount": round(abs(t["amount"]) / 100.0, 2),
            "type": t.get("type"),
            "status": t.get("status"),
            "title": (t.get("title") or "").strip(),
            "matchingName": (t.get("matchingName") or "").strip(),
            "externalMemo": (t.get("externalMemo") or "").strip(),
            "ruleSuggestionString": (t.get("ruleSuggestionString") or "").strip(),
            "pocket": (t.get("subaccount") or {}).get("displayName"),
            "has_receipt": bool(t.get("receiptImageUrl")),
            "receipt_file_type": t.get("receiptFileType"),
        })
    return purchases


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract external debit purchases from fetched transactions.")
    ap.add_argument("--in", dest="inp", default=None, help="Input JSON (default: <data-dir>/txns.json)")
    ap.add_argument("--out", default=None, help="Output JSON (default: <data-dir>/purchases.json)")
    add_data_dir_arg(ap)
    args = ap.parse_args()

    data_dir = resolve_data_dir(args.data_dir)
    inp = args.inp or os.path.join(data_dir, "txns.json")
    out = args.out or os.path.join(data_dir, "purchases.json")

    with open(inp, encoding="utf-8") as f:
        d = json.load(f)
    all_txns = d["transactions"]
    purchases = extract_purchases(all_txns)

    with open(out, "w", encoding="utf-8") as f:
        json.dump({
            "since": d.get("since"),
            "until": d.get("until"),
            "total_all_txns": len(all_txns),
            "total_purchases": len(purchases),
            "purchases": purchases,
        }, f, indent=2)

    by_m: dict[str, list[dict]] = defaultdict(list)
    for p in purchases:
        by_m[p["title"] or p["ruleSuggestionString"] or "UNKNOWN"].append(p)

    print(f"Total txns: {len(all_txns)} | External debits (CARD/CREDIT_EARMARK/ACH negative): "
          f"{len(purchases)} | Unique merchants: {len(by_m)}")
    for m, lst in sorted(by_m.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        tot = sum(x["amount"] for x in lst)
        types = ",".join(sorted({x["type"] for x in lst}))
        samp = " | ".join(x["date"] + " $" + format(x["amount"], ".2f") for x in lst[:3])
        print(f"{len(lst):3d}x  {m[:34]:34s} [{types:14s}] $" + format(tot, "9.2f") + f"  {samp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
