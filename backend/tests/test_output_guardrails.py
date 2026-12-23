import json
from pathlib import Path

import pytest

from app.guardrails.output_guardrails import (
    OutputGuardrailViolation,
    check_no_pii_leak,
    validate_report,
)

CHUNKS = Path(__file__).resolve().parents[2] / "data" / "processed" / "chunks.jsonl"
REAL_ID = json.loads(CHUNKS.read_text(encoding="utf-8").splitlines()[0])["chunk_id"]
LONG_REPORT = "# Compliance Impact Memo\n\n" + "The policy partially meets the KFS requirement. " * 3


def test_clean_report_with_real_citation_passes():
    findings = [{"requirement": "KFS", "status": "Partial", "rbi_citation": REAL_ID}]
    assert validate_report(LONG_REPORT, findings) == LONG_REPORT


def test_citation_with_subclause_suffix_is_normalized():
    findings = [{"requirement": "KFS", "status": "Partial", "rbi_citation": f"{REAL_ID} (ii)"}]
    assert validate_report(LONG_REPORT, findings) == LONG_REPORT


def test_made_up_citation_is_blocked():
    findings = [{"requirement": "KFS", "status": "Not Met", "rbi_citation": "RBI/9999-00/1::99"}]
    with pytest.raises(OutputGuardrailViolation) as exc:
        validate_report(LONG_REPORT, findings)
    assert exc.value.code == "ungrounded_citation"


def test_no_requirement_placeholder_needs_no_citation():
    findings = [
        {"requirement": "KFS", "status": "Partial", "rbi_citation": REAL_ID},
        {"requirement": "(no current requirement found for this topic)", "status": "Met", "rbi_citation": ""},
    ]
    assert validate_report(LONG_REPORT, findings) == LONG_REPORT


@pytest.mark.parametrize(
    "finding",
    [
        {"requirement": "KFS must be given", "status": "Met", "rbi_citation": ""},
        {"requirement": "(no current requirement found for this topic)", "status": "Not Met", "rbi_citation": ""},
    ],
)
def test_other_findings_without_citation_are_still_blocked(finding):
    with pytest.raises(OutputGuardrailViolation) as exc:
        validate_report(LONG_REPORT, [finding])
    assert exc.value.code == "ungrounded_citation"


def test_short_report_is_blocked():
    with pytest.raises(OutputGuardrailViolation) as exc:
        validate_report("too short", [])
    assert exc.value.code == "report_too_short"


def test_pan_shaped_text_is_blocked():
    with pytest.raises(OutputGuardrailViolation) as exc:
        validate_report(LONG_REPORT + " Borrower PAN ABCDE1234F.", [])
    assert exc.value.code == "possible_pii_leak"


def test_aadhaar_shaped_number_is_detected():
    assert check_no_pii_leak("id 1234 5678 9012") == ["possible_aadhaar"]
