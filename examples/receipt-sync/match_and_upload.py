#!/usr/bin/env python3
"""Match fetched email threads to Crew purchases, render PDFs, and upload via the crew CLI.

Dry run by default. Pass --yes to render and upload.

Fetched thread files are JSON objects keyed by thread id, each value holding
a "messages" list. Each message has message_id, sent_at, from, to (list),
subject, body (plain text), raw_html, and attachments (list).
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import html
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (
    add_aliases_arg,
    add_crew_bin_arg,
    add_data_dir_arg,
    keywords_for,
    load_aliases,
    resolve_crew_bin,
    resolve_data_dir,
)
from render_receipt import render_to_pdf

MAX_PDF_BYTES = 10_000_000

# Subjects that are reminders, statements, shipping notices, marketing, refunds
# or cancellations, not proof that a charge happened.
EXCLUDE_SUBJ_RE = re.compile(
    r"(upcoming scheduled payment|payment reminder|upcoming payment|autopay reminder|"
    r"scheduled for|will be charged|bill is ready|statement is ready|is almost due|"
    r"payment due|statement is available|\bstatements?\b|hello, money|review your|rate your|survey|feedback|out for delivery|has shipped|"
    r"tracking|package is arriving|deals for you|unsubscribe|refund|return confirmation|"
    r"canceled|cancelled)",
    re.IGNORECASE,
)

GOOD_SUBJ_RE = re.compile(
    r"(receipt|payment received|payment confirmation|you paid|order confirmation|"
    r"thanks for your|thank you for your|invoice|your order|your trip|you purchased|"
    r"payment processed|payment posted|payment complete|billing confirmation|"
    r"subscription|your purchase|delivered|order #|order number)",
    re.IGNORECASE,
)

STRONG_SUBJ_RE = re.compile(r"(receipt|payment received|payment confirmation|you paid|invoice|your trip)", re.IGNORECASE)

DONE_STATUSES = ("already_had_receipt", "uploaded")


def load_state(state_path: str) -> dict:
    if os.path.exists(state_path):
        with open(state_path, encoding="utf-8") as f:
            st = json.load(f)
        st.setdefault("transactions", {})
        st.setdefault("used_messages", {})
        return st
    return {"transactions": {}, "used_messages": {}}


def save_state(state_path: str, st: dict) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(state_path)), exist_ok=True)
    tmp = state_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=2, sort_keys=True)
    os.replace(tmp, state_path)


def parse_dt(s: str) -> datetime:
    return datetime.strptime(s[:10], "%Y-%m-%d")


BLOCK_TAG_RE = re.compile(
    r"</?(?:address|article|aside|blockquote|br|caption|center|dd|div|dl|dt|fieldset|figcaption|figure|"
    r"footer|form|h[1-6]|header|hr|li|main|nav|ol|p|pre|section|table|tbody|td|tfoot|th|thead|tr|ul)\b[^>]*>",
    re.IGNORECASE,
)


def strip_html(h: str) -> str:
    txt = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", h, flags=re.DOTALL | re.IGNORECASE)
    # Block and table-cell boundaries become spaces so neighboring cells do not merge.
    txt = BLOCK_TAG_RE.sub(" ", txt)
    # Inline formatting tags are dropped without spaces so amounts split across them stay intact.
    txt = re.sub(r"<[^>]+>", "", txt)
    txt = html.unescape(txt).replace(" ", " ")
    txt = re.sub(r"\s+", " ", txt)
    return txt


def amount_matches(amount: float, text: str) -> bool:
    s = f"{amount:.2f}"
    pats = [re.escape(s)]
    if amount >= 1000:
        pats.append(re.escape(f"{amount:,.2f}"))
    pat = r"(?<![\d.,])(?:\$|USD\s*)?(?:" + "|".join(pats) + r")(?!\d)"
    return bool(re.search(pat, text))


def load_fetched_messages(thread_files: list[str]) -> list[dict]:
    msgs = []
    seen: set[str] = set()
    for fp in thread_files:
        with open(fp, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("threads"), dict):
            data = data["threads"]
        for tid, th in data.items():
            if not isinstance(th, dict) or th.get("error"):
                continue
            for m in th.get("messages") or []:
                mid = m.get("message_id")
                if not mid or mid in seen:
                    continue
                # Use only the message's own date; a thread's last activity can be much later.
                # Check the date before marking the id seen, so an undated copy
                # does not hide a dated copy of the same message in another file.
                sent_at = m.get("sent_at") or ""
                if len(sent_at) < 10:
                    continue
                seen.add(mid)
                subj = m.get("subject") or th.get("subject") or ""
                frm = m.get("from") or ""
                body_text = m.get("body") or ""
                body_html = m.get("raw_html") or ""
                searchable = f"{frm} {subj} {body_text} {strip_html(body_html)}"
                to = m.get("to") or []
                msgs.append({
                    "thread_id": tid,
                    "message_id": mid,
                    "sent_at": sent_at,
                    "date": sent_at[:10],
                    "dt": parse_dt(sent_at[:10]),
                    "from": frm,
                    "to": ", ".join(to) if isinstance(to, list) else str(to),
                    "subject": subj,
                    "body_text": body_text,
                    "body_html": body_html,
                    "attachments": m.get("attachments") or [],
                    "searchable": searchable,
                    "header_low": f"{frm} {subj}".lower(),
                    "searchable_low": searchable.lower(),
                })
    return msgs


def score_candidates(txn: dict, msgs: list[dict], used_msg_ids: set[str],
                     aliases: dict[str, list[str]], long_ship: set[str] | None = None) -> list[tuple[int, int, dict]]:
    """All unused messages that match merchant (header), exact amount, and the date window, best first."""
    mname = (txn.get("title") or "").lower().strip()
    kws = keywords_for(mname, aliases)
    if not kws:
        return []
    tdt = parse_dt(txn["date"])
    max_before = 10 if mname in (long_ship or set()) else 6
    max_after = 6 if txn.get("type") == "ACH" else 4

    scored = []
    for m in msgs:
        if m["message_id"] in used_msg_ids:
            continue
        delta = (m["dt"] - tdt).days
        if delta < -max_before or delta > max_after:
            continue
        if EXCLUDE_SUBJ_RE.search(m["subject"]):
            continue
        if not any(kw in m["header_low"] for kw in kws):
            continue
        if not amount_matches(txn["amount"], m["searchable"]):
            continue

        score = 100 - abs(delta) * 5
        if GOOD_SUBJ_RE.search(m["subject"]):
            score += 30
        if STRONG_SUBJ_RE.search(m["subject"]):
            score += 20
        if m["attachments"]:
            score += 10
        # Prefer email on or before posting date (transactions often post 0-3 days after purchase)
        if -3 <= delta <= 0:
            score += 15
        scored.append((score, abs(delta), m))

    scored.sort(key=lambda x: (-x[0], x[1], x[2]["message_id"]))
    return scored


def find_best_match(txn: dict, msgs: list[dict], used_msg_ids: set[str],
                    aliases: dict[str, list[str]], long_ship: set[str] | None = None) -> dict | None:
    """Best unused message that matches merchant (header), exact amount, and a tight date window."""
    scored = score_candidates(txn, msgs, used_msg_ids, aliases, long_ship)
    return scored[0][2] if scored else None


def record_existing_receipts(purchases: list[dict], state: dict) -> None:
    for p in purchases:
        cur = state["transactions"].get(p["id"])
        if p.get("has_receipt") and (cur is None or cur.get("status") not in DONE_STATUSES):
            state["transactions"][p["id"]] = {
                "status": "already_had_receipt",
                "date": p["date"],
                "title": p["title"],
                "amount": p["amount"],
                "receipt_file_type": p.get("receipt_file_type"),
            }


def pair_scores(pending: list[dict], msgs: list[dict], used_msgs: set[str],
                aliases: dict[str, list[str]], long_ship: set[str]) -> dict[tuple[str, str], int]:
    scores: dict[tuple[str, str], int] = {}
    for p in pending:
        for score, _, m in score_candidates(p, msgs, used_msgs, aliases, long_ship):
            scores[(p["id"], m["message_id"])] = score
    return scores


def improve_by_score(txn_owner_map: dict[str, str], options: dict[str, list[dict]],
                     scores: dict[tuple[str, str], int]) -> None:
    """Local search on a maximum matching: swap or move assignments while total score rises.

    txn_owner_map maps message id -> transaction id and is updated in place.
    """
    txn_msg = {tid: mid for mid, tid in txn_owner_map.items()}
    improved = True
    rounds = 0
    while improved and rounds < 50:
        improved = False
        rounds += 1
        for tid in sorted(options):
            cands = options[tid]
            cur_mid = txn_msg.get(tid)
            cur_score = scores.get((tid, cur_mid), 0) if cur_mid else 0
            for m in cands:
                mid = m["message_id"]
                if mid == cur_mid:
                    continue
                new_score = scores[(tid, mid)]
                owner = txn_owner_map.get(mid)
                if owner is None:
                    if cur_mid is None and new_score > 0:
                        txn_owner_map[mid] = tid
                        txn_msg[tid] = mid
                        improved = True
                        break
                    if cur_mid is not None and new_score > cur_score:
                        del txn_owner_map[cur_mid]
                        txn_owner_map[mid] = tid
                        txn_msg[tid] = mid
                        improved = True
                        break
                    continue
                if cur_mid is None:
                    continue
                # Swap: tid takes mid from owner, owner takes tid's current message.
                owner_now = scores.get((owner, mid), 0)
                owner_swap = scores.get((owner, cur_mid))
                if owner_swap is None:
                    continue
                if new_score + owner_swap > cur_score + owner_now:
                    txn_owner_map[mid] = tid
                    txn_owner_map[cur_mid] = owner
                    txn_msg[tid] = mid
                    txn_msg[owner] = cur_mid
                    improved = True
                    break


def plan_matches(purchases: list[dict], msgs: list[dict], state: dict,
                 aliases: dict[str, list[str]], long_ship: set[str]) -> list[tuple[dict, dict]]:
    """One-to-one matching: each message is used for at most one transaction, across runs.

    Uses maximum bipartite matching, preferring higher-scoring pairs, so the
    number of matched transactions is as large as possible and does not depend
    on input order.
    """
    used_msgs = set(state.get("used_messages", {}).keys())
    pending: list[dict] = []
    seen_ids: set[str] = set()
    for p in purchases:
        cur = state["transactions"].get(p["id"], {})
        if cur.get("status") in DONE_STATUSES or p.get("has_receipt") or p["id"] in seen_ids:
            continue
        seen_ids.add(p["id"])
        pending.append(p)

    # txn id -> candidate messages, best first
    options: dict[str, list[dict]] = {}
    for p in pending:
        options[p["id"]] = [m for _, _, m in score_candidates(p, msgs, used_msgs, aliases, long_ship)]

    msg_owner: dict[str, str] = {}

    def assign(tid: str, visited: set[str]) -> bool:
        for m in options[tid]:
            mid = m["message_id"]
            if mid in visited:
                continue
            visited.add(mid)
            owner = msg_owner.get(mid)
            if owner is None or assign(owner, visited):
                msg_owner[mid] = tid
                return True
        return False

    best_score = {}
    for p in pending:
        scored = score_candidates(p, msgs, used_msgs, aliases, long_ship)
        best_score[p["id"]] = scored[0][0] if scored else 0
    order = sorted(pending, key=lambda p: (-best_score[p["id"]], p["date"], p["id"]))
    for p in order:
        assign(p["id"], set())

    improve_by_score(txn_owner_map=msg_owner, options=options, scores=pair_scores(pending, msgs, used_msgs, aliases, long_ship))

    by_id = {m["message_id"]: m for m in msgs}
    txn_msg = {tid: mid for mid, tid in msg_owner.items()}
    return [(p, by_id[txn_msg[p["id"]]]) for p in pending if p["id"] in txn_msg]


def message_file_key(message_id: str) -> str:
    """Stable, filename-safe, collision-resistant key for a message id (lowercase hex hash)."""
    return hashlib.sha256(message_id.encode("utf-8")).hexdigest()[:16]


def find_saved_attachment(receipts_dir: str, message_id: str) -> str | None:
    """A real PDF attachment saved earlier for this message.

    Looked up as receipts/att_key_<key>.pdf where key is message_file_key(message_id),
    falling back to receipts/att_id_<message_id>.pdf when the raw id is filename-safe.
    The distinct prefixes keep one message's key from colliding with another's raw id.
    """
    names = [f"att_key_{message_file_key(message_id)}.pdf"]
    if re.fullmatch(r"[A-Za-z0-9._-]+", message_id) and message_id not in (".", ".."):
        names.append(f"att_id_{message_id}.pdf")
    for name in names:
        path = os.path.join(receipts_dir, name)
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
    return None


def upload_receipt(crew_bin: str, txn_id: str, path: str) -> None:
    up = subprocess.run(
        [crew_bin, "transactions", "upload-receipt", txn_id, path, "--yes", "--json"],
        capture_output=True, text=True, timeout=60, check=False,
    )
    if up.returncode != 0:
        raise RuntimeError(f"crew upload failed ({up.returncode}): {up.stderr.strip() or up.stdout.strip()}")
    up_doc = json.loads(up.stdout)
    if not (up_doc.get("ok") and up_doc.get("receipt", {}).get("has_receipt")):
        raise RuntimeError("Upload not confirmed: " + up.stdout[:200])


def main() -> int:
    ap = argparse.ArgumentParser(description="Match fetched emails to Crew purchases and upload receipts.")
    ap.add_argument("--threads", nargs="+", default=[], help="Fetched thread JSON files (default: <data-dir>/fetched_threads*.json)")
    ap.add_argument("--purchases", default=None, help="Purchases JSON (default: <data-dir>/purchases.json)")
    ap.add_argument("--yes", action="store_true", help="Actually render and upload receipts (default is dry run)")
    ap.add_argument("--limit", type=int, default=0, help="Max uploads to perform in this run (0 = unlimited)")
    ap.add_argument("--finalize-missing", action="store_true", help="Mark unmatched transactions as no_receipt_found in state")
    ap.add_argument("--chrome-bin", default=None, help="Chrome/Chromium binary for rendering (default: $CHROME_BIN or PATH)")
    add_data_dir_arg(ap)
    add_crew_bin_arg(ap)
    add_aliases_arg(ap)
    args = ap.parse_args()

    data_dir = resolve_data_dir(args.data_dir)
    crew_bin = resolve_crew_bin(args.crew_bin)
    state_path = os.path.join(data_dir, "state.json")
    receipts_dir = os.path.join(data_dir, "receipts")
    aliases, long_ship = load_aliases(args.aliases)

    thread_files = args.threads or sorted(glob.glob(os.path.join(data_dir, "fetched_threads*.json")))
    with open(args.purchases or os.path.join(data_dir, "purchases.json"), encoding="utf-8") as f:
        purchases = json.load(f)["purchases"]

    state = load_state(state_path)
    record_existing_receipts(purchases, state)

    msgs = load_fetched_messages(thread_files)
    print(f"Loaded {len(purchases)} purchases and {len(msgs)} fetched email messages from {len(thread_files)} file(s).")

    matches = plan_matches(purchases, msgs, state, aliases, long_ship)
    print(f"Found {len(matches)} verified exact-amount + merchant + date match(es).")
    os.makedirs(receipts_dir, exist_ok=True)

    uploaded = 0
    errors = 0
    for p, m in matches:
        if args.limit and uploaded >= args.limit:
            break
        safe_title = re.sub(r"[^a-zA-Z0-9]+", "_", p["title"]).strip("_")[:24]
        key = message_file_key(m["message_id"])
        pdf_path = os.path.join(receipts_dir, f"{p['date']}_{safe_title}_{p['amount']:.2f}_{key}.pdf")
        print(f"  MATCH: {p['date']} $" + format(p["amount"], "7.2f")
              + f" {p['title'][:26]:26s} <- {m['date']} {m['subject'][:48]!r} (atts={len(m['attachments'])})")
        if not args.yes:
            continue
        try:
            # Prefer a real PDF attachment saved earlier (att_key_<key>.pdf or att_id_<message_id>.pdf)
            att_override = find_saved_attachment(receipts_dir, m["message_id"])
            if att_override:
                upload_path = att_override
            else:
                size = render_to_pdf(m, pdf_path, args.chrome_bin)
                if size <= 0 or size > MAX_PDF_BYTES:
                    raise RuntimeError(f"Rendered PDF invalid size: {size}")
                upload_path = pdf_path

            upload_receipt(crew_bin, p["id"], upload_path)

            state["transactions"][p["id"]] = {
                "status": "uploaded",
                "date": p["date"],
                "title": p["title"],
                "amount": p["amount"],
                "thread_id": m["thread_id"],
                "message_id": m["message_id"],
                "email_date": m["date"],
                "email_subject": m["subject"],
                "email_from": m["from"],
                "pdf_path": upload_path,
                "uploaded_at": datetime.now(UTC).isoformat(),
            }
            state.setdefault("used_messages", {})[m["message_id"]] = p["id"]
            save_state(state_path, state)
            uploaded += 1
            print(f"    -> UPLOADED & VERIFIED ({os.path.basename(upload_path)})")
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:  # keep going; report at the end
            errors += 1
            print(f"    -> ERROR: {e}", file=sys.stderr)

    if args.finalize_missing and not args.yes:
        print("--finalize-missing only writes state together with --yes; skipped on dry run.")
    elif args.finalize_missing:
        matched_ids = {p["id"] for p, _ in matches}
        for p in purchases:
            if p["id"] not in state["transactions"] and p["id"] not in matched_ids and not p.get("has_receipt"):
                state["transactions"][p["id"]] = {
                    "status": "no_receipt_found",
                    "date": p["date"],
                    "title": p["title"],
                    "amount": p["amount"],
                }
    if args.yes:
        save_state(state_path, state)

    if args.yes:
        print(f"Done: uploaded={uploaded}, errors={errors}")
    else:
        print("Dry run complete (pass --yes to render and upload).")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
