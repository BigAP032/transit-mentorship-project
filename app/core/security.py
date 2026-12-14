"""HTTP Basic Auth: every endpoint needs a login, and changing data needs the operator role.

The users live in the users table, with a salted scrypt hash instead of the password.
Add users with: python create_user.py
"""

import hashlib
import secrets

from fastapi import Depends, HTTPException
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import engine
from app.models import User

# scrypt settings from the OWASP Password Storage Cheat Sheet (N=2^14, r=8, p=5).
# One hash takes about 0.2 s: slow on purpose, so guessing passwords is slow too.
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 5

ROLES = ("viewer", "operator")  # viewer = may read, operator = may also change data
MIN_PASSWORD_LENGTH = 8

# Reads the "Authorization: Basic ..." header. If it's missing, FastAPI answers 401 by itself.
security = HTTPBasic()

# Used when the username doesn't exist, so that answer takes as long as a wrong password
# and nobody can find out which usernames exist from how fast we answer.
DUMMY_SALT = secrets.token_bytes(16)


# Turns a password into its scrypt hash. The same password + salt always gives the same hash,
# but the hash can't be turned back into the password.
def hash_password(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P)


# True if the typed password gives the stored hash. compare_digest takes the same time
# whether the first or the last byte differs (no "timing attack").
def check_password(password, salt, password_hash):
    return secrets.compare_digest(hash_password(password, salt), password_hash)


# Saves a new user with a fresh random salt and the hash of the password (never the password).
# Raises ValueError for an empty or taken username, a short password or an unknown role.
def add_user(session, username, password, role):
    if not username.strip():
        raise ValueError("The username can't be empty")
    if role not in ROLES:
        raise ValueError(f"The role must be one of: {', '.join(ROLES)}")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"The password must be at least {MIN_PASSWORD_LENGTH} characters")
    if session.scalar(select(User).where(User.username == username)) is not None:
        raise ValueError(f"The username {username!r} is already taken")

    salt = secrets.token_bytes(16)
    user = User(username=username, salt=salt, password_hash=hash_password(password, salt), role=role)
    session.add(user)
    session.commit()
    return user


# Lets the request through if the username exists and the password matches, otherwise 401.
# Used on the whole app in main.py, so every endpoint needs a login. Returns the user.
def require_login(credentials: HTTPBasicCredentials = Depends(security)):
    with Session(engine) as session:
        user = session.scalar(select(User).where(User.username == credentials.username))

    # Always hash once, even for an unknown username, so both cases take the same time.
    salt = user.salt if user else DUMMY_SALT
    stored_hash = user.password_hash if user else b""
    right_password = check_password(credentials.password, salt, stored_hash)

    # The same answer for a wrong username and a wrong password.
    if user is None or not right_password:
        raise HTTPException(
            status_code=401,
            detail="Wrong username or password",
            headers={"WWW-Authenticate": "Basic"},  # tells a browser to show its login box
        )
    return user


# Lets the request through only for an operator: no or a wrong login is 401 (from
# require_login), a right login without the operator role is 403. Used on endpoints that change data.
def require_operator(user: User = Depends(require_login)):
    if user.role != "operator":
        raise HTTPException(status_code=403, detail="Only an operator may do this")
    return user
