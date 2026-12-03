"""
Full document pipeline: all PDFs -> parse -> chunk -> attach metadata -> JSONL.

This is the pipeline runner. Its output (data/processed/chunks.jsonl) is what
gets embedded into the vector store; no retrieval is possible before it runs.
"""

import json
from pathlib import Path

from chunker import chunk_by_paragraph
from metadata import get_metadata
from parser import extract_text

CIRCULARS_DIR = Path(__file__).resolve().parents[3] / "data" / "circulars"
OUTPUT_PATH = Path(__file__).resolve().parents[3] / "data" / "processed" / "chunks.jsonl"


def build():
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    with open(OUTPUT_PATH, "w", encoding="utf-8") as out:
        for pdf_path in sorted(CIRCULARS_DIR.glob("*.pdf")):
            meta = get_metadata(pdf_path.name)
            text = extract_text(str(pdf_path))
            chunks = chunk_by_paragraph(text)
            seen_ids: dict[str, int] = {}
            for i, c in enumerate(chunks):
                base_id = f"{meta['circular_ref']}::{c['para_no'] or i}"
                # The same para_no sometimes appears twice in one document (e.g.
                # the "repealed circulars" annex table at the end, whose
                # numbering restarts at 1, 2, 3...). The FIRST occurrence (the
                # real clause) keeps the clean id; later occurrences get a
                # unique suffix so Chroma does not raise DuplicateIDError.
                if base_id in seen_ids:
                    seen_ids[base_id] += 1
                    chunk_id = f"{base_id}-dup{seen_ids[base_id]}"
                else:
                    seen_ids[base_id] = 0
                    chunk_id = base_id
                record = {
                    "chunk_id": chunk_id,
                    **meta,
                    "chapter": c["chapter"],
                    "para_no": c["para_no"],
                    "heading": c["heading"],
                    "text": c["text"],
                }
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                total += 1
            print(f"{pdf_path.name}: {len(chunks)} chunks")
    print(f"\nTotal: {total} chunks -> {OUTPUT_PATH}")


if __name__ == "__main__":
    build()
