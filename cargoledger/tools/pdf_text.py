"""Read a shipping PDF into (a) layout-aware text lines and (b) positioned spans for the offline parser.

Text PDFs are read directly. A page with no text layer (a scan) is transcribed by Gemini Vision when a key is
configured, otherwise by Tesseract OCR if it is installed. If neither is available the page is reported as
unreadable instead of guessed."""
from __future__ import annotations

import base64
import os
import shutil
from dataclasses import dataclass, field

import pymupdf

from cargoledger import config


@dataclass
class Span:
    text: str
    x: float
    y: float
    page: int


@dataclass
class PdfText:
    text: str                       # one line per visual row, cells joined with " | "
    spans: list[Span] = field(default_factory=list)
    pages: int = 0
    ocr_pages: list[int] = field(default_factory=list)
    method: str = "text layer"
    warnings: list[str] = field(default_factory=list)


def read_pdf(data: bytes) -> PdfText:
    doc = pymupdf.open(stream=data, filetype="pdf")
    out = PdfText(text="", pages=len(doc))
    rows_all: list[str] = []
    for pno, page in enumerate(doc):
        spans = _spans(page, pno)
        if sum(len(s.text) for s in spans) >= 30:
            out.spans.extend(spans)
            rows_all.extend(_rows(spans))
            continue
        out.ocr_pages.append(pno + 1)
        text, how, ocr_spans = _ocr(page, pno)
        if ocr_spans:
            out.method = how
            out.spans.extend(ocr_spans)
            rows_all.extend(_rows(ocr_spans, tol=8.0))
        elif text:
            out.method = how
            rows_all.extend(t for t in text.splitlines() if t.strip())
        else:
            out.warnings.append(f"Page {pno + 1} is a scanned image and no OCR is available "
                                "(set GOOGLE_API_KEY for Gemini Vision, or install Tesseract).")
    out.text = "\n".join(rows_all)
    return out


def _spans(page, pno: int) -> list[Span]:
    spans = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for s in line["spans"]:
                t = s["text"].strip()
                if t:
                    spans.append(Span(t, round(s["bbox"][0], 1), round(s["bbox"][1], 1), pno))
    spans.sort(key=lambda s: (s.page, s.y, s.x))
    return spans


def _rows(spans: list[Span], tol: float = 3.0) -> list[str]:
    rows, cur, cur_y = [], [], None
    for s in spans:
        if cur_y is None or abs(s.y - cur_y) <= tol:
            cur.append(s)
            cur_y = s.y if cur_y is None else cur_y
        else:
            rows.append(cur)
            cur, cur_y = [s], s.y
    if cur:
        rows.append(cur)
    return [" | ".join(s.text for s in sorted(r, key=lambda s: s.x)) for r in rows]


def _ocr(page, pno: int) -> tuple[str, str, list[Span]]:
    """Returns (text, method, spans). Tesseract gives word boxes, so its output gets positions like a text PDF."""
    png = page.get_pixmap(dpi=200).tobytes("png")
    scale = 72 / 200
    if config.llm_enabled():
        try:
            from langchain_core.messages import HumanMessage

            from cargoledger.llm import get_llm

            msg = HumanMessage(content=[
                {"type": "text", "text": "Transcribe this shipping document exactly, one visual row per line. "
                                          "Separate table cells on the same row with ' | '. Output the text only."},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}},
            ])
            return str(get_llm().invoke([msg]).content), "Gemini Vision OCR", []
        except Exception:
            pass
    cmd = os.getenv("TESSERACT_CMD")
    if cmd or shutil.which("tesseract"):
        try:
            import io

            import pytesseract
            from PIL import Image

            if cmd:
                pytesseract.pytesseract.tesseract_cmd = cmd
            d = pytesseract.image_to_data(Image.open(io.BytesIO(png)), output_type=pytesseract.Output.DICT)
            words = [(d["text"][i].strip(), d["left"][i], d["top"][i], d["width"][i], d["height"][i],
                      (d["block_num"][i], d["par_num"][i], d["line_num"][i]))
                     for i in range(len(d["text"])) if d["text"][i].strip() and float(d["conf"][i]) > 30]
            spans, cur = [], None
            for w, x, y, wd, h, line in words:  # join words of one line unless there is a wide gap (a new cell)
                if cur and cur["line"] == line and x - cur["end"] < 1.6 * h:
                    cur["text"] += " " + w
                    cur["end"] = x + wd
                else:
                    if cur:
                        spans.append(Span(cur["text"], round(cur["x"] * scale, 1), round(cur["y"] * scale, 1), pno))
                    cur = {"text": w, "x": x, "y": y, "end": x + wd, "line": line}
            if cur:
                spans.append(Span(cur["text"], round(cur["x"] * scale, 1), round(cur["y"] * scale, 1), pno))
            spans.sort(key=lambda s: (s.y, s.x))
            return "", "Tesseract OCR", spans
        except Exception:
            pass
    return "", "", []
