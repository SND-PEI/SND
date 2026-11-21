FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend:/app
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# O .dockerignore permite apenas o código/configuração necessário.
# Inclui alembic.ini quando estiver integrado, sem exigir que já exista.
COPY . .
RUN useradd --create-home --uid 10001 snd
USER snd
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
