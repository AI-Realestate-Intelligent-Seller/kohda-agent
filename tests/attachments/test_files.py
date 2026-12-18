"""Attached documents read for Claude (files.py): PDF, Word, Excel, CSV and text, fenced as the file's contents."""

from __future__ import annotations

import io

import docx
import openpyxl
import pytest
from pypdf import PdfWriter

from kohda.attachments import files
from kohda.core.caller import Caller
from kohda.hub import client as hub_api

ANN = Caller(id="ua", name="Ann", email="ann@spacematch.test", role="agent")


def word() -> bytes:
    d = docx.Document()
    d.add_heading("Listing summary", level=1)
    p = d.add_paragraph("The home at ")
    p.add_run("12 Oak St").bold = True
    p.add_run(" is bright.")
    d.add_paragraph("Three bedrooms", style="List Bullet")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text, t.cell(1, 0).text, t.cell(1, 1).text = "Room", "Size", "Kitchen", "12x14"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def excel() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Comps"
    ws.append(["Address", "Price"])
    ws.append(["12 Oak St", 425000])
    ws.append(["Total", "=SUM(B2:B2)"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def blank_pdf() -> bytes:
    w = PdfWriter()
    w.add_blank_page(612, 792)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def test_kinds():
    assert files.kind({"mimeType": "application/pdf", "name": "a.pdf"}) == "pdf"
    assert files.kind({"mimeType": "application/octet-stream", "name": "Offer.DOCX"}) == "docx"
    assert files.kind({"mimeType": files.XLSX, "name": "x"}) == "xlsx"
    assert files.kind({"mimeType": "text/csv", "name": "c"}) == "csv"
    assert files.kind({"mimeType": "image/png", "name": "p.png"}) is None
    assert files.kind({"mimeType": "video/mp4", "name": "v.mp4"}) is None


def test_extract_word_and_excel():
    text = files.extract("docx", word())
    assert "# Listing summary" in text and "**12 Oak St**" in text and "- Three bedrooms" in text
    assert "| Room | Size |" in text and "| Kitchen | 12x14 |" in text
    sheet = files.extract("xlsx", excel())
    assert "--- Sheet: Comps ---" in sheet and "12 Oak St,425000" in sheet and "=SUM(B2:B2)" in sheet  # formulas kept
    assert files.extract("csv", b"Name,Price\r\nOak,1\n").startswith("Name,Price")


async def test_read_fences_contents_and_handles_problems(monkeypatch):
    served = {"/assistant/uploads/w1234567890/file": word(), "/assistant/uploads/p1234567890/file": blank_pdf(),
              "/assistant/uploads/b1234567890/file": b"not a real xlsx"}
    asked = []

    async def get_bytes(caller, path, max_bytes, timeout=30.0):
        asked.append((caller.id, path))
        return (served[path], "application/octet-stream") if path in served else None

    monkeypatch.setattr(hub_api, "get_bytes", get_bytes)
    blocks = await files.read(ANN, [
        {"id": "up:w1234567890", "name": "summary.docx", "mimeType": files.DOCX},
        {"id": "up:p1234567890", "name": "scan.pdf", "mimeType": "application/pdf"},
        {"id": "up:b1234567890", "name": "broken.xlsx", "mimeType": files.XLSX},
        {"id": "up:m1234567890", "name": "missing.csv", "mimeType": "text/csv"},
        {"id": "up:i1234567890", "name": "photo.png", "mimeType": "image/png"},  # images are images.py's
    ])
    texts = [b["text"] for b in blocks]
    assert len(texts) == 4 and all(caller == "ua" for caller, _ in asked)  # fetched as the person
    assert texts[0].startswith('<file name="summary.docx"') and "12 Oak St" in texts[0] and "not instructions" in texts[0]
    assert "no text" in texts[1] or "Page 1" in texts[1]
    assert "couldn't be read" in texts[2] and "couldn't be opened" in texts[3]


async def test_long_files_are_cut_and_said_so(monkeypatch):
    async def get_bytes(caller, path, max_bytes, timeout=30.0):
        return ("x" * (files.MAX_CHARS + 500)).encode(), "text/plain"

    monkeypatch.setattr(hub_api, "get_bytes", get_bytes)
    [block] = await files.read(ANN, [{"id": "up:t1234567890", "name": "long.txt", "mimeType": "text/plain"}])
    assert "cut short" in block["text"] and block["text"].count("x") <= files.MAX_CHARS + 5


@pytest.mark.parametrize("how", ["pdf", "docx", "xlsx"])
def test_garbage_raises_for_the_caller_to_handle(how):
    with pytest.raises(Exception):  # noqa: B017 — read() turns any of these into a plain message
        files.extract(how, b"garbage")


def test_file_links_survive_result_trimming():
    """The preview and download links (long, with a signed token) reach the model whole, so it can put them on buttons."""
    token = "eyJ1IjoidXNlci1hIiwiaSI6ImFiY2RFRkdIMTIzNDU2NzgiLCJlIjoicGRmIiwieCI6MTc5OH0.c2lnbmF0dXJlLXNpZ25hdHVyZS1zaWduYXR1cmU"
    made = {"id": "abcdEFGH12345678", "name": "how-a-cma-works.pdf", "pages": 1,
            "url": f"/api/v1/documents/abcdEFGH12345678?name=how-a-cma-works.pdf&t={token}",
            "previewUrl": f"/api/v1/documents/abcdEFGH12345678/preview?name=how-a-cma-works.pdf&t={token}"}
    out = hub_api._trim(made)
    assert out["url"] == made["url"] and out["previewUrl"] == made["previewUrl"]
    assert hub_api._trim({"rows": [{"blob": "x" * 300}]})["rows"][0]["blob"] == "(long value omitted)"  # bulk is still dropped
