# Compile the browser app once; the runtime image contains no Node development server.
FROM node:24.19.0-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
ENV VITE_PUBLIC_SANDBOX=1
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 UV_NO_CACHE=1
WORKDIR /app
RUN pip install --no-cache-dir uv==0.9.18
COPY backend/pyproject.toml backend/uv.lock /app/backend/
WORKDIR /app/backend
RUN uv sync --locked --no-dev
COPY requirements-production.txt /app/
RUN uv pip install --python .venv/bin/python -r /app/requirements-production.txt
COPY backend/ /app/backend/
COPY seed/ /app/seed/
COPY deploy/ /app/deploy/
COPY --from=frontend /build/dist /app/frontend/dist
ENV PATH="/app/backend/.venv/bin:$PATH" DJANGO_SETTINGS_MODULE=config.production SCREENING_DATA_DIR=/var/data
EXPOSE 10000
CMD ["python", "/app/deploy/serve.py"]
