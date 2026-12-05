# One command: `make run` -> venv, pinned deps, full test suite, 50-account x 2-year simulation + audit.
PY      ?= python3
VENV    := .venv
BIN     := $(VENV)/bin
export PYTHONPATH := src

.PHONY: run test sim bench docker docker-run clean dashboard dashboard-build dashboard-dev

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

# Dashboard: Python backend (stdlib http.server) + prebuilt React app from dashboard/dist.
# Loads the last `make run` output from results/ (runs the simulation first if there is none).
PORT ?= 8000
dashboard: $(VENV)/.installed
	@test -f results/summary.json -a -f results/nav.npz -a -f results/audit_log.jsonl || $(BIN)/python -m pms.cli run
	$(BIN)/python -m pms.server --port $(PORT)

# Rebuild the React app (needs Node >= 20.19 and npm). Not needed to view it: dashboard/dist is committed.
dashboard-build:
	cd dashboard && npm ci && npm run build

# Hot-reload UI on :5173 that proxies /api to the backend on :8000 (run `make dashboard` in another terminal).
dashboard-dev:
	cd dashboard && npm ci && npm run dev

docker:
	docker build -t yubi-pms .

docker-run: docker
	docker run --rm yubi-pms

clean:
	rm -rf $(VENV) .pytest_cache results/audit_log.jsonl results/nav.npz
