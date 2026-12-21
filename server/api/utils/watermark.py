from __future__ import annotations

import logging
from dataclasses import dataclass
from io import BytesIO
from typing import TYPE_CHECKING

import fitz
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor
from PIL import Image, UnidentifiedImageError

if TYPE_CHECKING:
    from api.authenticate.models import Organization

logger = logging.getLogger(__name__)

LOGO_OPACITY = 0.6
LOGO_MAX_PIXELS = 400
TEXT_GRAY = 0.45
DOCX_LOGO_HEIGHT = Pt(18)
DOCX_TEXT_SIZE = Pt(8)
PDF_MARK_HEIGHT_RATIO = 0.035
PDF_MARGIN_RATIO = 0.025
PDF_GAP_RATIO = 0.3


@dataclass(frozen=True)
class Watermark:
    organization_name: str
    text: str
    logo_png: bytes | None
    logo_aspect_ratio: float = 1.0


def _faded_png(raw: bytes) -> bytes | None:
    try:
        image = Image.open(BytesIO(raw))
        image.load()
    except (UnidentifiedImageError, OSError):
        return None
    image = image.convert("RGBA")
    image.thumbnail((LOGO_MAX_PIXELS, LOGO_MAX_PIXELS))
    image.putalpha(image.getchannel("A").point(lambda value: int(value * LOGO_OPACITY)))
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def _aspect_ratio(png: bytes) -> float:
    width, height = Image.open(BytesIO(png)).size
    return width / height


def _read_logo_png(organization: "Organization") -> bytes | None:
    if not organization.logo:
        return None
    try:
        with organization.logo.open("rb") as f:
            raw = f.read()
    except (FileNotFoundError, OSError):
        logger.warning("Watermark logo missing for organization %s", organization.id)
        return None
    return _faded_png(raw)


def _section_headers(document, section, is_first_section: bool):
    headers = [section.header]
    if section.different_first_page_header_footer:
        headers.append(section.first_page_header)
    if document.settings.odd_and_even_pages_header_footer:
        headers.append(section.even_page_header)
    return [h for h in headers if is_first_section or not h.is_linked_to_previous]


def _mark_paragraph(header):
    paragraphs = header.paragraphs
    if paragraphs and not paragraphs[0].runs and not paragraphs[0].text:
        return paragraphs[0]
    if paragraphs:
        return paragraphs[0].insert_paragraph_before()
    return header.add_paragraph()


def _add_docx_mark(header, watermark: Watermark) -> None:
    header.is_linked_to_previous = False
    paragraph = _mark_paragraph(header)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    if watermark.logo_png:
        paragraph.add_run().add_picture(BytesIO(watermark.logo_png), height=DOCX_LOGO_HEIGHT)
    if watermark.text:
        separator = " " if watermark.logo_png else ""
        run = paragraph.add_run(f"{separator}{watermark.text}")
        run.font.size = DOCX_TEXT_SIZE
        gray = int(TEXT_GRAY * 255)
        run.font.color.rgb = RGBColor(gray, gray, gray)


def _stamp_pdf_page(page, watermark: Watermark, logo_xref: int) -> int:
    rect = page.rect
    short_side = min(rect.width, rect.height)
    height = short_side * PDF_MARK_HEIGHT_RATIO
    margin = short_side * PDF_MARGIN_RATIO
    font_size = height * 0.55
    right = rect.x1 - margin
    top = rect.y0 + margin

    if watermark.text:
        text_width = fitz.get_text_length(watermark.text, fontname="helv", fontsize=font_size)
        baseline = top + (height + font_size * 0.7) / 2
        page.insert_text(
            fitz.Point(right - text_width, baseline),
            watermark.text,
            fontname="helv",
            fontsize=font_size,
            color=(TEXT_GRAY, TEXT_GRAY, TEXT_GRAY),
            overlay=True,
        )
        right -= text_width + height * PDF_GAP_RATIO

    if watermark.logo_png:
        logo_width = height * watermark.logo_aspect_ratio
        logo_rect = fitz.Rect(right - logo_width, top, right, top + height)
        logo_xref = page.insert_image(
            logo_rect,
            stream=None if logo_xref else watermark.logo_png,
            xref=logo_xref,
            overlay=True,
        )
    return logo_xref


def _merged_pdf_metadata(current: dict, watermark: Watermark) -> dict:
    keys = ("title", "author", "subject", "keywords", "creator", "producer", "creationDate", "modDate")
    metadata = {key: current.get(key) or "" for key in keys}
    if not metadata["author"]:
        metadata["author"] = watermark.organization_name
    if watermark.text:
        metadata["keywords"] = watermark.text
    return metadata


def get_organization_watermark(organization: "Organization | None") -> Watermark | None:
    if organization is None or not organization.watermark_enabled:
        return None
    logo_png = _read_logo_png(organization)
    text = organization.watermark_text.strip()
    if not logo_png and not text:
        text = organization.name
    return Watermark(
        organization_name=organization.name,
        text=text,
        logo_png=logo_png,
        logo_aspect_ratio=_aspect_ratio(logo_png) if logo_png else 1.0,
    )


def apply_docx_watermark(docx_bytes: bytes, watermark: Watermark) -> bytes:
    document = Document(BytesIO(docx_bytes))
    for index, section in enumerate(document.sections):
        for header in _section_headers(document, section, index == 0):
            _add_docx_mark(header, watermark)
    properties = document.core_properties
    if not properties.author:
        properties.author = watermark.organization_name
    if watermark.text:
        properties.keywords = watermark.text
    out = BytesIO()
    document.save(out)
    return out.getvalue()


def apply_pdf_watermark(pdf_bytes: bytes, watermark: Watermark) -> bytes:
    document = fitz.open(stream=pdf_bytes, filetype="pdf")
    logo_xref = 0
    for page in document:
        logo_xref = _stamp_pdf_page(page, watermark, logo_xref)
    document.set_metadata(_merged_pdf_metadata(document.metadata or {}, watermark))
    return document.tobytes(garbage=3, deflate=True)


def watermark_docx_for_organization(docx_bytes: bytes, organization: "Organization | None") -> bytes:
    watermark = get_organization_watermark(organization)
    return apply_docx_watermark(docx_bytes, watermark) if watermark else docx_bytes


def watermark_pdf_for_organization(pdf_bytes: bytes, organization: "Organization | None") -> bytes:
    watermark = get_organization_watermark(organization)
    return apply_pdf_watermark(pdf_bytes, watermark) if watermark else pdf_bytes
