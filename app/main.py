import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import overview
from app.config import Settings, get_settings
from app.db import Todo, TodoChange, get_session

log = logging.getLogger("uvicorn.error")
STATIC = Path(__file__).parent / "static"

Db = Annotated[Session, Depends(get_session)]
Config = Annotated[Settings, Depends(get_settings)]

app = FastAPI(title="Study Cockpit")
# There is no login, so a foreign website must not be able to read the page
# by pointing its own name at this server (DNS rebinding).
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=[h.strip() for h in get_settings().allowed_hosts.split(",") if h.strip()],
    www_redirect=False,
)


@app.get("/api/overview")
def get_overview(db: Db, config: Config) -> overview.Overview:
    return overview.build(db, datetime.now(UTC), config.timezone, config.demo)


class TodoUpdate(BaseModel):
    done: bool


# PUT, because browsers never let foreign websites send it without asking this server first.
@app.put("/api/todos/{todo_id}", status_code=status.HTTP_204_NO_CONTENT)
def update_todo(todo_id: str, update: TodoUpdate, db: Db) -> None:
    if db.get(Todo, todo_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "To-do not found")
    db.merge(
        TodoChange(todo_id=todo_id, done=update.done, changed_at=datetime.now(UTC), error=None)
    )
    db.commit()


@app.get("/healthz")
def healthz(db: Db, config: Config) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1 FROM sync_state LIMIT 1"))
    except SQLAlchemyError as exc:
        log.warning("Health check: database not ready (%s)", type(exc).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Database not ready") from exc
    return {"status": "ok", "version": config.app_version}


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
