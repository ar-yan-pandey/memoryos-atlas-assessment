"""Runs the five assessment tasks plus three extra checks against the LIVE MemoryOS API.

Simulated failures (Task 5) are labelled SIMULATED in the output and the log.
Env vars: MEMORYOS_API_KEY, MEMORYOS_API_URL, MEMORYOS_TEST_OWNER (optional).
"""
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone

import httpx
from memoryos import Memory, MemoryOSError

from atlas_agent.agent import AtlasAgent, Session, STATUS_QUESTION, await_visibility

RUN_ID = uuid.uuid4().hex[:6]
OWNER = os.environ.get("MEMORYOS_TEST_OWNER") or f"atlas_test_user_01_{RUN_ID}"
LOG = open(f"logs/run-{RUN_ID}.jsonl", "w")
results = {}


def log(tag, **kw):
    rec = {"t": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tag": tag, **kw}
    LOG.write(json.dumps(rec, default=str) + "\n"); LOG.flush()
    print(f"[{tag}] " + " ".join(f"{k}={v!r}" for k, v in kw.items()))


def main():
    key, url = os.environ["MEMORYOS_API_KEY"], os.environ["MEMORYOS_API_URL"]
    memory = Memory(api_key=key, base_url=url)
    agent = AtlasAgent(memory, OWNER)
    log("run", owner=OWNER, api_url=url, python=sys.version.split()[0])

    # ---- Task 1: connect, one documented request
    s0 = Session()
    try:
        page = memory.list(external_user_id=OWNER)
        log("task1.list", ok=True, count=len(page.items))
        results[1] = "pass"
    except Exception as e:  # noqa
        log("task1.list", ok=False, err=type(e).__name__)
        results[1] = "fail"; return

    # ---- Task 2: save the preference, wait for the job (verification only)
    save_key = f"{RUN_ID}-pref-bullets"
    t0 = time.monotonic()
    adm = agent.save(s0, "For project Atlas, send status updates as bullet points.", key=save_key)
    log("task2.add", status=adm.status, job_id=adm.job_id, quota=adm.quota_mode)
    job = memory.wait_for_job(adm.job_id, timeout=120, poll_interval=1)
    log("task2.job", status=job.status, memories_created=job.memories_created,
        created_ids=job.created_memory_ids, pending_buffered=job.pending_candidates_buffered,
        seconds=round(time.monotonic() - t0, 1))
    results[2] = "pass" if job.status == "completed" and job.memories_created == 1 else "fail"
    bullets_id = (job.created_memory_ids or [None])[0]

    # ---- Task 3: fresh session, no history, retrieve-before-generate
    s1 = Session()
    assert s1.history == []
    r, attempts, waited = await_visibility(agent, s1, STATUS_QUESTION)
    log("task3.reply", status=r.status, gate=r.gate, attempts=attempts, waited_s=round(waited, 1),
        retrieved=r.retrieved, retrieval_id=r.retrieval_id)
    print("--- reply ---\n" + r.text + "\n-------------")
    results[3] = "pass" if r.status == "answered" and r.text.count("\n- ") >= 3 else "fail"

    # ---- Task 4: correction through the documented follow-up update path
    s2 = Session()
    adm2 = agent.save(s2, "Update: for project Atlas, use a short paragraph for status updates instead.",
                      key=f"{RUN_ID}-pref-paragraph")
    log("task4.add", status=adm2.status, job_id=adm2.job_id)
    job2 = memory.wait_for_job(adm2.job_id, timeout=120)
    log("task4.job", status=job2.status, memories_created=job2.memories_created,
        created_ids=job2.created_memory_ids, pending_buffered=job2.pending_candidates_buffered)
    s3 = Session()
    r2, attempts2, waited2 = await_visibility(agent, s3, STATUS_QUESTION)
    log("task4.reply", status=r2.status, gate=r2.gate, attempts=attempts2, waited_s=round(waited2, 1),
        retrieved=r2.retrieved)
    print("--- reply ---\n" + r2.text + "\n-------------")
    if bullets_id:
        h = httpx.get(f"{url}/v1/memories/{bullets_id}/history",
                      headers={"Authorization": f"ApiKey {key}"}, timeout=30)
        log("task4.history_of_old_memory", http=h.status_code,
            changes=[(d["version_number"], d["change_type"]) for d in h.json().get("data", [])])
    results[4] = "pass" if (r2.status == "answered" and "\n- " not in r2.text and "on track" in r2.text) else "fail"

    # ---- Task 5: fallback + visibility gate
    # 5a. SIMULATED unreachable API: connection refused on a closed local port.
    down = AtlasAgent(Memory(api_key=key, base_url="http://127.0.0.1:9", timeout=2.0), OWNER)
    f1 = down.reply(Session(), STATUS_QUESTION)
    log("task5.SIMULATED_unreachable", status=f1.status, gate=f1.gate, text=f1.text)
    # 5b. SIMULATED timeout: real API, client timeout of 1 ms.
    slow = AtlasAgent(Memory(api_key=key, base_url=url, timeout=0.001), OWNER)
    f2 = slow.reply(Session(), STATUS_QUESTION)
    log("task5.SIMULATED_timeout", status=f2.status, gate=f2.gate)
    # 5c. SIMULATED hold: fake retrieval result carrying memory_visibility, to test the gate.
    from types import SimpleNamespace as NS
    fake = NS(memory_visibility=NS(state="processing", scope="affected_context"), preference_scope_request=None,
              preference_decisions=[], is_passthrough=False, items=[NS(content="stale")], retrieval_id="sim")
    from atlas_agent.agent import memory_gate
    log("task5.SIMULATED_visibility_gate", gate=memory_gate(fake))
    # 5d. LIVE: write one more Atlas preference and record what the real API does with reads afterwards.
    adm3 = agent.save(Session(), "For project Atlas, add a one-line risks section when blocked.",
                      key=f"{RUN_ID}-pref-risks")
    job3 = memory.wait_for_job(adm3.job_id, timeout=120)
    log("task5.LIVE_add_after_paragraph", status=adm3.status, job_status=job3.status,
        created=job3.memories_created, pending_buffered=job3.pending_candidates_buffered)
    q = memory.get(query="How should status updates for project Atlas be formatted?", external_user_id=OWNER)
    cards = list(q.source_reviews or [])
    log("task5.LIVE_read_after_job", hold=(q.memory_visibility.state if q.memory_visibility else None),
        review_cards=[(c.kind, c.actions, c.current_memory_content) for c in cards])
    results[5] = "pass" if (f1.status == "fallback" and f2.status == "fallback" and memory_gate(fake) == "held") else "fail"

    # ---- Task 4b: if the live API raised a source-review card, resolve it with a synthetic user choice
    if cards:
        card = cards[0]
        ans = memory.answer_source_review(review_id=card.id, external_user_id=OWNER,
                                          version=card.version, action="keep_current")
        log("task4b.answer_source_review", action="keep_current", resolved=ans.resolved, next_step=ans.next_step)
        r4, a4, w4 = await_visibility(agent, Session(), STATUS_QUESTION)
        log("task4b.reply_after_review", status=r4.status, attempts=a4, waited_s=round(w4, 1), retrieved=r4.retrieved)
        print("--- reply ---\n" + r4.text + "\n-------------")
        results["4b"] = "pass" if r4.status == "answered" and "on track" in r4.text else "fail"
    else:
        results["4b"] = "not triggered"

    # ---- Extra A: write replay (same key, same payload) and changed payload
    rk = f"{RUN_ID}-replay"
    body = [{"role": "user", "content": "For project Orion, send status updates as a table.",
             "external_turn_id": "o1", "source_kind": "direct_user_input"}]
    a1 = memory.add(external_user_id=OWNER, conversation_id="orion-1", idempotency_key=rk, messages=body)
    a2 = memory.add(external_user_id=OWNER, conversation_id="orion-1", idempotency_key=rk, messages=body)
    log("extraA.replay_same_payload", first=(a1.status, a1.job_id, a1.blocked_reason),
        second=(a2.status, a2.job_id, a2.blocked_reason))
    try:
        memory.add(external_user_id=OWNER, conversation_id="orion-1", idempotency_key=rk,
                   messages=[{**body[0], "content": "different payload"}])
        log("extraA.replay_changed_payload", result="accepted")
    except MemoryOSError as e:
        log("extraA.replay_changed_payload", result="rejected", err=str(e))
    if a1.job_id:
        memory.wait_for_job(a1.job_id, timeout=120)

    # ---- Extra B: project separation by prose (no typed scope available)
    time.sleep(6)
    for proj in ("Atlas", "Orion"):
        q = memory.get(query=f"How should status updates for project {proj} be formatted?", external_user_id=OWNER)
        log("extraB.retrieve", project=proj, hold=q.memory_visibility is not None, items=[i.content for i in q.items])

    # ---- Extra C: explicit scoped preferences (typed project scope) availability
    try:
        memory.add(external_user_id=OWNER, conversation_id="orion-2", idempotency_key=f"{RUN_ID}-typed",
                   messages=[{"role": "user", "content": "Use numbered outlines for project Orion.",
                              "external_turn_id": "x1", "source_kind": "direct_user_input"}],
                   preference_claims=[{"property_key": "response.layout", "value": "numbered outlines",
                                       "applicability": {"kind": "context", "namespace": "project", "key": "orion"},
                                       "turn_index": 0, "quote": "Use numbered outlines for project Orion.",
                                       "commitment": "asserted"}])
        log("extraC.explicit_preferences", result="accepted")
    except MemoryOSError as e:
        log("extraC.explicit_preferences", result="rejected", err=str(e))

    log("summary", results=results)
    memory.close()


if __name__ == "__main__":
    main()
