"""Plain text from a Word .docx so the privacy gate can read it.

The bytes stay in storage. Only the text sent to a model is extracted here.
"""

from __future__ import annotations

import logging
import zipfile
from io import BytesIO
from xml.etree import ElementTree as ET

logger = logging.getLogger(__name__)

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_W_P = f"{_W}p"
_W_T = f"{_W}t"
_W_TAB = f"{_W}tab"
_W_BR = f"{_W}br"

_TEXT_PARTS = (
    "word/document.xml",
    "word/footnotes.xml",
    "word/endnotes.xml",
    "word/comments.xml",
)


def docx_plain_text(raw: bytes, filename: str = "", mime: str = "") -> str | None:
    """Return the document text, or None when these bytes are not a readable .docx.

    An empty string means the file is Word but has no extractable text.
    """
    if not _should_read_as_docx(raw, filename, mime):
        return None
    try:
        return _read_docx_text(raw)
    except (zipfile.BadZipFile, ET.ParseError, KeyError, OSError):
        logger.debug("Could not read Word text from %s", filename or "document")
        return None


def _should_read_as_docx(raw: bytes, filename: str, mime: str) -> bool:
    if not raw or not raw.startswith(b"PK\x03\x04"):
        return False
    name = (filename or "").lower()
    mime_l = (mime or "").lower()
    if name.endswith((".xlsx", ".xlsm", ".xls", ".pptx", ".ppt")):
        return False
    if "spreadsheet" in mime_l or "excel" in mime_l or "presentationml" in mime_l:
        return False
    if name.endswith((".docx", ".docm")) or "wordprocessingml" in mime_l:
        return True
    return _zip_contains(raw, "word/document.xml")


def _zip_contains(raw: bytes, member: str) -> bool:
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            return member in archive.namelist()
    except zipfile.BadZipFile:
        return False


def _read_docx_text(raw: bytes) -> str:
    chunks: list[str] = []
    with zipfile.ZipFile(BytesIO(raw)) as archive:
        names = archive.namelist()
        ordered = [name for name in _TEXT_PARTS if name in names]
        ordered.extend(
            name
            for name in names
            if name.startswith(("word/header", "word/footer")) and name.endswith(".xml")
        )
        for name in ordered:
            chunks.append(_xml_to_text(archive.read(name)))
    return "\n".join(part for part in chunks if part).strip()


def _xml_to_text(xml_bytes: bytes) -> str:
    root = ET.fromstring(xml_bytes)
    lines: list[str] = []
    for paragraph in root.iter(_W_P):
        pieces: list[str] = []
        for node in paragraph.iter():
            if node.tag == _W_T and node.text:
                pieces.append(node.text)
            elif node.tag == _W_TAB:
                pieces.append("\t")
            elif node.tag == _W_BR:
                pieces.append("\n")
        line = "".join(pieces).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)
