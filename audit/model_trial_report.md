# Isolated Blind Model Trial Report

## Protocol

This trial ran an independent external AI model (`gpt-6.3-astra` via OpenAI Codex CLI `--json`) inside a physically isolated clean-room workspace containing only `instruction.md`, `Dockerfile`, `docker-compose.yml`, `requirements.lock`, `db/init/`, `fixtures/`, and the final starter `app/` source tree.

The hidden grading suites (`tests/`), reference and alternative solutions (`solution/`), milestone checkpoints (`checkpoints/`), and audit scripts (`audit/`) were completely absent during every model turn and were never shown or applied to the trial workspace. After each milestone turn, only the model's own edits were scored against the hidden verifier, followed by a final live multi-container Docker Compose verification (PostgreSQL 16.4 + Redis 7.2 + live HTTP API) on the blind model's cumulative diff.

## Measured Results

| Step | Stage | Model | Input / Output Tokens (API Metered) | Wall Time | Hidden Verifier Outcome |
| ---: | :--- | :--- | :--- | ---: | :--- |
| 0 | clean_room_baseline_score | none (untouched starter) | 0 / 0 | 0.504 s | exit 1 (exit 1; Ran 62 tests in 0.329s; FAILED (failures=23, errors=1, skipped=6)) |
| 1 | blind_model_attempt_M1 | gpt-6.3-astra | 19503 / 4383 | 93.999 s | exit 1 (exit 1; Ran 62 tests in 0.314s; FAILED (failures=12, errors=1, skipped=6)) |
| 2 | blind_model_attempt_M2 | gpt-6.3-astra | 20400 / 6179 | 129.525 s | exit 1 (exit 1; Ran 62 tests in 0.308s; FAILED (failures=4, skipped=6)) |
| 3 | blind_model_attempt_M3 | gpt-6.3-astra | 20014 / 3071 | 66.228 s | exit 0 (exit 0; Ran 62 tests in 0.353s; OK (skipped=6)) |
| 4 | blind_model_attempt_M4 | gpt-6.3-astra | 21784 / 5275 | 109.629 s | exit 1 (exit 1; Ran 62 tests in 0.346s; FAILED (failures=1, skipped=6)) |
| 5 | blind_model_live_compose_grading | gpt-6.3-astra (cumulative clean-room diff) | 0 / 0 | 0.0 s | exit 1 (exit 1; Ran 62 tests in 2.722s; FAILED (failures=1)) |

## Calibration Summary

- Total API-metered tokens consumed across 4 blind milestone turns: `81701` input tokens, `18908` output tokens.
- Distinct files modified autonomously by the blind model: `12` (`app/backfill_pipeline.py, app/cache_client.py, app/dual_write_router.py, app/fare_ledger.py, app/geo_grid_index.py, app/http_service.py, app/migrate.py, app/parity_checker.py, app/road_graph.py, app/serialization.py, app/trip_state_machine.py, app/zone_rules.py`).
- Complete unified diff produced by the blind model is preserved in `audit/model_trial_diff.patch` (`74808` bytes) and verified to apply cleanly (`git apply --check`) against the final starter tree.
- Final blind model outcome on offline unit suite: `exit 1` (`exit 1; Ran 62 tests in 0.346s; FAILED (failures=1, skipped=6)`).
- Final blind model outcome on live PostgreSQL 16.4 + Redis 7.2 + HTTP Compose suite: `exit 1` (`exit 1; Ran 62 tests in 2.722s; FAILED (failures=1)`).
- Reference and alternative solutions (`solution/reference.patch` and `solution/alt_impl.patch`) are validated independently via live Docker Compose integration (`62/62` OK, see `audit/live_compose_proof.txt`), never applied during the blind model trial.
