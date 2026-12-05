#!/usr/bin/env python3
"""Fail if the tree contains credentials or an optional private denylist.

Generic patterns (emails, phone numbers, bearer tokens, JWTs, Relay ids,
absolute home or workspace paths, macOS and Windows user-home paths, and
masked account last-four numbers) live in this file. Account-specific words
do not. Supply those at runtime, one per line:

    PRIVACY_DENYLIST          newline-separated environment variable
    PRIVACY_DENYLIST_FILE     path to a file (default: .privacy-denylist)

Lines starting with # are comments. The default file is gitignored. CI passes
the same variable from the PRIVACY_DENYLIST secret when that secret exists.
A missing denylist does not fail the run; the generic patterns still run.

Hits from the private denylist name the file only. They do not print the word.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org", "example.net")
PHONE_E164 = re.compile(r"\+\d{10,15}")
PHONE_DASHED = re.compile(r"\b\d{3}-\d{3}-\d{4}\b")
BEARER = re.compile(r"\bBearer\s+[A-Za-z0-9\-._]{24,}")
JWT = re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]+\b")
RELAY = re.compile(r"\b[A-Za-z0-9+/_\-]{20,}={0,2}\b")
# Built without a literal path so this file is not a hit for its own check.
_SLASH = chr(47)
_BACK = chr(92)
_BACK_RE = _BACK + _BACK
_NAME = r"[A-Za-z0-9._\-]+"
_BULLET = chr(0x2022) + chr(0x00B7) + chr(0x25CF)
# A slash-led path. The prefix keeps a relative "workspace" segment in a
# lockfile from matching. A path that starts at the slash still matches.
_BEFORE = r"(?:^|[\s\"'])"
ABS_PATH = re.compile(
    _BEFORE + _SLASH + "workspace" + _SLASH
    + "|"
    + _BEFORE + _SLASH + "home" + _SLASH + _NAME + _SLASH
    + "|"
    + _BEFORE + _SLASH + "Users" + _SLASH + _NAME + _SLASH
)
WIN_USER_PATH = re.compile(
    r"[A-Za-z]:(?:" + _BACK_RE + r"|/)" + "Users" + r"(?:" + _BACK_RE + r"|/)"
    + _NAME + r"(?:" + _BACK_RE + r"|/)",
    re.IGNORECASE,
)
# Shared profile folders, not a person's home.
_PUBLIC_USER_NAMES = frozenset({
    "shared", "guest", "public", "default", "default user", "all users",
})
# Mask characters, then exactly four digits. Built so this file is not a hit.
_LAST4_MASK = re.compile(
    r"(?<![A-Za-z0-9])(?:[xX]{2,}|\*{2,}|" + "[" + _BULLET + "]" + r"{2,})"
    + r"[-.\s]*\d{4}\b(?![\d/-])"
)
# "ending" / "ending in" plus four digits. A following date hyphen is not a hit.
_LAST4_ENDING = re.compile(
    r"\bending(?:\s+in)?\s+#?\d{4}\b(?![\d/-])",
    re.IGNORECASE,
)
# One star tight against four digits. Counted only in an account context.
_LAST4_STAR = re.compile(r"(?<![\w*])\*\d{4}\b(?![\d/-])")
_ACCOUNT_CTX = re.compile(
    r"\b(?:accounts?|accts?|cards?|debits?|credits?|checking|savings|"
    r"routing|masks?|masked|visa|mastercard|amex|iban|ach|deposits?)\b",
    re.IGNORECASE,
)
_CALENDAR_ENDING = re.compile(
    r"\b(?:year|years|week|weeks|month|months|quarter|quarters|day|days|"
    r"period|periods|fiscal|tax|file|files|line|lines|string|strings|"
    r"word|words|path|paths|sentence|sentences)\s+ending\b",
    re.IGNORECASE,
)
UUID = re.compile(
    r"^[A-Za-z][A-Za-z0-9]*:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


def load_private_terms() -> list[str]:
    chunks = []
    env = os.environ.get("PRIVACY_DENYLIST", "")
    if env.strip():
        chunks.append(env)
    path = Path(os.environ.get("PRIVACY_DENYLIST_FILE") or (ROOT / ".privacy-denylist"))
    if path.is_file():
        chunks.append(path.read_text(encoding="utf-8"))
    terms = []
    for chunk in chunks:
        for line in chunk.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            terms.append(line)
    return terms


def _phone_ok(number: str) -> bool:
    digits = re.sub(r"\D", "", number)
    if digits.startswith("1"):
        digits = digits[1:]
    return digits.startswith("555")


def _relay_hit(token: str) -> bool:
    import base64
    pad = token + "=" * (-len(token) % 4)
    try:
        raw = base64.b64decode(pad.replace("-", "+").replace("_", "/"), validate=False)
        text = raw.decode("ascii")
    except Exception:
        return False
    match = UUID.match(text)
    if not match:
        return False
    uuid = text.split(":", 1)[1]
    return uuid != "00000000-0000-0000-0000-000000000000" and set(uuid) != set("0-")


def _line(text: str, start: int) -> int:
    return text[:start].count(chr(10)) + 1


def _users_dir_name(path: str) -> str | None:
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    folded = [p.casefold() for p in parts]
    if "users" not in folded:
        return None
    index = folded.index("users")
    if index + 1 >= len(parts):
        return None
    return parts[index + 1].casefold()


def _personal_path(path: str) -> bool:
    name = _users_dir_name(path)
    if name is not None and name in _PUBLIC_USER_NAMES:
        return False
    return True


def _calendar_ending(text: str, start: int) -> bool:
    return bool(_CALENDAR_ENDING.search(text[max(0, start - 40):start + 8]))


def _star_in_account_context(text: str, match: re.Match) -> bool:
    prefix = text[max(0, match.start() - 48):match.start()]
    if _CALENDAR_ENDING.search(prefix):
        return False
    if re.search(r"ending(?:\s+in)?\s+$", prefix, re.IGNORECASE):
        return True
    window = text[max(0, match.start() - 48):min(len(text), match.end() + 48)]
    return bool(_ACCOUNT_CTX.search(window))


def _last4_hits(text: str) -> list[str]:
    found = []
    for match in _LAST4_MASK.finditer(text):
        found.append(f"line {_line(text, match.start())}: last four")
    for match in _LAST4_ENDING.finditer(text):
        if _calendar_ending(text, match.start()):
            continue
        found.append(f"line {_line(text, match.start())}: last four")
    for match in _LAST4_STAR.finditer(text):
        if _star_in_account_context(text, match):
            found.append(f"line {_line(text, match.start())}: last four")
    return found


def generic_hits(text: str) -> list[str]:
    found = []
    for match in EMAIL.finditer(text):
        domain = match.group(0).rsplit("@", 1)[1].lower()
        if domain not in ALLOWED_EMAIL_DOMAINS:
            found.append(f"line {_line(text, match.start())}: email")
    for pattern in (PHONE_E164, PHONE_DASHED):
        for match in pattern.finditer(text):
            if not _phone_ok(match.group(0)):
                found.append(f"line {_line(text, match.start())}: phone")
    for label, pattern in (("bearer", BEARER), ("jwt", JWT), ("path", ABS_PATH), ("path", WIN_USER_PATH)):
        for match in pattern.finditer(text):
            if label == "path" and not _personal_path(match.group(0)):
                continue
            found.append(f"line {_line(text, match.start())}: {label}")
    for match in RELAY.finditer(text):
        if _relay_hit(match.group(0)):
            found.append(f"line {_line(text, match.start())}: relay id")
    found.extend(_last4_hits(text))
    return found


def files_to_scan() -> list[Path]:
    out = subprocess.check_output(
        ["git", "ls-files", "-z", "-c", "-o", "--exclude-standard"],
        cwd=ROOT,
    )
    files = []
    for raw in out.split(b"\0"):
        if not raw:
            continue
        path = ROOT / raw.decode()
        if path.is_file():
            files.append(path)
    return files


def main() -> int:
    terms = load_private_terms()
    hits = []
    files = files_to_scan()
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeError:
            text = path.read_text(encoding="utf-8", errors="replace")
        rel = path.relative_to(ROOT).as_posix()
        for item in generic_hits(text):
            hits.append(f"{rel}: {item}")
        if terms and any(term in text for term in terms):
            hits.append(f"{rel}: matches the private denylist")
    if hits:
        print("privacy sweep failed:", file=sys.stderr)
        for hit in hits:
            print(f"  {hit}", file=sys.stderr)
        return 1
    extra = "private denylist loaded" if terms else "private denylist not configured"
    print(f"privacy sweep clean ({len(files)} files; {extra})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
