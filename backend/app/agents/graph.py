"""
LangGraph orchestration for the 6-agent pipeline, with a human-in-the-loop
(HITL) approval gate via LangGraph's native `interrupt()`.

State is a typed dict updated node-by-node, saved by a checkpointer after
each step -- so a run can resume from a `thread_id` after a crash or while
waiting on human approval, and a follow-up question can re-run just the
node(s) it needs instead of the whole graph.

Graph shape (supervisor pattern -- workers always hand control back to the
supervisor, which picks the next node through a conditional edge):

  START -> supervisor --(conditional edge)--+--> process_topics --> supervisor
                                            +--> verify ---------> supervisor
                                            +--> report --> human_approval --> finalize --> END

  process_topics: Retrieval + Diff + Impact per pending topic, concurrently
  verify:         Verifier Agent on the not-yet-verified findings
  supervisor:     rule-based router (supervisor.py); re-queues topics that got
                  zero verified findings for ONE retry with a wider retrieval
                  window, then routes to report
  report:         Report Agent, deterministic templating
  human_approval: interrupt() -- pauses for approve/reject
  finalize:       approved -> output_guardrails re-check; rejected -> withheld
"""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import TypedDict


def _ts() -> str:
    """[HH:MM:SS] prefix for progress logs -- lets you see the run is alive vs stuck."""
    return datetime.now().strftime("%H:%M:%S")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "documents"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "retrieval"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
# backend/ root -- so `app.guardrails...` resolves as the same package main.py
# uses, not a second flat-imported module identity (would break isinstance
# checks on OutputGuardrailViolation in FastAPI's exception handler).
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt

from app.core.config import get_settings
from app.guardrails.output_guardrails import OutputGuardrailViolation, validate_report

from report_agent import compile_report
from supervisor import DEFAULT_K, decide_next

# The LLM / vector-store agents are imported lazily inside _agents(), so the
# graph wiring and the supervisor routing can be built and tested without
# NVIDIA keys or a Chroma index (see backend/tests/test_graph_flow.py).

TOPICS = [
    "Default Loss Guarantee (DLG) cap and structure",
    "Key Fact Statement (KFS) disclosure requirements",
    "Cooling-off / look-up period for digital loans",
    "Reporting to Central Information Management System (CIMS)",
    "Grievance redressal and Lending Service Provider (LSP) responsibilities",
    "Data collection, storage and consent requirements",
]


class AnalysisState(TypedDict):
    circular_ref: str
    policy_text: str
    topics: list[str]
    diffs: list[dict]
    raw_findings: list[dict]
    verified_findings: list[dict]
    report: str
    approval_status: str  # "pending" | "approved" | "rejected"
    approval_feedback: str
    # --- supervisor routing state ---
    pending_topics: list[str]  # topics the next process_topics run must handle
    retrieval_k: int  # retrieval window for that run (widened on retry)
    retry_round: int  # how many retry rounds the supervisor has spent
    unverified: list[dict]  # raw findings from the latest run, not yet verified
    next_step: str  # the supervisor's routing decision
    keyword_topics: list[str]  # topics retrieved by the BM25 fallback, disclosed in the memo


# Module-level singletons -- built once, not re-initialized on every node call.
_retrieval = None
_diff_agent = None
_impact_agent = None
_verifier = None


def _agents():
    global _retrieval, _diff_agent, _impact_agent, _verifier
    if _retrieval is None:
        from diff_agent import DiffAgent
        from impact_agent import ImpactAgent
        from retrieval_agent import RetrievalAgent
        from verifier_agent import VerifierAgent

        _retrieval = RetrievalAgent()
        _diff_agent = DiffAgent()
        _impact_agent = ImpactAgent()
        _verifier = VerifierAgent()
    return _retrieval, _diff_agent, _impact_agent, _verifier


# Biggest speed win in the pipeline: topics are fully independent (different
# chunks, no shared state), but used to run one at a time -- ~945s of a
# 16m26s production run was pure sequential waiting. Now run concurrently;
# a mid-run retry already redid every topic from scratch either way, so
# this loses no resilience. 6 = all topics at once, up to 12 concurrent
# LLM calls (diff+impact x 6); NVIDIA's tier is credit-pool, not per-minute.
TOPIC_CONCURRENCY = 6


def process_topics_node(state: AnalysisState) -> dict:
    """Processes all topics concurrently (they previously ran one by one).
    Diff and impact still run in parallel within each topic, as before;
    the topics just no longer wait on each other."""
    retrieval, diff_agent, impact_agent, _ = _agents()
    topics = state["pending_topics"]
    k = state.get("retrieval_k", DEFAULT_K)
    total = len(topics)
    round_label = f"retry round {state.get('retry_round', 0)}" if state.get("retry_round") else "first pass"
    print(f"\n[{_ts()}] Processing {total} topic(s) concurrently, k={k} ({round_label})...")

    keyword_topics = set(state.get("keyword_topics", []))

    def _process_one(item: tuple[int, str]) -> tuple[int, dict, list[dict]]:
        idx, topic = item
        print(f"[{_ts()}] [Topic {idx + 1}/{total}] {topic} -- retrieving context...")
        ctx = retrieval.get_context(topic, k=k)
        if ctx.get("retrieval_mode") == "keyword":
            keyword_topics.add(topic)
        print(
            f"[{_ts()}] [Topic {idx + 1}/{total}]   retrieved: {len(ctx['current'])} current, "
            f"{len(ctx['repealed'])} repealed chunks -- calling LLM (diff + impact, in parallel)..."
        )
        t0 = time.monotonic()
        with ThreadPoolExecutor(max_workers=2) as ex:
            diff_future = ex.submit(diff_agent.diff, topic, ctx["current"], ctx["repealed"])
            impact_future = ex.submit(impact_agent.assess, topic, ctx["current"], state["policy_text"])
            d = diff_future.result()
            findings = impact_future.result()
        elapsed = time.monotonic() - t0
        print(f"[{_ts()}] [Topic {idx + 1}/{total}]   done ({elapsed:.0f}s): {len(findings)} raw finding(s)")
        return idx, d, findings

    results: list[tuple[dict, list[dict]] | None] = [None] * total
    t_all = time.monotonic()
    with ThreadPoolExecutor(max_workers=TOPIC_CONCURRENCY) as ex:
        for idx, d, findings in ex.map(_process_one, enumerate(topics)):
            results[idx] = (d, findings)

    new_diffs = [r[0] for r in results if r is not None]
    new_findings = [f for r in results if r is not None for f in r[1]]
    print(
        f"[{_ts()}] {total} topic(s) done ({time.monotonic() - t_all:.0f}s total). "
        f"{len(new_findings)} raw finding(s)."
    )
    # On a retry round, the fresh diff replaces the old one for that topic.
    redone = set(topics)
    diffs = [d for d in state.get("diffs", []) if d.get("topic") not in redone] + new_diffs
    return {
        "diffs": diffs,
        "raw_findings": state.get("raw_findings", []) + new_findings,
        "unverified": new_findings,
        "pending_topics": [],
        "keyword_topics": sorted(keyword_topics),
    }


def verify_node(state: AnalysisState) -> dict:
    _, _, _, verifier = _agents()
    # Per-finding progress prints inside VerifierAgent.verify -- this used to be
    # the longest silent stretch in a run, which read as "stuck".
    batch = state["unverified"]
    print(f"\n[{_ts()}] Verifying {len(batch)} new finding(s)...")
    t0 = time.monotonic()
    verified = verifier.verify(batch)
    dropped = len(batch) - len(verified)
    print(f"[{_ts()}]   verification done ({time.monotonic() - t0:.0f}s): {len(verified)} verified, {dropped} dropped (ungrounded/uncited)")
    return {"verified_findings": state.get("verified_findings", []) + verified, "unverified": []}


def supervisor_node(state: AnalysisState) -> dict:
    """Decides the next node (see supervisor.py for the rules)."""
    decision = decide_next(state)
    if decision.get("retry_round"):
        print(
            f"[{_ts()}] Supervisor: {len(decision['pending_topics'])} topic(s) have no verified finding -- "
            f"retrying them with k={decision['retrieval_k']}: {decision['pending_topics']}"
        )
    else:
        print(f"[{_ts()}] Supervisor -> {decision['next_step']}")
    return decision


def route_from_supervisor(state: AnalysisState) -> str:
    return state["next_step"]


def report_node(state: AnalysisState) -> dict:
    print(f"[{_ts()}] Compiling report...")
    dropped = len(state["raw_findings"]) - len(state["verified_findings"])
    report = compile_report(
        state["circular_ref"], state["diffs"], state["verified_findings"], dropped, state.get("keyword_topics", [])
    )
    print(f"[{_ts()}] Report ready -- awaiting human approval.")
    return {"report": report, "approval_status": "pending"}


def human_approval_node(state: AnalysisState) -> dict:
    """Pauses here until a Command(resume=...) is sent back with a decision --
    the payload below is what the compliance officer's review screen shows."""
    decision = interrupt(
        {
            "type": "approval_required",
            "circular_ref": state["circular_ref"],
            "report": state["report"],
            "verified_findings_count": len(state["verified_findings"]),
            "question": "Approve this compliance report for delivery?",
        }
    )
    # Expected shape: {"status": "approved"} or {"status": "rejected", "feedback": "..."}
    status = decision.get("status", "rejected") if isinstance(decision, dict) else "rejected"
    feedback = decision.get("feedback", "") if isinstance(decision, dict) else ""
    return {"approval_status": status, "approval_feedback": feedback}


def finalize_node(state: AnalysisState) -> dict:
    if state["approval_status"] != "approved":
        rejected_note = (
            f"[REPORT NOT APPROVED FOR DELIVERY]\n\n"
            f"Status: {state['approval_status']}\n"
            f"Feedback: {state.get('approval_feedback') or '(none given)'}\n\n"
            f"--- Draft (not delivered) ---\n{state['report']}"
        )
        return {"report": rejected_note}

    # Last safety net -- an independent non-LLM re-check; blocks delivery even
    # if a human already approved.
    try:
        validated = validate_report(state["report"], state["verified_findings"])
        return {"report": validated}
    except OutputGuardrailViolation as e:
        blocked_note = (
            f"[BLOCKED BY OUTPUT GUARDRAIL — code={e.code}]\n{e.reason}\n\n"
            f"--- Draft (blocked, not delivered) ---\n{state['report']}"
        )
        return {"report": blocked_note}


# Module-level singleton: one ConnectionPool + PostgresSaver reused across
# the process. `.setup()` is idempotent, so it's safe to only run once.
_checkpointer = None


def _get_checkpointer():
    """PostgresSaver when DATABASE_URL is Postgres (real cross-process resume
    -- start in one process, approve in another); MemorySaver otherwise
    (dev fallback, single-process only). Uses a ConnectionPool rather than a
    single connection since FastAPI serves concurrent requests. Verified
    against a real local Postgres: pause at interrupt, resume from a
    separately compiled graph object -- state genuinely lives in Postgres."""
    global _checkpointer
    if _checkpointer is not None:
        return _checkpointer

    settings = get_settings()
    if settings.database_url.startswith("postgresql"):
        import psycopg
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg_pool import ConnectionPool

        pool = ConnectionPool(
            conninfo=settings.database_url,
            max_size=10,
            kwargs={"autocommit": True, "row_factory": psycopg.rows.dict_row},
            open=True,
        )
        saver = PostgresSaver(pool)
        saver.setup()
        _checkpointer = saver
    else:
        _checkpointer = MemorySaver()
    return _checkpointer


def ensure_checkpointer() -> None:
    """Creates the checkpointer (and, on Postgres, its tables) up front.

    Call this at process start-up, before any request or job opens a DB
    session. On a fresh database PostgresSaver.setup() runs
    CREATE INDEX CONCURRENTLY, which waits for every open transaction in the
    database to finish -- including a SQLAlchemy session the same process
    still holds open. Done lazily inside a job, the first analysis on a new
    database would wait on itself forever."""
    _get_checkpointer()


def build_graph():
    graph = StateGraph(AnalysisState)
    graph.add_node("supervisor", supervisor_node)
    graph.add_node("process_topics", process_topics_node)
    graph.add_node("verify", verify_node)
    graph.add_node("report", report_node)
    graph.add_node("human_approval", human_approval_node)
    graph.add_node("finalize", finalize_node)

    graph.set_entry_point("supervisor")
    graph.add_conditional_edges(
        "supervisor",
        route_from_supervisor,
        {"process_topics": "process_topics", "verify": "verify", "report": "report"},
    )
    graph.add_edge("process_topics", "supervisor")
    graph.add_edge("verify", "supervisor")
    graph.add_edge("report", "human_approval")
    graph.add_edge("human_approval", "finalize")
    graph.add_edge("finalize", END)

    return graph.compile(checkpointer=_get_checkpointer())


def start_analysis(circular_ref: str, policy_pdf_path: str, thread_id: str = "default") -> dict:
    """Runs the graph up to the human_approval interrupt; returns the
    approval-request payload, not the full report, until it's approved."""
    import sys as _sys
    from pathlib import Path as _Path

    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1] / "documents"))
    from parser import extract_text

    print(f"\n[{_ts()}] === Starting analysis: {circular_ref} (thread {thread_id}) ===")
    print(f"[{_ts()}] Loading policy from {policy_pdf_path}...")
    policy_text = extract_text(policy_pdf_path)
    print(f"[{_ts()}]   {len(policy_text)} chars extracted")
    print(f"[{_ts()}] {len(TOPICS)} topics to process (diff + impact per topic, all topics concurrently), then verification, then report.")

    app = build_graph()
    initial_state: AnalysisState = {
        "circular_ref": circular_ref,
        "policy_text": policy_text,
        "topics": TOPICS,
        "diffs": [],
        "raw_findings": [],
        "verified_findings": [],
        "report": "",
        "approval_status": "pending",
        "approval_feedback": "",
        "pending_topics": list(TOPICS),
        "retrieval_k": DEFAULT_K,
        "retry_round": 0,
        "unverified": [],
        "next_step": "",
        "keyword_topics": [],
    }
    config = {"configurable": {"thread_id": thread_id}}
    result = app.invoke(initial_state, config=config)
    return {"thread_id": thread_id, "state": result}


def resume_analysis(thread_id: str, approved: bool, feedback: str = "") -> dict:
    """Resumes a previously interrupted analysis. `build_graph()` builds a new
    StateGraph object, but the actual state lives in the Postgres checkpointer
    keyed by thread_id -- so this can run in any process (a different FastAPI
    or RQ worker) as long as it's the same Postgres. With MemorySaver this
    needed an in-process registry instead; removed once Postgres was wired in."""
    app = build_graph()
    config = {"configurable": {"thread_id": thread_id}}
    decision = {"status": "approved" if approved else "rejected", "feedback": feedback}
    result = app.invoke(Command(resume=decision), config=config)
    return result


# Backward-compat wrapper for evals -- runs the full pipeline in one call,
# auto-approving. Real usage calls start_analysis + resume_analysis separately.
def run_full_analysis(circular_ref: str, policy_pdf_path: str, thread_id: str = "default") -> str:
    start_analysis(circular_ref, policy_pdf_path, thread_id=thread_id)
    final_state = resume_analysis(thread_id, approved=True)
    return final_state["report"]


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv()

    ROOT = Path(__file__).resolve().parents[3]
    policy_path = ROOT / "data" / "policies" / "FinTrust_Digital_Lending_Policy_v2.1.pdf"
    out_path = ROOT / "evals" / "phase9_hitl_memo.md"

    print("=== Demo: start_analysis (runs until human_approval interrupt) ===")
    started = start_analysis("RBI/2025-26/36", str(policy_path))
    interrupt_payload = started["state"].get("__interrupt__")
    print("\nGraph paused for approval. Interrupt payload:")
    print(interrupt_payload)

    print("\n=== Simulating human APPROVAL and resuming ===")
    final_state = resume_analysis(started["thread_id"], approved=True)
    report = final_state["report"]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")
    print(f"\n\nReport saved -> {out_path}")
    print("\n" + "=" * 60)
    print(report)
