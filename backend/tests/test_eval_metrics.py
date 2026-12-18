from app.evaluation.metrics import score_item, summarize


def test_retrieval_hit_when_expected_paragraph_is_retrieved():
    item = {"category": "grounded", "source_clause": "para 23"}
    result = {"answer": "x", "retrieved_chunk_ids": ["RBI/2025-26/36::7", "RBI/2025-26/36::23"]}
    assert score_item(item, result)["retrieval_hit"] is True


def test_retrieval_miss_when_only_other_circulars_match_the_number():
    item = {"category": "grounded", "source_clause": "para 23"}
    result = {"answer": "x", "retrieved_chunk_ids": ["RBI/2022-23/111::23"]}
    assert score_item(item, result)["retrieval_hit"] is False


def test_abstention_is_scored_for_unanswerable_items():
    item = {"category": "unanswerable"}
    assert score_item(item, {"answer": "I don't know.", "retrieved_chunk_ids": []})["abstained_correctly"]
    assert not score_item(item, {"answer": "The cap is 5%.", "retrieved_chunk_ids": []})["abstained_correctly"]


def test_summarize_counts_hits_and_abstentions():
    rows = [{"retrieval_hit": True}, {"retrieval_hit": False}, {"abstained_correctly": True}]
    assert summarize(rows) == {"retrieval_hit": 1, "retrieval_total": 2, "abstain_hit": 1, "abstain_total": 1}
