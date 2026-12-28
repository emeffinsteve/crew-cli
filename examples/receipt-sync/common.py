#!/usr/bin/env python3
"""Shared helpers for the receipt-sync example scripts.

Paths, the crew binary, and merchant aliases are all configurable so the
scripts carry no machine-specific or account-specific defaults.
"""
from __future__ import annotations

import json
import os
import re
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))

# Generic, public national-brand aliases only. Anything else (local shops,
# utilities, lenders, and so on) belongs in a user-supplied aliases file.
DEFAULT_ALIASES: dict[str, list[str]] = {
    "amazon": ["amazon"],
    "amazon prime": ["amazon", "prime"],
    "prime video": ["amazon", "prime video", "primevideo"],
    "walmart": ["walmart"],
    "apple": ["apple.com", "apple store", "itunes", "icloud", "apple"],
    "apple wallet": ["apple", "apple cash", "apple pay"],
    "uber": ["uber"],
    "target": ["target"],
}

# Merchants whose receipt email can arrive well before the charge posts.
DEFAULT_LONG_SHIP_MERCHANTS: set[str] = {"amazon", "walmart"}


def default_data_dir() -> str:
    """Data directory: $CREW_RECEIPT_SYNC_DIR, else ./receipt-sync-data."""
    return os.environ.get("CREW_RECEIPT_SYNC_DIR") or os.path.join(os.getcwd(), "receipt-sync-data")


def add_data_dir_arg(parser) -> None:
    parser.add_argument(
        "--data-dir",
        "--state-dir",
        "--output-dir",
        dest="data_dir",
        default=None,
        help="Directory for inputs, outputs, receipts and state.json "
        "(default: $CREW_RECEIPT_SYNC_DIR or ./receipt-sync-data)",
    )


def resolve_data_dir(value: str | None) -> str:
    path = os.path.abspath(os.path.expanduser(value or default_data_dir()))
    os.makedirs(path, exist_ok=True)
    return path


def add_crew_bin_arg(parser) -> None:
    parser.add_argument(
        "--crew-bin",
        default=None,
        help="Path to the crew CLI (default: crew on PATH)",
    )


def resolve_crew_bin(value: str | None) -> str:
    if value:
        return os.path.expanduser(value)
    return shutil.which("crew") or "crew"


def add_aliases_arg(parser) -> None:
    parser.add_argument(
        "--aliases",
        default=None,
        help="Optional JSON file with extra merchant aliases "
        "(see aliases.example.json)",
    )


def load_aliases(path: str | None) -> tuple[dict[str, list[str]], set[str]]:
    """Return (aliases, long_ship_merchants), merging a user file over the defaults.

    File format (either form works):
        {"example store": ["example store", "examplestore"]}
    or
        {"aliases": {"example store": ["example store"]},
         "long_ship_merchants": ["example store"]}
    """
    aliases = {k: list(v) for k, v in DEFAULT_ALIASES.items()}
    long_ship = set(DEFAULT_LONG_SHIP_MERCHANTS)
    if not path:
        return aliases, long_ship
    with open(os.path.expanduser(path), encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise TypeError("aliases file must be a JSON object")
    if "aliases" in data and isinstance(data["aliases"], dict):
        extra = data["aliases"]
        for name in data.get("long_ship_merchants") or []:
            long_ship.add(str(name).lower().strip())
    else:
        extra = data
    for name, kws in extra.items():
        if isinstance(kws, str):
            kws = [kws]
        if not isinstance(kws, list):
            raise TypeError(f"aliases for {name!r} must be a list of strings")
        key = str(name).lower().strip()
        merged = list(aliases.get(key, []))
        for kw in kws:
            kw = str(kw).lower().strip()
            if kw and kw not in merged:
                merged.append(kw)
        aliases[key] = merged
    return aliases, long_ship


def keywords_for(title: str, aliases: dict[str, list[str]]) -> list[str]:
    """Alias keywords for a transaction title, falling back to its first word."""
    name = (title or "").lower().strip()
    if name in aliases:
        return aliases[name]
    first = name.split()
    return [first[0]] if first else []


def keyword_in(keyword: str, text: str) -> bool:
    """Case-insensitive match that does not match inside a longer word.

    "apple" matches "Apple Store" but not "Pineapple". Boundaries are only
    required on sides where the keyword itself starts or ends with a letter or digit.
    """
    kw = (keyword or "").lower().strip()
    if not kw:
        return False
    pat = re.escape(kw)
    if kw[0].isalnum():
        pat = r"(?<![a-z0-9])" + pat
    if kw[-1].isalnum():
        pat = pat + r"(?![a-z0-9])"
    return re.search(pat, (text or "").lower()) is not None
