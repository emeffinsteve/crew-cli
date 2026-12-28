#!/usr/bin/env python3
"""Pre-match purchases against an email thread index to find candidate threads to fetch.

The email index is a JSON list of thread summaries, each with thread_id,
subject, snippet, participants (list) and last_message_at (ISO date).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (
    add_aliases_arg,
    add_data_dir_arg,
    keywords_for,
    load_aliases,
    resolve_data_dir,
)
from match_and_upload import EXCLUDE_SUBJ_RE, amount_matches

# Obvious marketing or survey subjects. Kept only if the subject also looks transactional.
SKIP_SUBJ_RE = re.compile(
    r"(unsubscribe|newsletter|black friday|cyber monday|deals for you|save up to|% off|flash sale|"
    r"recommended for you|top picks|don't miss|weekly ad|price drop|your cart|left in your cart|"
    r"review your|rate your|how was your|survey|feedback|introducing|new arrival|trending)",
    re.IGNORECASE,
)
TRANSACTIONAL_SUBJ_RE = re.compile(
    r"(receipt|order|invoice|payment|statement|charged|confirmation|delivered|shipped)", re.IGNORECASE
)
RECEIPT_LIKE_SUBJ_RE = re.compile(
    r"(receipt|invoice|payment|confirmation|order|charged|thank you for your|statement)", re.IGNORECASE
)


def parse_dt(s: str) -> datetime:
    return datetime.strptime(s[:10], "%Y-%m-%d")


def index_threads(threads: list[dict]) -> list[dict]:
    parsed = []
    for t in threads:
        subj = t.get("subject") or ""
        snip = t.get("snippet") or ""
        parts = " ".join(t.get("participants") or [])
        dt_str = (t.get("last_message_at") or "")[:10]
        if not dt_str or not t.get("thread_id"):
            continue
        parsed.append({
            "thread_id": t["thread_id"],
            "subject": subj,
            "snippet": snip,
            "date": dt_str,
            "dt": parse_dt(dt_str),
            "hay": f"{parts} {subj} {snip}".lower(),
            "is_promo": bool(SKIP_SUBJ_RE.search(subj)) and not TRANSACTIONAL_SUBJ_RE.search(subj),
        })
    return parsed


def find_candidates(purchases: list[dict], threads: list[dict], aliases: dict[str, list[str]],
                    days_before: int = 10, days_after: int = 30,
                    long_ship: set[str] | None = None) -> tuple[dict, set[str], int]:
    """Return (candidates_by_txn, unique_thread_ids, direct_amount_hits)."""
    parsed = index_threads(threads)
    candidates_by_txn: dict = {}
    unique_tids: set[str] = set()
    direct_amt_hits = 0

    for p in purchases:
        if p.get("has_receipt"):
            continue
        kws = keywords_for(p.get("title") or "", aliases)
        if not kws:
            continue
        tdt = parse_dt(p["date"])
        # Same window the final matcher uses for this transaction.
        mname = (p.get("title") or "").lower().strip()
        match_before = 10 if mname in (long_ship or set()) else 6
        match_after = 6 if p.get("type") == "ACH" else 4

        cands = []
        for th in parsed:
            if th["is_promo"]:
                continue
            delta = (th["dt"] - tdt).days
            # Only the early side is bounded: later replies move last_message_at
            # forward, so a thread active long after the charge can still hold the receipt.
            if delta < -days_before:
                continue
            if not any(kw in th["hay"] for kw in kws):
                continue
            amt_in_snip = amount_matches(p["amount"], th["subject"] + " " + th["snippet"])
            score = (100 if amt_in_snip else 0) - abs(delta) * 2
            if RECEIPT_LIKE_SUBJ_RE.search(th["subject"]):
                score += 20
            cands.append({
                "thread_id": th["thread_id"],
                "date": th["date"],
                "delta_days": delta,
                "subject": th["subject"],
                "amt_in_snip": amt_in_snip,
                "score": score,
            })
        cands.sort(key=lambda x: -x["score"])
        # Keep every eligible exact-amount candidate, plus fallbacks.
        eligible = [
            c for c in cands
            if not EXCLUDE_SUBJ_RE.search(c["subject"])
            and -match_before <= c["delta_days"] <= match_after
        ]
        # Amount hits first, then the best few other candidates as fallbacks.
        # Fallbacks come from all candidates, because a thread's last message
        # date can be later than the receipt message itself, and the merchant
        # may appear only in the snippet at this stage.
        hits_ = [c for c in eligible if c["amt_in_snip"]]
        rest = [c for c in cands if c not in hits_]
        # Eligible fallbacks first, so statements or out-of-window threads do not fill the slots.
        # Every eligible fallback is kept; ineligible ones (statements, threads
        # whose last activity is outside the match window) are kept as well.
        # Thread subjects are only summaries; a thread titled like a statement can
        # still contain a receipt message, so excluded subjects stay as fallbacks.
        others = [c for c in rest if c not in eligible]
        # No cap: this step only decides which threads to fetch, and dropping a
        # candidate here would lose the receipt for good.
        fallback = [c for c in rest if c in eligible] + others
        top = hits_ + fallback
        if top:
            candidates_by_txn[p["id"]] = {"txn": p, "candidates": top}
            if any(c["amt_in_snip"] for c in top):
                direct_amt_hits += 1
            unique_tids.update(c["thread_id"] for c in top)
    return candidates_by_txn, unique_tids, direct_amt_hits


def main() -> int:
    ap = argparse.ArgumentParser(description="Find candidate email threads for purchases without receipts.")
    ap.add_argument("--purchases", default=None, help="Purchases JSON (default: <data-dir>/purchases.json)")
    ap.add_argument("--email-index", default=None, help="Email thread index JSON (default: <data-dir>/email_index.json)")
    ap.add_argument("--out", default=None, help="Output JSON (default: <data-dir>/candidate_matches.json)")
    ap.add_argument("--days-before", type=int, default=10, help="Email may be this many days before the charge")
    ap.add_argument("--days-after", type=int, default=30, help="Accepted for compatibility; threads active long after the charge are no longer dropped")
    add_data_dir_arg(ap)
    add_aliases_arg(ap)
    args = ap.parse_args()

    data_dir = resolve_data_dir(args.data_dir)
    with open(args.purchases or os.path.join(data_dir, "purchases.json"), encoding="utf-8") as f:
        purchases = json.load(f)["purchases"]
    with open(args.email_index or os.path.join(data_dir, "email_index.json"), encoding="utf-8") as f:
        threads = json.load(f)
    if isinstance(threads, dict):
        threads = threads.get("threads", [])
    aliases, long_ship = load_aliases(args.aliases)

    cands, tids, hits = find_candidates(purchases, threads, aliases, args.days_before, args.days_after, long_ship)
    out = args.out or os.path.join(data_dir, "candidate_matches.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"candidates_by_txn": cands, "unique_thread_ids": sorted(tids)}, f, indent=2)

    print(f"Purchases without receipt: {sum(1 for p in purchases if not p.get('has_receipt'))}")
    print(f"Purchases with >=1 candidate thread: {len(cands)}")
    print(f"Purchases with the exact amount already visible in subject/snippet: {hits}")
    print(f"Unique candidate threads to fetch: {len(tids)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
