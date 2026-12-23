"""
Impact Agent -- outputs structured JSON (not free text) so the Verifier
Agent can check each finding independently and granularly.
"""

import json
import re

from langchain_core.prompts import ChatPromptTemplate
from langchain_nvidia_ai_endpoints import ChatNVIDIA

from app.core.config import get_settings

from text_cleanup import clean_watermark_noise

PROMPT = ChatPromptTemplate.from_messages(
    [
        # See diff_agent.py's PROMPT -- without this, the reasoning model
        # dumps chain-of-thought instead of strict JSON, breaking _parse_json_list().
        ("system", "detailed thinking off"),
        (
            "human",
            """You are a compliance gap-analysis assistant. Below are the RBI
requirement clauses for one topic and the text of an NBFC's internal policy.
Decide whether the policy satisfies each requirement.

Rules:
- Check only against the RBI clauses provided; do not assume RBI rules
  from your own knowledge.
- If the policy does not mention what the requirement asks for at all, set
  status "Not Met".
- If the policy covers it but incompletely or vaguely, set status "Partial".
- If the policy fully covers the requirement, set status "Met".
- Respond with ONLY a JSON array, no extra text, in exactly this shape:
[{{"requirement": "...", "status": "Met|Partial|Not Met", "rbi_citation": "chunk_id", "explanation": "...", "suggested_policy_change": "..."}}]
- In the "rbi_citation" field write ONLY the bare chunk_id, for example
  RBI/2025-26/36::23 -- do NOT put square brackets '[' ']' around it, even
  though the RBI CURRENT CLAUSES section shows chunks in brackets (that is
  only a visual marker for reading, not the JSON output format).
- If the status is "Met", set suggested_policy_change to "" (empty string).
- If the RBI clauses contain nothing on this topic, return a single item with
  requirement="(no current requirement found for this topic)" and status="Met".
- Always write the "requirement", "explanation" and "suggested_policy_change"
  fields in clear, professional English (they are part of a real compliance
  memo that regulatory and legal reviewers will read).
- You may reason first if you need to. After that, start EXACTLY with this
  line (this exact text, nothing else): ###FINAL_ANSWER### -- and right
  after that line, give ONLY the JSON array, with no reasoning or extra
  commentary.

TOPIC: {topic}

RBI CURRENT CLAUSES:
{current_context}

NBFC POLICY TEXT:
{policy_text}

JSON (you may reason first, but after ###FINAL_ANSWER### give only the JSON array):""",
        ),
    ]
)

FINAL_MARKER = "###FINAL_ANSWER###"


def _extract_final(text: str) -> str:
    """See diff_agent.py's _extract_final -- needed even more here since any
    leaked reasoning preamble makes json.loads() fail outright."""
    if FINAL_MARKER in text:
        return text.rsplit(FINAL_MARKER, 1)[-1].strip()
    return text.strip()


def _content_to_text(content) -> str:
    """Gemini sometimes returns response.content as a list of parts instead
    of a plain string (multi-part / AFC response shape). Always normalize it
    to a plain string."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(item.get("text", ""))
        return "".join(parts)
    return str(content)


def _format(docs) -> str:
    if not docs:
        return "(no clauses found)"
    # Strips watermark noise (see text_cleanup.py) so this matches the clean
    # text VerifierAgent checks against later.
    return "\n\n".join(f"[{d.metadata['chunk_id']}] {clean_watermark_noise(d.page_content)}" for d in docs)


def _parse_json_list(text: str) -> list[dict]:
    """Gemini sometimes wraps the JSON in a ```json ... ``` fence, so strip
    it before parsing. If parsing still fails, return the raw text as a
    fallback finding so no output is lost."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE)
    try:
        return json.loads(cleaned)
    except (json.JSONDecodeError, ValueError):
        return [
            {
                "requirement": "(JSON parse failed — raw model output)",
                "status": "Partial",
                "rbi_citation": "",
                "explanation": cleaned[:500],
                "suggested_policy_change": "",
            }
        ]


class ImpactAgent:
    def __init__(self):
        # Same NVIDIA NIM / token / timeout tuning as DiffAgent.__init__ (see
        # there for the full reasoning) -- a truncated response here is
        # invalid JSON, not just messy, so it matters even more.
        self.llm = ChatNVIDIA(
            model=get_settings().nvidia_chat_model,
            model_kwargs=get_settings().nvidia_chat_model_kwargs,
            temperature=0,
            max_completion_tokens=16384,
            timeout=120,
        ).with_retry(
            wait_exponential_jitter=True,
            stop_after_attempt=3,
        )

    def assess(self, topic: str, current_docs, policy_text: str) -> list[dict]:
        chain = PROMPT | self.llm
        response = chain.invoke(
            {"topic": topic, "current_context": _format(current_docs), "policy_text": policy_text}
        )
        text = _extract_final(_content_to_text(response.content))
        findings = _parse_json_list(text)
        for f in findings:
            f["topic"] = topic
        return findings
