"""HTTP API for other systems, such as a case management tool. It uses the same rules as the pages.

    uvicorn case_assistant.api:app        # documentation at /docs

The caller signs in at /token with the same account as on the pages, and sends the token with each request.
"""
from __future__ import annotations

import json
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel, ConfigDict, Field

from case_assistant import config
from case_assistant.auth import TOKEN_LIFE, Accounts, Forbidden, SignInFailed, User, make_token, read_token, require
from case_assistant.data import load_cases
from case_assistant.evidence import build_evidence
from case_assistant.knowledge import load_knowledge
from case_assistant.llm import ModelError, get_model
from case_assistant.policy import minimum_action
from case_assistant.schemas import Action
from case_assistant.service import NotAllowed, Service, letter_status
from case_assistant.store import Store
from case_assistant.telemetry import start
from case_assistant.tools import law_text

start()
app = FastAPI(title="CDD Case Assistant", description="Drafts cited case reports. A second person decides.")
cases = lru_cache(1)(load_cases)
model = lru_cache(1)(get_model)


def service() -> Service:
    return Service(cases(), Store(config.DATABASE), model(config.PROVIDER),
                   fallback=model(config.FALLBACK) if config.FALLBACK else None)


def signed_in(token: Annotated[str, Depends(OAuth2PasswordBearer(tokenUrl="token"))]) -> User:
    if user := read_token(token, Accounts(Store(config.DATABASE))):
        return user
    raise HTTPException(401, "sign in again", {"WWW-Authenticate": "Bearer"})


def may(step: str):
    def check(user: Annotated[User, Depends(signed_in)]) -> User:
        require(user, step)
        return user
    return Depends(check)


App = Annotated[Service, Depends(service)]
Reader = Annotated[User, may("read")]          # the steps below also check the role themselves
SignedIn = Annotated[User, Depends(signed_in)]


@app.exception_handler(Forbidden)
def forbidden(_: Request, error: Forbidden) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 403)


@app.exception_handler(NotAllowed)
def not_allowed(_: Request, error: NotAllowed) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 409)


@app.exception_handler(ModelError)
def model_failed(_: Request, error: ModelError) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 503)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Question(Input):
    question: str = Field(min_length=1, max_length=500)


class Decision(Input):
    approve: bool
    action: Action
    note: str = Field("", max_length=2000)
    letter: str | None = Field(None, max_length=5000)


def find(app: Service, customer_id: str):
    if customer_id not in app.cases:
        raise HTTPException(404, "no such case")
    return app.cases[customer_id]


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/token")
def token(form: Annotated[OAuth2PasswordRequestForm, Depends()]) -> dict:
    """Sign in with a name and a password. The token is valid for 30 minutes."""
    try:
        user = Accounts(Store(config.DATABASE)).sign_in(form.username, form.password)
    except SignInFailed as error:
        raise HTTPException(401, str(error), {"WWW-Authenticate": "Bearer"}) from None
    return {"access_token": make_token(user), "token_type": "bearer", "expires_in": int(TOKEN_LIFE.total_seconds())}


@app.get("/cases")
def list_cases(_: Reader, app: App, limit: Annotated[int, Field(ge=1, le=600)] = 50) -> list[dict]:
    status = {r["customer_id"]: r["status"] for r in app.store.rows("SELECT customer_id, status FROM reports ORDER BY id")}
    order = sorted(app.cases.values(), key=lambda c: (-c.score, c.customer_id))[:limit]
    return [{"customer_id": c.customer_id, "priority_score": c.score, "minimum_action": minimum_action(c),
             "status": status.get(c.customer_id, "new")} for c in order]


@app.get("/cases/{customer_id}")
def read_case(customer_id: str, _: Reader, app: App) -> dict:
    case = find(app, customer_id)
    return {"customer_id": customer_id, "priority_score": case.score, "minimum_action": minimum_action(case),
            "evidence": [{"id": e.id, "source": e.source, "fact": e.text} for e in build_evidence(case)]}


@app.post("/cases/{customer_id}/reports", status_code=201)
def prepare_report(customer_id: str, user: SignedIn, app: App) -> dict:
    require(user, "prepare")
    find(app, customer_id)
    return read(app, app.prepare(customer_id, user))


@app.post("/cases/{customer_id}/questions")
def ask(customer_id: str, body: Question, user: Reader, app: App) -> dict:
    find(app, customer_id)
    answer, tools = app.ask(customer_id, body.question, user)
    cited = {i for s in answer.statements for i in s.evidence}
    evidence = [{"id": e.id, "source": e.source, "fact": e.text} for e in tools.evidence if e.id in cited]
    return {**answer.model_dump(), "withheld": tools.withheld, "evidence": evidence, "searches": tools.calls}


@app.get("/regulations")
def search_regulations(query: Annotated[str, Field(min_length=3, max_length=300)], _: Reader,
                       limit: Annotated[int, Field(ge=1, le=20)] = 8) -> list[dict]:
    """Paragraphs of the Money Laundering Regulations 2017 that fit a question. No language model is used."""
    return [{"regulation": p.paragraph, "text": law_text(p), "url": p.url} for p in load_knowledge().search(query, limit)]


@app.get("/reports/{report_id}")
def read_report(report_id: int, _: Reader, app: App) -> dict:
    return read(app, report_id)


@app.post("/reports/{report_id}/decision")
def decide(report_id: int, body: Decision, user: SignedIn, app: App) -> dict:
    require(user, "decide")                 # before the report is read, so 404 tells nothing to others
    read(app, report_id)
    app.decide(report_id, user, body.approve, body.action, body.note, body.letter)
    return read(app, report_id)


def read(app: Service, report_id: int) -> dict:
    found = app.store.rows("SELECT * FROM reports WHERE id = ?", report_id)
    if not found:
        raise HTTPException(404, "no such report")
    row = found[0]
    return {k: row[k] for k in ("id", "customer_id", "status", "prepared_by", "created_at", "reviewed_by", "reviewed_at",
                                "final_action", "note", "letter", "model")} | {
        "report": json.loads(row["report"]), "written_from_template": bool(row["fallback"]),
        "letter_status": letter_status(row["status"], row["final_action"], row["letter"])}
