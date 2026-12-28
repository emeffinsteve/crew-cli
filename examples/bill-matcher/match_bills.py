#!/usr/bin/env python3
"""Match recent Crew Checking debits to active bills (example).

Scans the last --days of transactions, keeps external debits that are not
already linked to a bill, and fuzzy-matches each one to an active bill by
merchant text (bill name or match rule), amount (rule min/max or a
tolerance), and distance to the bill's due dates.

Default is a dry run that prints a linking plan with the exact
'crew bills pay-occurrence' command for each match. Links are only sent
when --yes is passed, and only for unambiguous one-to-one matches.
"""
from __future__ import annotations

import argparse
import calendar
import json
import os
import subprocess
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (
    CrewError,
    add_crew_bin_arg,
    amount_fits,
    bill_active,
    bill_rule,
    date_distance,
    days_ago,
    in_window,
    is_external_debit,
    load_bills,
    load_transactions,
    money,
    monthly_bill,
    name_similarity,
    parse_day,
    phrase_in,
    probe_bill_rule,
    resolve_crew_bin,
    rule_fields_known,
    run_crew_json,
    sh_quote,
    txn_account_name,
    txn_amount,
    txn_bill,
    txn_date,
    txn_text,
)


def enrich_rules(bills: list[dict], crew_bin: str) -> None:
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


def link_status(txn: dict, crew_bin: str | None) -> str:
    """'linked', 'unlinked' or 'unknown'. The list output has no bill field,
    so live runs read each debit with 'crew transactions show'."""
    if "bill" in txn or "isMarkedAsBill" in txn:
        return "linked" if txn_bill(txn) or txn.get("isMarkedAsBill") else "unlinked"
    if not crew_bin or not txn.get("id"):
        return "unknown"
    data = run_crew_json(crew_bin, ["transactions", "show", txn["id"]], timeout=60)
    detail = data.get("transaction", data) if isinstance(data, dict) else {}
    if not isinstance(detail, dict) or not ("bill" in detail or "isMarkedAsBill" in detail):
        return "unknown"
    txn["bill"] = detail.get("bill")
    txn["isMarkedAsBill"] = detail.get("isMarkedAsBill")
    return "linked" if txn_bill(txn) or txn.get("isMarkedAsBill") else "unlinked"


def merchant_score(bill: dict, txn: dict) -> tuple[float, str]:
    text = txn_text(txn)
    rule_match = bill_rule(bill).get("match")
    if rule_match and phrase_in(rule_match, text):
        return 1.0, "match rule"
    sim = name_similarity(bill.get("name"), text)
    return sim, "bill name"


def occurrence_date(bill: dict, txn_day: str) -> str | None:
    """Pick the occurrence a debit most likely pays.

    Candidates are the bill's overdue date and next due date. For a monthly
    bill, the due day in the debit's own month (and the months on either side)
    is also a candidate, because next_due can be a month after the occurrence
    the debit pays. Paid and anchor dates are never used. Returns the
    candidate closest to the debit, or None.
    """
    td = parse_day(txn_day)
    if not td:
        return None
    cands = []
    for k in ("overdue_date", "next_due"):
        bd = parse_day(bill.get(k))
        if bd:
            cands.append(bd)
    if cands and monthly_bill(bill):
        due_day = cands[0].day
        for shift in (-1, 0, 1):
            m = td.month + shift
            y = td.year + (m - 1) // 12
            m = (m - 1) % 12 + 1
            last = calendar.monthrange(y, m)[1]
            cands.append(date(y, m, min(due_day, last)))
    if not cands:
        return None
    return min(cands, key=lambda d: (abs((td - d).days), d)).isoformat()


def score_pair(bill, txn, *, min_similarity, tolerance_pct, tolerance_abs, date_window):
    sim, how = merchant_score(bill, txn)
    if sim < min_similarity:
        return None
    ok, why = amount_fits(bill, txn_amount(txn), tolerance_pct, tolerance_abs)
    if not ok or why == "bill amount unknown":
        return None
    dist = date_distance(txn_date(txn), bill)
    if dist is None or dist > date_window:
        return None
    score = sim + (0.1 if how == "match rule" else 0) - (dist or 0) / 1000.0
    return {"score": round(score, 4), "merchant": how, "similarity": round(sim, 3),
            "amount_check": why, "days_from_due": dist}


def build_plan(bills, txns, *, crew_bin=None, account_name="Checking", since="", until=None,
               min_similarity=0.75, tolerance_pct=10.0, tolerance_abs=500, date_window=10,
               min_margin=0.05):
    active = [b for b in bills if bill_active(b)]
    candidates = []
    skipped = {"linked": 0, "unknown_link": 0, "not_external_debit": 0, "other_account": 0, "unknown_account": 0}
    unknown_link = []
    for t in txns:
        if not in_window(t, since, until):
            continue
        if account_name and txn_account_name(t) != account_name:
            skipped["other_account" if txn_account_name(t) else "unknown_account"] += 1
            continue
        if not is_external_debit(t):
            skipped["not_external_debit"] += 1
            continue
        status = link_status(t, crew_bin)
        if status == "linked":
            skipped["linked"] += 1
            continue
        if status == "unknown":
            # Link status not confirmed, so never propose linking it.
            skipped["unknown_link"] += 1
            unknown_link.append({"transaction_id": t.get("id"), "date": txn_date(t),
                                 "amount": txn_amount(t), "title": t.get("title")})
            continue
        candidates.append(t)

    proposals = []
    for t in candidates:
        scored = []
        for b in active:
            s = score_pair(b, t, min_similarity=min_similarity, tolerance_pct=tolerance_pct,
                           tolerance_abs=tolerance_abs, date_window=date_window)
            if s:
                scored.append((s["score"], b, s))
        scored.sort(key=lambda x: (-x[0], x[1].get("name") or ""))
        proposals.append((t, scored))

    # One bill occurrence gets at most one transaction. If two transactions
    # want the same bill with scores closer than min_margin, neither is linked.
    wants: dict[str, list[tuple[float, str]]] = {}
    for t, scored in proposals:
        if not scored:
            continue
        if len(scored) > 1 and scored[0][0] - scored[1][0] < min_margin:
            continue  # ambiguous between bills; does not claim one
        wants.setdefault(scored[0][1].get("id"), []).append((scored[0][0], t.get("id")))
    claimed: dict[str, str | None] = {}
    contested: set[str] = set()
    for bid, rows in wants.items():
        rows.sort(key=lambda x: -x[0])
        if len(rows) > 1 and rows[0][0] - rows[1][0] < min_margin:
            claimed[bid] = None
            contested.update(tid for _, tid in rows if rows[0][0] - _ < min_margin)
        else:
            claimed[bid] = rows[0][1]

    plan, ambiguous, unmatched = [], [], []
    for t, scored in proposals:
        row = {"transaction_id": t.get("id"), "date": txn_date(t), "amount": txn_amount(t),
               "title": t.get("title")}
        if not scored:
            unmatched.append(row)
            continue
        best_score, bill, info = scored[0]
        close = [s for s in scored[1:] if best_score - s[0] < min_margin]
        if close or t.get("id") in contested or claimed.get(bill.get("id")) != t.get("id"):
            row["candidates"] = [{"bill": s[1].get("name"), "bill_id": s[1].get("id"), **s[2]} for s in scored[:3]]
            if close:
                row["reason"] = "more than one bill fits"
            elif t.get("id") in contested:
                row["reason"] = "more than one transaction fits this bill about equally"
            else:
                row["reason"] = "bill already matched to a closer transaction"
            ambiguous.append(row)
            continue
        occ = occurrence_date(bill, txn_date(t))
        if not occ or not bill.get("id") or not t.get("id"):
            row["candidates"] = [{"bill": bill.get("name"), "bill_id": bill.get("id"), **info}]
            row["reason"] = "no occurrence date or id to link with"
            ambiguous.append(row)
            continue
        row.update({"bill": bill.get("name"), "bill_id": bill.get("id"), "occurrence_date": occ, **info})
        row["command"] = (
            f"crew bills pay-occurrence --bill {sh_quote('id:' + str(bill.get('id')))} "
            f"--transaction {sh_quote(str(t.get('id')))} --date {occ} --yes"
        )
        plan.append(row)
    plan.sort(key=lambda r: (r["date"], r["title"] or ""))
    return {"since": since, "until": until, "active_bills": len(active),
            "debits_checked": len(candidates), "skipped": skipped,
            "plan": plan, "ambiguous": ambiguous, "unmatched": unmatched, "unknown_link": unknown_link}


def execute_plan(plan: list[dict], crew_bin: str) -> int:
    failures = 0
    for i, row in enumerate(plan):
        cmd = [crew_bin, "bills", "pay-occurrence", "--bill", "id:" + str(row["bill_id"]),
               "--transaction", str(row["transaction_id"]), "--date", str(row["occurrence_date"]),
               "--yes", "--json"]
        try:
            proc = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=120)
        except (subprocess.TimeoutExpired, OSError) as e:
            # Outcome unknown: stop so later links are not sent blindly.
            row["executed"] = False
            row["error"] = f"outcome unknown ({type(e).__name__}); check the bill in Crew before retrying"
            for later in plan[i + 1:]:
                later["executed"] = False
                later["error"] = "not attempted after an earlier failure"
            return failures + 1
        ok = proc.returncode == 0
        row["executed"] = ok
        if not ok:
            failures += 1
            row["error"] = (proc.stderr or proc.stdout or "").strip()[-300:]
    return failures


def print_plan(result: dict, executed: bool) -> None:
    print(f"Bill matcher: {result['debits_checked']} unlinked external debits checked against "
          f"{result['active_bills']} active bills since {result['since']}")
    sk = result["skipped"]
    print(f"Skipped: {sk['linked']} already linked, {sk['not_external_debit']} internal or credits, "
          f"{sk['other_account']} other accounts" + (f", {sk['unknown_link']} link status unknown" if sk["unknown_link"] else ""))
    print(f"\nLinking plan ({'executed' if executed else 'dry run'}): {len(result['plan'])}")
    for r in result["plan"]:
        status = ""
        if executed:
            status = "  [linked]" if r.get("executed") else f"  [FAILED: {r.get('error', '')}]"
        print(f"  {r['date']}  {money(r['amount']):>10}  {r['title']}  ->  {r['bill']} (occurrence {r['occurrence_date']}){status}")
        if not executed:
            print(f"      {r['command']}")
    print(f"\nAmbiguous, review by hand: {len(result['ambiguous'])}")
    for r in result["ambiguous"]:
        names = ", ".join(c["bill"] or "?" for c in r["candidates"])
        print(f"  {r['date']}  {money(r['amount']):>10}  {r['title']}  ({r['reason']}: {names})")
    print(f"\nNo bill match: {len(result['unmatched'])}")
    if result.get("unknown_link"):
        print(f"\nLink status unknown, not proposed: {len(result['unknown_link'])}")
        for r in result["unknown_link"]:
            print(f"  {r['date']}  {money(r['amount']):>10}  {r['title']}")
    if not executed and result["plan"]:
        print("\nDry run. Nothing was linked. Rerun with --yes to link the plan above.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Match recent Crew debits to active bills (dry run unless --yes).",
                                 allow_abbrev=False)
    ap.add_argument("--days", type=int, default=14, help="Look back this many days (default 14)")
    ap.add_argument("--account-name", default="Checking", help="Spending account display name (default Checking)")
    ap.add_argument("--min-similarity", type=float, default=0.75, help="Minimum merchant name similarity 0-1 (default 0.75)")
    ap.add_argument("--amount-tolerance-pct", type=float, default=10.0,
                    help="Allowed amount difference from the bill amount, percent (default 10)")
    ap.add_argument("--amount-tolerance", type=float, default=5.0,
                    help="Minimum allowed amount difference in dollars (default 5.00)")
    ap.add_argument("--date-window", type=int, default=10, help="Max days between the debit and a bill due date (default 10)")
    ap.add_argument("--limit", type=int, default=2000, help="Max transactions to fetch (default 2000)")
    ap.add_argument("--no-probe-rules", action="store_true", help="Do not read match rules with a dry-run 'crew bills update'")
    ap.add_argument("--yes", action="store_true", help="Link the planned matches (default is a dry run)")
    ap.add_argument("--json", action="store_true", help="Print the result as JSON")
    ap.add_argument("--input-bills", help="Saved 'crew bills list --json' output (include rule match/min/max if known)")
    ap.add_argument("--input-transactions", help="Saved transactions JSON; include 'bill' on each row to mark linked ones")
    add_crew_bin_arg(ap)
    args = ap.parse_args(argv)
    if args.days < 1:
        ap.error("--days must be >= 1")
    if args.yes and (args.input_bills or args.input_transactions):
        ap.error("--yes only works with live Crew data; saved --input-* files are for dry runs")
    crew_bin = resolve_crew_bin(args.crew_bin)
    since = days_ago(args.days)
    try:
        bills = load_bills(args, crew_bin)
        txns = load_transactions(args, crew_bin, since, args.limit)
        if not args.input_bills and not args.no_probe_rules:
            enrich_rules(bills, crew_bin)
        result = build_plan(
            bills, txns, crew_bin=None if args.input_transactions else crew_bin,
            account_name=args.account_name, since=since, min_similarity=args.min_similarity,
            tolerance_pct=args.amount_tolerance_pct, tolerance_abs=round(args.amount_tolerance * 100),
            date_window=args.date_window,
        )
    except CrewError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    result["dry_run"] = not args.yes
    failures = 0
    if args.yes and result["plan"]:
        failures = execute_plan(result["plan"], crew_bin)
        result["dry_run"] = False
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print_plan(result, executed=bool(args.yes))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
