.PHONY: dev test lint typecheck check migrate

API = apps/api
WEB = apps/web

dev:
	docker compose up --build

migrate:
	cd $(API) && alembic upgrade head

lint:
	cd $(API) && ruff check . && ruff format --check .
	cd $(WEB) && npm run lint

typecheck:
	cd $(API) && mypy app
	cd $(WEB) && npx tsc --noEmit

test:
	cd $(API) && pytest
	cd $(WEB) && npm test --if-present

check: lint typecheck test
