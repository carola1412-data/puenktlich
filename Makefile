.PHONY: install test lint fetch build dashboard sample site

install:
	pip install -e ".[dev]"

test:
	pytest

lint:
	ruff check .
	ruff format --check .

# Real data: roughly 400-600 MB of CSV per day.
fetch:
	puenktlich fetch --last 3

build:
	puenktlich build

dashboard:
	puenktlich dashboard

# Tiny synthetic file, just to see the wiring work without downloading anything.
sample:
	PUENKTLICH_DATA_DIR=data-sample puenktlich build --csv tests/fixtures/sample_istdaten.csv
	PUENKTLICH_DATA_DIR=data-sample puenktlich dashboard

# Demo data through the real pipeline, then serve the static page on http://localhost:8000
site:
	puenktlich demo
	python -m http.server -d site 8000
