"""
Guard for the public demo (Railway).

Both checks are off unless their environment variable is set, so running
locally works exactly as before.

- DEMO_PASSWORD: asks for a password (HTTP Basic, any user name) on every page.
- MAX_GENERATIONS_PER_DAY: caps how many letters /api/generate can make per
  day (UTC), so nobody can spend the OpenAI key without limit.
"""
import base64
import json
import os
import secrets
from datetime import datetime, timezone

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response


class DemoGuard(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        self.password = os.getenv("DEMO_PASSWORD") or None
        limit = os.getenv("MAX_GENERATIONS_PER_DAY")
        self.limit = int(limit) if limit else None
        self.day = None
        self.used = 0

    def _authorized(self, request) -> bool:
        header = request.headers.get("authorization", "")
        if not header.lower().startswith("basic "):
            return False
        try:
            _, _, given = base64.b64decode(header[6:]).decode("utf-8").partition(":")
        except Exception:
            return False
        return secrets.compare_digest(given, self.password)

    async def dispatch(self, request, call_next):
        if self.password and not self._authorized(request):
            return Response(
                "Senha necessária.",
                status_code=401,
                headers={"WWW-Authenticate": 'Basic realm="Case Enter demo"'},
            )

        if self.limit is not None and request.method == "POST" and request.url.path == "/api/generate":
            today = datetime.now(timezone.utc).date()
            if today != self.day:
                self.day, self.used = today, 0
            body = await request.body()
            try:
                wanted = len(json.loads(body or b"{}").get("client_ids", []))
            except ValueError:
                wanted = 1
            if self.used + wanted > self.limit:
                return JSONResponse(
                    {"detail": f"Limite diário da demo atingido ({self.limit} cartas). Tente amanhã."},
                    status_code=429,
                )
            self.used += wanted

        return await call_next(request)
