.PHONY: install test lint typecheck check wallclock

PYTHON ?= python3

install:
	$(PYTHON) -m pip install -e ".[dev]"

test:
	$(PYTHON) -m pytest

# import-linter reads .importlinter.
# If it reports "Module 'X' does not exist", the fix is to land module X — never
# to remove it from a contract's source_modules.
lint: wallclock
	$(PYTHON) -m importlinter.cli lint

# Supplementary half of the "no wall clock in policy/" contract: an AST checker,
# because the call sites are attribute accesses import-linter cannot see. It
# replaced a regex that every rename-based bypass walked straight through
# (e.g. `from datetime import datetime as _d; _d.now()`).
wallclock:
	$(PYTHON) scripts/check_wallclock.py covenant/policy

typecheck:
	$(PYTHON) -m mypy

check: lint typecheck test
