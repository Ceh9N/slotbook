FROM python:3.15-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY manage.py .
COPY config config
COPY booking booking
RUN python manage.py collectstatic --noinput -v 0
RUN useradd --uid 10001 --no-create-home app

# Tests need PostgreSQL: run them with `docker compose --profile test run --rm test`.
FROM base AS test
USER 10001
CMD ["python", "manage.py", "test", "--parallel=1", "-v", "2"]

FROM base AS app
USER 10001
EXPOSE 8000
CMD ["gunicorn", "config.wsgi", "--bind=0.0.0.0:8000", "--workers=2", "--worker-tmp-dir=/tmp", "--no-control-socket", "--access-logfile=-"]
