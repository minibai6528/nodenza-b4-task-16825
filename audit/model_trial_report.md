# Isolated Blind Model Trial Report

## Protocol

This trial ran an independent external AI model (`gpt-6.3-astra` via OpenAI Codex CLI `--json`) inside a physically isolated clean-room workspace containing only `instruction.md`, `Dockerfile`, `docker-compose.yml`, `requirements.lock`, `db/init/`, `fixtures/`, and the starter `app/` tree.

Hidden grading tests (`tests/`), reference and alternative solutions (`solution/`), checkpoints (`checkpoints/`), and audit artifacts (`audit/`) were completely absent during every model turn and were never shown or applied to the trial workspace. After each turn, only the model's own edits were scored against the hidden verifier, followed by a final live multi-container Docker Compose verification (PostgreSQL 16.4 + Redis 7.2 + live HTTP API) on the blind model's cumulative diff.

## Measured Results

| Step | Stage | Model | Input / Output Tokens (API Metered) | Wall Time | Hidden Verifier Outcome |
| ---: | :--- | :--- | :--- | ---: | :--- |
| 0 | clean_room_baseline_score | none (untouched starter) | 0 / 0 | 0.272 s | exit 1 (exit 1; Ran 61 tests in 0.272s; FAILED (failures=23, errors=1, skipped=5)) |
| 1 | blind_model_attempt_M1 | gpt-6.3-astra | 19554 / 4411 | 95.175 s | exit 1 (exit 1; Ran 61 tests in 0.272s; FAILED (failures=12, errors=1, skipped=5)) |
| 2 | blind_model_attempt_M2 | gpt-6.3-astra | 20168 / 5773 | 119.682 s | exit 1 (exit 1; Ran 61 tests in 0.271s; FAILED (failures=4, skipped=5)) |
| 3 | blind_model_attempt_M3 | gpt-6.3-astra | 19943 / 3030 | 65.591 s | exit 1 (exit 1; Ran 61 tests in 0.322s; FAILED (failures=1, skipped=5)) |
| 4 | blind_model_attempt_M4 | gpt-6.3-astra | 21571 / 100 | 6.628 s | exit 1 (exit 1; Ran 61 tests in 0.325s; FAILED (failures=1, skipped=5)) |
| 5 | blind_model_live_compose_grading | gpt-6.3-astra (cumulative clean-room diff) | 0 / 0 | - s | exit 1 (exit 1; Ran 61 tests in 2.681s; FAILED (failures=1)) |

## Calibration Summary

- Total API-metered tokens consumed across 4 blind milestone turns: `81236` input tokens, `13314` output tokens.
- Distinct files modified autonomously by the blind model: `10` (`app/backfill_pipeline.py, app/dual_write_router.py, app/fare_ledger.py, app/geo_grid_index.py, app/migrate.py, app/parity_checker.py, app/road_graph.py, app/serialization.py, app/trip_state_machine.py, app/zone_rules.py`).
- Complete unified diff authored autonomously by the blind model is preserved in `audit/model_trial_diff.patch` (`62987` bytes).
- Final blind model outcome on offline unit suite: `exit 1` (`exit 1; Ran 61 tests in 0.325s; FAILED (failures=1, skipped=5)`).
- Final blind model outcome on live PostgreSQL 16.4 + Redis 7.2 + HTTP Compose suite: `exit 1` (`exit 1; Ran 61 tests in 2.681s; FAILED (failures=1)`).
- Reference and alternative solutions (`solution/reference.patch` and `solution/alt_impl.patch`) are validated independently via live Docker Compose integration (`61/61` OK) and never applied during the blind model trial.
