.PHONY: install lint typecheck test check eval clean

install:
	pip install -e ".[dev]"
	pre-commit install

lint:
	ruff check logfix tests
	ruff format --check logfix tests

typecheck:
	mypy --strict logfix

test:
	pytest -q

check: lint typecheck test

eval:
	@echo "Evaluation not implemented yet (Phase 5)"

clean:
	rm -rf .mypy_cache .ruff_cache .pytest_cache htmlcov .coverage
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true