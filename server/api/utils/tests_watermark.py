from io import BytesIO

import fitz
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.test import SimpleTestCase, TestCase
from docx import Document
from PIL import Image

from api.ai_layers.models import LanguageModel
from api.ai_layers.tools.generate_document_file import _generate_document_file_impl
from api.authenticate.models import Organization
from api.consumption.models import Currency
from api.messaging.models import Conversation, MessageAttachment
from api.providers.models import AIProvider
from api.utils.watermark import (
    Watermark,
    apply_docx_watermark,
    apply_pdf_watermark,
    get_organization_watermark,
)


def _bootstrap():
    Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
    provider, _ = AIProvider.objects.get_or_create(name="OpenAI-watermark")
    LanguageModel.objects.get_or_create(
        slug="gpt-watermark", defaults={"provider": provider, "name": "GPT Watermark"}
    )


def _png(width=200, height=100) -> bytes:
    out = BytesIO()
    Image.new("RGBA", (width, height), (200, 30, 30, 255)).save(out, format="PNG")
    return out.getvalue()


def _docx(header_text: str = "") -> bytes:
    document = Document()
    document.add_paragraph("Body text")
    if header_text:
        document.sections[0].header.paragraphs[0].text = header_text
    out = BytesIO()
    document.save(out)
    return out.getvalue()


def _pdf(pages: int = 2) -> bytes:
    document = fitz.open()
    for index in range(pages):
        page = document.new_page(width=595, height=842)
        page.insert_text((72, 400), f"Page {index + 1}")
    return document.tobytes()


def _header_texts(docx_bytes: bytes) -> list[str]:
    document = Document(BytesIO(docx_bytes))
    return [p.text for p in document.sections[0].header.paragraphs]


def _header_image_count(docx_bytes: bytes) -> int:
    document = Document(BytesIO(docx_bytes))
    return len(document.sections[0].header._element.xpath(".//pic:pic"))


class ApplyDocxWatermarkTests(SimpleTestCase):
    def test_adds_logo_and_text_to_header_and_metadata(self):
        watermark = Watermark("Acme", "Confidencial", _png(), 2.0)

        result = apply_docx_watermark(_docx(), watermark)

        self.assertEqual(_header_texts(result)[0], " Confidencial")
        self.assertEqual(_header_image_count(result), 1)
        properties = Document(BytesIO(result)).core_properties
        self.assertEqual(properties.keywords, "Confidencial")

    def test_keeps_existing_header_content_below_the_mark(self):
        watermark = Watermark("Acme", "Confidencial", None)

        result = apply_docx_watermark(_docx(header_text="Membrete original"), watermark)

        self.assertEqual(_header_texts(result), ["Confidencial", "Membrete original"])

    def test_keeps_existing_author(self):
        source = Document(BytesIO(_docx()))
        source.core_properties.author = "Ana"
        out = BytesIO()
        source.save(out)

        result = apply_docx_watermark(out.getvalue(), Watermark("Acme", "Confidencial", None))

        self.assertEqual(Document(BytesIO(result)).core_properties.author, "Ana")


class ApplyPdfWatermarkTests(SimpleTestCase):
    def test_stamps_every_page_top_right_and_shares_one_logo_image(self):
        watermark = Watermark("Acme", "Confidencial", _png(), 2.0)

        document = fitz.open(stream=apply_pdf_watermark(_pdf(pages=3), watermark), filetype="pdf")

        logo_xrefs = set()
        for page in document:
            hits = page.search_for("Confidencial")
            self.assertEqual(len(hits), 1)
            self.assertGreater(hits[0].x0, page.rect.width / 2)
            self.assertLess(hits[0].y1, page.rect.height * 0.1)
            images = page.get_images()
            self.assertEqual(len(images), 1)
            logo_xrefs.add(images[0][0])
            logo_rect = page.get_image_rects(images[0][0])[0]
            self.assertLess(logo_rect.x1, hits[0].x0)
            self.assertAlmostEqual(logo_rect.width / logo_rect.height, 2.0, places=1)
        self.assertEqual(len(logo_xrefs), 1)
        self.assertEqual(document.metadata["author"], "Acme")
        self.assertEqual(document.metadata["keywords"], "Confidencial")

    def test_original_page_content_is_kept(self):
        result = apply_pdf_watermark(_pdf(pages=1), Watermark("Acme", "Borrador", None))

        page = fitz.open(stream=result, filetype="pdf")[0]
        self.assertIn("Page 1", page.get_text())
        self.assertEqual(page.get_images(), [])


class OrganizationWatermarkTests(TestCase):
    def setUp(self):
        _bootstrap()
        self.owner = User.objects.create_user(username="wm-tool-owner", password="x")
        self.org = Organization.objects.create(name="Acme Org", owner=self.owner)
        self.conversation = Conversation.objects.create(
            user=self.owner, organization=self.org, title="Docs"
        )

    def tearDown(self):
        if self.org.logo:
            self.org.logo.delete(save=False)
        for attachment in MessageAttachment.objects.filter(conversation=self.conversation):
            attachment.file.delete(save=False)

    def _set_logo(self, content: bytes, name: str):
        self.org.logo.save(name, ContentFile(content), save=True)

    def _generate(self) -> bytes:
        result = _generate_document_file_impl(
            document_string="# Report\n\nHello",
            extension="md",
            output_filename="report.docx",
            conversation_id=str(self.conversation.id),
            user_id=self.owner.id,
            agent_slug=None,
        )
        attachment = MessageAttachment.objects.get(id=result.attachment_id)
        with attachment.file.open("rb") as f:
            return f.read()

    def test_disabled_organization_has_no_watermark(self):
        self.org.watermark_text = "Confidencial"
        self.org.save()

        self.assertIsNone(get_organization_watermark(self.org))
        self.assertIsNone(get_organization_watermark(None))

    def test_enabled_without_logo_or_text_falls_back_to_organization_name(self):
        self.org.watermark_enabled = True
        self.org.save()

        watermark = get_organization_watermark(self.org)

        self.assertEqual(watermark.text, "Acme Org")
        self.assertIsNone(watermark.logo_png)

    def test_unreadable_logo_falls_back_to_text(self):
        self.org.watermark_enabled = True
        self.org.save()
        self._set_logo(b"<svg xmlns='http://www.w3.org/2000/svg'/>", "logo.svg")

        watermark = get_organization_watermark(self.org)

        self.assertIsNone(watermark.logo_png)
        self.assertEqual(watermark.text, "Acme Org")

    def test_logo_is_faded_and_keeps_aspect_ratio(self):
        self.org.watermark_enabled = True
        self.org.save()
        self._set_logo(_png(300, 100), "logo.png")

        watermark = get_organization_watermark(self.org)

        self.assertEqual(watermark.text, "")
        self.assertAlmostEqual(watermark.logo_aspect_ratio, 3.0)
        alpha = Image.open(BytesIO(watermark.logo_png)).getchannel("A").getextrema()
        self.assertEqual(alpha, (153, 153))

    def test_generate_document_file_adds_watermark_when_enabled(self):
        self.org.watermark_enabled = True
        self.org.watermark_text = "Confidencial"
        self.org.save()
        self._set_logo(_png(), "logo.png")

        docx_bytes = self._generate()

        self.assertEqual(_header_texts(docx_bytes)[0], " Confidencial")
        self.assertEqual(_header_image_count(docx_bytes), 1)

    def test_generate_document_file_unchanged_when_disabled(self):
        docx_bytes = self._generate()

        self.assertEqual("".join(_header_texts(docx_bytes)), "")
        self.assertEqual(_header_image_count(docx_bytes), 0)
