FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend:/app
WORKDIR /app
# The worker reaches the VMs with ssh (Ansible and the agent tools).
RUN apt-get update && apt-get install -y --no-install-recommends openssh-client \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# O .dockerignore permite apenas o código/configuração necessário.
COPY . .
# Same uid as the host user, so the worker can read the mounted SSH key (mode 600).
ARG SND_UID=10001
RUN useradd --create-home --uid ${SND_UID} snd && chown snd /app/worker/rag
USER snd
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
