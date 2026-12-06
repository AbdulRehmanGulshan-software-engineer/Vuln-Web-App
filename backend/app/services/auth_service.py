"""Authentication business logic (signup and login).

INTENTIONALLY VULNERABLE — security education lab.
All SQL in this module is built with string concatenation on purpose
(VULNERABILITY #1: SQL Injection). Do not "fix" unless an exercise asks you to.
"""

import sqlite3

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app.core.security import hash_password
from app.db.session import get_db

BACK_TO_SIGNUP = '<a href="/signup">Back to signup</a>'


def signup(username: str, email: str, password: str) -> Response:
    """Register a new user.

    Returns a 303 redirect to /login on success, or an HTML error response.
    """
    if not username.strip() or not email.strip() or not password:
        return HTMLResponse("<p>All fields are required</p>" + BACK_TO_SIGNUP, status_code=400)

    hashed = hash_password(password)

    # VULNERABILITY #1: SQL Injection — user input concatenated into the query.
    query = (
        "INSERT INTO users (username, email, password) VALUES ('"
        + username + "', '" + email + "', '" + hashed + "')"
    )

    conn = get_db()
    try:
        conn.execute(query)
        conn.commit()
    except sqlite3.IntegrityError:
        # Uniqueness is enforced only by the UNIQUE constraint (no pre-check SELECT).
        return HTMLResponse("<p>Username already exists</p>" + BACK_TO_SIGNUP, status_code=400)
    except sqlite3.Error as e:
        # Information leakage: raw database error text is returned to the client.
        return HTMLResponse(f"<p>Registration failed: {e}</p>" + BACK_TO_SIGNUP, status_code=500)
    finally:
        conn.close()

    # 303 so the browser follows with GET (307 would re-POST the form to /login).
    return RedirectResponse("/login", status_code=303)


def login(request: Request, username: str, password: str) -> JSONResponse:
    """Authenticate a user and populate the session.

    Always returns JSON; the login page's fetch() handler performs the redirect.
    """
    if not username.strip() or not password:
        return JSONResponse(
            {"success": False, "error": "Username and password are required"}, status_code=400
        )

    hashed = hash_password(password)

    # VULNERABILITY #1: SQL Injection — e.g. username `' OR '1'='1' --` bypasses the password.
    query = (
        "SELECT * FROM users WHERE username = '" + username
        + "' AND password = '" + hashed + "'"
    )

    conn = get_db()
    try:
        row = conn.execute(query).fetchone()
    except sqlite3.Error as e:
        return JSONResponse({"success": False, "error": f"Database error: {e}"}, status_code=500)
    finally:
        conn.close()

    if row is None:
        return JSONResponse(
            {"success": False, "error": "Invalid username or password"}, status_code=401
        )

    # Session values come from the matched DB row, not from the submitted input.
    request.session["user_id"] = row["id"]
    request.session["username"] = row["username"]
    request.session["email"] = row["email"]

    return JSONResponse({"success": True, "redirect": "/welcome"})
