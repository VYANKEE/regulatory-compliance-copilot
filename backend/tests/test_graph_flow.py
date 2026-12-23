"""Runs the real LangGraph wiring (supervisor routing, retry loop, HITL
interrupt + resume, output guardrail) with fake agents instead of LLMs."""

import json
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

import graph as graph_module

CHUNKS = Path(__file__).resolve().parents[2] / "data" / "processed" / "chunks.jsonl"
REAL_ID = json.loads(CHUNKS.read_text(encoding="utf-8").splitlines()[0])["chunk_id"]
TOPICS = ["DLG cap", "KFS", "Cooling-off"]


class FakeRetrieval:
    def __init__(self):
        self.calls = []

    def get_context(self, topic, k=12):
        self.calls.append((topic, k))
        return {"topic": topic, "current": [], "repealed": [], "k": k}


class FakeDiff:
    def diff(self, topic, current, repealed):
        return {"topic": topic, "diff_text": f"What changed for {topic}.", "current_chunk_ids": [], "repealed_chunk_ids": []}


class FakeImpact:
    def assess(self, topic, current, policy_text):
        return [
            {
                "topic": topic,
                "requirement": f"{topic} requirement",
                "status": "Partial",
                "rbi_citation": REAL_ID,
                "explanation": "Policy covers it only partly.",
                "suggested_policy_change": "Add the missing clause.",
            }
        ]


class FakeVerifier:
    """Rejects 'Cooling-off' on the first pass only, to trigger the retry."""

    def __init__(self):
        self.batches = []

    def verify(self, findings):
        self.batches.append([f["topic"] for f in findings])
        first_pass = len(self.batches) == 1
        return [f for f in findings if not (first_pass and f["topic"] == "Cooling-off")]


@pytest.fixture
def fakes(monkeypatch):
    agents = (FakeRetrieval(), FakeDiff(), FakeImpact(), FakeVerifier())
    monkeypatch.setattr(graph_module, "_agents", lambda: agents)
    saver = MemorySaver()
    monkeypatch.setattr(graph_module, "_get_checkpointer", lambda: saver)
    return agents


def initial_state():
    return {
        "circular_ref": "RBI/2025-26/36",
        "policy_text": "policy",
        "topics": TOPICS,
        "diffs": [],
        "raw_findings": [],
        "verified_findings": [],
        "report": "",
        "approval_status": "pending",
        "approval_feedback": "",
        "pending_topics": list(TOPICS),
        "retrieval_k": 12,
        "retry_round": 0,
        "unverified": [],
        "next_step": "",
    }


def test_supervisor_retries_weak_topic_then_pauses_for_human(fakes):
    retrieval, _, _, verifier = fakes
    app = graph_module.build_graph()
    config = {"configurable": {"thread_id": "t1"}}
    state = app.invoke(initial_state(), config=config)

    # first pass on all topics at k=12, then ONE retry for the weak topic at k=20
    assert sorted(retrieval.calls[:3]) == sorted((t, 12) for t in TOPICS)
    assert retrieval.calls[3:] == [("Cooling-off", 20)]
    assert sorted(verifier.batches[0]) == sorted(TOPICS)
    assert verifier.batches[1:] == [["Cooling-off"]]
    assert state["retry_round"] == 1
    assert {f["topic"] for f in state["verified_findings"]} == set(TOPICS)
    assert len(state["diffs"]) == 3  # retried topic's diff replaced, not duplicated

    # paused at the human approval interrupt
    snapshot = app.get_state(config)
    assert snapshot.next == ("human_approval",)
    assert state["approval_status"] == "pending"


def test_resume_after_approval_runs_output_guardrail(fakes):
    app = graph_module.build_graph()
    config = {"configurable": {"thread_id": "t2"}}
    app.invoke(initial_state(), config=config)

    final = app.invoke(Command(resume={"status": "approved"}), config=config)
    assert final["approval_status"] == "approved"
    assert not final["report"].startswith("[BLOCKED")
    assert not final["report"].startswith("[REPORT NOT APPROVED")


def test_topic_with_no_requirement_does_not_block_approved_report(fakes, monkeypatch):
    """Regression: one topic with nothing to cite used to block the whole memo
    at the output guardrail, even after a human had approved it."""
    _, _, impact, _ = fakes
    normal_assess = impact.assess

    def assess(topic, current, policy_text):
        if topic != "KFS":
            return normal_assess(topic, current, policy_text)
        return [
            {
                "topic": topic,
                "requirement": "(no current requirement found for this topic)",
                "status": "Met",
                "rbi_citation": "",
                "explanation": "",
                "suggested_policy_change": "",
            }
        ]

    monkeypatch.setattr(impact, "assess", assess)
    app = graph_module.build_graph()
    config = {"configurable": {"thread_id": "t4"}}
    app.invoke(initial_state(), config=config)

    final = app.invoke(Command(resume={"status": "approved"}), config=config)
    assert final["report"].startswith("# Compliance Impact Memo")
    assert "no current requirement found" not in final["report"].lower()


def test_rejection_withholds_the_report(fakes):
    app = graph_module.build_graph()
    config = {"configurable": {"thread_id": "t3"}}
    app.invoke(initial_state(), config=config)

    final = app.invoke(Command(resume={"status": "rejected", "feedback": "re-check KFS"}), config=config)
    assert final["report"].startswith("[REPORT NOT APPROVED FOR DELIVERY]")
    assert "re-check KFS" in final["report"]
