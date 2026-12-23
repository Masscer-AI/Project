from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from io import BytesIO
from typing import TYPE_CHECKING

import fitz
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor
from openpyxl import load_workbook
from PIL import Image, ImageDraw, ImageFont, UnidentifiedImageError
from PIL.PngImagePlugin import PngInfo
from pptx import Presentation
from pptx.dml.color import RGBColor as PptxRGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu
from pptx.util import Pt as PptxPt

if TYPE_CHECKING:
    from api.authenticate.models import Organization
    from api.messaging.models import MessageAttachment

logger = logging.getLogger(__name__)

FILE_TYPES = ("image", "pdf", "docx", "pptx", "xlsx")
METADATA_ONLY_FILE_TYPES = ("xlsx",)
MODES = ("off", "metadata", "visible")
POSITIONS = ("top_left", "top_right", "bottom_left", "bottom_right")
CONTENTS = ("logo_and_text", "logo", "text")
DEFAULT_SETTINGS = {
    "content": "logo_and_text",
    "image": {"mode": "off", "position": "bottom_right", "opacity": 60},
    "pdf": {"mode": "visible", "position": "top_right", "opacity": 60},
    "docx": {"mode": "visible", "position": "top_right", "opacity": 60},
    "pptx": {"mode": "off", "position": "top_right", "opacity": 60},
    "xlsx": {"mode": "off"},
}
WATERMARK_RESULT_DESCRIPTION = (
    "Whether the organization's watermark was added to this file automatically: 'visible' (a mark on "
    "every page, slide or image, plus metadata), 'metadata' (hidden metadata only) or 'none'. "
    "Never add a watermark yourself."
)
CLEAN_ORIGINAL_KEY = "watermark_clean_original"
CLEAN_ORIGINAL_DIR = "message_attachments/watermark_originals"

MIN_OPACITY = 10
MAX_OPACITY = 100
LOGO_MAX_PIXELS = 400
TEXT_GRAY = 0.08
DOCX_LOGO_HEIGHT = Pt(18)
DOCX_TEXT_SIZE = Pt(8)
MARK_HEIGHT_RATIO = 0.035
MARK_MARGIN_RATIO = 0.025
MARK_GAP_RATIO = 0.3
IMAGE_MARK_HEIGHT_RATIO = 0.05
IMAGE_MIN_MARK_HEIGHT = 16
IMAGE_TEXT_OPACITY_BOOST = 1.5
JPEG_QUALITY = 95
EXIF_IMAGE_DESCRIPTION = 270
EXIF_ARTIST = 315
OFFICE_PLACEHOLDER_AUTHORS = ("", "openpyxl", "python-docx", "python-pptx")
IMAGE_EXTENSIONS = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}


@dataclass(frozen=True)
class Watermark:
    organization_name: str
    text: str = ""
    logo_png: bytes | None = None
    logo_aspect_ratio: float = 1.0
    keywords: str = ""
    visible: bool = True
    position: str = "top_right"
    opacity: float = 0.6

    @property
    def is_top(self) -> bool:
        return self.position.startswith("top")

    @property
    def is_left(self) -> bool:
        return self.position.endswith("left")


def _faded_png(raw: bytes, opacity: float) -> bytes | None:
    try:
        image = Image.open(BytesIO(raw))
        image.load()
    except (UnidentifiedImageError, OSError):
        return None
    image = image.convert("RGBA")
    image.thumbnail((LOGO_MAX_PIXELS, LOGO_MAX_PIXELS))
    image.putalpha(image.getchannel("A").point(lambda value: int(value * opacity)))
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def _aspect_ratio(png: bytes) -> float:
    width, height = Image.open(BytesIO(png)).size
    return width / height


def _read_logo_png(organization: "Organization", opacity: float) -> bytes | None:
    if not organization.logo:
        return None
    try:
        with organization.logo.open("rb") as f:
            raw = f.read()
    except (FileNotFoundError, OSError):
        logger.warning("Watermark logo missing for organization %s", organization.id)
        return None
    return _faded_png(raw, opacity)


def _gray_on_white(opacity: float) -> int:
    return round((1 - (1 - TEXT_GRAY) * opacity) * 255)


def _office_author(current: str | None, watermark: Watermark) -> str:
    if (current or "") in OFFICE_PLACEHOLDER_AUTHORS:
        return watermark.organization_name
    return current


def _docx_parts(document, section, watermark: Watermark, is_first_section: bool):
    if watermark.is_top:
        parts = [section.header]
        first_page, even_page = section.first_page_header, section.even_page_header
    else:
        parts = [section.footer]
        first_page, even_page = section.first_page_footer, section.even_page_footer
    if section.different_first_page_header_footer:
        parts.append(first_page)
    if document.settings.odd_and_even_pages_header_footer:
        parts.append(even_page)
    return [part for part in parts if is_first_section or not part.is_linked_to_previous]


def _docx_mark_paragraph(part, watermark: Watermark):
    paragraphs = part.paragraphs
    if len(paragraphs) == 1 and not paragraphs[0].runs and not paragraphs[0].text:
        return paragraphs[0]
    if paragraphs and watermark.is_top:
        return paragraphs[0].insert_paragraph_before()
    return part.add_paragraph()


def _add_docx_mark(part, watermark: Watermark) -> None:
    part.is_linked_to_previous = False
    paragraph = _docx_mark_paragraph(part, watermark)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT if watermark.is_left else WD_ALIGN_PARAGRAPH.RIGHT
    if watermark.logo_png:
        paragraph.add_run().add_picture(BytesIO(watermark.logo_png), height=DOCX_LOGO_HEIGHT)
    if watermark.text:
        separator = " " if watermark.logo_png else ""
        run = paragraph.add_run(f"{separator}{watermark.text}")
        run.font.size = DOCX_TEXT_SIZE
        gray = _gray_on_white(watermark.opacity)
        run.font.color.rgb = RGBColor(gray, gray, gray)


def _mark_origin(watermark: Watermark, width: float, height: float, mark_width: float, mark_height: float, margin: float):
    left = margin if watermark.is_left else width - margin - mark_width
    top = margin if watermark.is_top else height - margin - mark_height
    return left, top


def _stamp_pdf_page(page, watermark: Watermark, logo_xref: int) -> int:
    rect = page.rect
    short_side = min(rect.width, rect.height)
    height = short_side * MARK_HEIGHT_RATIO
    margin = short_side * MARK_MARGIN_RATIO
    font_size = height * 0.55
    logo_width = height * watermark.logo_aspect_ratio if watermark.logo_png else 0
    text_width = (
        fitz.get_text_length(watermark.text, fontname="helv", fontsize=font_size) if watermark.text else 0
    )
    gap = height * MARK_GAP_RATIO if logo_width and text_width else 0
    left, top = _mark_origin(watermark, rect.width, rect.height, logo_width + gap + text_width, height, margin)
    left += rect.x0
    top += rect.y0

    if watermark.logo_png:
        logo_xref = page.insert_image(
            fitz.Rect(left, top, left + logo_width, top + height),
            stream=None if logo_xref else watermark.logo_png,
            xref=logo_xref,
            overlay=True,
        )
    if watermark.text:
        page.insert_text(
            fitz.Point(left + logo_width + gap, top + (height + font_size * 0.7) / 2),
            watermark.text,
            fontname="helv",
            fontsize=font_size,
            color=(TEXT_GRAY, TEXT_GRAY, TEXT_GRAY),
            fill_opacity=watermark.opacity,
            overlay=True,
        )
    return logo_xref


def _merged_pdf_metadata(current: dict, watermark: Watermark) -> dict:
    keys = ("title", "author", "subject", "keywords", "creator", "producer", "creationDate", "modDate")
    metadata = {key: current.get(key) or "" for key in keys}
    if not metadata["author"]:
        metadata["author"] = watermark.organization_name
    if watermark.keywords:
        metadata["keywords"] = watermark.keywords
    return metadata


def _stamp_image(image: Image.Image, watermark: Watermark) -> Image.Image:
    base = image.convert("RGBA")
    short_side = min(base.size)
    height = max(int(short_side * IMAGE_MARK_HEIGHT_RATIO), IMAGE_MIN_MARK_HEIGHT)
    margin = int(short_side * MARK_MARGIN_RATIO)
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    font = ImageFont.load_default(size=height * 0.6)
    outline = max(1, height // 28)

    logo = None
    if watermark.logo_png:
        logo = Image.open(BytesIO(watermark.logo_png))
        logo = logo.resize((max(1, int(height * watermark.logo_aspect_ratio)), height))
    logo_width = logo.width if logo else 0
    text_width = int(draw.textlength(watermark.text, font=font)) + outline * 2 if watermark.text else 0
    gap = int(height * MARK_GAP_RATIO) if logo_width and text_width else 0
    left, top = _mark_origin(watermark, base.width, base.height, logo_width + gap + text_width, height, margin)
    left, top = int(left), int(top)

    if logo:
        layer.paste(logo, (left, top), logo)
    if watermark.text:
        draw.text(
            (left + logo_width + gap + outline, top + height / 2),
            watermark.text,
            font=font,
            anchor="lm",
            fill=(255, 255, 255, min(255, round(255 * watermark.opacity * IMAGE_TEXT_OPACITY_BOOST))),
            stroke_width=outline,
            stroke_fill=(0, 0, 0, round(255 * watermark.opacity)),
        )
    return Image.alpha_composite(base, layer)


def _save_image(image: Image.Image, image_format: str, watermark: Watermark) -> bytes:
    out = BytesIO()
    if image_format == "PNG":
        info = PngInfo()
        info.add_text("Author", watermark.organization_name)
        if watermark.keywords:
            info.add_text("Description", watermark.keywords)
        image.save(out, format="PNG", pnginfo=info)
        return out.getvalue()
    exif = image.getexif()
    exif[EXIF_ARTIST] = watermark.organization_name
    if watermark.keywords:
        exif[EXIF_IMAGE_DESCRIPTION] = watermark.keywords
    if image_format == "JPEG":
        image.convert("RGB").save(out, format="JPEG", quality=JPEG_QUALITY, exif=exif)
    else:
        image.save(out, format="WEBP", quality=JPEG_QUALITY, exif=exif)
    return out.getvalue()


def _stamp_slide(slide, watermark: Watermark, slide_width: int, slide_height: int) -> None:
    short_side = min(slide_width, slide_height)
    height = int(short_side * MARK_HEIGHT_RATIO * 1.3)
    margin = int(short_side * MARK_MARGIN_RATIO)
    logo_width = int(height * watermark.logo_aspect_ratio) if watermark.logo_png else 0
    top = margin if watermark.is_top else slide_height - margin - height
    logo_left = margin if watermark.is_left else slide_width - margin - logo_width

    if watermark.logo_png:
        slide.shapes.add_picture(BytesIO(watermark.logo_png), logo_left, top, height=height)
    if watermark.text:
        gap = int(height * MARK_GAP_RATIO) if logo_width else 0
        text_width = slide_width // 2
        text_left = logo_left + logo_width + gap if watermark.is_left else logo_left - gap - text_width
        frame = slide.shapes.add_textbox(text_left, top, text_width, height).text_frame
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        frame.word_wrap = False
        frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        paragraph = frame.paragraphs[0]
        paragraph.alignment = PP_ALIGN.LEFT if watermark.is_left else PP_ALIGN.RIGHT
        run = paragraph.add_run()
        run.text = watermark.text
        run.font.size = PptxPt(max(8, round(Emu(height).pt * 0.5)))
        gray = round(TEXT_GRAY * 255)
        run.font.color.rgb = PptxRGBColor(gray, gray, gray)
        color = run.font._element.find(qn("a:solidFill")).find(qn("a:srgbClr"))
        alpha = color.makeelement(qn("a:alpha"), {"val": str(round(watermark.opacity * 100000))})
        color.append(alpha)


def resolve_watermark_settings(stored: dict | None) -> dict:
    stored = stored or {}
    settings = {"content": stored.get("content", DEFAULT_SETTINGS["content"])}
    for file_type in FILE_TYPES:
        settings[file_type] = {**DEFAULT_SETTINGS[file_type], **stored.get(file_type, {})}
    return settings


def validate_watermark_settings(payload) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("watermark_settings must be an object")
    unknown = set(payload) - {"content", *FILE_TYPES}
    if unknown:
        raise ValueError(f"Unknown watermark_settings keys: {', '.join(sorted(unknown))}")
    if payload.get("content", DEFAULT_SETTINGS["content"]) not in CONTENTS:
        raise ValueError(f"content must be one of: {', '.join(CONTENTS)}")
    for file_type in FILE_TYPES:
        entry = payload.get(file_type, {})
        if not isinstance(entry, dict):
            raise ValueError(f"{file_type} must be an object")
        allowed_modes = ("off", "metadata") if file_type in METADATA_ONLY_FILE_TYPES else MODES
        if entry.get("mode", "off") not in allowed_modes:
            raise ValueError(f"{file_type}.mode must be one of: {', '.join(allowed_modes)}")
        if "position" in entry and (
            file_type in METADATA_ONLY_FILE_TYPES or entry["position"] not in POSITIONS
        ):
            raise ValueError(f"{file_type}.position must be one of: {', '.join(POSITIONS)}")
        opacity = entry.get("opacity", MIN_OPACITY)
        if (
            ("opacity" in entry and file_type in METADATA_ONLY_FILE_TYPES)
            or type(opacity) is not int
            or not MIN_OPACITY <= opacity <= MAX_OPACITY
        ):
            raise ValueError(
                f"{file_type}.opacity must be a whole number from {MIN_OPACITY} to {MAX_OPACITY}"
            )
    return resolve_watermark_settings(payload)


def get_organization_watermark(organization: "Organization | None", file_type: str) -> Watermark | None:
    if organization is None or not organization.watermark_enabled:
        return None
    settings = resolve_watermark_settings(organization.watermark_settings)
    mode = settings[file_type]["mode"]
    if mode == "off":
        return None
    keywords = organization.watermark_text.strip()
    if mode == "metadata":
        return Watermark(organization_name=organization.name, keywords=keywords, visible=False)

    content = settings["content"]
    opacity = settings[file_type]["opacity"] / 100
    logo_png = _read_logo_png(organization, opacity) if content != "text" else None
    text = keywords if content != "logo" else ""
    if not logo_png and not text:
        text = keywords or organization.name
    return Watermark(
        organization_name=organization.name,
        text=text,
        logo_png=logo_png,
        logo_aspect_ratio=_aspect_ratio(logo_png) if logo_png else 1.0,
        keywords=keywords,
        position=settings[file_type]["position"],
        opacity=opacity,
    )


def apply_docx_watermark(docx_bytes: bytes, watermark: Watermark) -> bytes:
    document = Document(BytesIO(docx_bytes))
    if watermark.visible:
        for index, section in enumerate(document.sections):
            for part in _docx_parts(document, section, watermark, index == 0):
                _add_docx_mark(part, watermark)
    properties = document.core_properties
    properties.author = _office_author(properties.author, watermark)
    if watermark.keywords:
        properties.keywords = watermark.keywords
    out = BytesIO()
    document.save(out)
    return out.getvalue()


def apply_pdf_watermark(pdf_bytes: bytes, watermark: Watermark) -> bytes:
    document = fitz.open(stream=pdf_bytes, filetype="pdf")
    if watermark.visible:
        logo_xref = 0
        for page in document:
            logo_xref = _stamp_pdf_page(page, watermark, logo_xref)
    document.set_metadata(_merged_pdf_metadata(document.metadata or {}, watermark))
    return document.tobytes(garbage=3, deflate=True)


def apply_image_watermark(image_bytes: bytes, watermark: Watermark) -> bytes:
    image = Image.open(BytesIO(image_bytes))
    image_format = image.format
    if image_format not in IMAGE_EXTENSIONS:
        return image_bytes
    if watermark.visible:
        image = _stamp_image(image, watermark)
    return _save_image(image, image_format, watermark)


def apply_pptx_watermark(pptx_bytes: bytes, watermark: Watermark) -> bytes:
    presentation = Presentation(BytesIO(pptx_bytes))
    if watermark.visible:
        for slide in presentation.slides:
            _stamp_slide(slide, watermark, presentation.slide_width, presentation.slide_height)
    properties = presentation.core_properties
    properties.author = _office_author(properties.author, watermark)
    if watermark.keywords:
        properties.keywords = watermark.keywords
    out = BytesIO()
    presentation.save(out)
    return out.getvalue()


def apply_xlsx_watermark(xlsx_bytes: bytes, watermark: Watermark) -> bytes:
    workbook = load_workbook(BytesIO(xlsx_bytes))
    workbook.properties.creator = _office_author(workbook.properties.creator, watermark)
    if watermark.keywords:
        workbook.properties.keywords = watermark.keywords
    out = BytesIO()
    workbook.save(out)
    return out.getvalue()


APPLIERS = {
    "image": apply_image_watermark,
    "pdf": apply_pdf_watermark,
    "docx": apply_docx_watermark,
    "pptx": apply_pptx_watermark,
    "xlsx": apply_xlsx_watermark,
}


def watermark_organization(conversation, organization_id) -> "Organization | None":
    if not organization_id:
        return conversation.organization
    from api.authenticate.models import Organization

    return Organization.objects.filter(id=organization_id).first()


def watermark_status(watermark: Watermark | None) -> str:
    if watermark is None:
        return "none"
    return "visible" if watermark.visible else "metadata"


def watermark_file_for_organization(
    raw: bytes, file_type: str, organization: "Organization | None"
) -> tuple[bytes, str]:
    watermark = get_organization_watermark(organization, file_type)
    marked = APPLIERS[file_type](raw, watermark) if watermark else raw
    return marked, watermark_status(watermark)


def save_clean_original(attachment: "MessageAttachment", raw: bytes) -> None:
    extension = os.path.splitext(attachment.file.name)[1]
    name = default_storage.save(f"{CLEAN_ORIGINAL_DIR}/{attachment.id}{extension}", ContentFile(raw))
    attachment.metadata = {**(attachment.metadata or {}), CLEAN_ORIGINAL_KEY: name}
    attachment.save(update_fields=["metadata"])


def clean_original_path(attachment: "MessageAttachment") -> str:
    name = (attachment.metadata or {}).get(CLEAN_ORIGINAL_KEY)
    if name and default_storage.exists(name):
        return default_storage.path(name)
    return attachment.file.path


def delete_clean_original(attachment: "MessageAttachment") -> None:
    name = (attachment.metadata or {}).get(CLEAN_ORIGINAL_KEY)
    if name:
        default_storage.delete(name)
