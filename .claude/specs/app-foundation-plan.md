# Implementation Plan — App Foundation

**Inputs:** `docs/PRD.md`, `docs/TDD.md`, `.claude/specs/app-foundation.md` (the "spec")
**Branch:** `feature/app-foundation`
**Output of this plan:** a running, intentionally vulnerable FastAPI + SQLite web app on port 3001

> ⚠️ **The vulnerabilities in this plan are intentional.** This is a security-education lab.
> Every SQL statement in `auth_service.py` and `auth.py` MUST be built with **string
> concatenation**, never with parameterized queries (`?` placeholders), an ORM, or escaping.
> Do not "fix" anything listed in the vulnerability map below while implementing it.

---

## 0. Vulnerability Map (what each phase must deliberately introduce)

| # | Vulnerability | Introduced in | Mechanism |
|---|---------------|---------------|-----------|
| 1 | SQL Injection | Phase 4 (`auth_service.py` signup + login); Phase 5 (`auth.py` search) | SQL built by `+` string concatenation |
| 2 | Stored XSS | Phase 5 (`/welcome`) + Phase 7 (`dashboard.html`) | `html.replace('{{username}}', username)`, no escaping |
| 3 | Reflected XSS | Phase 5 (`/search`) | `q` interpolated raw into the HTML response |
| 4 | Session Hijacking | Phase 6 (`main.py`) | `SECRET_KEY = "super-secret-key-12345"` hardcoded |
| 5 | Weak Password Storage | Phase 3 (`security.py`) | `hashlib.md5(...).hexdigest()`, no salt |
| 6 | Exposed Database | Phase 5 (`/download/db`) | `FileResponse` with no session check |
| 7 | No Rate Limiting | Global (Phase 6) | No throttling middleware or dependency added anywhere |
| 8 | CSRF | Global (Phases 5–7) | No CSRF tokens; no `SameSite=strict`; GET `/logout` |

---

## Phase 1: Project Structure

### Files / directories to create

```text
backend/
├── pyproject.toml
└── app/
    ├── __init__.py            (empty)
    ├── main.py
    ├── core/
    │   ├── __init__.py        (empty)
    │   └── security.py
    ├── db/
    │   ├── __init__.py        (empty)
    │   └── session.py
    ├── services/
    │   ├── __init__.py        (empty)
    │   └── auth_service.py
    └── api/
        ├── __init__.py        (empty)
        └── routes/
            ├── __init__.py    (empty)
            └── auth.py

frontend/
├── templates/
│   ├── login.html
│   ├── signup.html
│   └── dashboard.html
└── static/
    ├── css/
    │   └── styles.css
    └── images/                (already present: PUCIT_Logo.png, logixzone-logo.png)
```

### `backend/pyproject.toml`

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "vulnerable-app-backend"
version = "0.1.0"
description = "Intentionally vulnerable FastAPI app for security education"
requires-python = ">=3.9"
dependencies = [
    "fastapi>=0.109.0",
    "uvicorn>=0.27.0",
    "python-multipart>=0.0.6",
    "itsdangerous>=2.0.0",
]

[project.optional-dependencies]
dev = ["pytest"]

[tool.hatch.build.targets.wheel]
packages = ["app"]
```

### Notes
- The root `pyproject.toml` / `uv.lock` (already committed) are left as-is. They already
  contain the same runtime deps, so `uv run backend/app/main.py` from the repo root works.
- `.gitignore` already ignores `*.db`, `.venv/`, `__pycache__/`, so `vulnerable_app.db` and a
  possible `backend/.venv/` are never committed.

---

## Phase 2: Database Layer — `backend/app/db/session.py`

- **Path resolution:** `DB_PATH = Path(__file__).resolve().parents[3] / "vulnerable_app.db"`
  (`db → app → backend → <project root>`). This is independent of the working directory.
- **Schema DDL** (module constant):
  ```sql
  CREATE TABLE IF NOT EXISTS users (
      id       INTEGER PRIMARY KEY AUTOINCREMENT,
      username TEXT UNIQUE,
      email    TEXT,
      password TEXT
  )
  ```
- `get_db() -> sqlite3.Connection`
  - `sqlite3.connect(DB_PATH, check_same_thread=False)`
  - `conn.row_factory = sqlite3.Row`
  - Re-executes the `CREATE TABLE IF NOT EXISTS` DDL on every call, so a DB file deleted at
    runtime is recreated with its table on the next request (spec RB-02, EC-07).
  - Returns the connection. Callers commit and close.
- `init_db() -> None`: opens via `get_db()`, executes DDL, commits, closes. Called once at
  import time from `main.py` (Phase 6).
- Docstrings on module and both functions (PRD §4.4).

---

## Phase 3: Security Utilities — `backend/app/core/security.py`

```python
import hashlib

def hash_password(password: str) -> str:
    """VULNERABILITY #5: MD5, no salt, no KDF."""
    return hashlib.md5(password.encode("utf-8")).hexdigest()

def verify_password(plain: str, hashed: str) -> bool:
    """Compare MD5 hexdigests (plain string equality, not constant-time)."""
    return hash_password(plain) == hashed
```

- `verify_password` exists for completeness and for students to fix. `login()` still
  compares inside the SQL `WHERE` clause (that is what makes the SQLi bypass work), so
  `verify_password` is not on the login path.

---

## Phase 4: Business Logic — `backend/app/services/auth_service.py`

Imports: `sqlite3`, `Request`, `RedirectResponse`, `HTMLResponse`, `JSONResponse`,
`get_db`, `hash_password`.

### `signup(username: str, email: str, password: str) -> Response`

1. **Validate:** if any of `username.strip()`, `email.strip()`, `password` is empty →
   `HTMLResponse('<p>All fields are required</p><a href="/signup">Back to signup</a>', 400)`.
2. `hashed = hash_password(password)`.
3. **Build INSERT by concatenation (VULNERABILITY #1 — intentional):**
   ```python
   query = ("INSERT INTO users (username, email, password) VALUES ('"
            + username + "', '" + email + "', '" + hashed + "')")
   ```
4. `conn = get_db(); conn.execute(query); conn.commit()` inside `try / finally conn.close()`.
5. **Errors:**
   - `sqlite3.IntegrityError` → `HTMLResponse('<p>Username already exists</p><a href="/signup">Back to signup</a>', 400)`.
     Uniqueness is enforced only by the DB constraint. There is no pre-check `SELECT` (spec BR-06).
   - Any other `sqlite3.Error` → `HTMLResponse(f'<p>Registration failed: {e}</p><a href="/signup">Back to signup</a>', 500)`.
     The raw DB error text is deliberately leaked (TDD §5.1 #8).
6. **Success:** `RedirectResponse("/login", status_code=303)`.
   - Must be **303**. The default 307 would make the browser re-POST the form to `/login`.

### `login(request: Request, username: str, password: str) -> JSONResponse`

1. **Validate:** if `username.strip()` or `password` is empty →
   `JSONResponse({"success": False, "error": "Username and password are required"}, 400)`.
2. `hashed = hash_password(password)`.
3. **Build SELECT by concatenation (VULNERABILITY #1 — intentional):**
   query = ("SELECT * FROM users WHERE username = '" + username
            + "' AND password = '" + hashed + "'")
   - The PRD payload `' OR '1'='1' --` comments out the password check and returns the first row.
4. `row = conn.execute(query).fetchone()` inside `try / finally conn.close()`.
   - `sqlite3.Error` → `JSONResponse({"success": False, "error": f"Database error: {e}"}, 500)`.
5. **No row** → `JSONResponse({"success": False, "error": "Invalid username or password"}, 401)`.
6. **Match:** set the session from the **DB row**, not the input:
   ```python
   request.session["user_id"]  = row["id"]
   request.session["username"] = row["username"]
   request.session["email"]    = row["email"]
   ```
   → `JSONResponse({"success": True, "redirect": "/welcome"})` (200).
   The frontend redirects with `window.location.href = data.redirect`.

---

## Phase 5: Route Handlers — `backend/app/api/routes/auth.py`

- `router = APIRouter()`. All routes live on this single router.
- Paths:
  `TEMPLATES_DIR = Path(__file__).resolve().parents[4] / "frontend" / "templates"`
  (`routes → api → app → backend → <project root>`). `DB_PATH` is imported from `app.db.session`.
- Helper `load_template(name) -> str | None`: reads `TEMPLATES_DIR / name` (UTF-8) **on every
  call**, with no caching (spec RB-05). Returns `None` if the file is missing. Route handlers turn
  `None` into `HTMLResponse(f"<h1>500</h1><p>Template not found: {name}</p>", 500)` (spec EC-06).
- Form params are declared as `Form("")` and the query param as `Query("")`, so empty or missing
  input reaches the app's own validation instead of FastAPI's 422.

| Route | Handler | Behavior |
|-------|---------|----------|
| `GET /` | `index()` | `RedirectResponse("/signup", status_code=302)` |
| `GET /signup` | `signup_page()` | `HTMLResponse(load_template("signup.html"))` |
| `POST /signup` | `signup_post(username=Form(""), email=Form(""), password=Form(""))` | `return auth_service.signup(username, email, password)` (`confirm_password` is ignored) |
| `GET /login` | `login_page()` | `HTMLResponse(load_template("login.html"))` |
| `POST /login` | `login_post(request, username=Form(""), password=Form(""))` | `return auth_service.login(request, username, password)` |
| `GET /download/db` | `download_db()` | **VULNERABILITY #6:** no session check. Call `get_db().close()` first so the file exists, then `FileResponse(DB_PATH, filename="vulnerable_app.db", media_type="application/octet-stream")` |
| `GET /search` | `search_user(q=Query(""))` | See below |
| `GET /welcome` | `welcome_page(request)` | See below |
| `GET /logout` | `logout(request)` | `request.session.clear()` → `RedirectResponse("/login", status_code=303)`. GET with no token is part of VULNERABILITY #8 |

### `/search` (VULNERABILITIES #1 and #3)

1. If `q.strip() == ""` → `HTMLResponse("<p>Search query is required</p>", 400)`.
2. Build the query by concatenation (intentional):
   ```python
   query = ("SELECT username, email FROM users WHERE username LIKE '%" + q
            + "%' OR email LIKE '%" + q + "%'")
   ```
3. Execute and `fetchall()`. On **any** `Exception e` → `HTMLResponse("Error: " + str(e), 500)`
   (exception text exposed).
4. Build HTML **without escaping** (reflected XSS):
   ```text
   html = "<h2>Search results for: " + q + "</h2>"
   rows → "<ul>" + "".join(f"<li>{r[0]} ({r[1]})</li>" for r in rows) + "</ul>"
   no rows → "<p>No users found</p>"
   ```
5. Return `HTMLResponse(html)` (200). This is an unstyled fragment with no shared header.

### `/welcome` (VULNERABILITY #2)

1. `if "user_id" not in request.session: return RedirectResponse("/login", status_code=303)`.
2. `html = load_template("dashboard.html")`. If missing → 500 response.
3. `html = html.replace("{{username}}", request.session["username"])`. Raw replacement, no
   `html.escape` (stored XSS).
4. `return HTMLResponse(html)`.

---

## Phase 6: Application Entry Point — `backend/app/main.py`

1. **sys.path bootstrap (top of file, before any `app.*` import):**
   ```python
   import sys
   from pathlib import Path
   BACKEND_DIR = Path(__file__).resolve().parents[1]
   if str(BACKEND_DIR) not in sys.path:
       sys.path.insert(0, str(BACKEND_DIR))
   ```
   This makes `from app...` resolve for `uv run backend/app/main.py` (from the root) and for
   `python app/main.py` (from `backend/`).
2. `PROJECT_ROOT = BACKEND_DIR.parent` and `STATIC_DIR = PROJECT_ROOT / "frontend" / "static"`.
3. `app = FastAPI(title="Vulnerable Web App - Security Lab")`.
4. **VULNERABILITY #4:**
   ```python
   SECRET_KEY = "super-secret-key-12345"   # intentionally weak and hardcoded
   app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY)
   ```
   Use the default cookie name `session`, default max-age, and no `https_only`.
5. `app.include_router(auth.router)`.
6. Static mounts:
   ```python
   app.mount("/static/css",    StaticFiles(directory=STATIC_DIR / "css"),    name="css")
   app.mount("/static/images", StaticFiles(directory=STATIC_DIR / "images"), name="images")
   ```
7. `init_db()` is called at module level, after imports and before the server starts.
8. **VULNERABILITY #7:** no rate-limiting middleware, dependency, or lockout. Leave this absent on purpose.
9. Entrypoint:
   ```python
   if __name__ == "__main__":
       import os, uvicorn
       uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "3001")))
   ```
   Pass the `app` object, not an import string, so it works regardless of the working directory.

---

## Phase 7: Frontend Templates — `frontend/templates/*.html`

All templates are **static HTML files** read from disk. There is no template engine. Each one
links `/static/css/styles.css` and includes the shared header:

```html
<header class="app-header">
  <div class="app-title">Vulnerable Web App <span>Security Lab</span></div>
  <div class="header-logos">
    <img src="/static/images/PUCIT_Logo.png" alt="PUCIT">
    <img src="/static/images/logixzone-logo.png" alt="LogixZone">
  </div>
</header>
```

No template contains a CSRF token or hidden anti-forgery field (VULNERABILITY #8).

### `login.html`
- `.auth-container` 50/50 split.
  - **Left `.auth-left`:** gradient panel with badge `SECURITY LAB`, heading `Welcome Back`,
    description, three ✓ bullets, and two decorative `.circle` divs (spec §5.3.2 copy, verbatim).
  - **Right `.auth-right`:** `.auth-form` (max 400px) with title `Sign In`, subtitle, `username` and
    `password` inputs (`required`), `<div id="error-message" class="error-message" role="alert">`,
    a `Login` button, and the link `Don't have an account? Sign up`.
- **Inline JS:**
  ```js
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    btn.disabled = true; btn.textContent = "Signing in...";
    try {
      const res  = await fetch("/login", { method: "POST", body: new FormData(form) });
      const data = await res.json();
      if (data.success) { window.location.href = data.redirect; return; }
      showError(data.error); passwordInput.value = "";
    } catch { showError("Something went wrong. Please try again."); }
    finally { btn.disabled = false; btn.textContent = "Login"; }
  });
  ```
  `showError` sets the text with `textContent` and adds the `.visible` class. The client branches
  on `data.success`, not on the HTTP status.

### `signup.html`
- Same split-screen, header, gradient and circles. Left copy: `Join the Lab` plus its description.
- `<form id="signup-form" method="POST" action="/signup">`. This is a standard submit, not fetch.
- Fields in order: `username` (text), `email` (email), `password`, `confirm_password`. All `required`.
- `<div id="password-error" class="field-error"></div>` goes directly below the confirm input.
- **Inline JS:** on submit, if `password !== confirm_password`, call `preventDefault()`, set
  `Passwords do not match`, and add `.input-error` to the confirm input. An `input` listener on
  both password fields clears the error.
- Bottom link: `Already have an account? Log in`.

### `dashboard.html`
- `<body class="dashboard-body">`, then the shared header.
- **Hero banner** `.hero` (gradient `#1a237e → #3949ab`):
  - Left: title **`Security Vulnerability Lab`** and the subtitle.
  - Right: `Logged in as <strong>{{username}}</strong>` and `<a href="/logout" class="btn-logout">Logout</a>`.
- `<main class="dashboard-content">` (max 1100px):
  - **Mission card:** `Your Mission` and `Hello {{username}}, this application contains 8 …`.
    This is the second `{{username}}` occurrence.
  - `<h3 class="section-label">Vulnerabilities to Discover</h3>`.
  - `.vuln-grid` with 8 `.vuln-card` elements, each with a `.tag .tag-<type>` pill, a title and a
    description. Order and copy follow spec §5.5.4 (SQLi, XSS, XSS, Session, Crypto, Exposed,
    Brute Force, CSRF).
  - `.steps` with 3 `.step-card` elements: numbered `.step-number` badges 1–3 for Find, Exploit
    and Mitigate (spec §5.5.5 copy).
- The `{{username}}` tokens are plain text in the file. They are substituted server-side only (Phase 5).

---

## Phase 8: Styling — `frontend/static/css/styles.css`

Implement spec §5 exactly. Suggested file order:

1. **Reset and base:** `box-sizing`, font stack `"Segoe UI", system-ui, -apple-system, sans-serif`,
   body 0.9rem/400, color `#1e293b`, `padding-top: 70px`.
2. **CSS custom properties** for the colors in spec §5.1.3 and §5.1.4: `#1a237e`, `#3949ab`,
   `#283593`, `#0f172a`, `#eef1f8`, `#ffffff`, `#1e293b`, `#475569`, `#64748b`, `#c5cae9`.
3. **Header:** fixed, 70px, white, `1px solid #e2e8f0` bottom border, shadow
   `0 2px 10px rgba(26,35,126,0.08)`, logos 54×54 `object-fit: contain`.
4. **Auth layout:** `.auth-container` grid `1fr 1fr`, `min-height: calc(100vh - 70px)`.
   - `.auth-left`: gradient `135deg, #0d1b5e, #1a237e, #283593`. Badge, 2rem/800 heading,
     `#c5cae9` text, ✓ bullets.
   - `.circle-1` / `.circle-2`: `rgba(255,255,255,0.07)`.
   - `.auth-right` / `.auth-form`: max 400px.
5. **Forms:** labels 0.82rem/600. Inputs use `#f8f9ff` background, `1.5px solid #c5cae9` border and
   8px radius; on focus the border becomes `#3949ab` with glow `0 0 0 3px rgba(57,73,171,0.12)`.
   `.btn-primary` is full-width with `#1a237e` background (hover `#3949ab`, active `#283593`),
   1rem/600 text and 8px radius.
6. **Feedback:** `.error-message` (`#fef2f2` background, `#fecaca` border, `#991b1b` text, hidden
   until `.visible`). `.field-error` is `#dc2626`. `.input-error` sets the border color.
7. **Dashboard:**
   - `.dashboard-body` background `#eef1f8`.
   - `.hero` gradient. `.btn-logout` uses `rgba(255,255,255,0.15)` with a `rgba(255,255,255,0.3)` border.
   - `.mission-card`: 12px radius, hover-style shadow.
   - `.section-label`: 0.8rem/700, uppercase.
   - `.vuln-grid`: 2 columns. `.vuln-card`: 10px radius; hover adds shadow
     `0 4px 16px rgba(26,35,126,0.10)` and `translateY(-2px)`.
   - `.tag` pills (6px radius) with the 7 color pairs from spec §5.5.4.
   - `.steps`: 3 columns. `.step-card` has `#1a237e` background; `.step-number` is a circular 34px badge.
8. **Typography scale:** main 2rem/800, section 1.4rem/700, form 1.7rem/700, card 0.95rem/700,
   body 0.9rem/400, labels 0.82rem/600, buttons 1rem/600.
9. **Responsive** (spec §5.6):
   - `≤900px`: auth stacks to 1 column with the left panel on top.
   - `≤768px`: vuln grid and steps go to 1 column, the hero stacks, logos are 40px, the title
     `<span>` is hidden.
   - `≤480px`: logos are 32px and content padding is 1.25rem.

---

## Phase 9: `CLAUDE.md` (project root)

Sections to include:

1. **Project context:** intentionally vulnerable FastAPI + SQLite lab for security education.
   Never deploy it, and never "fix" vulnerabilities unless a task explicitly asks for it.
2. **Development commands:**
   - From the root: `uv sync`, then `uv run backend/app/main.py`.
   - From `backend/`: `uv sync`, then `python app/main.py`.
   - The app runs at `http://localhost:3001` (`PORT` env var to override).
   - Reset the DB by deleting `vulnerable_app.db` and restarting.
3. **Architecture overview:** `main.py` (app, middleware, mounts) → `api/routes/auth.py` (HTTP) →
   `services/auth_service.py` (logic) → `db/session.py` (SQLite). `core/security.py` handles hashing.
   Templates are read from disk per request.
4. **Vulnerability map:** the table from section 0 of this plan, with file and function locations.
5. **Frontend–backend integration:**
   - Signup is a form POST that gets a 303 redirect or an HTML error.
   - Login uses fetch and receives JSON `{success, redirect | error}`.
   - The dashboard gets `{{username}}` substitution.
   - Static files are served under `/static/css` and `/static/images`.
6. **Security education context:** ethical-use rules and the "do not deploy" warning (PRD §6.2–6.3).
7. **Specification hierarchy:** `.claude/specs/app-foundation.md` (implementation detail) >
   `docs/TDD.md` (technical design) > `docs/PRD.md` (product intent). This plan documents the known
   deviations from the spec.

---

## Phase 10: Testing and Validation

Run all steps from the project root with `uv run backend/app/main.py`. Also confirm
`cd backend && python app/main.py` starts (sys.path bootstrap check).

1. **Boot:** the server listens on `0.0.0.0:3001`, and `vulnerable_app.db` is created at the project root.
2. **Pages load:**
   - `GET /` → 302 to `/signup`.
   - `GET /signup` and `GET /login` → 200 with the header, logos and split layout.
   - `GET /static/css/styles.css` and `GET /static/images/PUCIT_Logo.png` → 200.
3. **Signup flow:**
   - Mismatched passwords show the inline error and send no request.
   - A valid signup returns 303 to `/login`.
   - Repeating it returns 400 `Username already exists`.
   - Blank fields (sent via curl) return 400 `All fields are required`.
4. **Login flow:**
   - Valid credentials return JSON `success: true`, set the `session` cookie and land on `/welcome`.
   - A wrong password returns 401 and the error shows inline with no reload.
   - Blank fields return 400.
5. **Session protection:**
   - `/welcome` without a cookie returns 303 to `/login`.
   - `/welcome` with a garbage `session` cookie returns 303 to `/login` (no 500).
   - The dashboard shows the username in the hero and the mission card, with no literal `{{username}}` left.
6. **Logout:** `GET /logout` returns 303 to `/login`, and a following `GET /welcome` returns 303 to `/login`.
7. **Exposed DB:** `curl -o out.db http://localhost:3001/download/db` without a cookie downloads a
   valid SQLite file containing MD5 password hashes.
8. **Search reflection:**
   - `/search?q=lab` lists matching users.
   - `/search?q=<b>x</b>` renders bold text, which shows `q` is reflected unescaped.
   - `/search?q=` returns 400.
9. **Vulnerability smoke checks** (TDD §7.1):
   - SQLi login bypass with `admin' OR '1'='1' --`.
   - Stored XSS with the username `<img src=x onerror=alert('XSS')>`.
   - A session cookie replayed after logout restores access.
   - Rapid repeated logins are never throttled.
10. **Persistence:** after a restart, existing users can still log in. If the DB file is deleted
    while the server runs, the next signup recreates it.
11. **Template hot reload:** editing `dashboard.html` shows up on refresh without a restart. A
    renamed template returns 500 `Template not found`.

Optional: encode steps 2–8 as `pytest` tests using FastAPI `TestClient` (dev extra).

---

## Deviations from `.claude/specs/app-foundation.md`

This plan follows the latest instructions. The spec should be updated to match in a follow-up.

| # | Spec says | Plan does | Reason |
|---|-----------|-----------|--------|
| D-1 | GAP-03: app package at the repo root | `backend/app/` + `backend/pyproject.toml` (hatchling) | Matches TDD §6.5 and the latest instructions |
| D-2 | §6.2 login error key `message` | Login error key is **`error`** (`data.error`) | Latest instructions |
| D-3 | FR-05: search uses bound parameters | `/search` SQL is built by string concatenation, and exception text is returned | Latest instructions (extra SQLi surface) |
| D-4 | §5.5.1 hero title `Security Lab Dashboard` | Hero title `Security Vulnerability Lab` | Latest instructions |
| D-5 | RB-01: init on startup | `init_db()` is called at `main.py` module level | Same effect; latest instructions |
| D-6 | TC-01: "3xx" for `/` | Exactly 302 | Latest instructions |
