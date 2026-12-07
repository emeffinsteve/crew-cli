"""Domain helpers: money, id/name resolution, loaders, and write plans."""
from __future__ import annotations

import base64
import difflib
import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from . import queries as Q
from . import store
from .client import CrewError, EXIT_REFUSED, EXIT_USAGE, Client, run_sections

DUP_WINDOW_SECONDS = 600


# ---------------------------------------------------------------- money
def parse_money(text: str, *, allow_zero: bool = False, what: str = "amount",
                example: str = "200.00") -> int:
    raw = str(text).strip().replace(",", "").lstrip("$")
    try:
        d = Decimal(raw)
    except InvalidOperation:
        raise CrewError(f"Invalid {what}: {text!r}. Use dollars, e.g. {example}",
                        code="bad_amount", exit_code=EXIT_USAGE) from None
    if d != d.quantize(Decimal("0.01")):
        raise CrewError(f"Invalid {what}: {text!r} has more than 2 decimal places.",
                        code="bad_amount", exit_code=EXIT_USAGE, hint=f"e.g. {example}")
    cents = int((d * 100).to_integral_value())
    if cents < 0 or (cents == 0 and not allow_zero):
        raise CrewError(f"Invalid {what}: {text!r} must be {'zero or ' if allow_zero else ''}positive.",
                        code="bad_amount", exit_code=EXIT_USAGE, hint=f"e.g. {example}")
    return cents


def fmt(cents) -> str:
    if cents is None:
        return "-"
    sign = "-" if cents < 0 else ""
    c = abs(int(cents))
    return f"{sign}${c // 100:,}.{c % 100:02d}"


# ---------------------------------------------------------------- tables
def table(rows: list[list], headers: list[str]) -> str:
    rows = [[("" if c is None else str(c)) for c in r] for r in rows]
    w = [len(h) for h in headers]
    for r in rows:
        for i, c in enumerate(r):
            w[i] = max(w[i], len(c))
    line = lambda r: "  ".join(c.ljust(w[i]) for i, c in enumerate(r)).rstrip()
    return "\n".join([line(headers), line(["-" * x for x in w])] + [line(r) for r in rows])


# ---------------------------------------------------------------- ids/names
def looks_like_id(s: str) -> bool:
    s = s.strip()
    if s.startswith("id:"):
        return True
    if not re.fullmatch(r"[A-Za-z0-9+/_\-]{16,}={0,2}", s):
        return False
    try:
        pad = s + "=" * (-len(s) % 4)
        dec = base64.b64decode(pad.replace("-", "+").replace("_", "/"), validate=False)
        return b":" in dec and dec.decode("ascii", "ignore").isprintable()
    except Exception:
        return False


def clean_id(s: str) -> str:
    return s.strip()[3:] if s.strip().startswith("id:") else s.strip()


def resolve(query: str, items: list[dict], kind: str, example: str) -> dict:
    """Find one item by id or name. items: dicts with id + name (+ optional label)."""
    q = query.strip()
    cid = clean_id(q)
    for it in items:
        if it["id"] == cid:
            return it
    ql = q.casefold()
    exact = [it for it in items if (it.get("name") or "").casefold() == ql]
    pool = exact
    if not pool:
        pool = [it for it in items if ql and ql in (it.get("name") or "").casefold()]
    if len(pool) == 1:
        return pool[0]
    if len(pool) > 1:
        lines = "\n".join(f"  {it.get('label') or it['name']}  id:{it['id']}" for it in pool[:15])
        raise CrewError(
            f"{kind.capitalize()} {query!r} is ambiguous ({len(pool)} matches):\n{lines}",
            code="ambiguous", exit_code=EXIT_USAGE,
            hint=f"Pass the exact name or id, e.g. {example.replace('<X>', 'id:' + pool[0]['id'])}")
    names = [it.get("name") or "" for it in items]
    close = difflib.get_close_matches(q, names, n=5, cutoff=0.5)
    sug = f" Closest: {', '.join(repr(c) for c in close)}." if close else ""
    raise CrewError(f"No {kind} matches {query!r}.{sug}", code="not_found", exit_code=EXIT_USAGE,
                    hint=f"List them first, e.g. {example.replace('<X>', '<name-or-id>')}")


# ---------------------------------------------------------------- loaders
def today() -> str:
    return datetime.now(local_tz()).date().isoformat()


def current_user(data: dict) -> dict:
    return (data or {}).get("currentUser") or {}


def spend_account(data: dict) -> dict | None:
    return current_user(data).get("spendAccount")


def spend_reserve(data: dict) -> tuple[dict | None, dict | None]:
    """billReserve hanging off currentUser.spendAccount (web-app shape)."""
    sa = spend_account(data)
    return sa, (sa or {}).get("billReserve") if sa else None


def _pocket(s: dict, account_id=None, account_name=None, owner=None, primary=None) -> dict:
    return {
        "id": s["id"], "name": s.get("displayName") or s.get("name"),
        "type": s.get("subaccountType") or s.get("type"),
        "balance": s.get("clearedBalance"),
        "account_id": account_id or (s.get("account") or {}).get("id"),
        "account": account_name,
        "owner": owner or (s.get("owner") or {}).get("displayName"),
        "primary": bool(s.get("isPrimary") if primary is None else primary),
        "hidden": s.get("hidden"), "status": s.get("status"),
        "target": s.get("targetAmount"),
    }


def _account(a: dict, owner=None) -> dict:
    return {
        "id": a["id"], "name": a.get("displayName"), "type": a.get("type"),
        "balance": a.get("clearedBalance") if a.get("clearedBalance") is not None else a.get("overallBalance"),
        "external": a.get("isExternalAccount"),
        "owner": owner or (a.get("owner") or {}).get("displayName"),
    }


def _walk_account(a, accounts, pockets, owner=None):
    if not a or not a.get("id"):
        return
    own = owner or (a.get("owner") or {}).get("displayName")
    accounts.append(_account(a, own))
    primary = (a.get("primarySubaccount") or {}).get("id")
    for s in a.get("subaccounts") or []:
        if s and s.get("id"):
            pockets.append(_pocket(s, a["id"], a.get("displayName"),
                                   (s.get("owner") or {}).get("displayName") or own,
                                   bool(s.get("isPrimary") or s["id"] == primary)))


def _walk_all_accounts(data: dict) -> tuple[list[dict], list[dict]]:
    accounts, pockets, seen_a, seen_p = [], [], set(), set()
    cu = current_user(data)
    _walk_account(cu.get("spendAccount"), accounts, pockets)
    _walk_account(cu.get("saveAccount"), accounts, pockets)
    fam = cu.get("family") or {}
    _walk_account(fam.get("signerSpendAccount"), accounts, pockets)
    for a in fam.get("externalAccounts") or []:
        _walk_account(a, accounts, pockets)
    for par in fam.get("parents") or []:
        who = (par or {}).get("displayedFirstName") or (par or {}).get("firstName")
        _walk_account((par or {}).get("spendAccount"), accounts, pockets, who)
        _walk_account((par or {}).get("saveAccount"), accounts, pockets, who)
    for ch in fam.get("children") or []:
        who = (ch or {}).get("displayedFirstName") or (ch or {}).get("firstName") or (ch or {}).get("preferredFirstName")
        _walk_account((ch or {}).get("spendAccount"), accounts, pockets, who)
        _walk_account((ch or {}).get("saveAccount"), accounts, pockets, who)
    # de-dupe keeping first
    def uniq(items, bucket):
        out = []
        for it in items:
            if it["id"] in bucket:
                continue
            bucket.add(it["id"])
            out.append(it)
        return out
    return uniq(accounts, seen_a), uniq(pockets, seen_p)


def load_pockets(client: Client) -> tuple[list[dict], list[dict]]:
    """AllAccounts (family tree) plus AccountsTile with explicit types so BILL pockets appear."""
    data = client.graphql(Q.Q_ALL_ACCOUNTS, operation="AllAccounts")
    accounts, pockets = _walk_all_accounts(data)
    by_a = {a["id"]: a for a in accounts}
    by_p = {p["id"]: p for p in pockets}
    uid = current_user(data).get("id")
    tile_err = None
    if uid:
        try:
            tile = client.graphql(Q.Q_ACCOUNTS_TILE,
                                  {"id": uid, "types": Q.SUBACCOUNT_TYPES},
                                  operation="AccountsTile")
        except CrewError as e:
            tile, tile_err = None, e
        sa = ((tile or {}).get("user") or {}).get("spendAccount") or {}
        if sa.get("id"):
            acc2, poc2 = [], []
            _walk_account(sa, acc2, poc2)
            for a in acc2:
                by_a.setdefault(a["id"], a)
            for p_ in poc2:
                if p_["id"] in by_p:
                    cur = by_p[p_["id"]]
                    for k, v in p_.items():
                        if v is not None:
                            cur[k] = v
                else:
                    by_p[p_["id"]] = p_
    accounts, pockets = list(by_a.values()), list(by_p.values())
    if tile_err and not pockets:
        raise tile_err
    return accounts, pockets



def load_bills(client: Client, date: str | None = None) -> list[dict]:
    date = date or today()
    data = client.graphql(Q.Q_AUTOPILOT_OVERVIEW, {"date": date}, operation="AutopilotPlanOverview")
    _, br = spend_reserve(data)
    out = []
    # index payment status by bill id (current month + future)
    status_by = {}
    amt_by = {}
    payments = (br or {}).get("billPayments") or {}
    for group in (payments.get("currentMonth") or []) + (payments.get("future") or []):
        if not group:
            continue
        bid = ((group.get("bill") or {}).get("id"))
        if bid:
            status_by.setdefault(bid, group.get("status"))
            amt_by.setdefault(bid, group.get("expectedAmount"))
    for b in (br or {}).get("bills") or []:
        if not b:
            continue
        nxt = b.get("firstUpcomingPayment") or {}
        late = b.get("firstLatePayment") or {}
        last = b.get("lastPayment") or {}
        bid = b["id"]
        out.append({
            "id": bid, "name": b.get("name"), "amount": b.get("amount"),
            "status": b.get("status") or "ACTIVATED", "paused": b.get("paused"),
            "frequency": b.get("frequency"), "interval": b.get("frequencyInterval"),
            "anchor": b.get("anchorDate"), "end": b.get("endDate"),
            "reserved": b.get("reservedAmount"), "auto_adjust": b.get("autoAdjustAmount"),
            "next_due": nxt.get("expectedDate"),
            "next_amount": nxt.get("expectedAmount") or amt_by.get(bid) or b.get("amount"),
            "next_status": nxt.get("status") or status_by.get(bid),
            "next_funded": nxt.get("fundedAmount"), "next_payment_id": nxt.get("id"),
            "overdue_date": late.get("expectedDate"),
            "overdue_amount": late.get("expectedAmount"),
            "last_paid": last.get("actualDate") or last.get("expectedDate"),
            "last_paid_amount": last.get("actualAmount"),
            "rule": b.get("reassignmentRule"),
            "amount_per_year": b.get("amountPerYear"),
            "on_track": b.get("onTrackBalance"),
        })
    return out


def load_spend_account_id(client: Client) -> str:
    """The spend account id that owns bills (CreateBillInput.accountId)."""
    data = client.graphql(Q.Q_AUTOPILOT_OVERVIEW, {"date": today()}, operation="AutopilotPlanOverview")
    sa = spend_account(data)
    if not sa or not sa.get("id"):
        raise CrewError("Could not find the spend account id (needed as accountId).",
                        code="no_account", exit_code=EXIT_USAGE,
                        hint="crew pockets list   # or pass --account <id>")
    return sa["id"]


def parse_iso_date(text: str, *, what: str) -> str:
    try:
        return date.fromisoformat(str(text).strip()).isoformat()
    except ValueError:
        raise CrewError(f"Invalid {what}: {text!r}. Use YYYY-MM-DD.", code="bad_date",
                        exit_code=EXIT_USAGE, hint=f"{what} 2027-01-15") from None


def norm_name(s) -> str:
    return (s or "").replace("\u2019", "'").replace("\u2018", "'").strip().casefold()


def load_bill_details(client: Client, bill_id: str, date: str | None = None) -> dict:
    date = date or today()
    data = client.graphql(Q.Q_BILL_DETAILS, {"billId": bill_id, "date": date}, operation="BillDetailsScreen")
    bill = data.get("bill") or data.get("node")
    if not bill or not bill.get("id"):
        raise CrewError(f"Bill {bill_id!r} not found.", code="not_found", exit_code=EXIT_USAGE,
                        hint="crew bills list --json")
    nxt = bill.get("firstUpcomingPayment") or {}
    late = bill.get("firstLatePayment") or {}
    return {
        "id": bill["id"], "name": bill.get("name"), "amount": bill.get("amount"),
        "status": bill.get("status"), "paused": bill.get("paused"),
        "frequency": bill.get("frequency"), "interval": bill.get("frequencyInterval"),
        "anchor": bill.get("anchorDate"), "end": bill.get("endDate"),
        "reserved": bill.get("reservedAmount"), "auto_adjust": bill.get("autoAdjustAmount"),
        "next_due": nxt.get("expectedDate"), "overdue_date": late.get("expectedDate"),
        "rule": bill.get("reassignmentRule"), "days_overdue": bill.get("daysOverdue"),
        "raw": bill,
    }


def per_contribution(monthly, frequency, interval=1, reported=None):
    """Cents per occurrence. Prefer the API's perOccurrenceAmount; otherwise derive.
    Weekly derivation matches the web UI: monthly * 84 * interval / 365.25.
    Example: $123.00/month weekly is $28.29 per contribution.
    """
    if reported is not None:
        return int(reported), False
    if monthly is None or not frequency:
        return None, False
    iv = interval or 1
    f = str(frequency).upper()
    if f == "WEEKLY":
        return int(round(monthly * 84 * iv / 365.25)), True
    if f == "DAILY":
        return int(round(monthly * 12 * iv / 365.25)), True
    if f == "MONTHLY":
        return int(monthly * iv), True
    if f == "BIMONTHLY":
        return int(round(monthly / 2 * iv)), True
    return None, True


def load_allocations(client: Client, date: str | None = None) -> list[dict]:
    date = date or today()
    data = client.graphql(Q.Q_POCKET_PLAN, {"date": date}, operation="PocketPlanScreen")
    _, br = spend_reserve(data)
    out = []
    for a in (br or {}).get("allocations") or []:
        if not a:
            continue
        pocket = a.get("targetSubaccount") or {}
        acct = a.get("targetAccount") or {}
        per, derived = per_contribution(a.get("monthlyTargetAmount"), a.get("frequency"),
                                        a.get("frequencyInterval") or 1, a.get("perOccurrenceAmount"))
        nxt = a.get("firstUpcomingPayment") or {}
        name = pocket.get("displayName") or a.get("nickname") or "(unnamed)"
        out.append({
            "id": a["id"], "name": name, "nickname": a.get("nickname"),
            "monthly": a.get("monthlyTargetAmount"),
            "per_contribution": per, "per_contribution_derived": derived,
            "frequency": a.get("frequency"), "interval": a.get("frequencyInterval") or 1,
            "anchor": a.get("anchorDate"), "end": a.get("endDate"),
            "do_not_exceed": a.get("doNotExceedTarget"),
            "pocket_id": pocket.get("id"), "pocket": pocket.get("displayName"),
            "account_id": acct.get("id"), "account": acct.get("displayName"),
            "next_due": nxt.get("expectedDate"),
            "raw": a,
        })
    return out


def load_allocation_details(client: Client, allocation_id: str) -> dict:
    data = client.graphql(Q.Q_EXISTING_ALLOCATION, {"allocationId": allocation_id},
                          operation="ExistingPocketAllocation")
    a = data.get("allocation") or data.get("node")
    if not a or not a.get("id"):
        raise CrewError(f"Allocation {allocation_id!r} not found.", code="not_found", exit_code=EXIT_USAGE,
                        hint="crew plan list")
    return a


def merge_allocation(current: dict, *, monthly=None, frequency=None, interval=None,
                     anchor=None, end=None, do_not_exceed=None, nickname=None) -> dict:
    """Build the full UpdateAllocationInput the web app sends (all fields, not a patch)."""
    cur = current or {}
    inp = {
        "allocationId": cur.get("id") or cur.get("allocationId"),
        "anchorDate": cur.get("anchorDate"),
        "endDate": cur.get("endDate"),
        "frequency": cur.get("frequency"),
        "frequencyInterval": cur.get("frequencyInterval") or 1,
        "monthlyTargetAmount": cur.get("monthlyTargetAmount"),
        "doNotExceedTarget": cur.get("doNotExceedTarget"),
        "nickname": cur.get("nickname"),
    }
    if monthly is not None:
        inp["monthlyTargetAmount"] = monthly
    if frequency is not None:
        inp["frequency"] = frequency
    if interval is not None:
        inp["frequencyInterval"] = interval
    if anchor is not None:
        inp["anchorDate"] = anchor
    if end is not None:
        inp["endDate"] = end  # empty string or "" means clear? pass through; None keeps current
    if do_not_exceed is not None:
        inp["doNotExceedTarget"] = do_not_exceed
    if nickname is not None:
        inp["nickname"] = nickname
    return inp


def load_catalog(client: Client) -> tuple[list[dict], dict]:
    """Every pocket/account that can be named in a transfer. Returns (entries, section_errors)."""
    entries: dict[str, dict] = {}

    def add(id_, name, kind, balance, account=None, owner=None, extra=None):
        if not id_ or id_ in entries:
            return
        e = {"id": id_, "name": name, "kind": kind, "balance": balance,
             "account": account, "owner": owner}
        e["label"] = f"{name} ({kind}{', ' + account if account and kind == 'pocket' else ''})"
        if extra:
            e.update(extra)
        entries[id_] = e

    accounts, pockets = load_pockets(client)  # core: auth/graphql errors propagate
    for a in accounts:
        add(a["id"], a["name"], "account", a["balance"], owner=a.get("owner"))
    for p in pockets:
        add(p["id"], p["name"], "pocket", p["balance"], p.get("account"), p.get("owner"),
            extra={"type": p["type"], "primary": p["primary"]})

    results, errors = run_sections(client, [("family", Q.Q_TRANSFER_SCREEN, {})])

    def walk_account(a, owner=None):
        if not a:
            return
        own = owner or (a.get("owner") or {}).get("displayName")
        bal = a.get("clearedBalance") if a.get("clearedBalance") is not None else a.get("overallBalance")
        add(a.get("id"), a.get("displayName"), "account", bal, owner=own)
        for s in a.get("subaccounts") or []:
            if s:
                add(s.get("id"), s.get("displayName"), "pocket", s.get("clearedBalance"),
                    a.get("displayName"), (s.get("owner") or {}).get("displayName") or own)

    cu = (results.get("family") or {}).get("currentUser") or {}
    fam = cu.get("family") or {}
    walk_account(fam.get("signerSpendAccount"))
    for a in fam.get("externalAccounts") or []:
        walk_account(a)
    for c in fam.get("children") or []:
        walk_account((c or {}).get("spendAccount"),
                     (c or {}).get("displayedFirstName") or (c or {}).get("firstName"))
    return list(entries.values()), errors


# ---------------------------------------------------------------- since
def parse_since(text: str, tz=None) -> datetime:
    t = text.strip().lower()
    m = re.fullmatch(r"(\d+)([dwm])", t)
    now = datetime.now(tz or timezone.utc)
    if m:
        n, u = int(m.group(1)), m.group(2)
        days = n * {"d": 1, "w": 7, "m": 30}[u]
        d = (now - timedelta(days=days)).date()
    else:
        try:
            d = date.fromisoformat(text.strip())
        except ValueError:
            raise CrewError(f"Invalid --since {text!r}. Use YYYY-MM-DD or 30d / 12w / 3m.",
                            code="bad_since", exit_code=EXIT_USAGE,
                            hint="crew transactions list --since 2026-09-01   |   --since 90d") from None
    return datetime(d.year, d.month, d.day, tzinfo=tz or timezone.utc)


def local_tz():
    """Zone for --since day boundaries.

    CREW_TZ overrides. Otherwise the system local zone. UTC when that
    cannot be determined, or when CREW_TZ names an unknown zone.
    """
    import os
    from zoneinfo import ZoneInfo

    override = (os.environ.get("CREW_TZ") or "").strip()
    if override:
        try:
            return ZoneInfo(override)
        except Exception:
            return timezone.utc
    return _system_local_tz()


def _system_local_tz():
    from zoneinfo import ZoneInfo

    try:
        current = datetime.now().astimezone().tzinfo
    except Exception:
        current = None
    key = getattr(current, "key", None) if current is not None else None
    if not key:
        key = _zoneinfo_key_from_localtime()
    if key:
        try:
            return ZoneInfo(key)
        except Exception:
            pass
    if current is not None:
        return current
    return timezone.utc


def _zoneinfo_key_from_localtime() -> str | None:
    import os
    try:
        resolved = os.path.realpath("/etc/localtime")
    except Exception:
        return None
    marker = os.sep + "zoneinfo" + os.sep
    if marker not in resolved:
        return None
    name = resolved.split(marker, 1)[1]
    return name or None


def iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- write plans
def op_plan(name: str, query: str, variables: dict, summary: str, **extra) -> dict:
    p = {"operation": name, "summary": summary, "variables": variables, "query": query}
    p.update(extra)
    return p


def transfer_plan(frm: dict, to: dict, cents: int, memo: str | None) -> dict:
    inp = {"accountFromId": frm["id"], "accountToId": to["id"], "amount": cents}
    if memo:
        inp["memo"] = memo
    return op_plan(
        "InitiateTransferRuth", Q.M_TRANSFER, {"input": inp},
        f"move {fmt(cents)} from {frm.get('name') or frm['id']} to {to.get('name') or to['id']}")


def dup_transfer(from_id: str, to_id: str, cents: int, now: float | None = None):
    now = now or time.time()
    for t in reversed(store.load_transfers()):
        if (t.get("from_id") == from_id and t.get("to_id") == to_id and t.get("cents") == cents
                and now - t.get("ts", 0) < DUP_WINDOW_SECONDS
                and t.get("status") in ("attempted", "ok")):
            return t
    return None


def execute_transfer(client: Client, plan: dict, *, force: bool) -> dict:
    inp = plan["variables"]["input"]
    dup = dup_transfer(inp["accountFromId"], inp["accountToId"], inp["amount"])
    if dup and not force:
        age = int(time.time() - dup["ts"])
        raise CrewError(
            f"Refusing: an identical transfer ({plan['summary']}) was already "
            f"{'sent' if dup.get('status') == 'ok' else 'attempted (outcome unknown)'} {age}s ago "
            f"and Crew has no idempotency key.",
            code="duplicate_transfer", exit_code=EXIT_REFUSED,
            hint="Verify first: crew transactions list --limit 10   "
                 "then, if you really want another: re-run the same command with --force --yes")
    ts = time.time()
    store.record_transfer({"ts": ts, "from_id": inp["accountFromId"], "to_id": inp["accountToId"],
                           "cents": inp["amount"], "status": "attempted"})
    try:
        data = client.graphql(plan["query"], plan["variables"], operation=plan["operation"])
    except CrewError as e:
        if e.code == "graphql_error":
            store.update_transfer(ts, status="failed")  # definitive rejection
        raise
    result = ((data.get("initiateTransfer") or {}).get("result")) or {}
    store.update_transfer(ts, status="ok", transfer_id=result.get("id"))
    return result


def merge_rule(current: dict | None, *, match=None, min_c=None, max_c=None,
               hint="crew bills update --bill 'Internet Co' --max-amount 80.00") -> dict:
    cur = current or {}
    rule = {}
    for k_api, k_cur in (("match", "match"), ("minAmount", "minAmount"), ("maxAmount", "maxAmount"),
                         ("transactionType", "transactionType")):
        if cur.get(k_cur) is not None:
            rule[k_api] = cur[k_cur]
    dc = (cur.get("debitCard") or {}).get("id")
    if dc:
        rule["debitCardId"] = dc
    if match is not None:
        rule["match"] = match
    if min_c is not None:
        rule["minAmount"] = min_c
    if max_c is not None:
        rule["maxAmount"] = max_c
    if rule.get("minAmount") is not None and rule.get("maxAmount") is not None \
            and rule["minAmount"] > rule["maxAmount"]:
        raise CrewError(
            f"Match range is inverted: min {fmt(rule['minAmount'])} > max {fmt(rule['maxAmount'])}.",
            code="bad_range", exit_code=EXIT_USAGE, hint=hint)
    return rule


# ---------------------------------------------------------------- cards
INACTIVE_CARD_STATUSES = {"DEACTIVATED", "DEACTIVATING", "CANCELED", "CANCELLED"}


def card_row(c: dict) -> dict:
    """One card in the CLI's own shape (snake_case, lowercase enums)."""
    sub = c.get("subaccount") or {}
    acct = c.get("account") or {}
    bills = [{"id": b.get("id"), "name": b.get("name")} for b in (c.get("bills") or []) if b]
    return {
        "id": c["id"],
        "name": c.get("name"),
        "last_four": c.get("lastFour"),
        "status": c.get("status"),
        "frozen_status": c.get("frozenStatus"),
        "type": (c.get("type") or "").lower() or None,
        "form_factor": (c.get("formFactor") or "").lower() or None,
        "pocket": sub.get("displayName") or sub.get("name"),
        "pocket_id": sub.get("id"),
        "owner": (c.get("user") or {}).get("firstName"),
        "owner_id": (c.get("user") or {}).get("id"),
        "account_id": acct.get("id"),
        "account": acct.get("displayName"),
        "account_mask": acct.get("mask"),
        "monthly_limit": c.get("monthlyLimit"),
        "cancel_after": c.get("cancelAfter"),
        "expires": c.get("expirationDate"),
        "note": c.get("note"),
        "bills": bills,
    }


def load_cards(client: Client) -> list[dict]:
    """Every card on the account (debit, credit, virtual, physical), de-duplicated by id."""
    data = client.graphql(Q.Q_CARDS, operation="CardsList")
    cu = data.get("currentUser") or {}
    seen: dict[str, dict] = {}
    for key in ("debitCards", "virtualDebitCards", "activePhysicalDebitCard", "activePhysicalCreditCard"):
        val = cu.get(key)
        for c in (val if isinstance(val, list) else [val]):
            if c and c.get("id") and c["id"] not in seen:
                seen[c["id"]] = card_row(c)
    return list(seen.values())


def card_label(c: dict) -> str:
    return f"{c.get('name') or c.get('form_factor') or 'card'} \u2022\u2022{c.get('last_four')}"


def card_is_inactive(c: dict) -> bool:
    return (c.get("status") or "").upper() in INACTIVE_CARD_STATUSES


def resolve_card(ref: str, cards: list[dict]) -> dict:
    """Find one card by id, last four digits, or name, across every status.

    Never guesses: more than one match is an error that lists the candidates, so a
    deactivated card can never silently resolve to a different, active one.
    """
    q = (ref or "").strip()
    if not q:
        raise CrewError("Card must not be empty.", code="bad_card", exit_code=EXIT_USAGE,
                        hint="crew cards list")
    cid = clean_id(q)
    for c in cards:
        if c["id"] == cid:
            return c
    digits = q.lstrip("*\u2022.# ").strip()
    if re.fullmatch(r"\d{4}", digits):
        hits = [c for c in cards if c.get("last_four") == digits]
        if len(hits) == 1:
            return hits[0]
        if hits:
            _ambiguous_card(ref, hits)
        # no card ends in these digits: fall through, a card could be named "2024"
    ql = q.casefold()
    exact = [c for c in cards if (c.get("name") or "").casefold() == ql]
    hits = exact or [c for c in cards if ql in (c.get("name") or "").casefold()]
    if len(hits) == 1:
        return hits[0]
    if hits:
        _ambiguous_card(ref, hits)
    names = [c.get("name") or "" for c in cards if c.get("name")]
    close = difflib.get_close_matches(q, names, n=5, cutoff=0.5)
    sug = f" Closest: {', '.join(repr(x) for x in close)}." if close else ""
    if re.fullmatch(r"\d{4}", digits):
        sug = f" No card ends in {digits}." + sug
    raise CrewError(f"No card matches {ref!r}.{sug}", code="not_found", exit_code=EXIT_USAGE,
                    hint="crew cards list --all   # then pass the last 4 digits, the name, or id:<id>")


def _ambiguous_card(ref, hits):
    lines = "\n".join(f"  {card_label(c)} [{c.get('status')}]  id:{c['id']}" for c in hits[:15])
    raise CrewError(f"Card {ref!r} is ambiguous ({len(hits)} matches):\n{lines}",
                    code="ambiguous", exit_code=EXIT_USAGE,
                    hint=f"Pass the last 4 digits or id:<id>, e.g. id:{hits[0]['id']}")
