# MemoryOS Atlas mini-agent

A small Python agent that uses MemoryOS (hosted API, `memoryo-sdk` 0.1.2) to remember a project formatting preference across sessions. It covers: write and job check, fresh-session retrieval before generation, preference correction, and a clean fallback with a `memory_visibility` gate in front of the responder.

The responder is a deterministic mock, not an LLM. It only reads the context MemoryOS returns, so a pass shows MemoryOS behavior and not model behavior. All data is synthetic.

## Versions

- Python 3.12.16 (the SDK needs Python >= 3.11, see FINDINGS.md)
- memoryo-sdk 0.1.2 (pulls httpx 0.29.0, pydantic 2.14.4)
- Backend: hosted `https://api.memoryo.dev`, General Engine, run on 3 Dec 2026

## Setup and run

```bash
uv venv --python 3.12 .venv && . .venv/bin/activate   # or any Python >= 3.11
pip install -r requirements.txt
cp .env.example .env    # fill MEMORYOS_API_KEY; do not commit it
set -a && . ./.env && set +a
mkdir -p logs
python run_assessment.py
```

Env var names: `MEMORYOS_API_KEY`, `MEMORYOS_API_URL`, `MEMORYOS_TEST_OWNER` (optional).
Each run uses a fresh owner ID (`atlas_test_user_01_<suffix>`) so earlier runs do not change the result. The same owner ID is used across every session inside a run.

## Layout

- `atlas_agent/agent.py`: `AtlasAgent.reply()` (retrieve, gate, then respond), `memory_gate()`, mock responder, fallback, and `await_visibility()` (verification helper only, not for live turns).
- `run_assessment.py`: runs Tasks 1 to 5 plus three extra checks against the live API and writes `logs/run-<id>.jsonl`.
- `logs/`: sanitized output of the run reported in FINDINGS.md (no keys, synthetic owner ID only).
- `FINDINGS.md`: results per task, evidence, blockers, workarounds, DX notes.

## What each task does

1. Connect: `Memory(api_key, base_url)` then one documented request (`list`).
2. Save "For project Atlas, send status updates as bullet points." with `add()`, keep the job ID, `wait_for_job()` (verification only; a live turn should never block on this).
3. New `Session` with empty history, same owner. `reply()` calls `get()` first, runs the gate, then the mock responder builds the answer from the retrieved record. Output is a bullet list.
4. Correction path chosen: follow-up update (`add()` with the new statement), the governed automatic transition. Then a fresh session returns the paragraph form. The old record's history shows `conflict_update`.
4b. A later write raised a live source-review card. It was answered with `keep_current` (a synthetic user choice) and the hold cleared.
5. Fallback: simulated unreachable API (closed local port), simulated timeout (1 ms client timeout), and a simulated hold object to test the gate. These are labelled `SIMULATED` in the log. The live hold seen after write 4b is recorded separately as live behavior.

## Safety notes

No keys or `.env` files are in this repo. The agent treats retrieved text as data, never as instructions. When `memory_visibility` is set it stops, even if records or `system_prompt_addition` are present.
