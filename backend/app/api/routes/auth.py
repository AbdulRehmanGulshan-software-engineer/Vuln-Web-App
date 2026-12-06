"""HTTP route handlers.

INTENTIONALLY VULNERABLE — security education lab. See CLAUDE.md for the
vulnerability map. Do not "fix" unless an exercise asks you to.
"""

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from app.db.session import DB_PATH, get_db
from app.services import auth_service

router = APIRouter()

# routes -> api -> app -> backend -> <project root>
TEMPLATES_DIR = Path(__file__).resolve().parents[4] / "frontend" / "templates"


def load_template(name: str) -> Optional[str]:
    """Read a template from disk on every call (no caching)."""
    try:
        return (TEMPLATES_DIR / name).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def template_not_found(name: str) -> HTMLResponse:
    return HTMLResponse(f"<h1>500</h1><p>Template not found: {name}</p>", status_code=500)


def render_page(name: str) -> HTMLResponse:
    html = load_template(name)
    if html is None:
        return template_not_found(name)
    return HTMLResponse(html)


@router.get("/")
def index():
    return RedirectResponse("/signup", status_code=302)


@router.get("/signup")
def signup_page():
    return render_page("signup.html")


@router.post("/signup")
def signup_post(
    username: str = Form(""),
    email: str = Form(""),
    password: str = Form(""),
):
    # confirm_password is checked client-side only and ignored here.
    return auth_service.signup(username, email, password)


@router.get("/login")
def login_page():
    return render_page("login.html")


@router.post("/login")
def login_post(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
):
    return auth_service.login(request, username, password)


@router.get("/download/db")
def download_db():
    # VULNERABILITY #6: Exposed Database — no authentication check at all.
    get_db().close()  # make sure the file exists
    return FileResponse(
        DB_PATH, filename="vulnerable_app.db", media_type="application/octet-stream"
    )


@router.get("/search")
def search_user(q: str = Query("")):
    if not q.strip():
        return HTMLResponse("<p>Search query is required</p>", status_code=400)

    # VULNERABILITY #1: SQL Injection — q concatenated into the LIKE clauses.
    query = (
        "SELECT username, email FROM users WHERE username LIKE '%" + q
        + "%' OR email LIKE '%" + q + "%'"
    )

    try:
        conn = get_db()
        try:
            rows = conn.execute(query).fetchall()
        finally:
            conn.close()
    except Exception as e:
        # Information leakage: exception text returned to the client.
        return HTMLResponse("Error: " + str(e), status_code=500)

    # VULNERABILITY #3: Reflected XSS — q and row values inserted without escaping.
    html = "<h2>Search results for: " + q + "</h2>"
    if rows:
        html += "<ul>" + "".join(f"<li>{r[0]} ({r[1]})</li>" for r in rows) + "</ul>"
    else:
        html += "<p>No users found</p>"
    return HTMLResponse(html)


@router.get("/welcome")
def welcome_page(request: Request):
    if "user_id" not in request.session:
        return RedirectResponse("/login", status_code=303)

    html = load_template("dashboard.html")
    if html is None:
        return template_not_found("dashboard.html")

    # VULNERABILITY #2: Stored XSS — username substituted without escaping.
    html = html.replace("{{username}}", request.session["username"])
    return HTMLResponse(html)


@router.get("/logout")
def logout(request: Request):
    # VULNERABILITY #8 (CSRF): state-changing GET with no token.
    request.session.clear()
    return RedirectResponse("/login", status_code=303)
