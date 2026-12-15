# Runbook

## Set up

| Need | Version |
|---|---|
| Docker + Docker Compose v2 | for the one-command path |
| *or* Python | 3.11 or 3.12 (wheels for the pinned versions are checked for both) |
| *and* PostgreSQL | 16, with the `pg_trgm` extension (bundled with the official image and with most distributions' contrib package) |

```bash
git clone <repo> && cd <repo>
cp .env.example .env          # edit passwords/DATABASE_URL if needed; never commit .env
```

## Run

**Docker (recommended):**
```bash
GIT_SHA=$(git rev-parse HEAD) docker compose up --build
```
- `db`: PostgreSQL 16 with a persistent volume `pgdata`.
- `init` (`python -m scripts.run_all`, roughly 8–9 min the first time on 2 cores, about 30 s after):
  1. migrations 001–005
  2. data generated and verified against `data/MANIFEST.sha256` (20 s)
  3. bulk load with batch entity assignment per partition (a few minutes, mostly scoring candidate pairs in the 104k history)
  4. the held-back late batches of the test and holdout sets linked through the database path
  5. index benchmark
- `api`: starts after `init` succeeds at http://localhost:8000/docs.
- `web`: the reviewer console at http://localhost:8080, served by nginx, which forwards `/api`, `/health`, `/version` and `/docs` to `api`. It starts at once and shows "API unreachable" until `api` is up.

**Local Python:**
```bash
pip install -r requirements-dev.txt
python -m scripts.run_all              # same steps as the init container
python -m uvicorn app.main:app --port 8000
```

Without Make, every `make <target>` has a `python -m scripts.<name>` equivalent (see `Makefile`).

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgresql://anvaya:anvaya@localhost:5432/anvaya` | PostgreSQL connection |
| `MODEL_VERSION` | `lgbm_v2` | which `models/<version>.{txt,json}` to load |
| `API_KEY` | empty (off) | require `X-API-Key` on `/api/v1/*` |
| `RATE_LIMIT_PER_MINUTE` | `0` (off) | per-client limit on `/api/v1/*`, per worker process |
| `CORS_ORIGINS` | empty | browser origins allowed to call the API |
| `GIT_SHA` | – | reported by `/version` |
| `LOG_LEVEL` | `INFO` | JSON logs to stdout |

## Test

```bash
python -m pytest           # unit tests always; DB/API tests need DATABASE_URL reachable
ruff check src app scripts tests
```
CI (`.github/workflows/ci.yml`) runs lint, migrations and the full test suite against a PostgreSQL service on every push.

## Evaluate and reproduce

```bash
python -m scripts.evaluate --set holdout      # score committed predictions (no DB, no training)
python -m scripts.evaluate --set holdout --error-analysis   # + error analysis (~1 min)
python -m scripts.train && python -m scripts.ablations     # dev-only experiments
python -m scripts.predict --set holdout       # sealed sets: run ONCE at pipeline lock
python -m scripts.benchmark                   # regenerate query plans
```

## Deploy

No live deployment (optional in the brief). To deploy, run the `api` image on any container host with a managed PostgreSQL 16 that allows `pg_trgm`. Set `DATABASE_URL` and `GIT_SHA`, then run `python -m scripts.run_all --skip-benchmark` once as a job before starting the API.

## Troubleshoot

| Symptom | Cause / fix |
|---|---|
| `data does not match the manifest` | Different numpy/pandas than pinned. `pip install -r requirements.txt`, then `python -m scripts.generate_data --force` |
| `/health` returns 503 | Database unreachable: check `DATABASE_URL`, `docker compose ps`, `pg_isready` |
| `permission denied to create extension "pg_trgm"` | Use a superuser once: `CREATE EXTENSION pg_trgm;` (the Docker image user is a superuser) |
| `init` exits with a CHECK violation | A normalisation or generator change produced invalid values. The constraint is doing its job: fix the code, then `python -m scripts.load --reset` |
| Load killed / out of memory | Candidate pairs are scored in chunks of 200k (`src/pipeline.py: CHUNK`); lower it on small machines |
| Want a clean database | `docker compose down -v` (drops the `pgdata` volume), or `python -m scripts.load --reset` |
| Port 5432, 8000 or 8080 busy | Change the left side of `ports:` in `docker-compose.yml` |
| Console says "Console server offline" | The server that served the page stopped (usually `npm run dev` was closed). Keep that terminal open, or use http://localhost:8080 from Docker Compose, then reload |
| Console says "API unreachable" | The console is up but the API is not: wait for `init` to finish (`docker compose logs -f init`), or start the API with `make serve` |
| `/version` shows `commit_sha: unknown` | Start with `GIT_SHA=$(git rev-parse HEAD) docker compose up --build` |
| Re-running ingestion | Safe: `(source_system, source_record_id)` is unique; repeats return the existing assignment |
| A record was linked to the wrong person | `POST /api/v1/records/{id}/detach` with a reason: it moves to a new entity of its own (audited) |
| Two entities are the same person but no review case exists | Ingest is not the tool. Accept a review case if one exists. Otherwise, as an operator, insert a `review_queue` row for one record of each entity and accept it through `PATCH /api/v1/reviews/{id}`, so the merge is locked and audited |
| `401` from `/api/v1/*` | `API_KEY` is set: send `X-API-Key` |
| `429` | `RATE_LIMIT_PER_MINUTE` reached: wait `Retry-After` seconds |
| `422 record rejected by data-quality rule …` | A value violated a database CHECK. The constraint name is in the message and in the `db_rejected_input` log line |
