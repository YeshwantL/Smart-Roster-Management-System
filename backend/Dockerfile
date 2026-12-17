FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN addgroup --system app && adduser --system --ingroup app app

COPY --chown=app:app alembic.ini .
COPY --chown=app:app alembic ./alembic
COPY --chown=app:app app ./app

EXPOSE 10000

USER app

CMD ["sh", "-c", "python -m alembic upgrade head && if [ \"${RESET_DEMO_DATA:-false}\" = \"true\" ]; then python -m app.services.seed --reset; elif [ \"${SEED_DEMO_DATA:-false}\" = \"true\" ]; then python -m app.services.seed; fi && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000}"]
