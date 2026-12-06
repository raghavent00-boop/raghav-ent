"""Login, sessions, users and roles."""
import hashlib
import hmac
import os
import secrets
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import SessionLocal, now
from .models import AuthSession, Company, User

SESSION_DAYS = 30
TRIES, LOCKED = 5, timedelta(minutes=15)
FAILED: dict[str, list] = {}  # username -> when its recent wrong passwords came (in memory: a restart forgets them)
# Online, the first visitor would get to make the owner account: with SETUP_CODE set (Render makes one), only
# someone who has the code can. Unset on this laptop.
SETUP_CODE = os.environ.get("SETUP_CODE")
router = APIRouter(prefix="/api")


# ---- passwords (scrypt from the standard library) ----

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    _, salt_hex, digest_hex = stored.split("$")
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1)
    return hmac.compare_digest(digest.hex(), digest_hex)


# ---- dependencies ----

def get_db():
    with SessionLocal() as db:
        yield db


def _token_key(authorization: str | None) -> str | None:
    """Only a hash of each token is stored, so a copied database file cannot log anyone in."""
    token = (authorization or "").removeprefix("Bearer ").strip()
    return hashlib.sha256(token.encode()).hexdigest() if token else None


def current_user(authorization: str | None = Header(None), db: Session = Depends(get_db)) -> User:
    key = _token_key(authorization)
    sess = db.get(AuthSession, key) if key else None
    if not sess or sess.created_at < now() - timedelta(days=SESSION_DAYS):
        raise HTTPException(401, "Please log in again")
    user = db.get(User, sess.user_id)
    if not user or not user.active:
        raise HTTPException(401, "Please log in again")
    db.info["user_id"] = user.id  # so the audit log knows who made each change
    return user


def owner_only(user: User = Depends(current_user)) -> User:
    if user.role != "owner":
        raise HTTPException(403, "Only the owner can do this")
    return user


# ---- request / response shapes ----

Username = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")


class LoginIn(BaseModel):
    username: str
    password: str


class SetupIn(BaseModel):
    username: str = Username
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=6, max_length=200)


class UserIn(SetupIn):
    role: Literal["owner", "accounts", "staff"]


class UserEdit(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    role: Literal["owner", "accounts", "staff"]
    active: bool
    password: str | None = Field(None, min_length=6, max_length=200)  # a new one; left out = unchanged


class UserOut(BaseModel):
    id: str
    username: str
    name: str
    role: str
    active: bool


class LoginOut(BaseModel):
    token: str
    user: UserOut


def _user_out(u: User) -> UserOut:
    return UserOut(id=u.id, username=u.username, name=u.name, role=u.role, active=u.active)


def _start_session(db: Session, user: User) -> LoginOut:
    token = secrets.token_hex(32)
    db.add(AuthSession(token=_token_key(token), user_id=user.id))
    db.commit()
    return LoginOut(token=token, user=_user_out(user))


def _add_user(db: Session, data: UserIn) -> User:
    if db.scalar(select(User.id).where(User.username == data.username)):
        raise HTTPException(409, "That username is taken")
    user = User(
        username=data.username, name=data.name, role=data.role,
        password_hash=hash_password(data.password),
    )
    db.add(user)
    db.flush()
    return user


# ---- routes ----

@router.get("/auth/status")
def status(db: Session = Depends(get_db)):
    return {"needs_setup": not db.scalar(select(func.count()).select_from(User)), "needs_code": bool(SETUP_CODE)}


@router.post("/auth/setup", response_model=LoginOut)
def setup(data: SetupIn, x_setup_code: str = Header(""), db: Session = Depends(get_db)):
    """Create the first owner account. Only works while there are no users."""
    if db.scalar(select(func.count()).select_from(User)):
        raise HTTPException(409, "Setup is already done")
    if SETUP_CODE and not hmac.compare_digest(x_setup_code.encode(), SETUP_CODE.encode()):
        raise HTTPException(403, "Wrong setup code. It is in Render: the app → Environment → SETUP_CODE")
    user = _add_user(db, UserIn(**data.model_dump(), role="owner"))
    db.info["user_id"] = user.id
    return _start_session(db, user)


@router.post("/auth/login", response_model=LoginOut)
def login(data: LoginIn, db: Session = Depends(get_db)):
    # Phase 8: online, anyone can try passwords, so 5 wrong ones lock that username for 15 minutes
    recent = [t for t in FAILED.get(data.username, []) if t > now() - LOCKED]
    if len(recent) >= TRIES:
        raise HTTPException(429, "Too many wrong passwords: try again in 15 minutes")
    user = db.scalar(select(User).where(User.username == data.username))
    if not user or not user.active or not check_password(data.password, user.password_hash):
        if user:  # only real usernames are counted, so the list stays small
            FAILED[data.username] = [*recent, now()]
        raise HTTPException(401, "Wrong username or password")
    FAILED.pop(data.username, None)
    return _start_session(db, user)


@router.post("/auth/logout")
def logout(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    key = _token_key(authorization)
    if key and (sess := db.get(AuthSession, key)):
        db.delete(sess)
        db.commit()
    return {"ok": True}


@router.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return _user_out(user)


@router.get("/users", response_model=list[UserOut])
def list_users(_: User = Depends(owner_only), db: Session = Depends(get_db)):
    return [_user_out(u) for u in db.scalars(select(User).order_by(User.created_at))]


@router.post("/users", response_model=UserOut)
def create_user(data: UserIn, _: User = Depends(owner_only), db: Session = Depends(get_db)):
    user = _add_user(db, data)
    db.commit()
    return _user_out(user)


@router.put("/users/{id}", response_model=UserOut)
def edit_user(id: str, data: UserEdit, me: User = Depends(owner_only), db: Session = Depends(get_db)):
    """Rename, change role, switch off, or set a new password (someone forgot theirs)."""
    user = db.get(User, id)
    if not user:
        raise HTTPException(404, "No such user")
    if user.id == me.id and (data.role != "owner" or not data.active):
        raise HTTPException(400, "You can't take away your own owner access")
    user.name, user.role, user.active = data.name, data.role, data.active
    if data.password:
        user.password_hash = hash_password(data.password)
        FAILED.pop(user.username, None)
    if data.password or not data.active:  # logged out everywhere: an old password or a switched-off user no longer works
        db.query(AuthSession).filter(AuthSession.user_id == user.id).delete()
    db.commit()
    return _user_out(user)


@router.get("/companies")
def companies(_: User = Depends(current_user), db: Session = Depends(get_db)):
    return [{"id": c.id, "name": c.name} for c in db.scalars(select(Company).order_by(Company.name))]


if __name__ == "__main__":  # the owner forgot their password: python -m app.auth <username>, then type a new one
    import getpass
    import sys

    from .db import DATA_DIR, DATABASE_URL, init_db

    init_db(DATA_DIR, DATABASE_URL)
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == (sys.argv[1] if len(sys.argv) > 1 else "")))
        if not user:
            sys.exit("Usage: python -m app.auth <username>   (no user has that username)")
        password = getpass.getpass(f"New password for {user.username} (6 or more characters): ")
        if len(password) < 6 or password != getpass.getpass("Type it again: "):
            sys.exit("Not changed: too short, or the two did not match")
        user.password_hash, user.active = hash_password(password), True
        db.query(AuthSession).filter(AuthSession.user_id == user.id).delete()
        db.commit()
        print(f"Done: {user.username} can log in with the new password.")
