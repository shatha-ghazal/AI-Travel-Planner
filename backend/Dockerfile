FROM python:3.12-slim

WORKDIR /srv/backend
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
RUN test -s "$SSL_CERT_FILE"

COPY requirements.lock .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --disable-pip-version-check --timeout 60 --only-binary=:all: -r requirements.lock && pip check
COPY alembic.ini .
COPY migrations ./migrations
COPY app ./app
COPY scripts/seed_admin.py ./scripts/seed_admin.py

USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
