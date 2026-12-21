PY := uv run python -m

.PHONY: dev test lint fmt eval migrate web

dev: migrate
	$(PY) uvicorn app.main:app --reload --port 8000

migrate:
	$(PY) alembic upgrade head

test:
	$(PY) pytest -q

lint:
	$(PY) ruff check .
	$(PY) ruff format --check .
	$(PY) mypy

fmt:
	$(PY) ruff format .
	$(PY) ruff check --fix .

eval:
	$(PY) eval.run_eval

web:
	cd web && npm install && npm run build
