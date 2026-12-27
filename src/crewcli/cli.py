"""crew: unofficial, agent-friendly CLI for a Crew (trycrew.com) account."""
from __future__ import annotations

import argparse
from datetime import date
import getpass
import hashlib
import json
import re
import sys
import time

from . import __version__, client as C, ops, store
from . import queries as Q
from .client import AuthRequired, Client, CrewError, run_sections
from .ops import fmt, table

# ------------------------------------------------------------------ parser
class P(argparse.ArgumentParser):
    def __init__(self, *a, example: str | None = None, **k):
        self.example = example
        super().__init__(*a, **k)

    def error(self, message):
        sys.stderr.write(f"Error: {message}\n")
        if self.example:
            sys.stderr.write(f"  Example: {self.example}\n")
        sys.stderr.write(f"  Help:    {self.prog} --help\n")
        sys.exit(C.EXIT_USAGE)


def common_parent() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--json", action="store_true", dest="json", help="machine-readable JSON output")
    p.add_argument("--verbose", action="store_true", help="log request summaries to stderr (never tokens)")
    return p


def write_parent() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(add_help=False)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--yes", action="store_true",
                   help="execute for real (default is a dry run that sends nothing)")
    g.add_argument("--dry-run", action="store_true", help="explicit dry run (this is the default)")
    return p


def emit(args, data, text: str) -> None:
    if args.json:
        print(json.dumps(data, indent=2, default=str))
    else:
        print(text)


# ------------------------------------------------------------------ auth
def _digits_phone(raw: str) -> str:
    s = raw.strip()
    digits = re.sub(r"\D", "", s)
    if s.startswith("+"):
        if len(digits) == 11 and digits.startswith("1"):
            return digits[1:]
        raise CrewError(f"Unsupported phone {raw!r}: only US/Canada +1 numbers are supported.",
                        code="bad_phone", exit_code=C.EXIT_USAGE,
                        hint="crew auth sms-send --phone +15551234567")
    if len(digits) == 10:
        return digits
    if len(digits) == 11 and digits.startswith("1"):
        return digits[1:]
    raise CrewError(f"Invalid phone {raw!r}: expected E.164 like +15551234567.",
                    code="bad_phone", exit_code=C.EXIT_USAGE,
                    hint="crew auth sms-send --phone +15551234567")


def _code(raw: str, example: str) -> str:
    c = re.sub(r"[\s-]", "", raw or "")
    if not re.fullmatch(r"[A-Za-z0-9]{4,10}", c):
        raise CrewError(f"Invalid code {raw!r}.", code="bad_code", exit_code=C.EXIT_USAGE, hint=example)
    return c


def _next_step() -> tuple[str, str]:
    s, p = store.load_session(), store.load_pending()
    stage = p.get("stage")
    if s and s.get("complete") and s.get("usable", True):
        return "logged_in", "crew auth status --check"
    if stage == "sms_sent":
        return "sms_sent", "crew auth sms-verify --code <sms-code>"
    if stage == "sms_verified":
        return "sms_verified", "crew auth email-send"
    if stage == "email_sent":
        return "email_sent", "crew auth email-verify --code <email-code>"
    return "logged_out", "crew login"


def auth_sms_send(args):
    raw = args.phone or store.config_value("phone", "CREW_PHONE")
    if not raw:
        raise CrewError("No phone given.", code="missing_phone", exit_code=C.EXIT_USAGE,
                        hint="crew auth sms-send --phone +15551234567")
    digits = _digits_phone(raw)
    data, _ = Client().auth_post("send_sms_otp", {"phone": digits}, use_token=False)
    pid = data.get("phone_id")
    if not pid:
        raise CrewError("Crew did not return a phone_id.", code="bad_response")
    store.save_pending({"stage": "sms_sent", "phone_id": pid, "phone_last4": digits[-4:]})
    out = {"ok": True, "stage": "sms_sent", "phone": f"***-***-{digits[-4:]}",
           "next": "crew auth sms-verify --code <sms-code>"}
    emit(args, out, f"SMS code requested for ***-***-{digits[-4:]}\nnext: {out['next']}")


def auth_sms_verify(args):
    p = store.load_pending()
    code = _code(args.code, "crew auth sms-verify --code 123456")
    if p.get("stage") in ("sms_verified", "email_sent"):
        nxt = "crew auth email-send" if p["stage"] == "sms_verified" else "crew auth email-verify --code <email-code>"
        emit(args, {"ok": True, "noop": True, "stage": p["stage"], "next": nxt},
             f"SMS already verified (no-op).\nnext: {nxt}")
        return
    if p.get("stage") != "sms_sent" or not p.get("phone_id"):
        raise CrewError("No SMS code is pending.", code="no_pending", exit_code=C.EXIT_USAGE,
                        hint="crew auth sms-send --phone +15551234567")
    data, resp = Client().auth_post("auth_sms_otp", {"otp": code, "phone_id": p["phone_id"]}, use_token=False)
    token = C.strip_bearer(resp.headers.get("authorization", ""))
    if not token:
        raise CrewError("Crew accepted the SMS code but returned no token.", code="bad_response")
    single = data.get("isSingleFactor") is True
    email = data.get("email") or ""
    store.save_session(token, complete=single, stage="complete" if single else "sms-verified")
    if single:
        store.delete(store.PENDING)
        out = {"ok": True, "stage": "complete", "next": "crew auth status --check"}
        emit(args, out, "Logged in (SMS only).\nnext: crew auth status --check")
        return
    store.save_pending({"stage": "sms_verified", "email_hint": email})
    out = {"ok": True, "stage": "sms_verified", "email_hint": email, "next": "crew auth email-send"}
    emit(args, out, f"SMS verified. Account email hint: {email or '(none)'}\nnext: crew auth email-send"
                    + ("" if email and "*" not in email else " --email <account-email>"))


def auth_email_send(args):
    p = store.load_pending()
    if p.get("stage") not in ("sms_verified", "email_sent"):
        raise CrewError("SMS login step is not finished.", code="no_pending", exit_code=C.EXIT_USAGE,
                        hint="crew auth status   # tells you the next step")
    hint = p.get("email_hint") or ""
    email = args.email or store.config_value("email", "CREW_EMAIL") or (hint if hint and "*" not in hint else None)
    if not email:
        raise CrewError(f"Crew only gave a masked email ({hint or 'none'}); pass the full address.",
                        code="missing_email", exit_code=C.EXIT_USAGE,
                        hint="crew auth email-send --email you@example.com")
    data, _ = Client().auth_post("send_email_otp", {"email": email}, use_token=True)
    eid = data.get("email_id")
    if not eid:
        raise CrewError("Crew did not return an email_id.", code="bad_response")
    p.update({"stage": "email_sent", "email_id": eid})
    store.save_pending(p)
    out = {"ok": True, "stage": "email_sent", "next": "crew auth email-verify --code <email-code>"}
    emit(args, out, "Email code requested.\nnext: crew auth email-verify --code <email-code>")


def auth_email_verify(args):
    p = store.load_pending()
    code = _code(args.code, "crew auth email-verify --code 654321")
    if p.get("stage") != "email_sent" or not p.get("email_id"):
        s = store.load_session()
        if s and s.get("complete") and s.get("usable", True) and not p:
            emit(args, {"ok": True, "noop": True, "stage": "complete"}, "Already logged in (no-op).")
            return
        raise CrewError("No email code is pending.", code="no_pending", exit_code=C.EXIT_USAGE,
                        hint="crew auth email-send")
    _, resp = Client().auth_post("auth_email_otp", {"otp": code, "email_id": p["email_id"]}, use_token=True)
    token = C.strip_bearer(resp.headers.get("authorization", ""))
    if not token:
        raise CrewError("Crew accepted the email code but returned no session token.", code="bad_response")
    store.save_session(token, complete=True, stage="complete")
    store.delete(store.PENDING)
    emit(args, {"ok": True, "stage": "complete", "next": "crew auth status --check"},
         "Logged in.\nnext: crew auth status --check   (or: crew pockets list)")


def auth_status(args):
    s = store.load_session()
    p = store.load_pending()
    stage, nxt = _next_step()
    out = {"stage": stage, "next": nxt, "home": str(store.home()),
           "session": None, "pending_stage": p.get("stage")}
    if s:
        out["session"] = {
            "complete": bool(s.get("complete")), "usable": s.get("usable", True),
            "source": s.get("source"), "age_seconds": int(time.time() - s.get("updated_at", 0)),
            "token_fingerprint": hashlib.sha256(s["token"].encode()).hexdigest()[:8]}
    if args.check:
        try:
            Client().graphql(Q.Q_CURRENT_USER, operation="CurrentUser")
            out["verified"] = True
        except AuthRequired as e:
            out["verified"] = False
            out["verify_error"] = e.message
        except CrewError as e:
            out["verified"] = None
            out["verify_error"] = e.message
    lines = [f"stage: {stage}", f"home: {out['home']}"]
    if s:
        ss = out["session"]
        lines.append(f"session: complete={ss['complete']} usable={ss['usable']} source={ss['source']} "
                     f"age={ss['age_seconds']}s fingerprint={ss['token_fingerprint']}")
    else:
        lines.append("session: none")
    if "verified" in out:
        lines.append(f"verified live: {out['verified']}" + (f" ({out['verify_error']})" if out.get("verify_error") else ""))
    lines.append(f"next: {nxt}")
    emit(args, out, "\n".join(lines))


def auth_logout(args):
    a = store.delete(store.SESSION)
    b = store.delete(store.PENDING)
    emit(args, {"ok": True, "removed_session": a, "removed_pending": b,
                "note": "local only; the Crew session was not revoked upstream"},
         "Removed local Crew session/pending state (not revoked upstream).")


LOGIN_EXAMPLE = (
    "crew login --phone +15551234567 --sms-code 123456 "
    "--email you@example.com --email-code 654321"
)


def _tty() -> bool:
    try:
        return bool(sys.stdin.isatty())
    except Exception:
        return False


def _prompt(value: str | None, label: str, *, secret: bool = False) -> str | None:
    if value:
        return value
    if not _tty():
        return None
    try:
        entered = getpass.getpass(label) if secret else input(label)
    except EOFError:
        return None
    entered = (entered or "").strip()
    return entered or None


def auth_login(args):
    """SMS, then email, in one command.

    On a TTY, missing values are prompted. Otherwise every value has to be a
    flag. A run stops at the first missing code and leaves the earlier step
    saved, so the next invocation continues instead of sending another code.
    """
    session = store.load_session()
    pending = store.load_pending()
    if session and session.get("complete") and session.get("usable", True) and not pending.get("stage"):
        emit(args, {"ok": True, "noop": True, "stage": "complete", "next": "crew pockets list"},
             "Already logged in (no-op).\nnext: crew pockets list")
        return

    stage = pending.get("stage")
    if stage not in ("sms_sent", "sms_verified", "email_sent"):
        phone = _prompt(args.phone or store.config_value("phone", "CREW_PHONE"), "Phone (+1): ")
        if not phone:
            raise CrewError("No phone given.", code="missing_phone", exit_code=C.EXIT_USAGE,
                            hint=LOGIN_EXAMPLE)
        digits = _digits_phone(phone)
        data, _ = Client().auth_post("send_sms_otp", {"phone": digits}, use_token=False)
        pid = data.get("phone_id")
        if not pid:
            raise CrewError("Crew did not return a phone_id.", code="bad_response")
        store.save_pending({"stage": "sms_sent", "phone_id": pid, "phone_last4": digits[-4:]})
        stage = "sms_sent"
        pending = store.load_pending()

    if stage == "sms_sent":
        code = _prompt(args.sms_code, "SMS code: ", secret=True)
        if not code:
            last4 = pending.get("phone_last4") or "????"
            raise CrewError(
                f"SMS code requested for ***-***-{last4}.",
                code="need_sms_code", exit_code=C.EXIT_USAGE,
                hint="crew login --sms-code <sms-code>")
        code = _code(code, "crew login --sms-code 123456")
        data, resp = Client().auth_post(
            "auth_sms_otp", {"otp": code, "phone_id": pending["phone_id"]}, use_token=False)
        token = C.strip_bearer(resp.headers.get("authorization", ""))
        if not token:
            raise CrewError("Crew accepted the SMS code but returned no token.", code="bad_response")
        single = data.get("isSingleFactor") is True
        email_hint = data.get("email") or ""
        store.save_session(token, complete=single, stage="complete" if single else "sms-verified")
        if single:
            store.delete(store.PENDING)
            emit(args, {"ok": True, "stage": "complete", "next": "crew pockets list"},
                 "Logged in (SMS only).\nnext: crew pockets list")
            return
        store.save_pending({"stage": "sms_verified", "email_hint": email_hint})
        stage = "sms_verified"
        pending = store.load_pending()

    if stage == "sms_verified":
        hint_email = pending.get("email_hint") or ""
        supplied = args.email or store.config_value("email", "CREW_EMAIL")
        if not supplied and hint_email and "*" not in hint_email:
            supplied = hint_email
        email = _prompt(supplied, f"Email ({hint_email or 'account email'}): ")
        if not email:
            shown = hint_email or "a masked address"
            raise CrewError(
                f"Crew has {shown}. Pass the full address to continue.",
                code="missing_email", exit_code=C.EXIT_USAGE,
                hint="crew login --email you@example.com --email-code <email-code>")
        data, _ = Client().auth_post("send_email_otp", {"email": email}, use_token=True)
        eid = data.get("email_id")
        if not eid:
            raise CrewError("Crew did not return an email_id.", code="bad_response")
        pending = dict(pending)
        pending.update({"stage": "email_sent", "email_id": eid})
        store.save_pending(pending)
        stage = "email_sent"

    if stage == "email_sent":
        pending = store.load_pending()
        code = _prompt(args.email_code, "Email code: ", secret=True)
        if not code:
            raise CrewError(
                "Email code requested.",
                code="need_email_code", exit_code=C.EXIT_USAGE,
                hint="crew login --email-code <email-code>")
        code = _code(code, "crew login --email-code 654321")
        _, resp = Client().auth_post(
            "auth_email_otp", {"otp": code, "email_id": pending["email_id"]}, use_token=True)
        token = C.strip_bearer(resp.headers.get("authorization", ""))
        if not token:
            raise CrewError("Crew accepted the email code but returned no session token.", code="bad_response")
        store.save_session(token, complete=True, stage="complete")
        store.delete(store.PENDING)
        emit(args, {"ok": True, "stage": "complete", "next": "crew pockets list"},
             "Logged in.\nnext: crew pockets list")
        return

    raise CrewError(f"Login is in an unexpected state ({stage}).", code="bad_stage",
                    hint="crew auth status")


def auth_token_import(args):
    if args.file:
        with open(args.file) as f:
            raw = f.read()
    elif args.stdin:
        raw = sys.stdin.read()
    else:
        raise CrewError("Give the token via stdin or file (never on the command line).",
                        code="missing_token", exit_code=C.EXIT_USAGE,
                        hint="pbpaste | crew auth token-import --stdin")
    tok = C.strip_bearer(raw.strip().splitlines()[0] if raw.strip() else "")
    if not tok or re.search(r"\s", tok):
        raise CrewError("That does not look like a bearer token.", code="bad_token",
                        exit_code=C.EXIT_USAGE, hint="pbpaste | crew auth token-import --stdin")
    store.save_session(tok, complete=True, stage="complete", source="import")
    store.delete(store.PENDING)
    emit(args, {"ok": True, "stage": "complete", "next": "crew auth status --check"},
         "Token imported.\nnext: crew auth status --check")


# ------------------------------------------------------------------ reads
def pockets_list(args):
    accounts, pockets = ops.load_pockets(Client())
    want = {t.strip().upper() for t in args.type.split(",")} if args.type else None
    shown, hidden_bills = [], 0
    for p in pockets:
        if want is not None:
            if p["type"] not in want:
                continue
        elif not args.all and p["type"] == "BILL":
            hidden_bills += 1
            continue
        if args.name and args.name.casefold() not in (p["name"] or "").casefold():
            continue
        shown.append(p)
    out = {"accounts": accounts, "pockets": shown, "hidden_bill_pockets": hidden_bills}
    rows = [[p["name"], p["type"], fmt(p["balance"]), p["account"], p["id"]] for p in shown]
    text = "\n".join(f"account: {a['name']} [{a['type']}] cleared {fmt(a['balance'])}  id:{a['id']}"
                     for a in accounts)
    text += "\n\n" + table(rows, ["POCKET", "TYPE", "BALANCE", "ACCOUNT", "ID"])
    if hidden_bills:
        text += f"\n\n({hidden_bills} BILL pockets hidden; use --all or --type BILL)"
    emit(args, out, text)


def bills_list(args):
    bills = ops.load_bills(Client())
    today = time.strftime("%Y-%m-%d")
    res = []
    for b in bills:
        if not args.all and (b["status"] or "ACTIVATED") != "ACTIVATED":
            continue
        if args.name and args.name.casefold() not in (b["name"] or "").casefold():
            continue
        if args.overdue and not b["overdue_date"]:
            continue
        if args.due_within is not None:
            d = b["overdue_date"] or b["next_due"]
            if not d or d > time.strftime("%Y-%m-%d", time.localtime(time.time() + args.due_within * 86400)):
                continue
        res.append(b)
    res.sort(key=lambda b: (b["overdue_date"] or b["next_due"] or "9999", b["name"] or ""))
    rows = []
    for b in res:
        st = b["next_status"] or "-"
        if b["overdue_date"]:
            st = f"OVERDUE since {b['overdue_date']}"
        rows.append([b["name"], fmt(b["amount"]), b["next_due"] or "-", fmt(b["next_amount"]),
                     st, fmt(b["reserved"]), b["id"]])
    text = table(rows, ["BILL", "AMOUNT", "NEXT DUE", "NEXT AMT", "STATUS", "RESERVED", "ID"])
    text += f"\n\n{len(res)} bills (as of {today})"
    emit(args, {"as_of": today, "count": len(res), "bills": res}, text)


def _spend_reserve(data):
    return ops.spend_reserve(data)


def _funding_and_checking(br, accounts, pockets):
    funding = ((br.get("settings") or {}).get("funding") or {}).get("subaccount") if br else None
    if not funding or funding.get("clearedBalance") is None:
        for p in pockets or []:
            if p and "autopilot funding" in (p.get("name") or "").casefold():
                funding = {"id": p["id"], "displayName": p["name"], "clearedBalance": p.get("balance")}
                break
    checking = None
    for p in pockets or []:
        if p.get("primary") and (p.get("type") or "").upper() in ("SPENDING", "SPEND", ""):
            checking = {"id": p["id"], "displayName": p["name"], "clearedBalance": p.get("balance")}
            if (p.get("name") or "").casefold() == "checking":
                break
    if checking is None:
        for a in accounts or []:
            if (a.get("type") or "").upper() in ("SPEND", "SPENDING", "CHECKING"):
                checking = {"clearedBalance": a.get("balance"), "displayName": a.get("name")}
                break
    return funding, checking or {}


def autopilot_status(args):
    date = ops.today()
    sections = [
        ("core", Q.Q_RESERVE_OVERVIEW, {}),
        ("projection", Q.Q_AUTOPILOT_PROJECTION, {}),
        ("overview", Q.Q_AUTOPILOT_OVERVIEW, {"date": date}),
        ("pockets", Q.Q_ALL_ACCOUNTS, {}),
    ]
    res, errs = run_sections(Client(), sections)
    _, br = _spend_reserve(res.get("core"))
    if not br:
        _, br = _spend_reserve(res.get("overview"))
    if not br:
        raise CrewError("No Autopilot bill reserve found on this login "
                        f"(section errors: {errs or 'none'}).", code="no_reserve",
                        hint="crew pockets list   # confirm the account is visible")
    # overlay overview fields (funding subaccount has clearedBalance there)
    _, br_ov = _spend_reserve(res.get("overview"))
    if br_ov:
        if not ((br.get("settings") or {}).get("funding") or {}).get("subaccount"):
            br.setdefault("settings", {}).setdefault("funding", {})["subaccount"] = (
                ((br_ov.get("settings") or {}).get("funding") or {}).get("subaccount"))
        elif ((br.get("settings") or {}).get("funding") or {}).get("subaccount") and \
                ((br_ov.get("settings") or {}).get("funding") or {}).get("subaccount"):
            src = ((br_ov.get("settings") or {}).get("funding") or {})["subaccount"]
            dst = ((br.get("settings") or {}).get("funding") or {})["subaccount"]
            if dst.get("clearedBalance") is None and src.get("clearedBalance") is not None:
                dst["clearedBalance"] = src["clearedBalance"]
            if not dst.get("displayName"):
                dst["displayName"] = src.get("displayName")
        for k in ("estimatedNextFundingAmount", "nextFundingDate"):
            if br.get(k) is None and br_ov.get(k) is not None:
                br[k] = br_ov[k]
    _, brp = _spend_reserve(res.get("projection"))
    proj = (brp or {}).get("autopilotReserveProjection")
    accounts, pockets = ops._walk_all_accounts(res.get("pockets") or {})
    sa = ops.spend_account(res.get("pockets") or {}) or {}
    br_all = sa.get("billReserve") or {}
    if br.get("topUpLimit") is None and br_all.get("topUpLimit") is not None:
        br["topUpLimit"] = br_all["topUpLimit"]
    funding, checking = _funding_and_checking(br, accounts, pockets)
    staging = br.get("stagingSubaccount") or {}
    nsf_date = br.get("projectedNsfDate")
    nsf_remainder = br.get("projectedNsfRemainder")
    if nsf_remainder is None and proj and proj.get("firstNegative"):
        bal = (proj["firstNegative"] or {}).get("balance")
        if bal is not None:
            nsf_remainder = abs(bal) if bal < 0 else bal
    reasons = []
    if nsf_date:
        reasons.append(f"projected shortfall on {nsf_date} of {fmt(nsf_remainder)}")
    if proj and proj.get("firstNegative"):
        fn = proj["firstNegative"]
        reasons.append(f"reserve projected negative on {fn['date']} ({fmt(fn['balance'])})")
    if funding and (funding.get("clearedBalance") or 0) < 0:
        reasons.append(f"{funding.get('displayName') or 'Autopilot Funding'} pocket is negative ({fmt(funding['clearedBalance'])})")
    if checking and (checking.get("clearedBalance") or 0) < 0:
        reasons.append(f"{checking.get('displayName') or 'Checking'} pocket is negative ({fmt(checking['clearedBalance'])})")
    out = {
        "banner_not_enough_for_bills": bool(reasons), "banner_reasons": reasons,
        "banner_note": "derived heuristic; Crew's exact banner rule is not exposed in the API",
        "reserve": {"enabled": br.get("enabled"), "recalculating": br.get("recalculating"),
                    "total_reserved": br.get("totalReservedAmount"),
                    "staging_pocket_balance": staging.get("clearedBalance"),
                    "daily_bill_cost": br.get("dailyBillCost"),
                    "cushion_balance": br.get("cushionBalance"),
                    "cushion_days_covered": br.get("cushionDaysCovered"),
                    "top_up_limit": br.get("topUpLimit")},
        "funding": {"pocket": (funding or {}).get("displayName"), "balance": (funding or {}).get("clearedBalance"),
                    "next_funding_date": br.get("nextFundingDate"),
                    "estimated_next_funding": br.get("estimatedNextFundingAmount"),
                    "previous_funding_date": br.get("previousFundingDate")},
        "checking": {"balance": checking.get("clearedBalance"), "name": checking.get("displayName")},
        "shortfall": {"projected_nsf_date": nsf_date,
                      "projected_nsf_remainder": nsf_remainder,
                      "projected_nsf_payment": br.get("projectedNsfPayment")},
        "projection": None, "plans": None, "section_errors": errs,
    }
    if proj:
        rows = (proj.get("rows") or [])[: args.rows]
        out["projection"] = {k: proj.get(k) for k in ("asOfDate", "throughDate", "openingBalance",
                                                      "maximumBalance", "firstNegative", "lowPoint")}
        out["projection"]["rows"] = rows
    if args.plans:
        _, brl = _spend_reserve(res.get("overview"))
        out["plans"] = {"income_plan": (brl or {}).get("activeFundingPlans") or (brl or {}).get("fundingPlans"),
                        "pocket_plan": (brl or {}).get("allocations")}
    L = [("BANNER: NOT ENOUGH FOR YOUR BILLS (derived)" if reasons else "banner: none (derived)")]
    L += [f"  - {r}" for r in reasons]
    L += [f"reserve: total {fmt(br.get('totalReservedAmount'))}  (staging pocket {fmt(staging.get('clearedBalance'))})  "
          f"enabled={br.get('enabled')}",
          f"funding: {(funding or {}).get('displayName') or '?'} {fmt((funding or {}).get('clearedBalance'))}; "
          f"next {br.get('nextFundingDate') or '-'} est {fmt(br.get('estimatedNextFundingAmount'))}",
          f"checking: {fmt(checking.get('clearedBalance'))}",
          f"shortfall: nsf date {nsf_date or '-'}  remainder {fmt(nsf_remainder)}  "
          f"top-up limit {fmt(br.get('topUpLimit'))}"]
    if proj:
        lp = proj.get("lowPoint") or {}
        L.append(f"projection {proj.get('asOfDate')}..{proj.get('throughDate') or ''}: opening {fmt(proj.get('openingBalance'))} "
                 f"max {fmt(proj.get('maximumBalance'))} low {fmt(lp.get('balance'))} on {lp.get('date')}")
        for r in out["projection"]["rows"]:
            L.append(f"  {r['date']}  {fmt(r['amount']):>12}  -> {fmt(r['balance']):>12}  "
                     + ", ".join(e["name"] for e in r.get("events") or []))
    if args.plans and out["plans"]:
        L.append("income plan:")
        for f in out["plans"]["income_plan"] or []:
            L.append(f"  {f.get('name')} {f.get('type')} {fmt(f.get('amount'))} {f.get('frequency')}")
        L.append("pocket plan:")
        for a in out["plans"]["pocket_plan"] or []:
            L.append(f"  {a.get('nickname') or a.get('name') or a.get('id')}: monthly {fmt(a.get('monthlyTargetAmount'))}")
    if errs:
        L.append("unverified sections that errored: " + "; ".join(f"{k}: {v}" for k, v in errs.items()))
    emit(args, out, "\n".join(L))


def transactions_list(args):
    client = Client()
    tz = ops.local_tz()
    since_dt = ops.parse_since(args.since, tz)
    filt = {"occurredAt": {"gte": ops.iso_utc(since_dt)}}
    pocket = None
    if args.pocket:
        if ops.looks_like_id(args.pocket):
            filt["subaccountId"] = ops.clean_id(args.pocket)
        else:
            _, pockets = ops.load_pockets(client)
            pocket = ops.resolve(args.pocket, pockets, "pocket", "crew transactions list --pocket <X>")
            filt["subaccountId"] = pocket["id"]
    if args.limit < 1:
        raise CrewError("--limit must be >= 1", code="bad_limit", exit_code=C.EXIT_USAGE,
                        hint="crew transactions list --limit 25")
    accounts, _ = ops.load_pockets(client)
    spend = next((a for a in accounts if (a.get("type") or "").upper() in ("SPEND", "SPENDING")), None)
    if spend is None and accounts:
        spend = accounts[0]
    if not spend:
        raise CrewError("No spend account found.", code="no_account",
                        hint="crew pockets list")
    rows, cursor = [], None
    while len(rows) < args.limit:
        size = min(100, args.limit - len(rows))
        variables = {"accountId": spend["id"], "pageSize": size, "cursor": cursor,
                     "searchFilters": filt, "sort": {"field": "OCCURRED_AT", "direction": "DESC"}}
        data = client.graphql(Q.Q_ACTIVITY_LIST, variables, operation="ActivityList")
        conn = ((data.get("account") or data.get("node") or {}).get("cashTransactions")) or {}
        rows += [e["node"] for e in conn.get("edges") or [] if e and e.get("node")]
        pi = conn.get("pageInfo") or {}
        if not pi.get("hasNextPage") or not pi.get("endCursor"):
            break
        cursor = pi["endCursor"]
    rows = rows[: args.limit]
    out = {"since": ops.iso_utc(since_dt), "count": len(rows), "transactions": rows,
           "account_id": spend["id"]}
    trs = [[(r.get("occurredAt") or "")[:10], fmt(r.get("amount")), (r.get("title") or "")[:34],
            (r.get("subaccount") or {}).get("displayName") or "-",
            (r.get("bill") or {}).get("name") or "-", r.get("status"),
            _receipt_label(r) if "receiptImageUrl" in r else "?", r.get("id")] for r in rows]
    text = table(trs, ["DATE", "AMOUNT", "TITLE", "POCKET", "BILL", "STATUS", "RECEIPT", "ID"])
    text += f"\n\n{len(rows)} shown since {args.since}"
    emit(args, out, text)


def _receipt_label(txn: dict) -> str:
    if not txn.get("receiptImageUrl"):
        return "-"
    kind = (txn.get("receiptFileType") or "").upper()
    return f"yes ({kind.lower()})" if kind else "yes"


def _receipt_state(txn: dict) -> dict:
    pa = txn.get("permittedActions") or {}
    return {
        "transaction_id": txn.get("id"),
        "date": (txn.get("occurredAt") or "")[:10],
        "title": txn.get("title"),
        "amount": txn.get("amount"),
        "status": txn.get("status"),
        "pocket": (txn.get("subaccount") or {}).get("displayName"),
        "account": (txn.get("account") or {}).get("displayName"),
        "has_receipt": bool(txn.get("receiptImageUrl")),
        "receipt_file_type": txn.get("receiptFileType"),
        "receipt_url": txn.get("receiptImageUrl"),
        "can_upload_receipt": pa.get("cashTransactionUploadReceipt"),
        "can_delete_receipt": pa.get("cashTransactionDeleteReceipt"),
    }


def _receipt_lines(st: dict) -> list[str]:
    return [f"transaction: {st['transaction_id']}",
            f"{st['date']}  {fmt(st['amount'])}  {st['title'] or '-'}  "
            f"pocket {st['pocket'] or '-'}  {st['status'] or '-'}",
            f"receipt: {_receipt_label({'receiptImageUrl': st['receipt_url'], 'receiptFileType': st['receipt_file_type']})}"]


def transactions_show(args):
    """Show one transaction and whether it has a receipt (read-only)."""
    txn = _txn_state(Client(), ops.clean_id(args.transaction))
    st = _receipt_state(txn)
    lines = _receipt_lines(st)
    if st["receipt_url"]:
        lines.append(f"receipt url: {st['receipt_url']}")
    lines.append(f"can upload receipt: {st['can_upload_receipt']}   can delete receipt: {st['can_delete_receipt']}")
    emit(args, {"transaction": txn, "receipt": st}, "\n".join(lines))


# Receipt file rules copied from the Crew web app's receipt picker (reverse-engineered,
# undocumented): it accepts image/jpeg, image/png and application/pdf, and refuses a PDF
# over 10 MB. The type is detected from the file's bytes, not its extension.
RECEIPT_TYPES = {"image/jpeg": "JPEG", "image/png": "PNG", "application/pdf": "PDF"}
RECEIPT_PDF_MAX_BYTES = 10_000_000


def _sniff_receipt(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:1024].lstrip().startswith(b"%PDF-"):
        return "application/pdf"
    return None


RECEIPT_IMAGE_MAX_BYTES = 25_000_000


def _load_receipt_file(path: str) -> dict:
    import os
    if not os.path.isfile(path):
        raise CrewError(f"Receipt file not found: {path}", code="file_not_found", exit_code=C.EXIT_USAGE,
                        hint="Pass a JPEG, PNG or PDF file path.")
    try:
        size = os.path.getsize(path)
        if size == 0:
            raise CrewError(f"Receipt file is empty: {path}", code="empty_file", exit_code=C.EXIT_USAGE)
        with open(path, "rb") as f:
            head = f.read(1024)
            ctype = _sniff_receipt(head)
            if ctype is None:
                extra = ""
                if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
                    extra = " It is a WebP image."
                elif head[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftyphevc"):
                    extra = " It is a HEIC image."
                raise CrewError("Crew receipts must be JPEG, PNG or PDF." + extra,
                                code="unsupported_file_type", exit_code=C.EXIT_USAGE,
                                hint="Convert the file to JPEG, PNG or PDF and try again.")
            if ctype == "application/pdf" and size > RECEIPT_PDF_MAX_BYTES:
                raise CrewError(f"PDF receipts can be up to 10 MB (this one is {size / 1e6:.1f} MB).",
                                code="file_too_large", exit_code=C.EXIT_USAGE)
            if ctype != "application/pdf" and size > RECEIPT_IMAGE_MAX_BYTES:
                raise CrewError(f"Image receipts can be up to 25 MB (this one is {size / 1e6:.1f} MB).",
                                code="file_too_large", exit_code=C.EXIT_USAGE)
            rest = f.read()
        data = head + rest
    except OSError as e:
        raise CrewError(f"Could not read receipt file {path}: {e}",
                        code="file_read_error", exit_code=C.EXIT_USAGE) from None
    return {"path": path, "filename": os.path.basename(path), "content_type": ctype,
            "kind": RECEIPT_TYPES[ctype], "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(), "data": data}


def _txn_account_guard(txn: dict) -> None:
    """Receipts are only managed on the spend (checking) account this CLI works with."""
    acct = txn.get("account") or {}
    kind = (acct.get("type") or "").upper()
    if kind not in ("SPEND", "SPENDING"):
        raise CrewError(
            f"Transaction is on account {acct.get('displayName') or '?'} ({kind or 'unknown'}), "
            "not the spend account.",
            code="wrong_account", exit_code=C.EXIT_REFUSED,
            hint="crew transactions list   # pick a transaction on the spend account")


def transactions_upload_receipt(args):
    """Attach a receipt file to a transaction (uploadCashTransactionReceipt; reverse-engineered,
    undocumented web-app mutation). Dry run unless --yes."""
    client = Client()
    txn_id = ops.clean_id(args.transaction)
    f = _load_receipt_file(args.file)
    txn = _txn_state(client, txn_id)
    _txn_account_guard(txn)
    st = _receipt_state(txn)
    file_info = {k: f[k] for k in ("path", "filename", "content_type", "kind", "bytes", "sha256")}
    if st["has_receipt"] and not args.replace:
        raise CrewError(f"Transaction already has a receipt ({st['receipt_file_type'] or 'unknown type'}).",
                        code="receipt_exists", exit_code=C.EXIT_REFUSED,
                        hint="Pass --replace to overwrite it, or remove it first: "
                             "crew transactions delete-receipt <txn-id> --yes")
    if st["can_upload_receipt"] is not True:
        raise CrewError("Crew does not allow attaching a receipt to this transaction.",
                        code="not_permitted", exit_code=C.EXIT_REFUSED,
                        hint="crew transactions show <txn-id>")
    plan = ops.op_plan("UploadCashTransactionReceipt", Q.M_UPLOAD_RECEIPT,
                       {"input": {"cashTransactionId": txn_id, "receiptImage": "<file: " + f["filename"] + ">"}},
                       f"attach receipt {f['filename']} ({f['kind']}, {f['bytes']} bytes) to "
                       f"{st['date']} {st['title']} {fmt(st['amount'])}")
    plan["transport"] = "multipart/form-data (file part named input.receiptImage)"
    plan["provenance"] = "reverse-engineered, undocumented web-app mutation"
    note = {"transaction": st, "file": file_info}
    if st["has_receipt"]:
        note["warning"] = "--replace given: this overwrites the existing receipt"
    if not args.yes:
        return show_plan(args, plan, note)
    data = client.graphql_upload(
        Q.M_UPLOAD_RECEIPT, {"input": {"cashTransactionId": txn_id}},
        file_path="input.receiptImage", filename=f["filename"], content_type=f["content_type"],
        data=f["data"], operation="UploadCashTransactionReceipt")
    res = (data.get("uploadCashTransactionReceipt") or {}).get("result") or {}
    after = _receipt_state(_txn_state(client, txn_id))
    replaced_unchanged = st["has_receipt"] and st["receipt_url"] and after["receipt_url"] == st["receipt_url"]
    if res.get("id") != txn_id or not res.get("receiptImageUrl") or not after["has_receipt"] or replaced_unchanged:
        raise CrewError("Crew did not confirm the receipt on the transaction. Check "
                        "`crew transactions show <txn-id>` before retrying.",
                        code="no_result", exit_code=1, hint=f"crew transactions show {txn_id}")
    lines = [f"attached receipt {f['filename']} ({f['kind']}) to {st['date']} {st['title']} {fmt(st['amount'])}"]
    lines += _receipt_lines(after)[2:]
    emit(args, {"ok": True, "executed": True, "result": res, "file": file_info, "receipt": after}, "\n".join(lines))


def transactions_delete_receipt(args):
    """Remove the receipt from a transaction (deleteCashTransactionReceipt; reverse-engineered,
    undocumented web-app mutation). Dry run unless --yes."""
    client = Client()
    txn_id = ops.clean_id(args.transaction)
    txn = _txn_state(client, txn_id)
    _txn_account_guard(txn)
    st = _receipt_state(txn)
    if not st["has_receipt"]:
        return emit(args, {"ok": True, "noop": True, "reason": "transaction has no receipt", "receipt": st},
                    f"{st['date']} {st['title']} {fmt(st['amount'])} has no receipt (no-op).")
    if st["can_delete_receipt"] is not True:
        raise CrewError("Crew does not allow deleting the receipt on this transaction.",
                        code="not_permitted", exit_code=C.EXIT_REFUSED,
                        hint="crew transactions show <txn-id>")
    plan = ops.op_plan("DeleteCashTransactionReceipt", Q.M_DELETE_RECEIPT,
                       {"input": {"cashTransactionId": txn_id}},
                       f"remove receipt from {st['date']} {st['title']} {fmt(st['amount'])}")
    plan["provenance"] = "reverse-engineered, undocumented web-app mutation"
    if not args.yes:
        return show_plan(args, plan, {"transaction": st})
    data = client.graphql(plan["query"], plan["variables"], operation=plan["operation"])
    res = (data.get("deleteCashTransactionReceipt") or {}).get("result") or {}
    after = _receipt_state(_txn_state(client, txn_id))
    if res.get("id") != txn_id or after["has_receipt"]:
        raise CrewError("Crew did not confirm the receipt was removed. Check "
                        "`crew transactions show <txn-id>` before retrying.",
                        code="no_result", exit_code=1, hint=f"crew transactions show {txn_id}")
    emit(args, {"ok": True, "executed": True, "result": res, "receipt": after},
         f"removed receipt from {st['date']} {st['title']} {fmt(st['amount'])}\nreceipt: -")


def transfers_destinations(args):
    entries, errs = ops.load_catalog(Client())
    if args.name:
        entries = [e for e in entries if args.name.casefold() in (e["name"] or "").casefold()]
    rows = [[e["name"], e["kind"], fmt(e["balance"]), e.get("account") or "-", e.get("owner") or "-", e["id"]]
            for e in entries]
    text = table(rows, ["NAME", "KIND", "BALANCE", "ACCOUNT", "OWNER", "ID"])
    if errs:
        text += "\n\nunverified sections that errored: " + "; ".join(f"{k}: {v}" for k, v in errs.items())
    emit(args, {"destinations": entries, "section_errors": errs}, text)


# ------------------------------------------------------------------ writes
def show_plan(args, plan: dict, extra: dict | None = None) -> None:
    out = {"dry_run": True, "executed": False, **plan, **(extra or {})}
    t = ["DRY RUN: nothing was sent. Re-run with --yes to execute.",
         f"operation: {plan['operation']}", f"summary: {plan['summary']}"]
    for k, v in (extra or {}).items():
        t.append(f"{k}: {v}")
    t += ["variables:", json.dumps(plan["variables"], indent=2), "query:", plan["query"]]
    emit(args, out, "\n".join(t))


def _resolve_bill(client, ref):
    if ops.looks_like_id(ref):
        return {"id": ops.clean_id(ref), "name": None}, None
    bills = ops.load_bills(client)
    return ops.resolve(ref, bills, "bill", "crew bills list --name <X>"), bills


def _txn_state(client, txn_id):
    data = client.graphql(Q.Q_ACTIVITY_DETAIL, {"activityId": txn_id}, operation="ActivityDetail")
    node = data.get("cashTransaction") or data.get("node")
    if not node:
        raise CrewError(f"Transaction {txn_id!r} not found.", code="not_found", exit_code=C.EXIT_USAGE,
                        hint="crew transactions list --limit 20   # copy an ID")
    return node


def bills_pay_extra(args):
    client = Client()
    bill, _ = _resolve_bill(client, args.bill)
    txn = ops.clean_id(args.transaction)
    plan = ops.op_plan("CreateUnscheduledBillPayment", Q.M_PAY_EXTRA,
                       {"input": {"billId": bill["id"], "cashTransactionId": txn}, "date": ops.today()},
                       f"attach transaction {txn[:12]}... as an EXTRA payment to bill {bill.get('name') or bill['id']} "
                       "(does not consume a scheduled occurrence)")
    if not args.yes:
        return show_plan(args, plan)
    if not args.skip_check:
        st = _txn_state(client, txn)
        cur = st.get("bill")
        if cur and cur.get("id") == bill["id"]:
            return emit(args, {"ok": True, "noop": True, "reason": "already assigned to this bill", "bill": cur},
                        f"Already assigned to {cur.get('name')} (no-op).")
        if cur:
            raise CrewError(f"Transaction is already assigned to bill {cur.get('name')!r}.",
                            code="already_assigned", exit_code=C.EXIT_REFUSED,
                            hint=f"crew bills unassign --transaction {txn} --yes   (then re-run pay-extra)")
    data = client.graphql(plan["query"], plan["variables"], operation=plan["operation"])
    res = (data.get("createUnscheduledBillPayment") or {}).get("result") or {}
    emit(args, {"ok": True, "executed": True, "result": res},
         f"attached as extra payment to {(res.get('bill') or {}).get('name') or bill.get('name')}: "
         f"payment_id={res.get('id')} status={res.get('status')} actual={fmt(res.get('actualAmount'))}")



def bills_pay_occurrence(args):
    client = Client()
    bill, _ = _resolve_bill(client, args.bill)
    txn = ops.clean_id(args.transaction)
    date = _ymd(args.date, "--date", "crew bills pay-occurrence --bill 'Electric Co' --transaction <txn-id> --date 2026-12-15")
    plan = ops.op_plan(
        "AssignTransactionToBillPaymentByDate", Q.M_PAY_OCCURRENCE,
        {"input": {"billId": bill["id"], "cashTransactionId": txn, "expectedDate": date},
         "date": ops.today()},
        f"assign transaction {txn[:12]}... to {bill.get('name') or bill['id']} occurrence on {date}")
    if not args.yes:
        return show_plan(args, plan)
    if not args.skip_check:
        st = _txn_state(client, txn)
        cur = st.get("bill")
        if cur and cur.get("id") == bill["id"]:
            return emit(args, {"ok": True, "noop": True, "reason": "already assigned to this bill", "bill": cur},
                        f"Already assigned to {cur.get('name')} (no-op).")
        if cur:
            raise CrewError(f"Transaction is already assigned to bill {cur.get('name')!r}.",
                            code="already_assigned", exit_code=C.EXIT_REFUSED,
                            hint=f"crew bills unassign --transaction {txn} --yes   (then re-run pay-occurrence)")
    data = client.graphql(plan["query"], plan["variables"], operation=plan["operation"])
    res = (data.get("assignTransactionToBillPaymentByDate") or {}).get("result") or {}
    emit(args, {"ok": True, "executed": True, "result": res},
         f"assigned to occurrence {date} on {(res.get('bill') or {}).get('name') or bill.get('name')}: "
         f"payment_id={res.get('id')} status={res.get('status')}")


def bills_unassign(args):
    client = Client()
    txn = ops.clean_id(args.transaction)
    plan = ops.op_plan("UnassignTransactionFromBill", Q.M_UNASSIGN, {"input": {"cashTransactionId": txn}},
                       f"detach transaction {txn[:12]}... from its bill")
    if not args.yes:
        return show_plan(args, plan)
    if not args.skip_check:
        st = _txn_state(client, txn)
        if not st.get("bill"):
            return emit(args, {"ok": True, "noop": True, "reason": "not assigned to any bill"},
                        "Transaction is not assigned to a bill (no-op).")
    data = client.graphql(plan["query"], plan["variables"], operation=plan["operation"])
    res = (data.get("unassignTransactionFromBill") or {}).get("result") or {}
    emit(args, {"ok": True, "executed": True, "result": res}, f"detached: transaction {res.get('id')}")


def bills_update(args):
    client = Client()
    fields = {}
    if args.amount is not None:
        fields["amount"] = ops.parse_money(args.amount, what="--amount", example="123.45")
    if args.name_new:
        fields["name"] = args.name_new
    if args.anchor_date:
        fields["anchorDate"] = args.anchor_date
    if args.end_date:
        fields["endDate"] = args.end_date
    if args.frequency:
        fields["frequency"] = args.frequency.upper()
    if args.interval is not None:
        fields["frequencyInterval"] = args.interval
    if args.auto_adjust is not None:
        fields["autoAdjustAmount"] = args.auto_adjust
    rule_given = any(x is not None for x in (args.match, args.min_amount, args.max_amount))
    min_c = ops.parse_money(args.min_amount, allow_zero=True, what="--min-amount", example="26.00") \
        if args.min_amount is not None else None
    max_c = ops.parse_money(args.max_amount, what="--max-amount", example="80.00") \
        if args.max_amount is not None else None
    if not fields and not rule_given:
        raise CrewError("Nothing to change.", code="no_changes", exit_code=C.EXIT_USAGE,
                        hint="crew bills update --bill Electric Co --amount 123.45")
    bill, bills = (None, None)
    if ops.looks_like_id(args.bill):
        bill = {"id": ops.clean_id(args.bill), "name": None}
    else:
        bills = ops.load_bills(client)
        bill = ops.resolve(args.bill, bills, "bill", "crew bills list --name <X>")
    note = {}
    if rule_given:
        current = None
        try:
            details = ops.load_bill_details(client, bill["id"])
            current = details
            bill["name"] = bill.get("name") or details.get("name")
        except CrewError as e:
            if args.yes:
                raise CrewError("Could not read the bill's current match rule to merge.",
                                code="not_found", hint="crew bills list --json") from e
            note["warning"] = (f"current match rule not fetched ({e.message}); the rule's other fields "
                               "are merged from Crew's current values at --yes time")
        fields["reassignmentRule"] = ops.merge_rule((current or {}).get("rule"),
                                                    match=args.match, min_c=min_c, max_c=max_c)
        if current and current.get("rule"):
            note["current_rule"] = {k: current["rule"].get(k) for k in ("match", "minAmount", "maxAmount")}
    inp = {"billId": bill["id"], **fields}
    plan = ops.op_plan("UpdateBill", Q.M_UPDATE_BILL, {"input": inp},
                       f"update bill {bill.get('name') or bill['id']}: " + ", ".join(sorted(fields)))
    if not args.yes:
        return show_plan(args, plan, note)
    data = client.graphql(plan["query"], plan["variables"], operation=plan["operation"])
    res = (data.get("updateBill") or {}).get("result") or {}
    emit(args, {"ok": True, "executed": True, "result": res},
         f"updated bill {res.get('name')}: amount {fmt(res.get('amount'))} rule {res.get('reassignmentRule')}")


def bills_create(args):
    """Create a bill (createBill). Dry run unless --yes; refuses a duplicate exact name."""
    client = Client()
    name = (args.name or "").strip()
    if not name:
        raise CrewError("--name must not be empty.", code="bad_name", exit_code=C.EXIT_USAGE,
                        hint="crew bills create --name 'Streaming Plus' --amount 15.99 --anchor-date 2027-01-15")
    cents = ops.parse_money(args.amount, what="--amount", example="123.45")
    anchor = ops.parse_iso_date(args.anchor_date, what="--anchor-date")
    int_max = 2**31 - 1
    interval = args.interval
    if interval < 1 or interval > int_max:
        raise CrewError("--interval must be between 1 and 2147483647.", code="bad_interval", exit_code=C.EXIT_USAGE,
                        hint="crew bills create ... --frequency monthly --interval 12   # yearly")
    min_c = ops.parse_money(args.min_amount, allow_zero=True, what="--min-amount", example="26.00") \
        if args.min_amount is not None else None
    max_c = ops.parse_money(args.max_amount, what="--max-amount", example="80.00") \
        if args.max_amount is not None else None
    for what, val in (("--amount", cents), ("--min-amount", min_c), ("--max-amount", max_c)):
        if val is not None and val > int_max:
            raise CrewError(f"{what} is too large (Crew stores cents as a 32-bit integer).",
                            code="bad_amount", exit_code=C.EXIT_USAGE, hint="e.g. 123.45")
    if args.match is not None and not args.match.strip():
        raise CrewError("--match must not be blank.", code="bad_match", exit_code=C.EXIT_USAGE,
                        hint="crew bills create ... --match 'gym annual'")
    rule = ops.merge_rule(None, match=args.match.strip() if args.match is not None else None,
                          min_c=min_c, max_c=max_c,
                          hint="crew bills create ... --min-amount 90 --max-amount 110")
    inp = {
        "accountId": ops.clean_id(args.account) if args.account else ops.load_spend_account_id(client),
        "name": name,
        "amount": cents,
        "anchorDate": anchor,
        "frequency": args.frequency.upper(),
        "frequencyInterval": interval,
        "reassignmentRule": rule,
    }
    if args.end_date:
        inp["endDate"] = ops.parse_iso_date(args.end_date, what="--end-date")
        if inp["endDate"] < anchor:
            raise CrewError("--end-date is before --anchor-date.", code="bad_date", exit_code=C.EXIT_USAGE,
                            hint="crew bills create ... --anchor-date 2027-01-15 --end-date 2028-01-15")
    if args.auto_adjust is not None:
        inp["autoAdjustAmount"] = args.auto_adjust
    note = {}
    dupes = []
    if args.account:
        note["duplicate_check"] = "skipped: --account names another account, and bills are listed for your spend account only"
    else:
        dupes = [b for b in ops.load_bills(client) if ops.norm_name(b.get("name")) == ops.norm_name(name)]
    if dupes:
        if not args.allow_duplicate:
            raise CrewError(f"A bill named {name!r} already exists ({len(dupes)} exact-name match).",
                            code="duplicate", exit_code=C.EXIT_REFUSED,
                            hint="crew bills update --bill <name>   # or add --allow-duplicate")
        note["warning"] = "a bill with this exact name already exists; --allow-duplicate was given"
    if not rule:
        note["match_rule"] = "none: no match text or range is set (add one later with crew bills update)"
    plan = ops.op_plan("CreateBill", Q.M_CREATE_BILL, {"input": inp},
                       f"create bill {name}: {fmt(cents)} {args.frequency.lower()} x{interval}, first due {anchor}")
    if not args.yes:
        return show_plan(args, plan, note)
    data = client.graphql(plan["query"], plan["variables"], operation=plan["operation"])
    res = (data.get("createBill") or {}).get("result") or {}
    if not res.get("id"):
        raise CrewError("Crew returned no bill for createBill. Check `crew bills list` before retrying.",
                        code="no_result", exit_code=1, hint="crew bills list --name <X>")
    emit(args, {"ok": True, "executed": True, "result": res},
         f"created bill {res.get('name')} (id {res.get('id')}): amount {fmt(res.get('amount'))} "
         f"{res.get('frequency')} x{res.get('frequencyInterval')} first due {res.get('anchorDate')} "
         f"rule {res.get('reassignmentRule')}")


def bills_delete(args):
    """Delete (archive) a bill. Exact name or id only; never a substring match."""
    client = Client()
    if ops.looks_like_id(args.bill):
        bill = {"id": ops.clean_id(args.bill), "name": None}
        reserved = None
    else:
        def norm(s):
            return (s or "").replace("\u2019", "'").replace("\u2018", "'").strip().casefold()
        bills = ops.load_bills(client)
        hits = [b for b in bills if norm(b.get("name")) == norm(args.bill)]
        if len(hits) != 1:
            raise CrewError(f"Bill {args.bill!r}: {len(hits)} exact-name matches (need exactly 1).",
                            code="not_found" if not hits else "ambiguous", exit_code=C.EXIT_USAGE,
                            hint="crew bills list --name <X>   # copy the exact name or id")
        bill = hits[0]
        reserved = (bill.get("reservedAmount") if "reservedAmount" in bill else bill.get("reserved"))
    plan = ops.op_plan("ArchiveBill", Q.M_DELETE_BILL, {"input": {"billId": bill["id"]}},
                       f"delete bill {bill.get('name') or bill['id']}")
    note = {"bill": bill.get("name"), "reserved_before": reserved,
            "undo": "undeleteBill exists in Crew's API; not wired into this CLI"}
    if not args.yes:
        return show_plan(args, plan, note)
    data = client.graphql(plan["query"], plan["variables"], operation=plan["operation"])
    res = (data.get("deleteBill") or {}).get("result") or {}
    emit(args, {"ok": True, "executed": True, "deleted": bill.get("name"), "result": res},
         f"deleted bill {bill.get('name') or res.get('id')} (id {res.get('id')})")


def _resolve_dest(client, ref, cache: dict):
    if ops.looks_like_id(ref):
        return {"id": ops.clean_id(ref), "name": None}
    if "entries" not in cache:
        cache["entries"], cache["errors"] = ops.load_catalog(client)
    return ops.resolve(ref, cache["entries"], "pocket/account", "crew transfers destinations --name <X>")


def _do_transfer(args, frm, to, cents, extra=None):
    client = Client()
    plan = ops.transfer_plan(frm, to, cents, args.memo)
    dup = ops.dup_transfer(frm["id"], to["id"], cents)
    note = dict(extra or {})
    if dup:
        note["duplicate_guard"] = (f"WOULD REFUSE: identical transfer {int(time.time() - dup['ts'])}s ago "
                                   f"(status {dup.get('status')}); needs --force")
    if not args.yes:
        return show_plan(args, plan, note)
    res = ops.execute_transfer(client, plan, force=args.force)
    emit(args, {"ok": True, "executed": True, "result": res},
         f"transfer {res.get('id')}: {fmt(res.get('amount'))} status={res.get('status')} "
         f"{(res.get('subaccountFrom') or res.get('accountFrom') or {}).get('displayName')} -> "
         f"{(res.get('subaccountTo') or res.get('accountTo') or {}).get('displayName')}")


def transfers_create(args):
    cents = ops.parse_money(args.amount, what="--amount", example="200.00")
    client, cache = Client(), {}
    frm = _resolve_dest(client, args.from_, cache)
    to = _resolve_dest(client, args.to, cache)
    if frm["id"] == to["id"]:
        raise CrewError("--from and --to are the same.", code="same_endpoint", exit_code=C.EXIT_USAGE,
                        hint="crew transfers create --from Checking --to Groceries --amount 200.00")
    _do_transfer(args, frm, to, cents)


def pockets_set(args):
    target = ops.parse_money(args.to, allow_zero=True, what="--to", example="200.00")
    client, cache = Client(), {}
    cache["entries"], cache["errors"] = ops.load_catalog(client)
    pocket = ops.resolve(args.pocket, cache["entries"], "pocket", "crew pockets list --name <X>")
    src = ops.resolve(args.from_, cache["entries"], "source pocket/account", "crew transfers destinations --name <X>")
    if pocket["id"] == src["id"]:
        raise CrewError("--from must differ from --pocket.", code="same_endpoint", exit_code=C.EXIT_USAGE,
                        hint="crew pockets set --pocket Groceries --to 200 --from Checking")
    cur = pocket.get("balance")
    if cur is None:
        raise CrewError(f"No balance known for {pocket['name']!r}.", code="no_balance")
    delta = target - cur
    extra = {"pocket": pocket["name"], "current": fmt(cur), "target": fmt(target), "delta": fmt(delta),
             "source": src["name"], "source_balance_before": fmt(src.get("balance"))}
    if delta == 0:
        return emit(args, {"ok": True, "noop": True, "reason": "already at target", **extra},
                    f"{pocket['name']} is already at {fmt(target)} (no-op).")
    if delta > 0:
        frm, to, amt = src, pocket, delta
        if src.get("balance") is not None and src["balance"] < amt:
            extra["warning"] = f"source {src['name']} holds {fmt(src['balance'])}, less than {fmt(amt)}"
    else:
        frm, to, amt = pocket, src, -delta
    _do_transfer(args, frm, to, amt, extra)


# ----------------------------------------------
def _ymd(raw: str, what: str, example: str) -> str:
    try:
        date.fromisoformat(raw.strip())
    except ValueError:
        raise CrewError(f"Invalid {what} {raw!r}: use YYYY-MM-DD.",
                        code="bad_date", exit_code=C.EXIT_USAGE, hint=example) from None
    return raw.strip()


def _freq(raw: str | None) -> str | None:
    if raw is None:
        return None
    return raw.upper()


def plan_list(args):
    rows = ops.load_allocations(Client())
    if args.pocket:
        q = args.pocket.casefold()
        rows = [a for a in rows if q in (a.get("name") or "").casefold()
                or q in (a.get("pocket") or "").casefold()
                or q in (a.get("nickname") or "").casefold()]
    table_rows = []
    for a in rows:
        per = fmt(a["per_contribution"]) if a.get("per_contribution") is not None else "-"
        if a.get("per_contribution_derived") and a.get("per_contribution") is not None:
            per += " (derived)"
        freq = a.get("frequency") or "-"
        if a.get("interval") and a["interval"] != 1:
            freq = f"{freq} /{a['interval']}"
        table_rows.append([
            a.get("pocket") or a.get("name"), fmt(a.get("monthly")), freq, per,
            "yes" if a.get("do_not_exceed") else "no",
            a.get("anchor") or "-", a.get("next_due") or "-", a["id"],
        ])
    text = table(table_rows, ["POCKET", "MONTHLY", "FREQUENCY", "PER CONTRIBUTION",
                              "CAP", "ANCHOR", "NEXT", "ID"])
    text += f"\n\n{len(rows)} pocket-plan allocations"
    emit(args, {"count": len(rows), "allocations": rows, "as_of": ops.today()}, text)


def _resolve_allocation(client, pocket_ref, allocations=None):
    allocations = allocations if allocations is not None else ops.load_allocations(client)
    # allow allocation id, pocket id, or pocket/nickname
    if ops.looks_like_id(pocket_ref):
        cid = ops.clean_id(pocket_ref)
        for a in allocations:
            if a["id"] == cid or a.get("pocket_id") == cid:
                return a, allocations
        # may still be a pocket id without a plan
        return {"id": None, "pocket_id": cid, "name": None, "pocket": None}, allocations
    items = []
    for a in allocations:
        items.append({**a, "name": a.get("pocket") or a.get("name")})
        if a.get("nickname") and a.get("nickname") != a.get("pocket"):
            items.append({**a, "name": a["nickname"]})
    found = ops.resolve(pocket_ref, items, "pocket plan", "crew plan list")
    return found, allocations


def plan_set(args):
    client = Client()
    monthly = ops.parse_money(args.monthly, what="--monthly", example="123.00") if args.monthly is not None else None
    frequency = _freq(args.frequency)
    interval = args.interval
    anchor = _ymd(args.anchor_date, "--anchor-date",
                  "crew plan set --pocket Groceries --monthly 123 --anchor-date 2026-01-15") if args.anchor_date else None
    end = None
    if args.end_date:
        end = None if args.end_date.lower() in ("none", "null", "") else _ymd(
            args.end_date, "--end-date", "crew plan set --pocket Groceries --monthly 123 --end-date 2027-12-31")
    do_not_exceed = args.do_not_exceed  # may be None
    if monthly is None and frequency is None and interval is None and anchor is None and end is None             and do_not_exceed is None and args.nickname is None:
        raise CrewError("Nothing to change.", code="no_changes", exit_code=C.EXIT_USAGE,
                        hint="crew plan set --pocket Groceries --monthly 123")
    current = None
    note = {}
    alloc = None
    if ops.looks_like_id(args.pocket):
        # try as allocation id first via ExistingPocketAllocation; fall back to list
        cid = ops.clean_id(args.pocket)
        try:
            raw = ops.load_allocation_details(client, cid)
            current = raw
            alloc = {"id": raw["id"], "name": (raw.get("targetSubaccount") or {}).get("displayName") or raw.get("nickname"),
                     "pocket": (raw.get("targetSubaccount") or {}).get("displayName")}
        except CrewError as e:
            try:
                alloc, _ = _resolve_allocation(client, args.pocket)
            except CrewError:
                if args.yes:
                    raise CrewError("Could not read the current allocation to merge.",
                                    code="not_found", hint="crew plan list") from e
                note["warning"] = f"current allocation not fetched ({e.message}); other fields are merged at --yes time"
                alloc = {"id": cid, "name": None}
    else:
        try:
            alloc, _ = _resolve_allocation(client, args.pocket)
        except CrewError as e:
            if args.yes:
                raise
            note["warning"] = f"current allocation not fetched ({e.message})"
            raise
    if alloc and not alloc.get("id"):
        raise CrewError(f"No pocket-plan allocation for {args.pocket!r}.",
                        code="not_found", exit_code=C.EXIT_USAGE,
                        hint="crew plan create --pocket Groceries --monthly 123 --frequency weekly --anchor-date 2026-01-15")
    if current is None and alloc and alloc.get("id"):
        try:
            current = ops.load_allocation_details(client, alloc["id"])
        except CrewError as e:
            # PocketPlanScreen already has most fields; use those
            current = {
                "id": alloc["id"],
                "nickname": alloc.get("nickname"),
                "monthlyTargetAmount": alloc.get("monthly"),
                "frequency": alloc.get("frequency"),
                "frequencyInterval": alloc.get("interval"),
                "anchorDate": alloc.get("anchor"),
                "endDate": alloc.get("end"),
                "doNotExceedTarget": alloc.get("do_not_exceed"),
            }
            note.setdefault("warning", f"ExistingPocketAllocation failed ({e.message}); merging from plan list fields")
            if args.yes and not alloc.get("frequency"):
                raise CrewError("Could not read the current allocation to merge.",
                                code="not_found", hint="crew plan list") from e
    if current is None:
        if args.yes:
            raise CrewError("Could not read the current allocation to merge.",
                            code="not_found", hint="crew plan list")
        current = {"id": alloc["id"]}
        note["warning"] = "current allocation fields not fetched; they are merged at --yes time"
    inp = ops.merge_allocation(current, monthly=monthly, frequency=frequency, interval=interval,
                               anchor=anchor, end=end, do_not_exceed=do_not_exceed, nickname=args.nickname)
    per, derived = ops.per_contribution(inp.get("monthlyTargetAmount"), inp.get("frequency"),
                                        inp.get("frequencyInterval") or 1)
    extra = {"current": {k: current.get(k) for k in
                         ("id", "nickname", "monthlyTargetAmount", "frequency", "frequencyInterval",
                          "anchorDate", "endDate", "doNotExceedTarget")},
             "per_contribution": per, "per_contribution_derived": derived, **note}
    name = (alloc or {}).get("pocket") or (alloc or {}).get("name") or inp["allocationId"]
    plan = ops.op_plan("UpdatePocketAllocation", Q.M_PLAN_UPDATE, {"input": inp},
                       f"set pocket plan for {name}: monthly {fmt(inp.get('monthlyTargetAmount'))} "
                       f"{inp.get('frequency') or ''} (per contribution {fmt(per)})")
    if not args.yes:
        return show_plan(args, plan, extra)
    data = client.graphql(plan["query"], plan["variables"], operation=plan["operation"])
    res = (data.get("updateAllocation") or {}).get("result") or {}
    emit(args, {"ok": True, "executed": True, "result": res},
         f"updated pocket plan {res.get('id')}: monthly {fmt(res.get('monthlyTargetAmount'))} "
         f"{res.get('frequency')} cap={res.get('doNotExceedTarget')}")


def plan_create(args):
    client = Client()
    monthly = ops.parse_money(args.monthly, what="--monthly", example="123.00")
    frequency = _freq(args.frequency) or "WEEKLY"
    interval = args.interval if args.interval is not None else 1
    anchor = _ymd(args.anchor_date, "--anchor-date",
                  "crew plan create --pocket Groceries --monthly 123 --frequency weekly --anchor-date 2026-01-15")
    end = None
    if args.end_date:
        end = _ymd(args.end_date, "--end-date",
                   "crew plan create --pocket Groceries --monthly 123 --frequency weekly --anchor-date 2026-01-15")
    do_not_exceed = True if args.do_not_exceed is None else args.do_not_exceed
    accounts, pockets = ops.load_pockets(client)
    pocket = ops.resolve(args.pocket, pockets, "pocket", "crew pockets list --name <X>")
    # refuse if an allocation already exists for this pocket
    existing = [a for a in ops.load_allocations(client) if a.get("pocket_id") == pocket["id"] or a.get("id") == pocket["id"]]
    if existing:
        raise CrewError(f"{pocket['name']} already has a pocket-plan allocation.",
                        code="already_exists", exit_code=C.EXIT_REFUSED,
                        hint=f"crew plan set --pocket {pocket['name']} --monthly {args.monthly}")
    spend = next((a for a in accounts if (a.get("type") or "").upper() in ("SPEND", "SPENDING")), None)
    if spend is None:
        # AllAccounts spend account is type from AccountFields; often "SPEND" or similar. Fall back to pocket's account.
        spend = next((a for a in accounts if a["id"] == pocket.get("account_id")), None)
    if not spend:
        raise CrewError("Could not find the spend account id (needed as accountId).",
                        code="no_account", hint="crew pockets list")
    inp = {
        "accountId": spend["id"],
        "anchorDate": anchor,
        "endDate": end,
        "frequency": frequency,
        "frequencyInterval": interval,
        "monthlyTargetAmount": monthly,
        "targetSubaccountId": pocket["id"],
        "doNotExceedTarget": do_not_exceed,
        "nickname": args.nickname,
    }
    per, derived = ops.per_contribution(monthly, frequency, interval)
    plan = ops.op_plan("CreatePocketAllocation", Q.M_PLAN_CREATE, {"input": inp},
                       f"create pocket plan for {pocket['name']}: monthly {fmt(monthly)} {frequency} "
                       f"(per contribution {fmt(per)})")
    if not args.yes:
        return show_plan(args, plan, {"per_contribution": per, "per_contribution_derived": derived})
    data = client.graphql(plan["query"], plan["variables"], operation=plan["operation"])
    res = (data.get("createAllocation") or {}).get("result") or {}
    emit(args, {"ok": True, "executed": True, "result": res},
         f"created pocket plan {res.get('id')} for {pocket['name']}: monthly {fmt(res.get('monthlyTargetAmount'))}")


def plan_delete(args):
    client = Client()
    alloc, _ = _resolve_allocation(client, args.pocket)
    if not alloc.get("id"):
        raise CrewError(f"No pocket-plan allocation for {args.pocket!r}.",
                        code="not_found", exit_code=C.EXIT_USAGE, hint="crew plan list")
    name = alloc.get("pocket") or alloc.get("name") or alloc.get("nickname")
    plan = ops.op_plan("DeletePocketAllocation", Q.M_PLAN_DELETE,
                       {"input": {"allocationId": alloc["id"]}},
                       f"DELETE pocket plan for {name} (allocation {alloc['id']})")
    if not args.yes:
        extra = {"confirm_name_required": name,
                 "note": "Execution requires --yes and --confirm-name matching the pocket name."}
        return show_plan(args, plan, extra)
    if not args.confirm_name:
        raise CrewError("Deleting a pocket plan requires --confirm-name matching the pocket name.",
                        code="confirm_required", exit_code=C.EXIT_USAGE,
                        hint=f"crew plan delete --pocket {name} --confirm-name '{name}' --yes")
    expect = {s.casefold() for s in (alloc.get("pocket"), alloc.get("name"), alloc.get("nickname")) if s}
    if args.confirm_name.casefold() not in expect:
        raise CrewError(f"--confirm-name {args.confirm_name!r} does not match {name!r}.",
                        code="confirm_mismatch", exit_code=C.EXIT_USAGE,
                        hint=f"crew plan delete --pocket {name} --confirm-name '{name}' --yes")
    data = client.graphql(plan["query"], plan["variables"], operation=plan["operation"])
    res = (data.get("deleteAllocation") or {}).get("result") or {}
    emit(args, {"ok": True, "executed": True, "result": res},
         f"deleted pocket plan {res.get('id') or alloc['id']} ({name})")


def income_list(args):
    client = Client()
    data = client.graphql(Q.Q_BUDGET_INCOME, operation="BudgetIncomeScreen")
    _, br = ops.spend_reserve(data)
    if not br:
        raise CrewError("No Autopilot bill reserve / income plan found.",
                        code="no_reserve", hint="crew autopilot status --plans")
    funding = ((br.get("settings") or {}).get("funding") or {}).get("subaccount") or {}
    plans = list(br.get("activeFundingPlans") or []) or list(br.get("paycheckFundingPlans") or [])
    # include paycheckFundingPlans that aren't in active
    seen = {p.get("id") for p in plans if p}
    for p_ in br.get("paycheckFundingPlans") or []:
        if p_ and p_.get("id") not in seen:
            plans.append(p_)
            seen.add(p_["id"])
    details_err = {}
    detailed = []
    for p_ in plans:
        if not p_ or not p_.get("id"):
            continue
        row = dict(p_)
        try:
            det = client.graphql(Q.Q_PAYCHECK_DETAILS, {"id": p_["id"]}, operation="PaycheckFundingPlanDetails")
            node = det.get("fundingPlan") or det.get("node") or {}
            if node:
                row.update({k: v for k, v in node.items() if v is not None})
        except CrewError as e:
            details_err[p_["id"]] = e.message
        detailed.append(row)
    out = {
        "earliest_upcoming_funding_date": data.get("earliestUpcomingFundingDate"),
        "funding_pocket_id": funding.get("id"),
        "bills_amount_per_year": sum((b or {}).get("amountPerYear") or 0 for b in br.get("bills") or []),
        "allocations_amount_per_year": sum((a or {}).get("amountPerYear") or 0 for a in br.get("allocations") or []),
        "plans": detailed,
        "detail_errors": details_err,
    }
    rows = []
    for p_ in detailed:
        per = p_.get("fundingAmountPerEvent") or p_.get("amount")
        rows.append([
            p_.get("name"), p_.get("type"), fmt(p_.get("amount")),
            p_.get("frequency") or "-", fmt(per),
            p_.get("anchorDate") or "-",
            (p_.get("sourceSubaccount") or {}).get("id") or (p_.get("sourceAccount") or {}).get("id") or "-",
            p_.get("id"),
        ])
    text = []
    if out["earliest_upcoming_funding_date"]:
        text.append(f"earliest upcoming funding: {out['earliest_upcoming_funding_date']}")
    text.append(f"bills / year {fmt(out['bills_amount_per_year'])}   pocket plan / year {fmt(out['allocations_amount_per_year'])}")
    text.append("")
    text.append(table(rows, ["NAME", "TYPE", "AMOUNT", "FREQUENCY", "PER EVENT", "ANCHOR", "SOURCE", "ID"]))
    if details_err:
        text.append("detail sections that errored: " + "; ".join(f"{k}: {v}" for k, v in details_err.items()))
    emit(args, out, "\n".join(text))


# ------------------------------------------------------------------ cards
def cards_list(args):
    cards = ops.load_cards(Client())
    shown = [c for c in cards if args.all or not ops.card_is_inactive(c)]
    shown.sort(key=lambda c: (ops.card_is_inactive(c), (c["name"] or "~").casefold(), c["last_four"] or ""))
    rows = []
    for c in shown:
        rows.append([c["name"] or "-", c["last_four"] or "-", c["status"] or "-", c["type"] or "-",
                     c["form_factor"] or "-", c["pocket"] or "-",
                     ", ".join(b["name"] or b["id"] for b in c["bills"]) or "-", c["id"]])
    text = table(rows, ["CARD", "LAST4", "STATUS", "TYPE", "FORM", "POCKET", "BILLS", "ID"])
    hidden = len(cards) - len(shown)
    text += f"\n\n{len(shown)} cards"
    if hidden:
        text += f" ({hidden} deactivated hidden; use --all)"
    emit(args, {"count": len(shown), "hidden_inactive": hidden, "cards": shown}, text)


def cards_cancel(args):
    """Cancel a card (cancelDebitCard). Dry run unless --yes; refuses a card with a bill attached unless --force."""
    client = Client()
    card = ops.resolve_card(args.card, ops.load_cards(client))
    label = ops.card_label(card)
    if ops.card_is_inactive(card):
        return emit(args, {"ok": True, "noop": True, "reason": f"card is already {card['status']}", "card": card,
                           "card_label": label},
                    f"{label} is already {card['status']} (no-op).")
    bills = card["bills"]
    note = {"card_label": f"{label} [{card['status']}, {card['type']}, {card['form_factor']}] "
                          f"pocket {card['pocket'] or '-'} owner {card['owner'] or '-'}"}
    if bills:
        names = ", ".join(b["name"] or b["id"] for b in bills)
        if not args.force:
            raise CrewError(f"{label} is attached to {len(bills)} bill(s): {names}. Cancelling it would leave them without a card.",
                            code="has_bills", exit_code=C.EXIT_REFUSED,
                            hint="Move the bill first: crew bills attach-card '<bill>' <other-card>   # or pass --force")
        note["warning"] = f"--force given: cancelling a card that is attached to {names}"
    if card["form_factor"] == "physical":
        note["warning_physical"] = "this is a physical card; cancelling it is permanent"
    plan = ops.op_plan("CancelDebitCard", Q.M_CANCEL_CARD, {"input": {"debitCardId": card["id"]}},
                       f"cancel card {label}")
    if not args.yes:
        return show_plan(args, plan, note)
    data = client.graphql(plan["query"], plan["variables"], operation=plan["operation"])
    res = (data.get("cancelDebitCard") or {}).get("result") or {}
    if res.get("id") != card["id"] or (res.get("status") or "").upper() not in ops.INACTIVE_CARD_STATUSES:
        raise CrewError("Crew did not confirm the cancellation. Check `crew cards list --all` before retrying.",
                        code="no_result", exit_code=1, hint="crew cards list --all")
    emit(args, {"ok": True, "executed": True, "result": res},
         f"cancelled card {label}: status {res.get('status')}")


def cards_update(args):
    """Move a virtual card to another pocket (updateVirtualDebitCard with debitCardId and subaccountId only)."""
    client = Client()
    card = ops.resolve_card(args.card, ops.load_cards(client))
    label = ops.card_label(card)
    if card["form_factor"] == "physical":
        raise CrewError(f"{label} is a physical card; updateVirtualDebitCard only changes virtual cards.",
                        code="not_virtual", exit_code=C.EXIT_USAGE, hint="crew cards list")
    if ops.card_is_inactive(card):
        raise CrewError(f"{label} is {card['status']}; it cannot be moved.", code="inactive",
                        exit_code=C.EXIT_REFUSED, hint="crew cards list")
    _, pockets = ops.load_pockets(client)
    spend_id = ops.load_spend_account_id(client)
    mine = [p for p in pockets if p.get("name") and p.get("account_id") == spend_id]
    pocket = ops.resolve(args.pocket, mine, "pocket", "crew pockets list --name <X>")
    note = {"card_label": f"{label} owner {card['owner'] or '-'}", "from_pocket": card["pocket"] or "-",
            "to_pocket": pocket["name"]}
    if card["pocket_id"] == pocket["id"]:
        return emit(args, {"ok": True, "noop": True, "reason": "card is already in that pocket", "card": card,
                           "card_label": label},
                    f"{label} is already in {pocket['name']} (no-op).")
    plan = ops.op_plan("UpdateVirtualDebitCard", Q.M_UPDATE_VIRTUAL_CARD,
                       {"input": {"debitCardId": card["id"], "subaccountId": pocket["id"]}},
                       f"move card {label} to pocket {pocket['name']}")
    if not args.yes:
        return show_plan(args, plan, note)
    data = client.graphql(plan["query"], plan["variables"], operation=plan["operation"])
    res = (data.get("updateVirtualDebitCard") or {}).get("result") or {}
    if res.get("id") != card["id"] or (res.get("subaccount") or {}).get("id") != pocket["id"]:
        raise CrewError("Crew did not confirm the move. Check `crew cards list` before retrying.",
                        code="no_result", exit_code=1, hint="crew cards list")
    sub = res.get("subaccount") or {}
    emit(args, {"ok": True, "executed": True, "result": res},
         f"moved card {label} to pocket {sub.get('displayName') or sub.get('name')}")


def _resolve_bill_for_card(client, ref):
    """A bill by name or id, with its current rule. An id missing from the overview is read directly."""
    bills = ops.load_bills(client)
    if ops.looks_like_id(ref) and not any(b["id"] == ops.clean_id(ref) for b in bills):
        return ops.load_bill_details(client, ops.clean_id(ref))
    return ops.resolve(ref, bills, "bill", "crew bills list --name <X>")


def bills_attach_card(args):
    """Attach a card to a bill (attachVirtualDebitCardToBill)."""
    client = Client()
    bill = _resolve_bill_for_card(client, args.bill)
    cards = ops.load_cards(client)
    card = ops.resolve_card(args.card, cards)
    label = ops.card_label(card)
    if ops.card_is_inactive(card) or (card["status"] or "").upper() != "ACTIVATED":
        raise CrewError(f"{label} is {card['status']}; only an ACTIVATED card can be attached to a bill.",
                        code="card_not_active", exit_code=C.EXIT_REFUSED, hint="crew cards list")
    if card["form_factor"] == "physical":
        raise CrewError(f"{label} is a physical card; attachVirtualDebitCardToBill is for virtual cards.",
                        code="card_not_virtual", exit_code=C.EXIT_REFUSED, hint="crew cards list")
    cur_id = (((bill.get("rule") or {}).get("debitCard")) or {}).get("id")
    cur = next((c for c in cards if c["id"] == cur_id), None)
    if cur_id == card["id"]:
        return emit(args, {"ok": True, "noop": True, "reason": "card already attached", "bill_name": bill["name"],
                           "card": card, "card_label": label},
                    f"{bill['name']} already uses {label} (no-op).")
    note = {"bill_name": bill["name"], "card_label": f"{label} owner {card['owner'] or '-'}",
            "current_card_label": ops.card_label(cur) if cur else ("an unknown card" if cur_id else "none")}
    if card["frozen_status"] not in (None, "UNFROZEN"):
        note["warning"] = f"card is {card['frozen_status']}"
    plan = ops.op_plan("AttachVirtualDebitCardToBill", Q.M_ATTACH_CARD_TO_BILL,
                       {"input": {"billId": bill["id"], "debitCardId": card["id"]}},
                       f"attach card {label} to bill {bill['name']}")
    if not args.yes:
        return show_plan(args, plan, note)
    data = client.graphql(plan["query"], plan["variables"], operation=plan["operation"])
    res = (data.get("attachVirtualDebitCardToBill") or {}).get("result") or {}
    got = (((res.get("reassignmentRule") or {}).get("debitCard")) or {}).get("id")
    if res.get("id") != bill["id"] or got != card["id"]:
        raise CrewError("Crew did not confirm the card on the bill. Check `crew cards list` before retrying.",
                        code="no_result", exit_code=1, hint="crew cards list")
    emit(args, {"ok": True, "executed": True, "result": res},
         f"attached card {label} to bill {res.get('name')}")


# ------------------------------------------------------------------ tree
def build_parser() -> P:
    root = P(prog="crew", example="crew pockets list", allow_abbrev=False,
             formatter_class=argparse.RawDescriptionHelpFormatter,
             description="Unofficial command-line client for Crew (trycrew.com), "
                         "maintained by Steve Taylor. Reads by default; every "
                         "write is a dry run until you pass --yes.",
             epilog="""Resources:
  login        log in (SMS, then email) in one command
  auth         the same steps, one command at a time
  pockets      list pockets/balances, set a pocket to a target balance
  bills        list bills, attach/detach payments, create, edit, delete, or attach a card to a bill
  cards        list cards, move a virtual card to another pocket, cancel a card
  plan         list/set/create/delete pocket-plan allocations
  income       list income / paycheck funding plans (read-only)
  autopilot    reserve, funding, shortfall/projection, 'not enough for bills' banner
  transactions list activity with pocket (and bill when the activity query includes it)
  transfers    list destinations, move money

Examples:
  crew login
  crew auth status
  crew pockets list --json
  crew plan set --pocket Groceries --monthly 123
  crew bills pay-extra --bill Internet Co --transaction <txn-id>          (dry run)
  crew transfers create --from Checking --to Groceries --amount 200 --yes

Names or ids work for --bill/--pocket/--from/--to. An id is the long opaque string
from --json output; write id:<value> to force id interpretation.
Exit codes: 0 ok, 1 error, 2 usage, 3 login needed, 4 refused (duplicate/conflict).
State: ~/.crew-api (override with CREW_HOME).""")
    root.add_argument("--version", action="version", version=f"crew {__version__}")
    root.add_argument("--json", action="store_true", dest="json_main", help="machine-readable JSON output")
    root.add_argument("--verbose", action="store_true", dest="verbose_main", help=argparse.SUPPRESS)
    res = root.add_subparsers(dest="resource", required=True, parser_class=P, metavar="<resource>")
    cp, wp = [common_parent()], [common_parent(), write_parent()]

    def resource(name, help_, example, examples):
        p = res.add_parser(name, help=help_, example=example, allow_abbrev=False,
                           formatter_class=argparse.RawDescriptionHelpFormatter,
                           description=help_, epilog="Examples:\n" + "\n".join("  " + e for e in examples))
        return p.add_subparsers(dest="verb", required=True, parser_class=P, metavar="<verb>")

    def verb(sub, name, func, help_, example, examples, parents=None, notes=""):
        p = sub.add_parser(name, help=help_, example=example, parents=parents or cp,
                           allow_abbrev=False,
                           formatter_class=argparse.RawDescriptionHelpFormatter,
                           description=help_ + ("\n\n" + notes if notes else ""),
                           epilog="Examples:\n" + "\n".join("  " + e for e in examples))
        p.set_defaults(func=func)
        return p

    login = res.add_parser(
        "login", help="Log in (SMS, then email) in one command.",
        example=LOGIN_EXAMPLE, parents=cp, allow_abbrev=False,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Log in with the SMS code, then the email code.\n\n"
                    "On a terminal, missing values are prompted (codes are hidden). "
                    "Without a terminal, pass flags. If a code is not available yet, "
                    "the command sends the previous step, saves it, and exits 2 with "
                    "the next command. Run that command to continue; it does not send "
                    "the same code again. Already logged in is a no-op.",
        epilog="Examples:\n"
               "  crew login\n"
               "  " + LOGIN_EXAMPLE + "\n"
               "  crew login --sms-code 123456\n"
               "  crew login --email you@example.com --email-code 654321")
    login.add_argument("--phone", metavar="E164", help="US number like +15551234567 (or $CREW_PHONE)")
    login.add_argument("--sms-code", help="SMS one-time code")
    login.add_argument("--email", help="account email, if Crew only shows a masked address")
    login.add_argument("--email-code", help="email one-time code")
    login.set_defaults(func=auth_login)

    # auth
    a = resource("auth", "The same login, one non-interactive step at a time.", "crew auth status",
                 ["crew auth sms-send --phone +15551234567", "crew auth status --check"])
    p = verb(a, "sms-send", auth_sms_send, "Step 1: text a login code to the phone.",
             "crew auth sms-send --phone +15551234567",
             ["crew auth sms-send --phone +15551234567", "CREW_PHONE=+15551234567 crew auth sms-send"],
             notes="Phone also read from $CREW_PHONE or ~/.crew-api/config.json {\"phone\": ...}.")
    p.add_argument("--phone", metavar="E164", help="US number like +15551234567")
    p = verb(a, "sms-verify", auth_sms_verify, "Step 2: submit the SMS code.", "crew auth sms-verify --code 123456",
             ["crew auth sms-verify --code 123456"])
    p.add_argument("--code", required=True, help="the SMS code")
    p = verb(a, "email-send", auth_email_send, "Step 3: email a login code (after sms-verify).",
             "crew auth email-send --email you@example.com",
             ["crew auth email-send", "crew auth email-send --email you@example.com"],
             notes="If Crew only returns a masked email you must pass --email (or set $CREW_EMAIL).")
    p.add_argument("--email", help="full account email address")
    p = verb(a, "email-verify", auth_email_verify, "Step 4: submit the email code; completes login.",
             "crew auth email-verify --code 654321", ["crew auth email-verify --code 654321"])
    p.add_argument("--code", required=True, help="the email code")
    p = verb(a, "status", auth_status, "Show login stage and the next command to run (no network by default).",
             "crew auth status", ["crew auth status", "crew auth status --check --json"])
    p.add_argument("--check", action="store_true", help="also do one live read to verify the token")
    verb(a, "logout", auth_logout, "Delete the local session/pending files (does not revoke upstream).",
         "crew auth logout", ["crew auth logout"])
    p = verb(a, "token-import", auth_token_import,
             "Import a bearer token copied from a signed-in browser (alternative to OTP).",
             "pbpaste | crew auth token-import --stdin", ["pbpaste | crew auth token-import --stdin",
                                                           "crew auth token-import --file /tmp/token.txt"])
    p.add_argument("--stdin", action="store_true", help="read the token from stdin")
    p.add_argument("--file", help="read the token from a file")

    # pockets
    k = resource("pockets", "Pockets (subaccounts) and balances.", "crew pockets list",
                 ["crew pockets list", "crew pockets set --pocket Groceries --to 200 --from Checking"])
    p = verb(k, "list", pockets_list, "List pockets with cleared balances (BILL pockets hidden by default).",
             "crew pockets list --type SPENDING,SAVINGS",
             ["crew pockets list", "crew pockets list --type SAVINGS --json", "crew pockets list --name groceries",
              "crew pockets list --all"])
    p.add_argument("--type", help="comma list of SPENDING,SAVINGS,BILL,BILL_RESERVE,CREDIT,CREDIT_RESERVE")
    p.add_argument("--name", help="substring filter")
    p.add_argument("--all", action="store_true", help="include BILL pockets")
    p = verb(k, "set", pockets_set, "Transfer whatever it takes to bring a pocket to a target balance.",
             "crew pockets set --pocket Groceries --to 200 --from Checking",
             ["crew pockets set --pocket Groceries --to 200 --from Checking",
              "crew pockets set --pocket Groceries --to 123.45 --from 'Autopilot Funding' --yes"],
             parents=wp, notes="Computes target minus current cleared balance. Positive: moves from --from into the "
                               "pocket; negative: moves the excess back to --from. Dry run by default.")
    p.add_argument("--pocket", required=True, help="pocket name or id")
    p.add_argument("--to", required=True, help="target balance in dollars")
    p.add_argument("--from", dest="from_", metavar="FROM", required=True, help="source/sink pocket name or id")
    p.add_argument("--memo", help="optional transfer memo")
    p.add_argument("--force", action="store_true", help="allow a repeat of an identical transfer within 10 minutes")

    # bills
    b = resource("bills", "Autopilot bills.", "crew bills list",
                 ["crew bills list --due-within 14", "crew bills pay-extra --bill 'Electric Co' --transaction <txn-id>"])
    p = verb(b, "list", bills_list, "List bills: next due, amount, status.", "crew bills list --due-within 14",
             ["crew bills list", "crew bills list --due-within 14", "crew bills list --overdue --json",
              "crew bills list --name electric"])
    p.add_argument("--name", help="substring filter")
    p.add_argument("--due-within", type=int, metavar="DAYS", help="only bills due (or overdue) within N days")
    p.add_argument("--overdue", action="store_true", help="only overdue bills")
    p.add_argument("--all", action="store_true", help="include deactivated bills")
    p = verb(b, "pay-extra", bills_pay_extra,
             "Attach a transaction to a bill as an EXTRA payment (createUnscheduledBillPayment).",
             "crew bills pay-extra --bill 'Electric Co' --transaction <txn-id>",
             ["crew bills pay-extra --bill 'Electric Co' --transaction <txn-id>",
              "crew bills pay-extra --bill 'Municipal Water' --transaction <txn-id> --yes"],
             parents=wp, notes="Dry run by default. With --yes it first checks the transaction is not already "
                               "assigned (no-op if it already is on this bill).")
    p.add_argument("--bill", required=True, help="bill name or id")
    p.add_argument("--transaction", required=True, help="cash transaction id (see: crew transactions list)")
    p.add_argument("--skip-check", action="store_true", help="skip the pre-flight assigned? check")
    p = verb(b, "pay-occurrence", bills_pay_occurrence,
             "Assign a transaction to a specific scheduled bill occurrence (AssignTransactionToBillPaymentByDate).",
             "crew bills pay-occurrence --bill 'Electric Co' --transaction <txn-id> --date 2026-12-15",
             ["crew bills pay-occurrence --bill 'Electric Co' --transaction <txn-id> --date 2026-12-15",
              "crew bills pay-occurrence --bill 'Electric Co' --transaction <txn-id> --date 2026-12-15 --yes"],
             parents=wp, notes="Dry run by default. --date is the occurrence's expected date (YYYY-MM-DD).")
    p.add_argument("--bill", required=True, help="bill name or id")
    p.add_argument("--transaction", required=True, help="cash transaction id")
    p.add_argument("--date", required=True, help="occurrence date YYYY-MM-DD")
    p.add_argument("--skip-check", action="store_true", help="skip the pre-flight assigned? check")
    p = verb(b, "unassign", bills_unassign, "Detach a transaction from its bill.",
             "crew bills unassign --transaction <txn-id>", ["crew bills unassign --transaction <txn-id>",
                                                           "crew bills unassign --transaction <txn-id> --yes"],
             parents=wp, notes="Dry run by default. With --yes, a transaction that is not on a bill is a no-op.")
    p.add_argument("--transaction", required=True, help="cash transaction id")
    p.add_argument("--skip-check", action="store_true", help="skip the pre-flight assigned? check")
    p = verb(b, "create", bills_create, "Create a bill (name, amount, schedule, optional match rule).",
             "crew bills create --name 'Streaming Plus' --amount 15.99 --anchor-date 2027-01-15",
             ["crew bills create --name 'Streaming Plus' --amount 15.99 --anchor-date 2027-01-15",
              "crew bills create --name 'Gym Annual' --amount 99.00 --anchor-date 2027-03-15 "
              "--frequency monthly --interval 12 --match 'gym annual' --min-amount 90 --max-amount 110 --yes"],
             parents=wp, notes="Dry run by default: prints the exact createBill variables and sends nothing. "
                               "Yearly is --frequency monthly --interval 12. The bill is created on your spend "
                               "account (override with --account). Refuses a second bill with the same exact "
                               "name unless --allow-duplicate. No card or funding is attached.")
    p.add_argument("--name", required=True, help="bill name")
    p.add_argument("--amount", required=True, help="bill amount in dollars")
    p.add_argument("--anchor-date", required=True, help="YYYY-MM-DD first/next due date")
    p.add_argument("--frequency", default="monthly", type=str.lower,
                   choices=["daily", "weekly", "bimonthly", "monthly"], help="daily|weekly|bimonthly|monthly (default monthly)")
    p.add_argument("--interval", type=int, default=1, help="frequency interval (default 1; yearly = monthly with 12)")
    p.add_argument("--match", help="match rule text (merchant text on the transaction)")
    p.add_argument("--min-amount", help="match rule minimum, dollars")
    p.add_argument("--max-amount", help="match rule maximum, dollars")
    p.add_argument("--end-date", help="YYYY-MM-DD last day of schedule")
    p.add_argument("--auto-adjust", dest="auto_adjust", action="store_true", default=None, help="enable auto-adjust amount")
    p.add_argument("--no-auto-adjust", dest="auto_adjust", action="store_false", help="disable auto-adjust amount")
    p.add_argument("--account", help="account id to create the bill on (default: your spend account)")
    p.add_argument("--allow-duplicate", action="store_true", help="allow a second bill with the same exact name")
    p = verb(b, "attach-card", bills_attach_card, "Attach a card to a bill (attachVirtualDebitCardToBill).",
             "crew bills attach-card 'Streaming Plus' 4242",
             ["crew bills attach-card 'Streaming Plus' 4242", "crew bills attach-card 'Streaming Plus' 'Bills Card' --yes"],
             parents=wp, notes="Dry run by default: prints the exact mutation variables and the bill's current card, "
                               "and sends nothing. The bill is a name or id; the card is its last 4 digits, "
                               "its name, or id:<id> (see: crew cards list). Only an ACTIVATED card can be attached. "
                               "Already attached is a no-op.")
    p.add_argument("bill", help="bill name or id")
    p.add_argument("card", help="card last 4 digits, name, or id")
    p = verb(b, "delete", bills_delete, "Delete (archive) a bill by exact name or id.",
             "crew bills delete --bill Streaming Plus",
             ["crew bills delete --bill Streaming Plus", "crew bills delete --bill 'Internet Co' --yes"],
             parents=wp, notes="Dry run by default. Exact name only (apostrophes ' and \u2019 are treated alike). "
                               "Runs ArchiveBill / deleteBill as the Crew web app does.")
    p.add_argument("--bill", required=True, help="exact bill name or id")
    p = verb(b, "update", bills_update, "Edit a bill's amount, schedule, name or match rule.",
             "crew bills update --bill Electric Co --amount 123.45",
             ["crew bills update --bill Electric Co --amount 123.45", "crew bills update --bill Internet Co --max-amount 80.00 --yes",
              "crew bills update --bill 'City Water' --match city water --min-amount 30 --max-amount 35"],
             parents=wp, notes="Match-rule flags merge into the bill's current rule (other rule fields are kept).")
    p.add_argument("--bill", required=True, help="bill name or id")
    p.add_argument("--amount", help="new bill amount in dollars")
    p.add_argument("--rename", dest="name_new", help="new bill name")
    p.add_argument("--match", help="match rule text")
    p.add_argument("--min-amount", help="match rule minimum, dollars")
    p.add_argument("--max-amount", help="match rule maximum, dollars")
    p.add_argument("--anchor-date", help="YYYY-MM-DD next/anchor due date")
    p.add_argument("--end-date", help="YYYY-MM-DD last day of schedule")
    p.add_argument("--frequency", help="daily|weekly|bimonthly|monthly", choices=["daily", "weekly", "bimonthly", "monthly", "DAILY", "WEEKLY", "BIMONTHLY", "MONTHLY"])
    p.add_argument("--interval", type=int, help="frequency interval")
    p.add_argument("--auto-adjust", dest="auto_adjust", action="store_true", default=None, help="enable auto-adjust amount")
    p.add_argument("--no-auto-adjust", dest="auto_adjust", action="store_false", help="disable auto-adjust amount")

    # autopilot
    # cards
    cd = resource("cards", "Cards: list, move a virtual card to another pocket, cancel.", "crew cards list",
                  ["crew cards list", "crew cards update 4242 --pocket Spending", "crew cards cancel 7777"])
    p = verb(cd, "list", cards_list, "List cards: name, last 4, status, debit or credit, virtual or physical, pocket, bills.",
             "crew cards list --all --json", ["crew cards list", "crew cards list --all --json"],
             notes="Deactivated and deactivating cards are hidden unless you pass --all. 'Pocket' is the pocket a "
                   "virtual card is pinned to; '-' means it spends from its account's main pocket.")
    p.add_argument("--all", action="store_true", help="include deactivated and deactivating cards")
    p = verb(cd, "cancel", cards_cancel, "Cancel a card (cancelDebitCard). Permanent.",
             "crew cards cancel 7777", ["crew cards cancel 7777", "crew cards cancel 'Old Gym Card' --yes"],
             parents=wp, notes="Dry run by default: prints the exact mutation and sends nothing. Refused (exit 4) "
                               "while a bill is attached to the card, unless you pass --force. A card that is "
                               "already deactivating or deactivated is a no-op. The card is its last 4 digits, "
                               "its name, or id:<id>.")
    p.add_argument("card", help="card last 4 digits, name, or id")
    p.add_argument("--force", action="store_true", help="cancel even though a bill is attached to the card")
    p = verb(cd, "update", cards_update, "Move a virtual card to another pocket (updateVirtualDebitCard).",
             "crew cards update 4242 --pocket Spending", ["crew cards update 4242 --pocket Spending",
                                                          "crew cards update 'Streaming' --pocket Groceries --yes"],
             parents=wp, notes="Dry run by default. Sends only debitCardId and subaccountId, so the card's name, "
                               "color, limit and cancel-after date are not touched. Virtual cards only. "
                               "Already in that pocket is a no-op.")
    p.add_argument("card", help="card last 4 digits, name, or id")
    p.add_argument("--pocket", required=True, help="pocket name or id (see: crew pockets list)")

    ap = resource("autopilot", "Autopilot reserve, funding and shortfall.", "crew autopilot status",
                  ["crew autopilot status", "crew autopilot status --plans --json"])
    p = verb(ap, "status", autopilot_status, "Reserve, funding pocket, shortfall/projection, banner-equivalent.",
             "crew autopilot status", ["crew autopilot status", "crew autopilot status --plans --rows 10",
                                       "crew autopilot status --json"])
    p.add_argument("--plans", action="store_true", help="include income plan and pocket plan")
    p.add_argument("--rows", type=int, default=5, help="projection rows to show (default 5)")

    # transactions
    t = resource("transactions", "Activity on the spend account.", "crew transactions list --since 30d",
                 ["crew transactions list --since 2026-09-01 --limit 100"])
    p = verb(t, "list", transactions_list, "List transactions with pocket and bill (newest first).",
             "crew transactions list --since 30d --limit 50",
             ["crew transactions list", "crew transactions list --since 90d --limit 500 --json",
              "crew transactions list --since 2026-11-01 --pocket Groceries"])
    p.add_argument("--since", default="30d", help="YYYY-MM-DD or 30d/12w/3m (default 30d)")
    p.add_argument("--pocket", help="pocket name or id")
    p.add_argument("--limit", type=int, default=50, help="max rows (default 50)")

    p = verb(t, "show", transactions_show, "Show one transaction and its receipt status (read-only).",
             "crew transactions show <txn-id>",
             ["crew transactions show <txn-id>", "crew transactions show <txn-id> --json"])
    p.add_argument("transaction", help="cash transaction id (see: crew transactions list)")

    # wp = common flags plus --yes/--dry-run
    p = verb(t, "upload-receipt", transactions_upload_receipt,
             "Attach a JPEG, PNG or PDF receipt to a transaction (dry run unless --yes).",
             "crew transactions upload-receipt <txn-id> <file>",
             ["crew transactions upload-receipt <txn-id> receipt.pdf",
              "crew transactions upload-receipt <txn-id> receipt.png --yes"],
             parents=wp,
             notes="Uses uploadCashTransactionReceipt, a reverse-engineered, undocumented web-app mutation. "
                   "Crew accepts JPEG, PNG and PDF; PDFs up to 10 MB. Refuses to overwrite an existing receipt unless --replace.")
    p.add_argument("transaction", help="cash transaction id (see: crew transactions list)")
    p.add_argument("file", help="receipt file: JPEG, PNG or PDF")
    p.add_argument("--replace", action="store_true", help="overwrite a receipt that is already attached")

    p = verb(t, "delete-receipt", transactions_delete_receipt,
             "Remove the receipt from a transaction (dry run unless --yes).",
             "crew transactions delete-receipt <txn-id>",
             ["crew transactions delete-receipt <txn-id>", "crew transactions delete-receipt <txn-id> --yes"],
             parents=wp,
             notes="Uses deleteCashTransactionReceipt, a reverse-engineered, undocumented web-app mutation.")
    p.add_argument("transaction", help="cash transaction id (see: crew transactions list)")

    # transfers
    x = resource("transfers", "Move money.", "crew transfers destinations",
                 ["crew transfers destinations", "crew transfers create --from Checking --to Groceries --amount 200"])
    p = verb(x, "destinations", transfers_destinations, "List every pocket/account usable in a transfer, with ids.",
             "crew transfers destinations --name savings", ["crew transfers destinations", "crew transfers destinations --name savings --json"])
    p.add_argument("--name", help="substring filter")
    p = verb(x, "create", transfers_create, "Transfer money between pockets/accounts.",
             "crew transfers create --from Checking --to Groceries --amount 200.00",
             ["crew transfers create --from Checking --to Groceries --amount 200.00",
              "crew transfers create --from 'Autopilot Funding' --to Groceries --amount 123.45 --yes"],
             parents=wp, notes="Amount is dollars (cents handled internally). Crew has no idempotency key, so an "
                               "identical transfer within 10 minutes is refused unless --force.")
    p.add_argument("--from", dest="from_", metavar="FROM", required=True, help="source pocket/account name or id")
    p.add_argument("--to", required=True, help="destination pocket/account name or id")
    p.add_argument("--amount", required=True, help="dollars, e.g. 200 or 200.00")
    p.add_argument("--memo", help="optional transfer memo")
    p.add_argument("--force", action="store_true", help="allow a repeat of an identical transfer within 10 minutes")

    # plan (pocket allocations)
    pl = resource("plan", "List and edit the Autopilot pocket plan (allocations).",
                  "crew plan list",
                  ["crew plan list", "crew plan set --pocket Groceries --monthly 123",
                   "crew plan create --pocket Groceries --monthly 123 --frequency weekly --anchor-date 2026-01-15 --yes",
                   "crew plan delete --pocket Groceries --confirm-name Groceries --yes"])
    p = verb(pl, "list", plan_list, "List pocket-plan allocations (monthly target, frequency, per contribution).",
             "crew plan list", ["crew plan list", "crew plan list --pocket Groceries --json"])
    p.add_argument("--pocket", help="filter by pocket or nickname")
    p = verb(pl, "set", plan_set,
             "Change an existing pocket-plan allocation; unread fields are kept from Crew.",
             "crew plan set --pocket Groceries --monthly 123",
             ["crew plan set --pocket Groceries --monthly 123",
              "crew plan set --pocket Groceries --monthly 123 --frequency weekly --yes"],
             parents=wp, notes="Merges into the current allocation (same fields the web app saves). Dry run by default.")
    p.add_argument("--pocket", required=True, help="pocket name, allocation id, or pocket id")
    p.add_argument("--monthly", help="monthly target in dollars (the value the web UI edits)")
    p.add_argument("--frequency", help="daily|weekly|bimonthly|monthly", choices=['daily', 'weekly', 'bimonthly', 'monthly', 'DAILY', 'WEEKLY', 'BIMONTHLY', 'MONTHLY'])
    p.add_argument("--interval", type=int, help="frequency interval (default: keep current)")
    p.add_argument("--anchor-date", help="YYYY-MM-DD")
    p.add_argument("--end-date", help="YYYY-MM-DD, or none to keep current")
    p.add_argument("--nickname", help="optional allocation nickname")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--do-not-exceed", dest="do_not_exceed", action="store_true", default=None,
                   help="cap contributions so the pocket does not exceed its target")
    g.add_argument("--allow-exceed", dest="do_not_exceed", action="store_false",
                   help="allow contributions to exceed the pocket target")
    p = verb(pl, "create", plan_create, "Create a pocket-plan allocation for a pocket that does not have one.",
             "crew plan create --pocket Groceries --monthly 123 --frequency weekly --anchor-date 2026-01-15",
             ["crew plan create --pocket Groceries --monthly 123 --frequency weekly --anchor-date 2026-01-15",
              "crew plan create --pocket Groceries --monthly 123 --frequency weekly --anchor-date 2026-01-15 --yes"],
             parents=wp, notes="Defaults: weekly, interval 1, do-not-exceed. --anchor-date is required.")
    p.add_argument("--pocket", required=True, help="target pocket name or id")
    p.add_argument("--monthly", required=True, help="monthly target in dollars")
    p.add_argument("--frequency", default="weekly", help="daily|weekly|bimonthly|monthly (default weekly)",
                   choices=['daily', 'weekly', 'bimonthly', 'monthly', 'DAILY', 'WEEKLY', 'BIMONTHLY', 'MONTHLY'])
    p.add_argument("--interval", type=int, default=1, help="frequency interval (default 1)")
    p.add_argument("--anchor-date", required=True, help="YYYY-MM-DD")
    p.add_argument("--end-date", help="YYYY-MM-DD")
    p.add_argument("--nickname", help="optional allocation nickname")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--do-not-exceed", dest="do_not_exceed", action="store_true", default=None,
                   help="cap contributions (this is the default)")
    g.add_argument("--allow-exceed", dest="do_not_exceed", action="store_false",
                   help="allow contributions to exceed the pocket target")
    p = verb(pl, "delete", plan_delete, "Delete a pocket-plan allocation. Requires --yes and --confirm-name.",
             "crew plan delete --pocket Groceries --confirm-name Groceries --yes",
             ["crew plan delete --pocket Groceries",
              "crew plan delete --pocket Groceries --confirm-name Groceries --yes"],
             parents=wp, notes="Dry run by default. Execution requires both --yes and --confirm-name.")
    p.add_argument("--pocket", required=True, help="pocket name, allocation id, or pocket id")
    p.add_argument("--confirm-name", help="must match the pocket name (required with --yes)")

    inc = resource("income", "List Autopilot income / paycheck funding plans (read-only).",
                   "crew income list", ["crew income list", "crew income list --json"])
    verb(inc, "list", income_list, "List income (paycheck) funding plans and yearly totals.",
         "crew income list", ["crew income list", "crew income list --json"])

    return root


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.json = bool(getattr(args, "json", False) or args.json_main)
    C.VERBOSE = bool(getattr(args, "verbose", False) or args.verbose_main)
    try:
        args.func(args)
        return 0
    except CrewError as e:
        if args.json:
            sys.stderr.write(json.dumps({"ok": False, "error": {"code": e.code, "message": e.message,
                                                                 "hint": e.hint}}) + "\n")
        else:
            sys.stderr.write(f"Error: {e.message}\n")
            if e.hint:
                sys.stderr.write(f"  {e.hint}\n")
        return e.exit_code
    except BrokenPipeError:
        return 0


def console_main(argv=None) -> None:
    """Setuptools entry point. ``main`` returns a code; this exits with it."""
    sys.exit(main(argv))
