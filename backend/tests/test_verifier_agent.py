"""Verifier Agent's handling of findings that carry no citation. The NVIDIA
client is stubbed, so this runs in CI without the package or an API key."""

import sys
import types

import pytest


@pytest.fixture
def verifier(monkeypatch):
    stub = types.ModuleType("langchain_nvidia_ai_endpoints")
    stub.ChatNVIDIA = object
    monkeypatch.setitem(sys.modules, "langchain_nvidia_ai_endpoints", stub)
    monkeypatch.delitem(sys.modules, "verifier_agent", raising=False)
    import verifier_agent
    from langchain_core.runnables import RunnableLambda

    def no_llm_call(_):
        raise AssertionError("findings without a citation must not reach the LLM")

    agent = verifier_agent.VerifierAgent.__new__(verifier_agent.VerifierAgent)
    agent.llm = RunnableLambda(no_llm_call)
    agent.corpus = {}
    yield agent
    sys.modules.pop("verifier_agent", None)


def _finding(requirement, status):
    return {"requirement": requirement, "status": status, "rbi_citation": ""}


def test_met_no_requirement_placeholder_is_kept(verifier):
    kept = verifier.verify([_finding("(no current requirement found for this topic)", "Met")])
    assert len(kept) == 1
    assert kept[0]["verified"] is True


@pytest.mark.parametrize(
    "requirement, status",
    [
        ("(no current requirement found for this topic)", "Not Met"),
        ("KFS must be given before signing", "Met"),
    ],
)
def test_other_uncited_findings_are_dropped(verifier, requirement, status):
    assert verifier.verify([_finding(requirement, status)]) == []
