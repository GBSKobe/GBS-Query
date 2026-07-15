"""Authentication.

Two modes, decided by the presence of users.json:

  USER MODE (users.json exists) — full logins: each user has a username,
  a PBKDF2-hashed password, a role, and a display name. Manage accounts
  with:  python3 manage_users.py add <username> --role admin --name "Full Name"

  LEGACY MODE (no users.json) — the original shared-password login, one
  password per role, configurable via *_PASSWORD env vars. Kept so the app
  works unchanged until user accounts are created.
"""

import hashlib
import hmac
import json
import os
import secrets
import uuid
from datetime import datetime, timedelta
from pathlib import Path

USERS_FILE = Path(__file__).parent / "users.json"

ROLE_VENDORS = {
    "fortinet_only":  ["fortinet"],
    "commvault_only": ["commvault"],
    "tricentis_only": ["tricentis"],
    "datadog_only":   ["datadog"],
    "horizon3_only":  ["horizon3"],
    "admin":          ["fortinet", "commvault", "tricentis", "datadog", "horizon3"],
}

ROLE_LABELS = {
    "fortinet_only":  "Fortinet",
    "commvault_only": "Commvault",
    "tricentis_only": "Tricentis",
    "datadog_only":   "DataDog",
    "horizon3_only":  "Horizon3",
    "admin":          "GBS Admin",
}

_sessions: dict = {}


# ── Password hashing (stdlib only — PBKDF2-SHA256) ───────────────────────────

_PBKDF2_ITERATIONS = 200_000


def hash_password(password: str, salt: "str | None" = None) -> tuple:
    """Returns (salt_hex, hash_hex)."""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt), _PBKDF2_ITERATIONS
    )
    return salt, digest.hex()


def _verify_password(password: str, salt: str, expected_hash: str) -> bool:
    _, candidate = hash_password(password, salt)
    return hmac.compare_digest(candidate, expected_hash)


# ── User store ────────────────────────────────────────────────────────────────

def load_users() -> dict:
    """{username: {salt, password_hash, role, name}} — {} when file absent."""
    if not USERS_FILE.exists():
        return {}
    try:
        return json.loads(USERS_FILE.read_text())
    except Exception:
        return {}


def save_users(users: dict) -> None:
    USERS_FILE.write_text(json.dumps(users, indent=2))


def user_mode() -> bool:
    return bool(load_users())


# ── Legacy shared passwords (used only when users.json is absent) ────────────

def _legacy_passwords() -> dict:
    return {
        os.getenv("FORTINET_PASSWORD",  "fortinet2026"):  "fortinet_only",
        os.getenv("COMMVAULT_PASSWORD", "commvault2026"): "commvault_only",
        os.getenv("TRICENTIS_PASSWORD", "tricentis2026"): "tricentis_only",
        os.getenv("DATADOG_PASSWORD",   "datadog2026"):   "datadog_only",
        os.getenv("HORIZON3_PASSWORD",  "horizon32026"):  "horizon3_only",
        os.getenv("GBS_PASSWORD",       "gbs_admin2026"): "admin",
    }


# ── Login / sessions ──────────────────────────────────────────────────────────

def _issue_session(role: str, label: str, username: "str | None" = None) -> dict:
    token = str(uuid.uuid4())
    _sessions[token] = {
        "role": role,
        "allowed_vendors": ROLE_VENDORS[role],
        "label": label,
        "username": username,
        "expires_at": datetime.now() + timedelta(hours=8),
    }
    return {
        "token": token,
        "role": role,
        "allowed_vendors": ROLE_VENDORS[role],
        "label": label,
    }


def login(password: str, username: "str | None" = None) -> "dict | None":
    users = load_users()

    if users:
        # USER MODE — username + password required
        if not username:
            return None
        u = users.get(username.strip().lower())
        if not u or not _verify_password(password, u["salt"], u["password_hash"]):
            return None
        if u.get("role") not in ROLE_VENDORS:
            return None
        u["last_login"] = datetime.now().isoformat(timespec="seconds")
        try:
            save_users(users)
        except Exception:
            pass  # read-only filesystems (some hosts) — login still succeeds
        label = u.get("name") or username
        return _issue_session(u["role"], label, username.strip().lower())

    # LEGACY MODE — shared password per role, username ignored
    role = _legacy_passwords().get(password)
    if not role:
        return None
    return _issue_session(role, ROLE_LABELS[role])


def get_session(token: str) -> "dict | None":
    session = _sessions.get(token)
    if not session:
        return None
    if datetime.now() > session["expires_at"]:
        del _sessions[token]
        return None
    return session


def logout(token: str) -> None:
    _sessions.pop(token, None)
