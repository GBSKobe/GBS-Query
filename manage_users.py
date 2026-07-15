#!/usr/bin/env python3
"""Manage GTM Data Query user accounts (users.json).

Usage:
  python3 manage_users.py add <username> --role admin --name "Kobe"
  python3 manage_users.py add sara --role fortinet_only --name "Sara @ Fortinet"
  python3 manage_users.py passwd <username>       # change a password
  python3 manage_users.py remove <username>
  python3 manage_users.py list

Roles: admin, fortinet_only, commvault_only, tricentis_only, datadog_only, horizon3_only

Passwords are prompted for (hidden) unless --password is given, and are stored
as PBKDF2-SHA256 hashes — never in plain text. Creating the first user switches
the app from shared-password mode to full logins.
"""

import argparse
import getpass
import sys
from datetime import datetime

from auth import ROLE_VENDORS, USERS_FILE, hash_password, load_users, save_users


def _prompt_password() -> str:
    pw = getpass.getpass("Password: ")
    if len(pw) < 8:
        sys.exit("Password must be at least 8 characters.")
    if pw != getpass.getpass("Confirm:  "):
        sys.exit("Passwords do not match.")
    return pw


def cmd_add(args):
    users = load_users()
    uname = args.username.strip().lower()
    if uname in users:
        sys.exit(f"User '{uname}' already exists — use `passwd` to change their password.")
    if args.role not in ROLE_VENDORS:
        sys.exit(f"Unknown role '{args.role}'. Valid: {', '.join(ROLE_VENDORS)}")
    pw = args.password or _prompt_password()
    if len(pw) < 8:
        sys.exit("Password must be at least 8 characters.")
    salt, ph = hash_password(pw)
    users[uname] = {
        "salt": salt,
        "password_hash": ph,
        "role": args.role,
        "name": args.name or args.username,
        "created": datetime.now().isoformat(timespec="seconds"),
    }
    save_users(users)
    print(f"✓ Added '{uname}' ({args.role}) → {USERS_FILE.name}")
    if len(users) == 1:
        print("  This is the first account: the app is now in FULL-LOGIN mode.")
        print("  Shared role passwords no longer work — add accounts for every user.")


def cmd_passwd(args):
    users = load_users()
    uname = args.username.strip().lower()
    if uname not in users:
        sys.exit(f"No such user '{uname}'.")
    pw = args.password or _prompt_password()
    salt, ph = hash_password(pw)
    users[uname]["salt"] = salt
    users[uname]["password_hash"] = ph
    save_users(users)
    print(f"✓ Password updated for '{uname}'.")


def cmd_remove(args):
    users = load_users()
    uname = args.username.strip().lower()
    if uname not in users:
        sys.exit(f"No such user '{uname}'.")
    del users[uname]
    save_users(users)
    print(f"✓ Removed '{uname}'.")
    if not users:
        print("  users.json is now empty — the app falls back to shared-password mode.")


def cmd_list(_args):
    users = load_users()
    if not users:
        print("No users — app is in legacy shared-password mode.")
        return
    w = max(len(u) for u in users) + 2
    print(f"{'USERNAME':<{w}} {'ROLE':<16} {'NAME':<24} LAST LOGIN")
    for uname, u in sorted(users.items()):
        print(f"{uname:<{w}} {u['role']:<16} {u.get('name',''):<24} {u.get('last_login','—')}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="create a user")
    a.add_argument("username")
    a.add_argument("--role", required=True, choices=sorted(ROLE_VENDORS))
    a.add_argument("--name", help="display name shown in the app header")
    a.add_argument("--password", help="set non-interactively (otherwise prompted)")
    a.set_defaults(fn=cmd_add)

    c = sub.add_parser("passwd", help="change a user's password")
    c.add_argument("username")
    c.add_argument("--password")
    c.set_defaults(fn=cmd_passwd)

    r = sub.add_parser("remove", help="delete a user")
    r.add_argument("username")
    r.set_defaults(fn=cmd_remove)

    l = sub.add_parser("list", help="list users")
    l.set_defaults(fn=cmd_list)

    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
