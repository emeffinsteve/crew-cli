#!/usr/bin/env python3
"""Shared helpers for the bill and card example scripts.

Standard library only. The crew binary and every input path are configurable,
so the scripts carry no machine-specific or account-specific defaults.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher

INTERNAL_TYPES = {"SUBACCOUNT", "BOOK", "ALLOWANCE", "INTEREST", "CREDIT_EARMARK"}
RESERVE_POCKET_TYPES = {"BILL_RESERVE"}


class CrewError(RuntimeError):
    pass


def add_crew_bin_arg(parser) -> None:
    parser.add_argument("--crew-bin", default=None, help="Path to the crew CLI (default: crew on PATH)")


def resolve_crew_bin(value: str | None) -> str:
    if value:
        return os.path.expanduser(value)
    return shutil.which("crew") or "crew"


def run_crew_json(crew_bin: str, args: list[str], timeout: int = 180):
    """Run a read-only crew command with --json and return the parsed output."""
    cmd = [crew_bin, *args, "--json"]
    try:
        proc = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as e:
        raise CrewError(f"crew CLI not found: {crew_bin}") from e
    except subprocess.TimeoutExpired as e:
        raise CrewError(f"crew timed out: {' '.join(args)}") from e
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise CrewError(f"crew {' '.join(args)} failed (exit {proc.returncode}): {msg[-1] if msg else ''}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        raise CrewError(f"crew {' '.join(args)} did not return JSON") from e


def load_json(path: str):
    with open(os.path.expanduser(path), encoding="utf-8") as f:
        return json.load(f)


def unwrap(data, key: str) -> list[dict]:
    """Accept a crew --json envelope ({key: [...]}) or a bare list."""
    if isinstance(data, dict):
        rows = data.get(key)
        if rows is None:
            for alt in ("items", "results", "data"):
                if isinstance(data.get(alt), list):
                    rows = data[alt]
                    break
        data = rows
    if not isinstance(data, list):
        raise CrewError(f"expected a list of {key}")
    return [r for r in data if isinstance(r, dict)]


def load_bills(args, crew_bin: str, include_inactive: bool = False) -> list[dict]:
    if getattr(args, "input_bills", None):
        return unwrap(load_json(args.input_bills), "bills")
    cmd = ["bills", "list"] + (["--all"] if include_inactive else [])
    return unwrap(run_crew_json(crew_bin, cmd), "bills")


def load_cards(args, crew_bin: str, include_inactive: bool = True) -> list[dict]:
    if getattr(args, "input_cards", None):
        return unwrap(load_json(args.input_cards), "cards")
    cmd = ["cards", "list"] + (["--all"] if include_inactive else [])
    return unwrap(run_crew_json(crew_bin, cmd), "cards")


def load_pockets_doc(args, crew_bin: str) -> dict:
    if getattr(args, "input_pockets", None):
        data = load_json(args.input_pockets)
    else:
        data = run_crew_json(crew_bin, ["pockets", "list", "--all"])
    if isinstance(data, list):
        return {"accounts": [], "pockets": data}
    return data if isinstance(data, dict) else {"accounts": [], "pockets": []}


def load_transactions(args, crew_bin: str, since: str, limit: int) -> list[dict]:
    if getattr(args, "input_transactions", None):
        return unwrap(load_json(args.input_transactions), "transactions")
    data = run_crew_json(crew_bin, ["transactions", "list", "--since", since, "--limit", str(limit)])
    rows = unwrap(data, "transactions")
    if len(rows) >= limit:
        oldest = min((txn_date(t) for t in rows if txn_date(t)), default="")
        if oldest and oldest >= since:
            raise CrewError(
                f"crew returned the --limit of {limit} transactions and the oldest is {oldest}, "
                f"not before {since}. The window may be incomplete; rerun with a higher --limit."
            )
    return rows


# ---------------------------------------------------------------- bills

def bill_active(bill: dict) -> bool:
    return (bill.get("status") or "ACTIVATED").upper() == "ACTIVATED"


def bill_rule(bill: dict) -> dict:
    rule = bill.get("rule")
    if rule is None:
        rule = bill.get("reassignmentRule")
    return rule if isinstance(rule, dict) else {}


def bill_card_id(bill: dict) -> str | None:
    card = bill_rule(bill).get("debitCard")
    if isinstance(card, dict):
        return card.get("id")
    return bill.get("card_id") or None


def rule_fields_known(rule: dict) -> bool:
    return any(k in rule for k in ("match", "minAmount", "maxAmount"))


def missing_rule_fields(rule: dict) -> list[str]:
    return [k for k in ("match", "minAmount", "maxAmount") if rule.get(k) in (None, "")]


def probe_bill_rule(crew_bin: str, bill_id: str) -> dict | None:
    """Read a bill's current match rule without changing anything.

    'crew bills list' does not include match, minAmount or maxAmount. A dry run
    of 'crew bills update --match' reports them as current_rule and sends no
    change (dry_run true, executed false). --yes is never passed here.
    """
    data = run_crew_json(crew_bin, ["bills", "update", "--bill", "id:" + bill_id, "--match", "__probe__"])
    if not isinstance(data, dict) or data.get("executed") or data.get("dry_run") is False:
        raise CrewError("rule probe did not come back as a dry run; stopping")
    rule = data.get("current_rule")
    return rule if isinstance(rule, dict) else None


# ---------------------------------------------------------------- cards

def card_virtual(card: dict) -> bool:
    return (card.get("form_factor") or "").lower() in ("virtual", "single_use")


def card_active(card: dict) -> bool:
    return (card.get("status") or "ACTIVATED").upper() == "ACTIVATED"


def card_frozen(card: dict) -> bool:
    return (card.get("frozen_status") or "").upper() == "FROZEN"


def card_label(card: dict) -> str:
    name = card.get("name") or "(unnamed card)"
    last4 = card.get("last_four")
    return f"{name} ({last4})" if last4 else name


# ---------------------------------------------------------------- transactions

def txn_date(txn: dict) -> str:
    return (txn.get("occurredAt") or txn.get("date") or "")[:10]


def txn_amount(txn: dict) -> int:
    try:
        return int(txn.get("amount") or 0)
    except (TypeError, ValueError):
        return 0


def txn_text(txn: dict) -> str:
    parts = [txn.get("title"), txn.get("matchingName"), txn.get("description"), txn.get("externalMemo")]
    return " ".join(str(p) for p in parts if p)


def txn_card_id(txn: dict) -> str | None:
    card = txn.get("debitCard")
    return card.get("id") if isinstance(card, dict) else None


def txn_bill(txn: dict) -> dict | None:
    bill = txn.get("bill")
    return bill if isinstance(bill, dict) and bill.get("id") else None


def txn_account_name(txn: dict) -> str:
    acct = txn.get("account")
    if isinstance(acct, dict):
        return acct.get("displayName") or ""
    return str(acct or "")


def is_external_debit(txn: dict) -> bool:
    """A debit that left the account to an outside merchant or biller."""
    if txn_amount(txn) >= 0:
        return False
    typ = (txn.get("type") or "").upper()
    rail = ((txn.get("transfer") or {}).get("type") or "").upper() if isinstance(txn.get("transfer"), dict) else ""
    if typ in INTERNAL_TYPES or rail in INTERNAL_TYPES:
        return False
    return (txn.get("status") or "").upper() not in ("FAILED", "DECLINED", "CANCELED", "CANCELLED", "RETURNED")


def in_window(txn: dict, since: str, until: str | None = None) -> bool:
    d = txn_date(txn)
    if not d or d < since:
        return False
    return not until or d <= until


def days_ago(days: int, today: date | None = None) -> str:
    return ((today or date.today()) - timedelta(days=days)).isoformat()


def parse_day(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(value[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def money(cents) -> str:
    if cents is None:
        return "-"
    return f"{cents / 100:,.2f}"


# ---------------------------------------------------------------- matching

_WORD = re.compile(r"[a-z0-9]+")
NOISE_WORDS = {"the", "inc", "llc", "com", "payment", "pymt", "pmt", "purchase", "pos", "debit", "card",
               "ach", "bill", "online", "web", "autopay", "recurring", "co", "corp"}


def norm_words(text: str | None) -> list[str]:
    return [w for w in _WORD.findall((text or "").lower()) if w not in NOISE_WORDS]


def phrase_in(phrase: str | None, text: str | None) -> bool:
    """True when every word of phrase appears in text (order-free), or the
    compact forms match (for example 'examplestream' vs 'Example Stream')."""
    pw = norm_words(phrase)
    if not pw:
        return False
    tw = set(norm_words(text))
    if all(w in tw for w in pw):
        return True
    # Compact comparison only across whole words, so 'example' does not match
    # inside 'counterexample'. 'examplestream' matches 'Example Stream' and
    # 'example stream' matches 'ExampleStream'.
    tw_list = norm_words(text)
    compact_p = "".join(pw)
    if len(compact_p) >= 4:
        for i in range(len(tw_list)):
            joined = ""
            for w in tw_list[i:]:
                joined += w
                if joined == compact_p:
                    return True
                if len(joined) >= len(compact_p):
                    break
    compact_t = "".join(tw_list)
    return len(pw) > 1 and len(compact_t) >= 4 and compact_t == compact_p


def name_similarity(a: str | None, b: str | None) -> float:
    wa, wb = norm_words(a), norm_words(b)
    if not wa or not wb:
        return 0.0
    if phrase_in(a, b) or phrase_in(b, a):
        return 1.0
    # Compare whole names only. Word-by-word fuzzy matching pairs unrelated
    # merchants that share similar-looking words.
    return SequenceMatcher(None, " ".join(wa), " ".join(wb)).ratio()


def _bound(value):
    """Rule bound as int cents, or None when missing, empty or not a number."""
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def amount_fits(bill: dict, cents: int, tolerance_pct: float, tolerance_abs: int) -> tuple[bool, str]:
    """Check a debit (negative cents) against the bill's rule bounds and amount.

    A rule with both min and max defines the accepted range. A rule with only
    one bound still has to be close to the bill amount, because a lone upper
    bound (for example a card limit) would otherwise accept unrelated small
    purchases from the same merchant.
    """
    paid = abs(cents)
    rule = bill_rule(bill)
    lo, hi = _bound(rule.get("minAmount")), _bound(rule.get("maxAmount"))
    if lo is not None and paid < int(lo):
        return False, "below rule min"
    if hi is not None and paid > int(hi):
        return False, "above rule max"
    if lo is not None and hi is not None:
        return True, "within rule min/max"
    bounded = lo is not None or hi is not None
    expected = bill.get("next_amount") or bill.get("amount")
    if not expected:
        return True, "bill amount unknown"
    expected = _bound(expected)
    if not expected:
        return True, "bill amount unknown"
    expected = abs(expected)
    allowed = max(round(expected * tolerance_pct / 100.0), tolerance_abs)
    if abs(paid - expected) <= allowed:
        return True, "within amount tolerance" + (" and rule bound" if bounded else "")
    return False, "outside amount tolerance"


def bill_due_dates(bill: dict) -> list[str]:
    out = []
    for k in ("overdue_date", "next_due", "last_paid", "anchor"):
        v = bill.get(k)
        if v and v[:10] not in out:
            out.append(v[:10])
    return out


def monthly_bill(bill: dict) -> bool:
    freq = (bill.get("frequency") or "MONTHLY").upper()
    try:
        interval = int(bill.get("interval") or 1)
    except (TypeError, ValueError):
        interval = 1
    return freq == "MONTHLY" and interval == 1


def date_distance(txn_day: str, bill: dict) -> int | None:
    """Smallest day distance from the transaction to a bill due date, allowing
    for monthly repeats of the due day when the known dates are far away."""
    td = parse_day(txn_day)
    if not td:
        return None
    best = None
    for d in bill_due_dates(bill):
        bd = parse_day(d)
        if not bd:
            continue
        direct = abs((td - bd).days)
        dist = direct
        if direct > 15 and monthly_bill(bill):
            # A monthly bill's next due date can be a month away from a debit
            # that pays the current occurrence, so compare the day of month.
            dist = min(direct, min(abs(td.day - bd.day), 31 - abs(td.day - bd.day)))
        best = dist if best is None else min(best, dist)
    return best


def sh_quote(value: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_:.\-]+", value or ""):
        return value
    return "'" + (value or "").replace("'", "'\\''") + "'"
