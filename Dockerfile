# Image for the Railway demo: Python (FastAPI) + Node (Rivet runner) together.
FROM python:3.11-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends curl ca-certificates \
 && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
 && apt-get install -y --no-install-recommends nodejs \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY web-app/backend/requirements.txt web-app/backend/requirements.txt
RUN pip install --no-cache-dir -r web-app/backend/requirements.txt

COPY web-app/rivet-runner/package.json web-app/rivet-runner/package-lock.json web-app/rivet-runner/
RUN cd web-app/rivet-runner && npm ci --omit=dev

COPY . .

ENV PYTHONUTF8=1 PORT=8000
WORKDIR /app/web-app/backend
# OPENAI_API_KEY, DEMO_PASSWORD and MAX_GENERATIONS_PER_DAY come from Railway variables.
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT}"]
