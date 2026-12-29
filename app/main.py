"""TaskFlow: a to-do list web app with accounts, sharing and an optional AI helper.

Built for the ATF AI Challenge warmup by team Glanris.
"""
import csv
from contextlib import asynccontextmanager
import io
import json
import logging
import os
import re
import time
from collections import defaultdict, deque
from datetime import date, timezone
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_

from . import auth
from .db import Item, SessionLocal, Share, TodoList, User, init_db, utcnow

STATIC_DIR = Path(__file__).parent / "static"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "taskflow"
log = logging.getLogger("taskflow")

# Any OpenAI-compatible chat API works. Defaults to Google Gemini; the old GROQ_API_KEY name still works.
AI_API_KEY = (os.getenv("AI_API_KEY") or os.getenv("GROQ_API_KEY", "")).strip()
AI_MODEL = os.getenv("AI_MODEL", "gemini-3.5-flash")
AI_FALLBACK_MODEL = os.getenv("AI_FALLBACK_MODEL", "gemini-2.5-flash")
AI_URL = os.getenv("AI_URL", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions")

@asynccontextmanager
async def lifespan(_app):
    init_db()
    yield


app = FastAPI(title="TaskFlow", docs_url="/api/docs", redoc_url=None, lifespan=lifespan)


# ---------- middleware ----------

@app.middleware("http")
async def security(request: Request, call_next):
    # Requests that change data must come from our own page (a custom header cannot be
    # set by a form on another site), which blocks cross-site request forgery.
    if request.url.path.startswith("/api/") and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
            return JSONResponse({"detail": "Missing request header."}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )
    return response


# ---------- dependencies ----------

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def current_user(request: Request, db=Depends(get_db)) -> User:
    user = auth.user_for_token(db, request.cookies.get(auth.SESSION_COOKIE))
    if user is None:
        raise HTTPException(401, "Please log in.")
    return user


def accessible_list(db, user: User, list_id: int, owner_only: bool = False) -> TodoList:
    """Return the list if this user may see it. Anyone else gets 404, so ids reveal nothing."""
    todo_list = db.get(TodoList, list_id)
    if todo_list is None:
        raise HTTPException(404, "List not found.")
    if todo_list.owner_id == user.id:
        return todo_list
    if not owner_only and db.query(Share).filter_by(list_id=list_id, user_id=user.id).first():
        return todo_list
    raise HTTPException(404, "List not found.")


def accessible_item(db, user: User, item_id: int) -> Item:
    item = db.get(Item, item_id)
    if item is None:
        raise HTTPException(404, "Item not found.")
    try:
        accessible_list(db, user, item.list_id)
    except HTTPException:
        raise HTTPException(404, "Item not found.")
    return item


def set_session_cookie(request: Request, response: Response, token: str) -> None:
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(auth.SESSION_COOKIE, token, max_age=auth.SESSION_DAYS * 86400,
                        httponly=True, samesite="lax", secure=secure, path="/")


# ---------- schemas ----------

class SignupIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Please enter your name.")
        return v

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not EMAIL_RE.match(v):
            raise ValueError("Please enter a valid email address.")
        return v


class LoginIn(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class PasswordIn(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class ListIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Please give the list a name.")
        return v


class ItemIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    due_date: date | None = None
    priority: int = Field(default=1, ge=0, le=2)

    @field_validator("text")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("The item can't be empty.")
        return v


class ItemPatch(BaseModel):
    text: str | None = Field(default=None, min_length=1, max_length=500)
    notes: str | None = Field(default=None, max_length=5000)
    done: bool | None = None
    due_date: date | None = None
    clear_due_date: bool = False
    priority: int | None = Field(default=None, ge=0, le=2)


class OrderIn(BaseModel):
    ids: list[int] = Field(max_length=2000)


class ShareIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)


# ---------- serializers ----------

def user_out(u: User) -> dict:
    return {"id": u.id, "name": u.name, "email": u.email}


def item_out(i: Item) -> dict:
    return {"id": i.id, "list_id": i.list_id, "text": i.text, "notes": i.notes, "done": i.done,
            "due_date": i.due_date.isoformat() if i.due_date else None, "priority": i.priority,
            "position": i.position,
            "completed_at": i.completed_at.isoformat() if i.completed_at else None}


def list_out(db, lst: TodoList, user: User) -> dict:
    total = db.query(func.count(Item.id)).filter(Item.list_id == lst.id).scalar()
    open_count = db.query(func.count(Item.id)).filter(Item.list_id == lst.id, Item.done.is_(False)).scalar()
    shared_with = db.query(func.count(Share.id)).filter(Share.list_id == lst.id).scalar()
    return {"id": lst.id, "name": lst.name, "position": lst.position,
            "role": "owner" if lst.owner_id == user.id else "editor",
            "owner_name": lst.owner.name, "total": total, "open": open_count,
            "shared_with": shared_with}


# ---------- pages ----------

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"ok": True}


@app.get("/api/config")
def config():
    return {"ai_enabled": bool(AI_API_KEY)}


# ---------- auth ----------

@app.post("/api/auth/signup", status_code=201)
def signup(body: SignupIn, request: Request, response: Response, db=Depends(get_db)):
    if db.query(User).filter_by(email=body.email).first():
        raise HTTPException(409, "An account with this email already exists. Try logging in.")
    user = User(name=body.name, email=body.email, password_hash=auth.hash_password(body.password))
    db.add(user)
    db.commit()
    starter = TodoList(owner_id=user.id, name="My first list", position=0)
    db.add(starter)
    db.commit()
    for pos, text in enumerate(["Tick me off when you're done", "Drag items to reorder them",
                                "Click an item's text to edit it"]):
        db.add(Item(list_id=starter.id, text=text, position=pos))
    db.commit()
    set_session_cookie(request, response, auth.create_session(db, user.id))
    return user_out(user)


@app.post("/api/auth/login")
def login(body: LoginIn, request: Request, response: Response, db=Depends(get_db)):
    email = body.email.strip().lower()
    if auth.limiter.blocked(email):
        raise HTTPException(429, "Too many failed attempts. Please wait 15 minutes and try again.")
    user = db.query(User).filter_by(email=email).first()
    if user is None or not auth.verify_password(body.password, user.password_hash):
        auth.limiter.fail(email)
        raise HTTPException(401, "Wrong email or password.")
    auth.limiter.reset(email)
    set_session_cookie(request, response, auth.create_session(db, user.id))
    return user_out(user)


@app.post("/api/auth/logout")
def logout(request: Request, response: Response, db=Depends(get_db)):
    auth.delete_session(db, request.cookies.get(auth.SESSION_COOKIE))
    response.delete_cookie(auth.SESSION_COOKIE, path="/")
    return {"ok": True}


@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return user_out(user)


@app.post("/api/me/password")
def change_password(body: PasswordChangeIn, user: User = Depends(current_user), db=Depends(get_db)):
    if not auth.verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Your current password is wrong.")
    user.password_hash = auth.hash_password(body.new_password)
    db.merge(user)
    db.commit()
    return {"ok": True}


@app.delete("/api/me")
def delete_account(body: PasswordIn, response: Response, user: User = Depends(current_user),
                   db=Depends(get_db)):
    if not auth.verify_password(body.password, user.password_hash):
        raise HTTPException(400, "That password is wrong.")
    db.query(Share).filter_by(user_id=user.id).delete()
    for lst in db.query(TodoList).filter_by(owner_id=user.id).all():
        db.delete(lst)
    from .db import Session as DbSession
    db.query(DbSession).filter_by(user_id=user.id).delete()
    db.delete(db.get(User, user.id))
    db.commit()
    response.delete_cookie(auth.SESSION_COOKIE, path="/")
    return {"ok": True}


# ---------- lists ----------

@app.get("/api/lists")
def get_lists(user: User = Depends(current_user), db=Depends(get_db)):
    shared_ids = [s.list_id for s in db.query(Share).filter_by(user_id=user.id)]
    lists = (db.query(TodoList)
             .filter(or_(TodoList.owner_id == user.id, TodoList.id.in_(shared_ids)))
             .order_by(TodoList.position, TodoList.id).all())
    return [list_out(db, lst, user) for lst in lists]


@app.post("/api/lists", status_code=201)
def create_list(body: ListIn, user: User = Depends(current_user), db=Depends(get_db)):
    top = db.query(func.max(TodoList.position)).filter_by(owner_id=user.id).scalar()
    lst = TodoList(owner_id=user.id, name=body.name, position=(top or 0) + 1)
    db.add(lst)
    db.commit()
    return list_out(db, lst, user)


@app.patch("/api/lists/{list_id}")
def rename_list(list_id: int, body: ListIn, user: User = Depends(current_user), db=Depends(get_db)):
    lst = accessible_list(db, user, list_id, owner_only=True)
    lst.name = body.name
    db.commit()
    return list_out(db, lst, user)


@app.delete("/api/lists/{list_id}")
def delete_list(list_id: int, user: User = Depends(current_user), db=Depends(get_db)):
    lst = accessible_list(db, user, list_id, owner_only=True)
    db.delete(lst)
    db.commit()
    return {"ok": True}


@app.put("/api/lists/order")
def order_lists(body: OrderIn, user: User = Depends(current_user), db=Depends(get_db)):
    owned = {lst.id: lst for lst in db.query(TodoList).filter_by(owner_id=user.id)}
    for pos, lid in enumerate(body.ids):
        if lid in owned:
            owned[lid].position = pos
    db.commit()
    return {"ok": True}


@app.get("/api/lists/{list_id}/export.csv")
def export_list(list_id: int, user: User = Depends(current_user), db=Depends(get_db)):
    lst = accessible_list(db, user, list_id)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["item", "done", "due_date", "priority", "notes"])
    for i in sorted(lst.items, key=lambda i: (i.done, i.position)):
        writer.writerow([i.text, "yes" if i.done else "no",
                         i.due_date.isoformat() if i.due_date else "",
                         ["low", "normal", "high"][i.priority], i.notes])
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", lst.name).strip("-") or "list"
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{safe}.csv"'})


# ---------- items ----------

@app.get("/api/lists/{list_id}/items")
def get_items(list_id: int, user: User = Depends(current_user), db=Depends(get_db)):
    lst = accessible_list(db, user, list_id)
    items = sorted(lst.items, key=lambda i: (i.done, i.position, i.id))
    return [item_out(i) for i in items]


@app.post("/api/lists/{list_id}/items", status_code=201)
def add_item(list_id: int, body: ItemIn, user: User = Depends(current_user), db=Depends(get_db)):
    lst = accessible_list(db, user, list_id)
    top = db.query(func.max(Item.position)).filter_by(list_id=lst.id).scalar()
    item = Item(list_id=lst.id, text=body.text, due_date=body.due_date, priority=body.priority,
                position=(top or 0) + 1)
    db.add(item)
    db.commit()
    return item_out(item)


@app.patch("/api/items/{item_id}")
def update_item(item_id: int, body: ItemPatch, user: User = Depends(current_user), db=Depends(get_db)):
    item = accessible_item(db, user, item_id)
    if body.text is not None:
        text = body.text.strip()
        if not text:
            raise HTTPException(422, "The item can't be empty.")
        item.text = text
    if body.notes is not None:
        item.notes = body.notes
    if body.done is not None and body.done != item.done:
        item.done = body.done
        item.completed_at = utcnow() if body.done else None
    if body.clear_due_date:
        item.due_date = None
    elif body.due_date is not None:
        item.due_date = body.due_date
    if body.priority is not None:
        item.priority = body.priority
    db.commit()
    return item_out(item)


@app.delete("/api/items/{item_id}")
def delete_item(item_id: int, user: User = Depends(current_user), db=Depends(get_db)):
    item = accessible_item(db, user, item_id)
    db.delete(item)
    db.commit()
    return {"ok": True}


@app.put("/api/lists/{list_id}/items/order")
def order_items(list_id: int, body: OrderIn, user: User = Depends(current_user), db=Depends(get_db)):
    lst = accessible_list(db, user, list_id)
    by_id = {i.id: i for i in lst.items}
    for pos, iid in enumerate(body.ids):
        if iid in by_id:
            by_id[iid].position = pos
    db.commit()
    return {"ok": True}


@app.post("/api/lists/{list_id}/clear-completed")
def clear_completed(list_id: int, user: User = Depends(current_user), db=Depends(get_db)):
    lst = accessible_list(db, user, list_id)
    removed = db.query(Item).filter(Item.list_id == lst.id, Item.done.is_(True)).delete()
    db.commit()
    return {"removed": removed}


@app.get("/api/search")
def search(q: str = "", user: User = Depends(current_user), db=Depends(get_db)):
    q = q.strip()
    if len(q) < 2:
        return []
    shared_ids = [s.list_id for s in db.query(Share).filter_by(user_id=user.id)]
    rows = (db.query(Item, TodoList.name)
            .join(TodoList, Item.list_id == TodoList.id)
            .filter(or_(TodoList.owner_id == user.id, TodoList.id.in_(shared_ids)))
            .filter(Item.text.ilike(f"%{q[:100]}%"))
            .order_by(Item.done, Item.id.desc()).limit(50).all())
    return [{**item_out(i), "list_name": name} for i, name in rows]


# ---------- sharing ----------

@app.get("/api/lists/{list_id}/shares")
def get_shares(list_id: int, user: User = Depends(current_user), db=Depends(get_db)):
    lst = accessible_list(db, user, list_id)
    return {"owner": user_out(lst.owner),
            "members": [user_out(s.user) for s in lst.shares]}


@app.post("/api/lists/{list_id}/shares", status_code=201)
def add_share(list_id: int, body: ShareIn, user: User = Depends(current_user), db=Depends(get_db)):
    lst = accessible_list(db, user, list_id, owner_only=True)
    other = db.query(User).filter_by(email=body.email.strip().lower()).first()
    if other is None:
        raise HTTPException(404, "No TaskFlow account uses that email. Ask them to sign up first.")
    if other.id == user.id:
        raise HTTPException(400, "You already own this list.")
    if db.query(Share).filter_by(list_id=lst.id, user_id=other.id).first():
        raise HTTPException(409, "This list is already shared with them.")
    db.add(Share(list_id=lst.id, user_id=other.id))
    db.commit()
    return user_out(other)


@app.delete("/api/lists/{list_id}/shares/{member_id}")
def remove_share(list_id: int, member_id: int, user: User = Depends(current_user), db=Depends(get_db)):
    lst = accessible_list(db, user, list_id)
    # The owner can remove anyone; a member can only remove themselves (leave the list).
    if lst.owner_id != user.id and member_id != user.id:
        raise HTTPException(404, "List not found.")
    db.query(Share).filter_by(list_id=lst.id, user_id=member_id).delete()
    db.commit()
    return {"ok": True}


# ---------- AI helper ----------

_ai_calls: dict[int, deque] = defaultdict(deque)
AI_LIMIT_PER_HOUR = 20


def _ai_allowed(user_id: int) -> bool:
    q = _ai_calls[user_id]
    now = time.monotonic()
    while q and q[0] < now - 3600:
        q.popleft()
    if len(q) >= AI_LIMIT_PER_HOUR:
        return False
    q.append(now)
    return True


def ai_request_body(prompt: str) -> dict:
    """The request sent to the AI. Gemini and GPT-OSS think first, so keep that short."""
    body = {"model": AI_MODEL, "temperature": 0.3, "max_tokens": 2000,
            "messages": [{"role": "user", "content": prompt}]}
    if AI_MODEL.startswith(("gemini", "openai/gpt-oss")):
        body["reasoning_effort"] = "low"
    return body


def parse_steps(text: str) -> list[str]:
    """Pull a list of short steps out of the model's reply, whatever shape it took."""
    text = text.strip()
    match = re.search(r"\[.*\]", text, re.S)
    steps: list = []
    if match:
        try:
            steps = json.loads(match.group(0))
        except json.JSONDecodeError:
            steps = []
    if not steps:
        steps = [re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line) for line in text.splitlines()]
    clean = []
    for s in steps:
        if isinstance(s, str):
            s = s.strip().strip('"').strip()
            if s:
                clean.append(s[:200])
    return clean[:7]


@app.post("/api/items/{item_id}/breakdown")
def breakdown(item_id: int, user: User = Depends(current_user), db=Depends(get_db)):
    if not AI_API_KEY:
        raise HTTPException(503, "The AI helper isn't switched on for this app.")
    item = accessible_item(db, user, item_id)
    if not _ai_allowed(user.id):
        raise HTTPException(429, "You've used the AI helper a lot this hour. Try again later.")
    prompt = (
        "Break this to-do item into 3 to 6 short, concrete next steps a person can tick off. "
        "Reply with only a JSON array of strings, each under 12 words.\n\n"
        f"To-do item: {item.text}"
    )
    headers = {"Authorization": f"Bearer {AI_API_KEY}"}
    try:
        resp = httpx.post(AI_URL, timeout=45, headers=headers, json=ai_request_body(prompt))
        if resp.status_code == 400:
            # Some models refuse the optional settings. Try once more with only the basics.
            log.warning("AI request refused the extra settings, retrying plainly: %s",
                        " ".join(resp.text.split())[:500])
            resp = httpx.post(AI_URL, timeout=45, headers=headers, json={
                "model": AI_MODEL, "messages": [{"role": "user", "content": prompt}]})
        if resp.status_code in (429, 500, 503) and AI_FALLBACK_MODEL and AI_FALLBACK_MODEL != AI_MODEL:
            # The main model is busy. Try the back-up model once.
            log.warning("AI model %s busy (%s), trying %s", AI_MODEL, resp.status_code, AI_FALLBACK_MODEL)
            resp = httpx.post(AI_URL, timeout=45, headers=headers, json={
                "model": AI_FALLBACK_MODEL, "messages": [{"role": "user", "content": prompt}]})
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"].get("content") or ""
    except httpx.TimeoutException:
        log.warning("AI request timed out after 45 s (model %s)", AI_MODEL)
        raise HTTPException(504, "The AI helper took too long. Please try again in a moment.")
    except httpx.HTTPStatusError as exc:
        log.warning("AI request failed: %s %s", exc.response.status_code, " ".join(exc.response.text.split())[:500])
        raise HTTPException(502, "The AI helper didn't answer. Please try again in a moment.")
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
        log.warning("AI request failed: %r", exc)
        raise HTTPException(502, "The AI helper didn't answer. Please try again in a moment.")
    steps = parse_steps(content)
    if not steps:
        raise HTTPException(502, "The AI helper gave an answer I couldn't use. Please try again.")
    # Insert the steps right after the original item, keeping the rest of the order.
    later = (db.query(Item).filter(Item.list_id == item.list_id, Item.position > item.position)
             .order_by(Item.position).all())
    for offset, other in enumerate(later, start=len(steps) + 1):
        other.position = item.position + offset
    created = []
    for n, step in enumerate(steps, start=1):
        new = Item(list_id=item.list_id, text=step, position=item.position + n, due_date=item.due_date)
        db.add(new)
        created.append(new)
    db.commit()
    return [item_out(i) for i in created]
