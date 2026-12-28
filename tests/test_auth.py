import json
import re
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from case_assistant import auth, config
from case_assistant.auth import Accounts, Forbidden, NotAllowed, Role, SignInFailed, User, make_token, read_token
from case_assistant.store import Store

PASSWORD, SECRET = "a long password", "s" * 40


@pytest.fixture
def accounts(monkeypatch):
    monkeypatch.setattr(config, "JWT_SECRET", SECRET)
    found = Accounts(Store(":memory:"))
    for name, role in (("Ana Silva", Role.ANALYST), ("Cem", Role.ADMIN)):
        found.add(name, role, PASSWORD)
    return found


def events(accounts):
    return [r["event"] for r in accounts.store.rows("SELECT event FROM audit ORDER BY id")]


def test_sign_in(accounts):
    assert accounts.sign_in(" ana  silva ", PASSWORD) == User("Ana Silva", Role.ANALYST, 1)
    stored = accounts.store.rows("SELECT password FROM accounts")
    assert stored[0]["password"].startswith("scrypt$") and stored[0] != stored[1]        # the same password, another salt
    assert PASSWORD not in json.dumps(accounts.store.rows("SELECT * FROM audit") + stored)


def test_every_refusal_looks_the_same(accounts):
    accounts.add("Dee", Role.ANALYST, PASSWORD)
    accounts.set_active("Dee", False, User("Cem", Role.ADMIN))
    messages = set()
    for name, password in (("Nobody", PASSWORD), ("Ana Silva", "wrong"), ("Dee", PASSWORD), ("", "")):
        with pytest.raises(SignInFailed) as error:
            accounts.sign_in(name, password)
        messages.add(str(error.value))
    assert len(messages) == 1


def test_five_wrong_passwords_lock_the_account(accounts, monkeypatch):
    for _ in range(5):
        with pytest.raises(SignInFailed):
            accounts.sign_in("Ana Silva", "wrong")
    with pytest.raises(SignInFailed):
        accounts.sign_in("Ana Silva", PASSWORD)
    assert events(accounts).count("sign_in_refused") == 6
    monkeypatch.setattr(auth, "now", lambda: (datetime.now(UTC) + timedelta(minutes=16)).isoformat(timespec="seconds"))
    assert accounts.sign_in("Ana Silva", PASSWORD)


def test_a_right_password_starts_the_count_again(accounts):
    for _ in range(3):
        for _ in range(4):
            with pytest.raises(SignInFailed):
                accounts.sign_in("Ana Silva", "wrong")
        accounts.sign_in("Ana Silva", PASSWORD)


@pytest.mark.parametrize("change", [
    lambda a, cem: a.set_active("Ana Silva", False, cem), lambda a, cem: a.set_role("Ana Silva", Role.APPROVER, cem),
    lambda a, cem: a.reset_password("Ana Silva", cem),
    lambda a, cem: a.change_password(User("Ana Silva", Role.ANALYST, 1), PASSWORD, "another password")])
def test_a_change_ends_the_token_at_once(accounts, change):
    token = make_token(accounts.sign_in("Ana Silva", PASSWORD))
    assert read_token(token, accounts).name == "Ana Silva"
    change(accounts, User("Cem", Role.ADMIN))
    assert read_token(token, accounts) is None


def test_a_password_from_an_administrator_must_be_replaced(accounts):
    password = accounts.reset_password("Ana Silva", User("Cem", Role.ADMIN))
    user = accounts.sign_in("Ana Silva", password)
    with pytest.raises(Forbidden, match="your own password"):
        auth.require(user, "read")
    with pytest.raises(NotAllowed, match="another password"):
        accounts.change_password(user, password, password)
    auth.require(accounts.change_password(user, password, "my own password"), "read")
    assert {"password_reset", "password_changed"} <= set(events(accounts))


def claims(**changes):
    at = datetime.now(UTC)
    whole = {"sub": "Ana Silva", "session": 1, "iat": at, "exp": at + timedelta(minutes=5), "aud": auth.AUDIENCE,
             "iss": auth.AUDIENCE} | changes
    return {k: v for k, v in whole.items() if v is not None}


@pytest.mark.parametrize("token", [
    jwt.encode(claims(exp=datetime.now(UTC) - timedelta(minutes=1)), SECRET, "HS256"),
    jwt.encode(claims(exp=None), SECRET, "HS256"), jwt.encode(claims(aud="other"), SECRET, "HS256"),
    jwt.encode(claims(iss="other"), SECRET, "HS256"), jwt.encode(claims(session=2), SECRET, "HS256"),
    jwt.encode(claims(session=None), SECRET, "HS256"), jwt.encode(claims(sub="Nobody"), SECRET, "HS256"),
    jwt.encode(claims(), "x" * 40, "HS256"), jwt.encode(claims(), SECRET, "HS384"), jwt.encode(claims(), None, "none"),
    "", "a.b.c",
])
def test_a_wrong_token_is_refused(accounts, token):
    assert read_token(token, accounts) is None


def test_a_role_in_the_token_is_ignored(accounts):
    assert read_token(jwt.encode(claims(role="admin"), SECRET, "HS256"), accounts).role == Role.ANALYST


def test_a_short_secret_is_refused(accounts, monkeypatch):
    monkeypatch.setattr(config, "JWT_SECRET", "short")
    with pytest.raises(RuntimeError, match="32 characters"):
        make_token(User("Ana Silva", Role.ANALYST, 1))


def test_only_an_administrator_manages_accounts(accounts):
    ana, cem = User("Ana Silva", Role.ANALYST), User("Cem", Role.ADMIN)
    for call in (lambda by: accounts.add("Eve", Role.ADMIN, PASSWORD, by), lambda by: accounts.set_role("Cem", Role.ANALYST, by),
                 lambda by: accounts.reset_password("Cem", by), lambda by: accounts.set_active("Cem", False, by)):
        with pytest.raises(Forbidden):
            call(ana)
    with pytest.raises(NotAllowed, match="Another administrator"):
        accounts.set_role("cem", Role.APPROVER, cem)


@pytest.mark.parametrize("name, password, message", [
    ("ANA SILVA", PASSWORD, "used already"), ("Eve", "short", "12 characters"), (" ", PASSWORD, "2 to 80")])
def test_a_wrong_account_is_refused(accounts, name, password, message):
    with pytest.raises(NotAllowed, match=message):
        accounts.add(name, Role.ANALYST, password)


def test_demo_accounts_have_random_passwords(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "DATABASE", tmp_path / "cases.db")
    monkeypatch.setattr("sys.argv", ["auth", "demo"])
    auth.main()
    shown = re.findall(r"^(\w+)  \w+ +(\S+)$", capsys.readouterr().out, re.M)
    accounts = Accounts(Store(config.DATABASE))
    assert [accounts.sign_in(name, password).role for name, password in shown] == ["analyst", "approver", "admin"]
    with pytest.raises(SystemExit, match="already"):
        auth.main()
