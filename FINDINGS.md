# Findings

Run date: 3 Dec 2026. Hosted API `https://api.memoryo.dev`, General Engine, Python 3.12.16, memoryo-sdk 0.1.2 (httpx 0.29.0, pydantic 2.14.4). Responder: deterministic mock (no LLM). Synthetic data only. Evidence is in `logs/run-04d1df.jsonl` (and the console copy in `logs/run-output.txt`). Job and memory IDs below come from that log.

## Result per task

| Task | Result | Evidence |
| --- | --- | --- |
| 1. Connect and one documented request | Passed | `task1.list` ok. One blocker on the way: the SDK needs Python >= 3.11 (see friction 1). |
| 2. Save and job result | Passed | `add()` returned `queued`, job `96ce30e2-316b-4f8d-ac6a-9ddb23a7694c` completed in 6.1 s with 1 memory created (`6ff46b89-8ab3-4b81-9a21-8b12a22b75e1`). |
| 3. Fresh-session recall | Passed | New `Session` with empty history, same owner. Retrieved record: "For project Atlas, send status updates as bullet points." Reply was a bullet list built from that record. |
| 4. Preference correction | Passed (path: follow-up update, governed automatic transition) | Job `b2f63238-...` created memory `33c377a9-...`. Old record history: v1 `created`, v2 `conflict_update`. Fresh session retrieval returned only the paragraph preference, reply was a short paragraph. The Conflicts tab in the dashboard still showed 0 afterwards. |
| 4b. Review card (live, not planned) | Passed | A later write ("add a one-line risks section when blocked") completed with 0 memories created and 1 pending candidate buffered. The next read returned `memory_visibility.state = unavailable` plus one `restate_source` card (actions keep_current / restate / dismiss). I answered `keep_current` as a synthetic user. The hold cleared on the next read. |
| 5. Fallback and visibility gate | Passed (simulated failures) | SIMULATED unreachable API (closed local port) and SIMULATED timeout (1 ms client timeout): both returned the fallback reply, no model call. SIMULATED hold object: gate returned `held`. These are not live API behavior. The live hold in 4b is the live evidence. |

## Form grid (as it appears on the submission form)

The brief says a 5-row grid matching Tasks 1 to 5. The live form shows 4 rows with different names. Mapping used:

- Setup and access: Passed.
- Project separation and switching: Blocked. Typed project scope (explicit preferences) returned `explicit preferences unavailable` on the hosted backend. Prose-only attempt: a retrieval for "project Atlas" and one for "project Orion" each returned both projects' records (`extraB.retrieve`).
- Pending-state and failure handling: Passed (4b live hold and review, 5 simulated failures).
- Replay or stale replacement: Passed for replay. Same idempotency key and payload returned the same job ID (`1b9a1d6f-...`, status moved queued to processing). Same key with a changed payload was rejected with `memory add replay mismatch`. Stale replacement: not attempted, it needs the explicit preference contract, which is unavailable.

## Main finding

Project separation cannot be tested or relied on on the hosted backend today.

- Expected (docs, scoped preferences page): an `add()` with `preference_claims` and a project `applicability` stores a scoped preference, and a read with `preference_context` returns only that project's value.
- Actual: `add()` with `preference_claims` raises `MemoryOSError: explicit preferences unavailable`.
- Without typed scope, a plain read about Atlas returned the Orion preference too.
- Repro: `python run_assessment.py`, look for `extraC.explicit_preferences` and `extraB.retrieve` in the log.

## Friction points

1. Python version is not documented where you need it. `pip install memoryo-sdk==0.1.2` on Python 3.10 fails with "No matching distribution found (from versions: none)". PyPI metadata says `Requires-Python >=3.11`. Neither the quickstart, the Get started page nor the dashboard snippet say so. Workaround: `uv venv --python 3.12`.
2. A hold is hard to act on. During `memory_visibility`, `system_prompt_addition` says context is withheld but still contains the stored values (verified on a read right after a job completed). A client that only reads `system_prompt_addition` would use held text. Also, a plain extra preference ("add a one-line risks section when blocked") put the whole Atlas context into `unavailable` until a card was answered, with no conflicting statement in sight.
3. Stored memories are raw sentences, not normalized facts. The paragraph preference is stored as "Update: for project Atlas, use a short paragraph for status updates instead." including "Update:" and "instead". Any model that reads it later sees an edit instruction instead of a clean current fact.

Smaller things seen: after creating the organization the sign-in task page went blank and I had to open the dashboard URL by hand; the sign-up page says "we'll invite you when your workspace is ready" but access was immediate; the Conflicts tab showed 0 conflicts after a `conflict_update` and an open review card; History endpoint needs `Authorization: ApiKey <key>` and answers 401 to `Bearer` (documented, but easy to miss).

## Highest-value fix before onboarding a B2B client

Make project scoping work by default on hosted workspaces (enable explicit preferences, or scope by an `agent_id` or project field). A client with more than one project would otherwise see one project's rules applied to another, and today the only guard is a docs note.

## Time (approximate, agent working time)

- Setup (sign-up, email verification, org, API key, Python 3.12 env): about 8 minutes
- Integration (agent, gate, runner): about 10 minutes
- Debugging and exploring (history, replay, scoped preferences, review card): about 8 minutes
- Blocked: about 1 minute (job and hold waits; the Python 3.10 install failure cost about 1 minute and is counted under setup)
- Total: about 27 minutes. Blocked time is separate from the other categories.

## Cost

No LLM was called by my code. MemoryOS used `gpt-4o-mini` for extraction (job metadata). Cost to me is not shown. The write response reported budget_remaining_pct moving from 1.0 to 0.9988 after about 10 writes. Unknown otherwise.

## AI assistance

100% of the code was written by an AI assistant (Instinct). See the submission form for the full disclosure.

## Limits of this run

One run, one workspace, mock responder. Simulated failures are marked in the log. Nothing here verifies model-level behavior.
