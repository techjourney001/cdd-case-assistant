"""Accounts, roles and access tokens, shared by the pages and the API.

    python -m case_assistant.auth add "Ana Silva" analyst      # asks for a password
    python -m case_assistant.auth demo                         # one account for each role, with random passwords
    python -m case_assistant.auth list

An account is closed, never deleted, so a name in the audit log always means the same person.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

import jwt

from case_assistant import config
from case_assistant.store import Store, now

SHORTEST_PASSWORD = 12
MOST_FAILURES, LOCKED = 5, timedelta(minutes=15)
TOKEN_LIFE = timedelta(minutes=30)
SCRYPT = {"n": 2**15, "r": 8, "p": 3}                 # about 32 MB of memory for each try
AUDIENCE = "cdd-case-assistant"


class Role(StrEnum):
    ANALYST = "analyst"
    APPROVER = "approver"
    ADMIN = "admin"


# An administrator manages accounts and reads the audit log, but sees no case and decides none
MAY = {"read": {Role.ANALYST, Role.APPROVER}, "ask": {Role.ANALYST, Role.APPROVER}, "prepare": {Role.ANALYST},
       "decide": {Role.APPROVER}, "audit": {Role.ADMIN}, "accounts": {Role.ADMIN}}


class NotAllowed(ValueError):
    """The rules do not allow this step. The message is shown to the person."""


class Forbidden(NotAllowed):
    """The role does not allow this step."""


class SignInFailed(ValueError):
    pass


@dataclass(frozen=True)
class User:
    name: str
    role: Role
    session: int = 0               # goes up when the password or the role changes, which ends all earlier sessions
    must_change: bool = False      # an administrator knows this password


def require(user: User, step: str) -> None:
    if user.must_change:
        raise Forbidden("Choose your own password first")
    if user.role not in MAY[step]:
        raise Forbidden(f"The role {user.role} does not allow this")


class Accounts:
    def __init__(self, store: Store):
        self.store = store

    # ---------- Sign in ----------

    def sign_in(self, name: str, password: str) -> User:
        """The same message for a wrong name, a wrong password and a closed or locked account."""
        row = self._row(name)
        right = check_password(password, row["password"] if row else NOBODY)       # as slow for a name that does not exist
        if not row:
            raise SignInFailed("The name or the password is wrong, or the account is locked")
        with self.store.transaction():
            row = self._row(name)
            locked = row["locked_until"] and row["locked_until"] > now()
            welcome = right and not locked and row["active"]
            if not locked:
                failures = 0 if welcome else row["failures"] + 1
                until = _later(LOCKED) if failures >= MOST_FAILURES else None
                self.store.db.execute("UPDATE accounts SET failures = ?, locked_until = ? WHERE id = ?",
                                      [0 if until else failures, until, row["id"]])
            self.store.audit(row["name"], "signed_in" if welcome else "sign_in_refused", "")
        if not welcome:
            raise SignInFailed("The name or the password is wrong, or the account is locked")
        return _user(row)

    def current(self, name: str, session: int) -> User | None:
        """The account as it is now, or None if the session has ended."""
        row = self._row(name)
        return _user(row) if row and row["active"] and row["session"] == session else None

    # ---------- Manage ----------

    def add(self, name: str, role: Role, password: str, by: User | None = None, must_change: bool = False) -> None:
        """Without `by` it is the command line, which only the person who runs the server can use."""
        if by:
            require(by, "accounts")
        name = " ".join(name.split())
        if not 2 <= len(name) <= 80:
            raise NotAllowed("The name needs 2 to 80 characters")
        hashed = hash_password(password)
        with self.store.transaction():
            if self._row(name):
                raise NotAllowed("This name is used already, perhaps by a closed account")
            self.store.db.execute("INSERT INTO accounts (name, key, role, password, must_change) VALUES (?, ?, ?, ?, ?)",
                                  [name, name.casefold(), Role(role), hashed, must_change])
            self.store.audit(by.name if by else "command line", "account_added", "", account=name, role=Role(role))

    def change_password(self, user: User, old: str, new: str) -> User:
        self.sign_in(user.name, old)
        if hmac.compare_digest(old.encode(), new.encode()):
            raise NotAllowed("Choose another password than the old one")
        self._change(user.name, user.name, "password_changed", password=hash_password(new), must_change=False)
        row = self._row(user.name)
        return _user(row)

    def reset_password(self, name: str, by: User) -> str:
        """A new random password. The person must replace it, so the administrator cannot act in their name unnoticed."""
        self._manage(name, by)
        password = new_password()
        self._change(name, by.name, "password_reset", password=hash_password(password), must_change=True, failures=0,
                     locked_until=None)
        return password

    def set_role(self, name: str, role: Role, by: User) -> None:
        self._manage(name, by)
        self._change(name, by.name, "role_changed", role=Role(role))

    def set_active(self, name: str, active: bool, by: User) -> None:
        self._manage(name, by)
        self._change(name, by.name, "account_opened" if active else "account_closed", active=active)

    def list(self) -> list[dict]:
        return self.store.rows("SELECT name, role, active, must_change, locked_until FROM accounts ORDER BY key")

    def _manage(self, name: str, by: User) -> None:
        require(by, "accounts")
        if not self._row(name):
            raise NotAllowed("There is no such account")
        if name.casefold() == by.name.casefold():
            raise NotAllowed("Another administrator must change your account")

    def _change(self, name: str, by: str, event: str, **values) -> None:
        columns = ", ".join(f"{c} = ?" for c in values)                # the names of the columns come from this file only
        with self.store.transaction():
            self.store.db.execute(f"UPDATE accounts SET {columns}, session = session + 1 WHERE key = ?",
                                  [*values.values(), _key(name)])
            shown = {k: v for k, v in values.items() if k == "role"}
            self.store.audit(by, event, "", account=self._row(name)["name"], **shown)

    def _row(self, name: str) -> dict | None:
        found = self.store.rows("SELECT * FROM accounts WHERE key = ?", _key(name))
        return found[0] if found else None


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


def _user(row: dict) -> User:
    return User(row["name"], Role(row["role"]), row["session"], bool(row["must_change"]))


def _later(span: timedelta) -> str:
    return (datetime.now(UTC) + span).isoformat(timespec="seconds")


# ---------- Passwords ----------

def new_password() -> str:
    return secrets.token_urlsafe(12)


def hash_password(password: str) -> str:
    if not SHORTEST_PASSWORD <= len(password) <= 200:
        raise NotAllowed(f"The password needs at least {SHORTEST_PASSWORD} characters")
    salt = secrets.token_bytes(16)
    return f"scrypt${SCRYPT['n']}${SCRYPT['r']}${SCRYPT['p']}${salt.hex()}${_scrypt(password, salt, **SCRYPT).hex()}"


def check_password(password: str, stored: str) -> bool:
    _, n, r, p, salt, expected = stored.split("$")
    given = _scrypt(password[:1000], bytes.fromhex(salt), int(n), int(r), int(p))
    return hmac.compare_digest(given, bytes.fromhex(expected))


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=2**27, dklen=32)


NOBODY = f"scrypt${SCRYPT['n']}${SCRYPT['r']}${SCRYPT['p']}${'00' * 16}${'00' * 32}"        # no password has this hash


# ---------- Tokens of the API ----------

_random_secret = secrets.token_urlsafe(48)


def _secret() -> str:
    """Without JWT_SECRET the tokens end when the API restarts."""
    if config.JWT_SECRET and len(config.JWT_SECRET) < 32:
        raise RuntimeError("JWT_SECRET needs at least 32 characters")
    return config.JWT_SECRET or _random_secret


def make_token(user: User) -> str:
    at = datetime.now(UTC)
    return jwt.encode({"sub": user.name, "session": user.session, "iat": at, "exp": at + TOKEN_LIFE, "aud": AUDIENCE,
                       "iss": AUDIENCE}, _secret(), algorithm="HS256")


def read_token(token: str, accounts: Accounts) -> User | None:
    """The token says who it is. The role is read from the account, so a change counts at once and not after 30 minutes."""
    try:
        claims = jwt.decode(token, _secret(), algorithms=["HS256"], audience=AUDIENCE, issuer=AUDIENCE,
                            options={"require": ["sub", "session", "exp", "iat"]})
    except jwt.InvalidTokenError:
        return None
    return accounts.current(claims["sub"], claims["session"])


# ---------- Command line, for the person who runs the server ----------

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="add an account and ask for its password")
    add.add_argument("name")
    add.add_argument("role", choices=list(Role))
    commands.add_parser("demo", help="one account for each role, to try the application")
    commands.add_parser("list", help="show the accounts")
    args = parser.parse_args()
    accounts = Accounts(Store(config.DATABASE))
    try:
        if args.command == "add":
            password = getpass.getpass("Password: ")
            if password != getpass.getpass("Again: "):
                raise NotAllowed("The two passwords are different")
            accounts.add(args.name, Role(args.role), password)
        elif args.command == "demo":
            if accounts.list():
                raise NotAllowed("There are accounts already")
            for name, role in (("Ana", Role.ANALYST), ("Ben", Role.APPROVER), ("Cem", Role.ADMIN)):
                password = new_password()
                accounts.add(name, role, password)
                print(f"{name}  {role:8}  {password}")
            print("These passwords are not shown again.")
        else:
            for a in accounts.list():
                print(f"{a['name']}  {a['role']}  {'open' if a['active'] else 'closed'}")
    except NotAllowed as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
