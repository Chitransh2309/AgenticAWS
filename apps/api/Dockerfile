FROM python:3.12-slim

WORKDIR /app

# Built from the repo root (see docker-compose.yml) so this can also install
# the sibling packages/agentic_core package -- apps/api is a thin adapter
# over it (plan §10/§18), not a standalone codebase.
COPY packages/agentic_core /packages/agentic_core
COPY apps/api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir -e /packages/agentic_core

COPY apps/api/ .

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload --reload-dir /app --reload-dir /packages/agentic_core"]
