import json
import sqlite3
from contextlib import closing
from uuid import UUID

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from ingest import PDF
from agent import AgentError, MODEL, assist
from support import ORDERS
from processing import process

app = FastAPI(title="Nurche support")
DATABASE = PDF.with_name("conversations.sqlite")


class Turn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    chat: UUID
    message: str = Field(min_length=1, max_length=1000)


@app.get("/api/orders")
def orders():
    return ORDERS


@app.post("/api/message")
def message(turn: Turn):
    chat = str(turn.chat)
    with closing(sqlite3.connect(DATABASE)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY, state TEXT)")
        row = db.execute("SELECT state FROM chats WHERE id=?", (chat,)).fetchone()
        state = json.loads(row[0]) if row else {}
        try:
            reply = assist(state, turn.message)
        except AgentError as exc:
            raise HTTPException(503, str(exc)) from exc
        except (sqlite3.Error, ValueError, OSError) as exc:
            raise HTTPException(503, "The policy index is unavailable. Run python ingest.py and retry.") from exc
        process(db, chat, state, reply, turn.message)
        db.execute("INSERT OR REPLACE INTO chats VALUES(?, ?)", (chat, json.dumps(state)))
    return reply


@app.get("/api/assistant")
def assistant():
    return {"provider": "Groq", "model": MODEL, "version": "3"}


@app.middleware("http")
async def local_cache(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/handbook.pdf")
def handbook():
    return FileResponse(PDF)


app.mount("/", StaticFiles(directory=PDF.parent / "web", html=True), name="web")
