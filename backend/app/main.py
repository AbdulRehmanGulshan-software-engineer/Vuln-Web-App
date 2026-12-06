"""Application entry point.

INTENTIONALLY VULNERABLE — security education lab. Never deploy.

Run from the project root:  uv run backend/app/main.py
Or from backend/:           python app/main.py
"""

import sys
from pathlib import Path

# Make the `app` package importable regardless of the launch directory.
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import FastAPI  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from starlette.middleware.sessions import SessionMiddleware  # noqa: E402

from app.api.routes import auth  # noqa: E402
from app.db.session import init_db  # noqa: E402

PROJECT_ROOT = BACKEND_DIR.parent
STATIC_DIR = PROJECT_ROOT / "frontend" / "static"

# VULNERABILITY #4: Session Hijacking — weak, hardcoded signing secret.
SECRET_KEY = "super-secret-key-12345"

app = FastAPI(title="Vulnerable Web App - Security Lab")
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY)

# VULNERABILITY #7: No Rate Limiting — intentionally no throttling middleware.
# VULNERABILITY #8: CSRF — intentionally no CSRF middleware or tokens.

app.include_router(auth.router)

app.mount("/static/css", StaticFiles(directory=STATIC_DIR / "css"), name="css")
app.mount("/static/images", StaticFiles(directory=STATIC_DIR / "images"), name="images")

init_db()


if __name__ == "__main__":
    import os

    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "3001")))
