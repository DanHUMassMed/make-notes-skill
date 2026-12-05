.PHONY: install deploy test test-integration lint format run

install:
	uv sync

deploy:
	uv tool install --force --reinstall .

test:
	uv run pytest -m "not integration"

test-integration:
	uv run pytest -m integration -v

lint:
	uv run ruff check src tests

format:
	uv run ruff format src tests

run:
	uv run macnotes-mcp
