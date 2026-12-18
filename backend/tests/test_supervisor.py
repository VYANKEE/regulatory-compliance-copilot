from supervisor import DEFAULT_K, MAX_RETRY_ROUNDS, RETRY_K, decide_next, weak_topics

TOPICS = ["DLG cap", "KFS", "Cooling-off"]


def test_routes_to_process_topics_when_topics_are_pending():
    assert decide_next({"pending_topics": TOPICS})["next_step"] == "process_topics"


def test_routes_to_verify_when_findings_are_unverified():
    state = {"pending_topics": [], "unverified": [{"topic": "KFS"}]}
    assert decide_next(state)["next_step"] == "verify"


def test_weak_topics_are_those_with_no_verified_finding():
    verified = [{"topic": "DLG cap"}, {"topic": "DLG cap"}, {"topic": "KFS"}]
    assert weak_topics(TOPICS, verified) == ["Cooling-off"]


def test_retries_only_weak_topics_with_a_wider_window():
    state = {
        "topics": TOPICS,
        "pending_topics": [],
        "unverified": [],
        "verified_findings": [{"topic": "DLG cap"}, {"topic": "KFS"}],
        "retry_round": 0,
        "retrieval_k": DEFAULT_K,
    }
    decision = decide_next(state)
    assert decision == {
        "next_step": "process_topics",
        "pending_topics": ["Cooling-off"],
        "retrieval_k": RETRY_K,
        "retry_round": 1,
    }


def test_retry_budget_is_bounded_so_the_graph_cannot_loop_forever():
    state = {
        "topics": TOPICS,
        "pending_topics": [],
        "unverified": [],
        "verified_findings": [],
        "retry_round": MAX_RETRY_ROUNDS,
    }
    assert decide_next(state) == {"next_step": "report"}


def test_routes_to_report_when_every_topic_is_covered():
    state = {
        "topics": TOPICS,
        "pending_topics": [],
        "unverified": [],
        "verified_findings": [{"topic": t} for t in TOPICS],
        "retry_round": 0,
    }
    assert decide_next(state) == {"next_step": "report"}
