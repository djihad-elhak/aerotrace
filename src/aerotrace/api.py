"""HTTP API and web interface."""

from __future__ import annotations

from contextlib import asynccontextmanager
from importlib.resources import files

from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from .service import Service

state: dict[str, Service] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    if "service" not in state:  # tests inject their own
        state["service"] = await run_in_threadpool(Service)
    yield
    state.clear()


app = FastAPI(title="AeroTrace", version="0.1.0", lifespan=lifespan)


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


class ChangeRequest(BaseModel):
    citation: str = Field(examples=["25.1309(b)"], max_length=60)
    k: int = Field(default=10, ge=1, le=50)


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    return (files("aerotrace") / "web" / "index.html").read_text(encoding="utf-8")


@app.get("/health")
def health() -> dict:
    return state["service"].info()


@app.post("/ask")
def ask(q: Question) -> dict:
    if not q.question.strip():
        raise HTTPException(422, "The question is empty")
    return state["service"].ask(q.question)


@app.post("/impact")
def impact(r: ChangeRequest) -> dict:
    try:
        return state["service"].impact(r.citation, r.k)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0])) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@app.get("/section/{section_id}")
def section(section_id: str) -> dict:
    try:
        return state["service"].section(section_id)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0])) from e
