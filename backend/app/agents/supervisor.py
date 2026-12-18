"""
Supervisor -- the routing brain of the LangGraph pipeline (graph.py).

Every worker node (process_topics, verify) hands control back to the
supervisor node, and the supervisor decides what runs next by looking at
the shared state. graph.py turns that decision into a conditional edge
(`add_conditional_edges`), so the path through the graph is chosen at run
time, not hard-wired.

Routing rules (deterministic on purpose -- routing a regulated workflow with
an LLM would make the path itself non-reproducible and hard to audit):

1. Topics waiting to be processed            -> "process_topics"
2. Raw findings not yet verified             -> "verify"
3. A topic ended with ZERO verified findings, and the retry budget is not
   spent                                     -> re-queue only those topics with
                                                a wider retrieval window (k)
                                                and go back to "process_topics"
4. Otherwise                                 -> "report"

Rule 3 is the self-correction loop: a topic with no verified finding almost
always means retrieval missed the relevant clause (so the Impact Agent cited
nothing usable and the Verifier dropped it). Retrying just those topics with
k=20 instead of k=12 is cheap and bounded by MAX_RETRY_ROUNDS, so the graph
can never loop forever.

This module has no LLM or vector-store imports, so the routing logic is unit
tested in isolation (backend/tests/test_supervisor.py).
"""

DEFAULT_K = 12
RETRY_K = 20
MAX_RETRY_ROUNDS = 1


def weak_topics(topics: list[str], verified_findings: list[dict]) -> list[str]:
    """Topics that ended up with no verified finding at all."""
    covered = {f.get("topic") for f in verified_findings}
    return [t for t in topics if t not in covered]


def decide_next(state: dict) -> dict:
    """Returns the state update for the supervisor node. Always contains
    `next_step`; may also re-queue topics for a retry round."""
    if state.get("pending_topics"):
        return {"next_step": "process_topics"}

    if state.get("unverified"):
        return {"next_step": "verify"}

    weak = weak_topics(state.get("topics", []), state.get("verified_findings", []))
    retry_round = state.get("retry_round", 0)
    if weak and retry_round < MAX_RETRY_ROUNDS:
        return {
            "next_step": "process_topics",
            "pending_topics": weak,
            "retrieval_k": RETRY_K,
            "retry_round": retry_round + 1,
        }

    return {"next_step": "report"}
