# One command: `make run` -> venv, pinned deps, full test suite, 50-account x 2-year simulation + audit.
PY      ?= python3
VENV    := .venv
BIN     := $(VENV)/bin
export PYTHONPATH := src

.PHONY: run test sim bench docker docker-run clean

run: $(VENV)/.installed
	$(BIN)/python -m pytest
	$(BIN)/python -m pms.cli run

$(VENV)/.installed: requirements.txt requirements-dev.txt
	$(PY) -m venv $(VENV)
	$(BIN)/pip install --quiet --no-deps -r requirements-dev.txt
	touch $@

test: $(VENV)/.installed
	$(BIN)/python -m pytest

sim: $(VENV)/.installed
	$(BIN)/python -m pms.cli run

bench: $(VENV)/.installed
	$(BIN)/python -m pms.cli bench

docker:
	docker build -t yubi-pms .

docker-run: docker
	docker run --rm yubi-pms

clean:
	rm -rf $(VENV) .pytest_cache results/audit_log.jsonl results/nav.npz
