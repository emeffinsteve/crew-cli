"""Private on-disk state: session token, pending login, transfer log.

Everything lives in $CREW_HOME (default ~/.crew-api). The directory is 0700 and
every file is 0600. Writes are atomic (temp file + rename) so a crash can never
leave a half-written token.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path


def home() -> Path:
    return Path(os.environ.get("CREW_HOME") or (Path.home() / ".crew-api"))


def ensure_home() -> Path:
    h = home()
    h.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(h, 0o700)
    except OSError:
        pass
    return h


def _path(name: str) -> Path:
    return home() / name


SESSION = "session.json"
PENDING = "pending.json"
TRANSFERS = "transfers.json"
CONFIG = "config.json"


def write_private(name: str, data) -> Path:
    h = ensure_home()
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=h)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        dest = h / name
        os.replace(tmp, dest)
        os.chmod(dest, 0o600)
        return dest
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(name: str, default=None):
    p = _path(name)
    try:
        with open(p) as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (ValueError, OSError):
        return default


def delete(name: str) -> bool:
    try:
        _path(name).unlink()
        return True
    except FileNotFoundError:
        return False


# ---- session -------------------------------------------------------------

def load_session() -> dict | None:
    return read_json(SESSION)


def save_session(token: str, *, complete: bool, usable: bool = True,
                 stage: str = "", source: str = "otp") -> dict:
    s = {
        "token": token,
        "complete": complete,
        "usable": usable,
        "stage": stage,
        "source": source,
        "updated_at": int(time.time()),
    }
    write_private(SESSION, s)
    return s


def update_session(**fields) -> dict | None:
    s = load_session()
    if not s:
        return None
    s.update(fields)
    s["updated_at"] = int(time.time())
    write_private(SESSION, s)
    return s


# ---- pending login -------------------------------------------------------

def load_pending() -> dict:
    return read_json(PENDING, {}) or {}


def save_pending(p: dict) -> None:
    p = dict(p)
    p["updated_at"] = int(time.time())
    write_private(PENDING, p)


# ---- config (optional, user-managed defaults) ----------------------------

def config_value(key: str, env: str) -> str | None:
    v = os.environ.get(env)
    if v:
        return v
    cfg = read_json(CONFIG, {}) or {}
    v = cfg.get(key)
    return v or None


# ---- transfer log (duplicate guard; the API has no idempotency key) ------

TRANSFER_KEEP_SECONDS = 24 * 3600


def load_transfers() -> list:
    now = time.time()
    items = read_json(TRANSFERS, []) or []
    return [t for t in items if now - t.get("ts", 0) < TRANSFER_KEEP_SECONDS]


def record_transfer(entry: dict) -> None:
    items = load_transfers()
    items.append(entry)
    write_private(TRANSFERS, items)


def update_transfer(ts: float, **fields) -> None:
    items = load_transfers()
    for t in items:
        if t.get("ts") == ts:
            t.update(fields)
    write_private(TRANSFERS, items)
