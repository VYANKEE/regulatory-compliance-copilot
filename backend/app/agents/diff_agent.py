"""
Diff Agent -- compares only the retrieved old vs new clause text (never the
model's own training knowledge), so the diff stays grounded in real chunks.
"""

import re

from langchain_core.prompts import ChatPromptTemplate
from langchain_nvidia_ai_endpoints import ChatNVIDIA

from app.core.config import get_settings

from text_cleanup import clean_watermark_noise

PROMPT = ChatPromptTemplate.from_messages(
    [
        # Nemotron is a reasoning model -- without this it leaks raw
        # chain-of-thought into the response instead of a clean answer.
        ("system", "detailed thinking off"),
        (
            "human",
            """You are a regulatory analyst. Below are the clauses on one topic from
the OLD (repealed) circular and from the NEW (current) circular. Explain
what changed on this topic.

Rules:
- Base your answer only on the text provided; do not rely on your own
  memory of RBI rules.
- Cite the chunk_id for every point, in square brackets, for example
  [RBI/2025-26/36::23].
- If the OLD clauses contain nothing on this topic, say clearly that the
  earlier circulars do not cover it and that this is a new requirement.
- If the NEW clauses contain nothing on this topic, say clearly that the
  new circular does not cover it.
- OUTPUT LANGUAGE/FORMAT (important): the final output is part of a real
  compliance memo that regulatory and legal reviewers will read, so always
  write the final answer in clear, professional English.
  Use EXACTLY these three Markdown headings in the final answer, and nothing else:
  ### New or Added Requirements
  ### Changed or Tightened Requirements
  ### Unchanged Requirements
  Under each heading, write bullet points (starting with -); each bullet is
  1-2 sentences of clear professional prose ending with a chunk_id citation.
  If a heading has nothing under it, write "None identified for this topic."
  beneath that heading.
- Do not write any other heading, intro line or commentary besides these
  three headings. Do not repeat these instructions.
- Every heading must start with "### " only, and must never end with an
  extra '#' character (for example "### Some Heading###" is WRONG) --
  write one clean heading line and nothing else.
- You may reason first if you need to. After that, start EXACTLY with this
  line (this exact text, nothing else): ###FINAL_ANSWER### -- and right
  after that line, give ONLY the professional English format above, with
  no reasoning or extra commentary.

TOPIC: {topic}

OLD (repealed) CLAUSES:
{repealed_context}

NEW (current) CLAUSES:
{current_context}

DIFF ANALYSIS (you may reason first, but after ###FINAL_ANSWER### give only the clean, professional English answer in the three-heading format):""",
        ),
    ]
)

FINAL_MARKER = "###FINAL_ANSWER###"


def _extract_final(text: str) -> str:
    """"detailed thinking off" doesn't fully suppress Nemotron's reasoning
    trace, so the prompt asks for an explicit marker and we return only
    what's after it. Falls back to the full text if no marker is found."""
    if FINAL_MARKER in text:
        return text.rsplit(FINAL_MARKER, 1)[-1].strip()
    return text.strip()


def _strip_stray_heading_hashes(text: str) -> str:
    """Model sometimes emits "### Heading###" -- a trailing '###' with no
    space renders as literal text per CommonMark. Strip any trailing '#'
    run from lines that start with '#'; safe since headings here are fixed."""
    cleaned_lines = []
    for line in text.split("\n"):
        if line.lstrip().startswith("#"):
            cleaned_lines.append(re.sub(r"#+\s*$", "", line).rstrip())
        else:
            cleaned_lines.append(line)
    return "\n".join(cleaned_lines)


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
    # Strips the watermark noise spliced into some corpus chunks (see text_cleanup.py).
    return "\n\n".join(f"[{d.metadata['chunk_id']}] {clean_watermark_noise(d.page_content)}" for d in docs)


class DiffAgent:
    def __init__(self):
        # NVIDIA NIM instead of Gemini: reuses the same NVIDIA_API_KEY as the
        # embedding model, and its free tier is credit-pool based rather than
        # Gemini's hard 15 req/min wall. Model picked by actually invoking it
        # (NVIDIA's free catalog churns fast) -- confirmed working 2026-09-11.
        # max_completion_tokens=16384: this reasoning model's chain-of-thought
        # is long enough to get cut off (finish_reason="length") at lower
        # budgets, before ever reaching the ###FINAL_ANSWER### marker.
        # timeout=120 / stop_after_attempt=3: the langchain client's 60s
        # default timeout was too short for some topics' generation time; 120s
        # covers that while keeping a stuck call's worst case bounded (Windows
        # Ctrl+C can't interrupt a blocked network call). A run that still
        # fails here is retried at the job level (api/routes/analysis.py).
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

    def diff(self, topic: str, current_docs, repealed_docs) -> dict:
        chain = PROMPT | self.llm
        response = chain.invoke(
            {
                "topic": topic,
                "current_context": _format(current_docs),
                "repealed_context": _format(repealed_docs),
            }
        )
        text = _strip_stray_heading_hashes(_extract_final(_content_to_text(response.content)))
        return {
            "topic": topic,
            "diff_text": text,
            "current_chunk_ids": [d.metadata["chunk_id"] for d in current_docs],
            "repealed_chunk_ids": [d.metadata["chunk_id"] for d in repealed_docs],
        }
