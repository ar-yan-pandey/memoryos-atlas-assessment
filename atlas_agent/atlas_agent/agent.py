"""Minimal memory-backed status agent for the MemoryOS assessment.

Flow for every reply: retrieve from MemoryOS first, run the pre-LLM gate
(memory_visibility, scope request, pending decisions, passthrough), and only
then call the responder. If MemoryOS cannot be reached, return a clean fallback
that does not pretend to know the user's preference.
"""
from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

import httpx
from memoryos import Memory, MemoryOSError

ATLAS_FACTS = {  # synthetic project facts
    "project": "Atlas",
    "done": ["API schema frozen", "Auth service deployed to staging"],
    "in_progress": ["Load test at 60% of target traffic"],
    "blocked": ["Waiting on vendor sandbox keys"],
    "next": "Go/no-go review on Friday",
}

STATUS_QUESTION = "Give me a status update on Project Atlas."
PREF_QUERY = "How should status updates for project Atlas be formatted?"


# ---------------------------------------------------------------- gate

def memory_gate(result: Any) -> str:
    """Decision order from the Visibility and fallback docs."""
    if result.memory_visibility is not None:
        return "held"  # processing or unavailable: stop memory-dependent answer
    if result.preference_scope_request is not None:
        return "scope_required"
    if result.preference_decisions:
        return "choice_required"
    if result.is_passthrough:
        return "bypassed"
    return "available" if result.items else "empty"


# ----------------------------------------------------------- responder

def mock_responder(question: str, context: list[str]) -> str:
    """Deterministic stand-in for an LLM. It only reads the retrieved context.

    It looks for a layout preference about Atlas in the retrieved records. If
    the context holds contradictory layouts, it refuses to pick one.
    """
    text = " ".join(context).lower()
    wants_bullets = bool(re.search(r"bullet", text))
    wants_paragraph = bool(re.search(r"paragraph", text))
    f = ATLAS_FACTS
    if wants_bullets and wants_paragraph:
        return "CONFLICT: context holds both a bullet and a paragraph preference; not guessing."
    if wants_bullets:
        return (
            f"Project {f['project']} status:\n"
            + "".join(f"- Done: {x}\n" for x in f["done"])
            + "".join(f"- In progress: {x}\n" for x in f["in_progress"])
            + "".join(f"- Blocked: {x}\n" for x in f["blocked"])
            + f"- Next: {f['next']}"
        )
    if wants_paragraph:
        return (
            f"Project {f['project']} is on track overall. {f['done'][0]} and {f['done'][1].lower()}, "
            f"the {f['in_progress'][0][0].lower() + f['in_progress'][0][1:]}, and we are {f['blocked'][0][0].lower() + f['blocked'][0][1:]}. "
            f"Next up: {f['next']}."
        )
    return f"Project {f['project']}: no saved format preference found, using plain default. " + f["next"] + "."


# --------------------------------------------------------------- agent

@dataclass
class Session:
    """A chat session. A fresh session starts with no history at all."""
    conversation_id: str = field(default_factory=lambda: f"atlas-session-{uuid.uuid4().hex[:8]}")
    history: list[dict] = field(default_factory=list)


@dataclass
class Reply:
    status: str          # answered | processing | unavailable | no_context | selection_required | fallback
    text: str
    gate: str | None = None
    retrieved: list[str] = field(default_factory=list)
    retrieval_id: str | None = None
    visibility: str | None = None


class AtlasAgent:
    def __init__(self, memory: Memory, owner: str,
                 responder: Callable[[str, list[str]], str] = mock_responder):
        self.memory = memory
        self.owner = owner  # stable external_user_id, same across sessions
        self.responder = responder

    def reply(self, session: Session, question: str) -> Reply:
        """One live turn. Never polls or sleeps: retrieval first, then the gate."""
        try:
            result = self.memory.get(query=PREF_QUERY, external_user_id=self.owner)
        except (MemoryOSError, httpx.HTTPError) as exc:
            # Timeout, connection error or API error: state of memory is unknown.
            return Reply("fallback",
                         "I can't reach my memory service right now, so I don't know your usual "
                         "format. Here is a plain update: Project Atlas, next step is the Friday "
                         "go/no-go review. I'll use your saved format once memory is back.",
                         gate="error:" + type(exc).__name__)
        gate = memory_gate(result)
        items = [i.content for i in result.items]
        rid = result.retrieval_id
        if gate == "held":
            state = result.memory_visibility.state
            msg = ("Your memory update is still processing. Please try again shortly."
                   if state == "processing" else
                   "Memory is unavailable for this request right now.")
            return Reply("processing" if state == "processing" else "unavailable", msg, gate, [], rid, state)
        if gate in ("scope_required", "choice_required"):
            return Reply("selection_required", "I need you to pick which saved preference applies first.", gate, [], rid)
        if gate in ("bypassed", "empty"):
            return Reply("no_context", self.responder(question, []), gate, [], rid)
        # Only here do we build the model request from retrieved context.
        text = self.responder(question, items)
        session.history.append({"role": "user", "content": question})
        session.history.append({"role": "assistant", "content": text})
        return Reply("answered", text, gate, items, rid)

    def save(self, session: Session, text: str, key: str | None = None):
        """Admit one direct user statement. Returns the AddResult (queued != applied)."""
        return self.memory.add(
            external_user_id=self.owner,
            conversation_id=session.conversation_id,
            idempotency_key=key or str(uuid.uuid4()),
            messages=[{
                "role": "user", "content": text,
                "external_turn_id": f"{session.conversation_id}-t{len(session.history)+1}",
                "source_kind": "direct_user_input",
            }],
        )


def await_visibility(agent: AtlasAgent, session: Session, question: str,
                     timeout: float = 60.0, interval: float = 2.0) -> tuple[Reply, int, float]:
    """Verification helper only (NOT for live turns): re-ask until the hold clears.

    Returns (reply, attempts, seconds waited). Production code should show the
    'still processing' message and let the user retry instead.
    """
    start = time.monotonic()
    attempts = 0
    while True:
        attempts += 1
        r = agent.reply(session, question)
        if r.status != "processing" or time.monotonic() - start > timeout:
            return r, attempts, time.monotonic() - start
        time.sleep(interval)
