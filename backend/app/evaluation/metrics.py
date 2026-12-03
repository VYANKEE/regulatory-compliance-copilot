"""
Golden-set scoring, shared by the baseline and hybrid eval runners so both
are scored in EXACTLY the same way (otherwise the comparison would be
meaningless).
"""

import re


def score_item(item: dict, result: dict) -> dict:
    """One golden-set item + the system's result -> a scored record (with a
    retrieval_hit or abstained_correctly field)."""
    record = {**item, "system_answer": result["answer"], "retrieved": result["retrieved_chunk_ids"]}

    if item["category"] in ("grounded", "diff", "diff_partial_source") and item.get("source_clause"):
        expected_paras = set(re.findall(r"\d+", item["source_clause"]))
        found = any(
            cid.startswith("RBI/2025-26/36::") and cid.split("::")[-1] in expected_paras
            for cid in result["retrieved_chunk_ids"]
        )
        record["retrieval_hit"] = found

    if item["category"] == "unanswerable":
        # "pata nahi" matches answers produced by the earlier prompt wording.
        answer_text = result["answer"].lower()
        record["abstained_correctly"] = "i don't know" in answer_text or "pata nahi" in answer_text

    return record


def summarize(results: list[dict]) -> dict:
    grounded = [r for r in results if "retrieval_hit" in r]
    unanswerable = [r for r in results if "abstained_correctly" in r]
    hit = sum(r["retrieval_hit"] for r in grounded)
    abstained = sum(r["abstained_correctly"] for r in unanswerable)
    return {
        "retrieval_hit": hit,
        "retrieval_total": len(grounded),
        "abstain_hit": abstained,
        "abstain_total": len(unanswerable),
    }
