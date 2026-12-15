# Convenience shortcuts. Every target is also runnable as `python -m scripts.<name>` (no Make needed).
PY ?= python
# sealed set for predict / evaluate, e.g. make evaluate SET=test
SET ?= holdout
.PHONY: up data train ablations predict evaluate load incremental benchmark serve test lint all

up:          ## everything in Docker: db + init + api on :8000
	GIT_SHA=$$(git rev-parse HEAD) docker compose up --build
data:        ## generate the synthetic data (or verify it against the manifest)
	$(PY) -m scripts.generate_data
train:       ## train on dev_train, tune thresholds on dev_val -> models/
	$(PY) -m scripts.train
ablations:   ## ablation study on dev_val -> reports/ablations_dev_val.json
	$(PY) -m scripts.ablations
predict:     ## sealed-set predictions (run once, at pipeline lock) -> predictions/  [SET=holdout|test]
	$(PY) -m scripts.predict --set $(SET)
evaluate:    ## score committed predictions (+ error analysis) -> reports/<set>_results.json  [SET=holdout|test]
	$(PY) -m scripts.evaluate --set $(SET) --error-analysis
load:        ## bulk load PostgreSQL with records and entities
	$(PY) -m scripts.load
incremental: ## link the held-back late batch through the database path
	$(PY) -m scripts.run_incremental
benchmark:   ## EXPLAIN (ANALYZE, BUFFERS) before/after every index -> reports/query_plans/
	$(PY) -m scripts.benchmark
serve:       ## API on :8000 (docs at /docs)
	$(PY) -m uvicorn app.main:app --host 0.0.0.0 --port 8000
test:        ## all tests (DB tests skip without DATABASE_URL)
	$(PY) -m pytest
lint:
	ruff check src app scripts tests
all: data train ablations predict evaluate
