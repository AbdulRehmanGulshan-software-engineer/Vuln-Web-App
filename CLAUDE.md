# CLAUDE.md

## Project Context

This is an **intentionally vulnerable** web application (FastAPI + SQLite) built for hands-on security education. It contains 8 deliberate vulnerabilities for students to find, exploit, and fix.

- **Never deploy it** to production or any publicly reachable host.
- **Never "fix" a vulnerability** while working on unrelated tasks. Do so only when a task explicitly asks for remediation.
- All SQL in `auth_service.py` and `auth.py` is built with string concatenation **on purpose**. Do not convert it to parameterized queries.

## Development Commands

```powershell
# From the project root
uv sync
uv run backend/app/main.py

# Or from backend/
cd backend
uv sync
python app/main.py   # with the backend venv activated
```

- The app runs at `http://localhost:3001`. Set the `PORT` env var to override it.
- The database is `vulnerable_app.db` at the project root (git-ignored). To reset it, delete the file and restart. It is recreated automatically.
- Templates are read from disk on every request, so HTML edits show up on refresh without a restart. Python changes need a restart.

## Architecture Overview

```
backend/app/main.py                  App setup: SessionMiddleware, router, static mounts, init_db()
backend/app/api/routes/auth.py       HTTP routes; reads templates from disk per request
backend/app/services/auth_service.py signup() / login() business logic
backend/app/db/session.py            get_db() / init_db(); SQLite path resolved to project root
backend/app/core/security.py         hash_password() / verify_password() (MD5)
frontend/templates/                  login.html, signup.html, dashboard.html (plain HTML, no engine)
frontend/static/css/styles.css       All styling
frontend/static/images/              PUCIT_Logo.png, logixzone-logo.png
```

`main.py` puts `backend/` on `sys.path`, so `from app...` imports work from any launch directory. All file paths (DB, templates, static) are resolved relative to source files, not the working directory.

## Vulnerability Map

| # | Vulnerability | Location | Mechanism |
|---|---------------|----------|-----------|
| 1 | SQL Injection | `services/auth_service.py` `signup()`, `login()`; `api/routes/auth.py` `search_user()` | String-concatenated SQL |
| 2 | Stored XSS | `api/routes/auth.py` `welcome_page()` + `dashboard.html` | `html.replace("{{username}}", username)` with no escaping |
| 3 | Reflected XSS | `api/routes/auth.py` `search_user()` | `q` and row values written raw into HTML |
| 4 | Session Hijacking | `main.py` `SECRET_KEY` | Hardcoded `"super-secret-key-12345"` |
| 5 | Weak Password Storage | `core/security.py` `hash_password()` | MD5, no salt |
| 6 | Exposed Database | `api/routes/auth.py` `download_db()` | `GET /download/db` with no auth |
| 7 | No Rate Limiting | Global (`main.py`) | No throttling middleware |
| 8 | CSRF | Global | No CSRF tokens; state-changing `GET /logout` |

Error responses also leak raw database and exception text (TDD §5.1, item 8).

## Frontend–Backend Integration

- **Signup:** a standard HTML form POST. Success gets a `303` redirect to `/login`. Errors get an HTML response (400/500). Password confirmation is checked client-side only.
- **Login:** `fetch()` POST with `FormData`. The server always returns JSON: `{"success": true, "redirect": "/welcome"}`, or `{"success": false, "error": "..."}` with status 400/401/500. The page JS redirects or shows the error inline.
- **Dashboard:** `/welcome` requires `user_id` in the session. Every `{{username}}` token in `dashboard.html` is replaced server-side.
- **Static files:** `/static/css/*` and `/static/images/*`.
- **Session keys:** `user_id`, `username`, `email` (set on login, cleared on logout).

## Security Education Context

- Educational use only, in isolated or local environments.
- Test only systems you own or are explicitly authorized to test.
- Never use real personal data or real passwords in test accounts.
- See `docs/PRD.md` §6.2–6.3 for the safety guidelines and legal disclaimer.

## Specification Hierarchy

When documents disagree, the higher one wins:

1. `.claude/specs/app-foundation-plan.md`: the implementation plan. Its "Deviations" table lists where it overrides the spec.
2. `.claude/specs/app-foundation.md`: implementation-level behavior, visual design, test cases.
3. `docs/TDD.md`: technical design.
4. `docs/PRD.md`: product requirements and intent.
