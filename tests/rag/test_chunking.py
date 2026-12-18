"""Chunking: sections, code units, overlap, context headers."""

from __future__ import annotations

from kohda.rag.ingestion.chunking import chunk, context_header, contextual, normalize


def test_markdown_chunks_keep_sections_and_overlap():
    text = "# Guide\n\nIntro line.\n\n## Requesting a CMA\n\n" + "\n\n".join(f"Paragraph {i} " + "word " * 120 for i in range(8))
    chunks = chunk(text, "markdown", size=300, overlap=40)
    assert len(chunks) > 2
    assert all(c.token_count <= 300 + 60 for c in chunks)
    assert chunks[0].section_title == "Guide"
    assert all(c.section_title == "Guide › Requesting a CMA" for c in chunks[1:])
    # overlap: the start of a chunk repeats the end of the previous one in the same section
    assert chunks[2].content.split()[0] in chunks[1].content


def test_code_chunks_split_at_functions():
    code = "import x\n\n" + "\n\n".join(f"export function handler{i}(req) {{\n  return {i};\n}}" for i in range(3))
    chunks = chunk(code, "code", size=20, overlap=0)
    titles = " ".join(c.section_title or "" for c in chunks)
    assert "handler0" in titles and "handler2" in titles
    assert all("\n" in c.content or "import" in c.content for c in chunks)


def test_context_header_names_property_and_version():
    doc = {"title": "CMA v3: 12 Oak St", "document_type": "cma_report", "metadata": {"property": "12 Oak St", "report_version": 3, "mls_number": "11223344"}}
    c = chunk("The recommended listing price is $425,000.", "cma_report", 600, 80)[0]
    header = context_header(doc, c)
    assert "12 Oak St" in header and "Report version: 3" in header and "MLS: 11223344" in header
    assert contextual(doc, c).endswith("The recommended listing price is $425,000.")  # evidence kept separately, unchanged


def test_normalize_is_stable():
    assert normalize("a  \r\n\r\n\r\n\r\nb\x00") == "a\n\nb"
