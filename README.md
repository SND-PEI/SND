# SND

## Correr a API

Com Python 3.11 ou superior, executar na raiz do projeto:

```bash
python3 -m venv backend/.venv
source backend/.venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --app-dir backend --reload
```

Swagger: http://127.0.0.1:8000/docs
