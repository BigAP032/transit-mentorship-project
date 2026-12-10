"""HTTP Basic Auth: the operator login that protects the endpoints that change data."""

import os
import secrets

from fastapi import Depends, HTTPException
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from load_env import load_env

# The operator's username and password come from .env, so they're not in the code.
load_env()

# Reads the "Authorization: Basic ..." header. If it's missing, FastAPI answers 401 by itself.
security = HTTPBasic()


# Lets the request through if the login matches OPERATOR_USERNAME and OPERATOR_PASSWORD
# from .env, otherwise answers 401. Used as Depends(require_operator) on endpoints that change data.
def require_operator(credentials: HTTPBasicCredentials = Depends(security)):
    username = os.environ.get("OPERATOR_USERNAME", "")
    password = os.environ.get("OPERATOR_PASSWORD", "")

    # compare_digest takes the same time whether the first or the last letter is wrong,
    # so nobody can guess the login from how fast we answer (a "timing attack").
    # Both are checked before the "if", so a wrong username doesn't answer faster either.
    right_username = secrets.compare_digest(credentials.username.encode("utf-8"), username.encode("utf-8"))
    right_password = secrets.compare_digest(credentials.password.encode("utf-8"), password.encode("utf-8"))

    # If .env has no username or password, nobody gets in (not even with an empty login).
    if not (username and password and right_username and right_password):
        raise HTTPException(
            status_code=401,
            detail="Wrong username or password",
            headers={"WWW-Authenticate": "Basic"},  # tells a browser to show its login box
        )
    return credentials.username
