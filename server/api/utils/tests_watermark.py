import os
from io import BytesIO
from unittest.mock import patch

import fitz
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import SimpleTestCase, TestCase
from docx import Document
from openpyxl import Workbook, load_workbook
from PIL import Image, ImageChops
from pptx import Presentation

from api.ai_layers.models import LanguageModel
from api.ai_layers.tools.create_image import _create_image_impl
from api.ai_layers.tools.generate_document_file import _generate_document_file_impl
from api.ai_layers.tools.generate_excel_file import _generate_excel_file_impl
from api.authenticate.models import Organization
from api.consumption.models import Currency
from api.messaging.gallery import _delete_attachment_file
from api.messaging.models import Conversation, MessageAttachment
from api.providers.models import AIProvider
from api.utils.watermark import (
    CLEAN_ORIGINAL_KEY,
    DEFAULT_SETTINGS,
    Watermark,
    apply_docx_watermark,
    apply_image_watermark,
    apply_pdf_watermark,
    apply_pptx_watermark,
    apply_xlsx_watermark,
    clean_original_path,
    get_organization_watermark,
    resolve_watermark_settings,
    validate_watermark_settings,
)


def _bootstrap():
    Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
    provider, _ = AIProvider.objects.get_or_create(name="OpenAI-watermark")
    LanguageModel.objects.get_or_create(
        slug="gpt-watermark", defaults={"provider": provider, "name": "GPT Watermark"}
    )


def _png(width=200, height=100, color=(200, 30, 30, 255)) -> bytes:
    out = BytesIO()
    Image.new("RGBA", (width, height), color).save(out, format="PNG")
    return out.getvalue()


def _photo(image_format="PNG", size=(800, 600)) -> bytes:
    out = BytesIO()
    Image.new("RGB", size, (10, 120, 60)).save(out, format=image_format)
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


def _pptx(slides: int = 2) -> bytes:
    presentation = Presentation()
    for _ in range(slides):
        presentation.slides.add_slide(presentation.slide_layouts[6])
    out = BytesIO()
    presentation.save(out)
    return out.getvalue()


def _xlsx() -> bytes:
    workbook = Workbook()
    workbook.active.append(["a", "b"])
    out = BytesIO()
    workbook.save(out)
    return out.getvalue()


def _part_texts(docx_bytes: bytes, part_name: str = "header") -> list[str]:
    section = Document(BytesIO(docx_bytes)).sections[0]
    return [p.text for p in getattr(section, part_name).paragraphs]


def _header_image_count(docx_bytes: bytes) -> int:
    document = Document(BytesIO(docx_bytes))
    return len(document.sections[0].header._element.xpath(".//pic:pic"))


def _changed_box(original: bytes, marked: bytes):
    before = Image.open(BytesIO(original)).convert("RGB")
    after = Image.open(BytesIO(marked)).convert("RGB")
    return ImageChops.difference(before, after).getbbox()


class WatermarkSettingsTests(SimpleTestCase):
    def test_empty_settings_resolve_to_defaults(self):
        self.assertEqual(resolve_watermark_settings({}), DEFAULT_SETTINGS)
        self.assertEqual(resolve_watermark_settings(None), DEFAULT_SETTINGS)

    def test_partial_settings_keep_other_defaults(self):
        settings = validate_watermark_settings({"image": {"mode": "visible"}, "content": "logo"})

        self.assertEqual(settings["image"], {"mode": "visible", "position": "bottom_right", "opacity": 60})
        self.assertEqual(settings["docx"], {"mode": "visible", "position": "top_right", "opacity": 60})
        self.assertEqual(settings["content"], "logo")

    def test_invalid_settings_are_rejected(self):
        invalid = [
            "visible",
            {"video": {"mode": "visible"}},
            {"content": "everything"},
            {"image": {"mode": "loud"}},
            {"pdf": {"mode": "visible", "position": "center"}},
            {"xlsx": {"mode": "visible"}},
            {"xlsx": {"mode": "metadata", "position": "top_left"}},
            {"xlsx": {"mode": "metadata", "opacity": 50}},
            {"image": {"opacity": 5}},
            {"image": {"opacity": 101}},
            {"image": {"opacity": 50.5}},
            {"image": {"opacity": "60"}},
            {"image": {"opacity": True}},
            {"docx": "visible"},
        ]
        for payload in invalid:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                validate_watermark_settings(payload)


class WatermarkOpacityTests(SimpleTestCase):
    def _logo_alpha(self, marked_docx: bytes) -> int:
        document = Document(BytesIO(marked_docx))
        blip = document.sections[0].header._element.xpath(".//a:blip")[0]
        relation_id = blip.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
        blob = document.sections[0].header.part.related_parts[relation_id].blob
        return Image.open(BytesIO(blob)).getchannel("A").getextrema()[1]

    def test_docx_text_gets_lighter_as_opacity_drops(self):
        grays = []
        for opacity in (1.0, 0.6, 0.2):
            result = apply_docx_watermark(_docx(), Watermark("Acme", "Confidencial", opacity=opacity))
            run = Document(BytesIO(result)).sections[0].header.paragraphs[0].runs[0]
            grays.append(run.font.color.rgb[0])

        self.assertEqual(grays, sorted(grays))
        self.assertLess(grays[0], 30)
        self.assertEqual(grays[1], 114)
        self.assertGreater(grays[2], 200)

    def test_pdf_text_uses_the_opacity(self):
        result = apply_pdf_watermark(_pdf(pages=1), Watermark("Acme", "Confidencial", opacity=0.3))

        document = fitz.open(stream=result, filetype="pdf")
        graphics_states = [
            document.xref_object(xref) for xref in range(1, document.xref_length())
            if "/ca " in document.xref_object(xref)
        ]
        self.assertTrue(any("/ca .3" in state for state in graphics_states), graphics_states)

    def test_image_mark_changes_pixels_less_at_low_opacity(self):
        original = Image.open(BytesIO(_photo())).convert("RGB")
        totals = []
        for opacity in (1.0, 0.2):
            marked = apply_image_watermark(
                _photo(), Watermark("Acme", "Confidencial", _png(), 2.0, opacity=opacity)
            )
            difference = ImageChops.difference(original, Image.open(BytesIO(marked)).convert("RGB"))
            totals.append(sum(sum(pixel) for pixel in difference.getdata()))

        self.assertGreater(totals[0], totals[1] * 1.2)
        self.assertGreater(totals[1], 0)

    def test_pptx_text_carries_alpha(self):
        result = apply_pptx_watermark(_pptx(slides=1), Watermark("Acme", "Confidencial", opacity=0.4))

        slide = Presentation(BytesIO(result)).slides[0]
        alphas = slide.shapes[0]._element.xpath(".//a:srgbClr/a:alpha/@val")
        self.assertEqual(alphas, ["40000"])


class ApplyDocxWatermarkTests(SimpleTestCase):
    def test_adds_logo_and_text_to_header_and_metadata(self):
        watermark = Watermark("Acme", "Confidencial", _png(), 2.0, keywords="Confidencial")

        result = apply_docx_watermark(_docx(), watermark)

        self.assertEqual(_part_texts(result)[0], " Confidencial")
        self.assertEqual(_header_image_count(result), 1)
        properties = Document(BytesIO(result)).core_properties
        self.assertEqual(properties.keywords, "Confidencial")
        self.assertEqual(properties.author, "Acme")

    def test_keeps_existing_header_content_below_the_mark(self):
        result = apply_docx_watermark(
            _docx(header_text="Membrete original"), Watermark("Acme", "Confidencial")
        )

        self.assertEqual(_part_texts(result), ["Confidencial", "Membrete original"])

    def test_bottom_left_goes_to_the_footer_aligned_left(self):
        result = apply_docx_watermark(
            _docx(), Watermark("Acme", "Confidencial", position="bottom_left")
        )

        footer = Document(BytesIO(result)).sections[0].footer
        self.assertEqual([p.text for p in footer.paragraphs], ["Confidencial"])
        self.assertEqual(footer.paragraphs[0].alignment, 0)
        self.assertEqual("".join(_part_texts(result)), "")

    def test_metadata_only_leaves_pages_untouched(self):
        result = apply_docx_watermark(
            _docx(), Watermark("Acme", keywords="Confidencial", visible=False)
        )

        self.assertEqual("".join(_part_texts(result)), "")
        self.assertEqual(Document(BytesIO(result)).core_properties.keywords, "Confidencial")

    def test_keeps_a_real_author(self):
        source = Document(BytesIO(_docx()))
        source.core_properties.author = "Ana"
        out = BytesIO()
        source.save(out)

        result = apply_docx_watermark(out.getvalue(), Watermark("Acme", "Confidencial"))

        self.assertEqual(Document(BytesIO(result)).core_properties.author, "Ana")


class ApplyPdfWatermarkTests(SimpleTestCase):
    def test_stamps_every_page_top_right_and_shares_one_logo_image(self):
        watermark = Watermark("Acme", "Confidencial", _png(), 2.0, keywords="Confidencial")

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

    def test_bottom_left_position(self):
        watermark = Watermark("Acme", "Confidencial", _png(), 2.0, position="bottom_left")

        page = fitz.open(stream=apply_pdf_watermark(_pdf(pages=1), watermark), filetype="pdf")[0]

        hit = page.search_for("Confidencial")[0]
        logo_rect = page.get_image_rects(page.get_images()[0][0])[0]
        self.assertLess(logo_rect.x0, page.rect.width * 0.1)
        self.assertGreater(logo_rect.y0, page.rect.height * 0.9)
        self.assertGreater(hit.x0, logo_rect.x1)
        self.assertLess(hit.x1, page.rect.width / 2)

    def test_metadata_only_leaves_pages_untouched(self):
        result = apply_pdf_watermark(
            _pdf(pages=1), Watermark("Acme", keywords="Borrador", visible=False)
        )

        document = fitz.open(stream=result, filetype="pdf")
        self.assertEqual(document[0].get_text().strip(), "Page 1")
        self.assertEqual(document[0].get_images(), [])
        self.assertEqual(document.metadata["keywords"], "Borrador")


class ApplyImageWatermarkTests(SimpleTestCase):
    def test_visible_mark_only_changes_the_chosen_corner(self):
        original = _photo()
        corners = {
            "top_left": lambda box: box[2] < 400 and box[3] < 300,
            "top_right": lambda box: box[0] > 400 and box[3] < 300,
            "bottom_left": lambda box: box[2] < 400 and box[1] > 300,
            "bottom_right": lambda box: box[0] > 400 and box[1] > 300,
        }
        for position, in_corner in corners.items():
            with self.subTest(position=position):
                watermark = Watermark("Acme", "Confidencial", _png(), 2.0, position=position)

                marked = apply_image_watermark(original, watermark)

                box = _changed_box(original, marked)
                self.assertIsNotNone(box)
                self.assertTrue(in_corner(box), box)
                self.assertEqual(Image.open(BytesIO(marked)).size, (800, 600))

    def test_png_metadata(self):
        marked = apply_image_watermark(
            _photo(), Watermark("Acme", keywords="Confidencial", visible=False)
        )

        image = Image.open(BytesIO(marked))
        self.assertEqual(image.format, "PNG")
        self.assertEqual(image.text["Author"], "Acme")
        self.assertEqual(image.text["Description"], "Confidencial")
        self.assertIsNone(_changed_box(_photo(), marked))

    def test_jpeg_and_webp_keep_their_format_and_get_exif(self):
        for image_format in ("JPEG", "WEBP"):
            with self.subTest(image_format=image_format):
                marked = apply_image_watermark(
                    _photo(image_format), Watermark("Acme", "Confidencial", keywords="Confidencial")
                )

                image = Image.open(BytesIO(marked))
                self.assertEqual(image.format, image_format)
                self.assertEqual(image.getexif()[315], "Acme")
                self.assertEqual(image.getexif()[270], "Confidencial")

    def test_unsupported_format_is_returned_unchanged(self):
        gif = _photo("GIF")

        self.assertEqual(apply_image_watermark(gif, Watermark("Acme", "Confidencial")), gif)


class ApplyOfficeWatermarkTests(SimpleTestCase):
    def test_pptx_marks_every_slide_and_sets_metadata(self):
        watermark = Watermark("Acme", "Confidencial", _png(), 2.0, keywords="Confidencial")

        presentation = Presentation(BytesIO(apply_pptx_watermark(_pptx(slides=3), watermark)))

        for slide in presentation.slides:
            pictures = [s for s in slide.shapes if s.shape_type == 13]
            texts = [s for s in slide.shapes if s.has_text_frame]
            self.assertEqual(len(pictures), 1)
            self.assertEqual([s.text_frame.text for s in texts], ["Confidencial"])
            self.assertGreater(pictures[0].left, presentation.slide_width / 2)
            self.assertLess(pictures[0].top, presentation.slide_height * 0.1)
            self.assertLessEqual(texts[0].left + texts[0].width, pictures[0].left)
        self.assertEqual(presentation.core_properties.author, "Acme")
        self.assertEqual(presentation.core_properties.keywords, "Confidencial")

    def test_pptx_metadata_only_adds_no_shapes(self):
        result = apply_pptx_watermark(_pptx(), Watermark("Acme", keywords="X", visible=False))

        presentation = Presentation(BytesIO(result))
        self.assertEqual([len(slide.shapes) for slide in presentation.slides], [0, 0])
        self.assertEqual(presentation.core_properties.keywords, "X")

    def test_xlsx_sets_metadata_and_keeps_cells(self):
        result = apply_xlsx_watermark(
            _xlsx(), Watermark("Acme", keywords="Confidencial", visible=False)
        )

        workbook = load_workbook(BytesIO(result))
        self.assertEqual(workbook.properties.creator, "Acme")
        self.assertEqual(workbook.properties.keywords, "Confidencial")
        self.assertEqual([c.value for c in workbook.active[1]], ["a", "b"])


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
            _delete_attachment_file(attachment)

    def _enable(self, text="", **settings):
        self.org.watermark_enabled = True
        self.org.watermark_text = text
        self.org.watermark_settings = settings
        self.org.save()

    def _set_logo(self, content: bytes, name: str):
        self.org.logo.save(name, ContentFile(content), save=True)

    def _read(self, attachment_id) -> bytes:
        attachment = MessageAttachment.objects.get(id=attachment_id)
        with attachment.file.open("rb") as f:
            return f.read()

    def _generate_docx(self) -> bytes:
        result = _generate_document_file_impl(
            document_string="# Report\n\nHello",
            extension="md",
            output_filename="report.docx",
            conversation_id=str(self.conversation.id),
            user_id=self.owner.id,
            agent_slug=None,
        )
        return self._read(result.attachment_id)

    def _generate_image(self, guidance=None):
        with (
            patch(
                "api.ai_layers.tools.create_image._generate_image_openai",
                return_value=(_photo(), "image/png"),
            ) as generate,
            patch(
                "api.authenticate.services.FeatureFlagService.is_feature_enabled",
                return_value=(True, ""),
            ),
            patch("api.consumption.tasks.async_register_image_generation.delay"),
        ):
            result = _create_image_impl(
                prompt="a green field",
                model=None,
                aspect_ratio="square",
                guidance_attachments=guidance or [],
                conversation_id=str(self.conversation.id),
                user_id=self.owner.id,
                agent_slug=None,
            )
        return MessageAttachment.objects.get(id=result.attachment_id), generate

    def test_disabled_organization_has_no_watermark(self):
        self.org.watermark_text = "Confidencial"
        self.org.save()

        self.assertIsNone(get_organization_watermark(self.org, "docx"))
        self.assertIsNone(get_organization_watermark(None, "docx"))

    def test_defaults_mark_word_and_pdf_only(self):
        self._enable("Confidencial")

        self.assertTrue(get_organization_watermark(self.org, "docx").visible)
        self.assertEqual(get_organization_watermark(self.org, "pdf").position, "top_right")
        for file_type in ("image", "pptx", "xlsx"):
            self.assertIsNone(get_organization_watermark(self.org, file_type))

    def test_file_type_mode_and_position_are_respected(self):
        self._enable(
            "Confidencial",
            image={"mode": "visible", "position": "top_left"},
            pdf={"mode": "metadata"},
            docx={"mode": "off"},
        )

        self.assertEqual(get_organization_watermark(self.org, "image").position, "top_left")
        metadata_only = get_organization_watermark(self.org, "pdf")
        self.assertFalse(metadata_only.visible)
        self.assertEqual(metadata_only.keywords, "Confidencial")
        self.assertIsNone(get_organization_watermark(self.org, "docx"))

    def test_content_setting_picks_logo_or_text(self):
        self._set_logo(_png(300, 100), "logo.png")

        self._enable("Confidencial", content="logo")
        logo_only = get_organization_watermark(self.org, "docx")
        self.assertEqual(logo_only.text, "")
        self.assertIsNotNone(logo_only.logo_png)
        self.assertEqual(logo_only.keywords, "Confidencial")

        self._enable("Confidencial", content="text")
        text_only = get_organization_watermark(self.org, "docx")
        self.assertEqual(text_only.text, "Confidencial")
        self.assertIsNone(text_only.logo_png)

    def test_nothing_to_show_falls_back_to_text_or_organization_name(self):
        self._enable()
        self.assertEqual(get_organization_watermark(self.org, "docx").text, "Acme Org")

        self._enable("Confidencial", content="logo")
        self.assertEqual(get_organization_watermark(self.org, "docx").text, "Confidencial")

    def test_unreadable_logo_falls_back_to_text(self):
        self._enable()
        self._set_logo(b"<svg xmlns='http://www.w3.org/2000/svg'/>", "logo.svg")

        watermark = get_organization_watermark(self.org, "docx")

        self.assertIsNone(watermark.logo_png)
        self.assertEqual(watermark.text, "Acme Org")

    def test_opacity_setting_reaches_the_logo_and_the_mark(self):
        self._enable("Confidencial", docx={"mode": "visible", "opacity": 100}, pdf={"opacity": 20})
        self._set_logo(_png(300, 100), "logo.png")

        full = get_organization_watermark(self.org, "docx")
        faint = get_organization_watermark(self.org, "pdf")

        self.assertEqual(full.opacity, 1.0)
        self.assertEqual(Image.open(BytesIO(full.logo_png)).getchannel("A").getextrema(), (255, 255))
        self.assertEqual(faint.opacity, 0.2)
        self.assertEqual(Image.open(BytesIO(faint.logo_png)).getchannel("A").getextrema(), (51, 51))

    def test_logo_is_faded_and_keeps_aspect_ratio(self):
        self._enable()
        self._set_logo(_png(300, 100), "logo.png")

        watermark = get_organization_watermark(self.org, "docx")

        self.assertEqual(watermark.text, "")
        self.assertAlmostEqual(watermark.logo_aspect_ratio, 3.0)
        alpha = Image.open(BytesIO(watermark.logo_png)).getchannel("A").getextrema()
        self.assertEqual(alpha, (153, 153))

    def test_generate_document_file_adds_watermark_when_enabled(self):
        self._enable("Confidencial")
        self._set_logo(_png(), "logo.png")

        docx_bytes = self._generate_docx()

        self.assertEqual(_part_texts(docx_bytes)[0], " Confidencial")
        self.assertEqual(_header_image_count(docx_bytes), 1)

    def test_generate_document_file_unchanged_when_disabled(self):
        docx_bytes = self._generate_docx()

        self.assertEqual("".join(_part_texts(docx_bytes)), "")
        self.assertEqual(_header_image_count(docx_bytes), 0)

    def test_generate_excel_file_gets_metadata_when_enabled(self):
        self._enable("Confidencial", xlsx={"mode": "metadata"})

        result = _generate_excel_file_impl(
            sheets_json='[{"name": "Datos", "headers": ["a"], "rows": [["1"]]}]',
            output_filename="datos.xlsx",
            conversation_id=str(self.conversation.id),
            user_id=self.owner.id,
            agent_slug=None,
        )

        workbook = load_workbook(BytesIO(self._read(result.attachment_id)))
        self.assertEqual(workbook.properties.creator, "Acme Org")
        self.assertEqual(workbook.properties.keywords, "Confidencial")

    def test_visible_image_keeps_a_clean_original_for_later_edits(self):
        self._enable("Confidencial", image={"mode": "visible", "position": "bottom_right"})

        attachment, _ = self._generate_image()

        with attachment.file.open("rb") as f:
            self.assertIsNotNone(_changed_box(_photo(), f.read()))
        clean_path = clean_original_path(attachment)
        self.assertNotEqual(clean_path, attachment.file.path)
        with open(clean_path, "rb") as f:
            self.assertEqual(f.read(), _photo())

        opened = []
        real_open = open

        def spy_open(path, *args, **kwargs):
            opened.append(str(path))
            return real_open(path, *args, **kwargs)

        with patch("api.ai_layers.tools.create_image.open", spy_open, create=True):
            with patch(
                "api.ai_layers.tools.create_image.images_edit",
                side_effect=RuntimeError("stop after opening guidance"),
            ), patch("api.authenticate.services.FeatureFlagService.is_feature_enabled", return_value=(True, "")):
                with self.assertRaises(ValueError):
                    _create_image_impl(
                        prompt="make it bluer",
                        model="gpt-image-2.5-flare",
                        aspect_ratio="square",
                        guidance_attachments=[str(attachment.id)],
                        conversation_id=str(self.conversation.id),
                        user_id=self.owner.id,
                        agent_slug=None,
                    )
        self.assertEqual(opened, [clean_path])

    def test_deleting_the_attachment_file_removes_the_clean_original(self):
        self._enable(image={"mode": "visible"})
        attachment, _ = self._generate_image()
        clean_name = attachment.metadata[CLEAN_ORIGINAL_KEY]
        self.assertTrue(default_storage.exists(clean_name))

        _delete_attachment_file(attachment)

        self.assertFalse(default_storage.exists(clean_name))

    def test_metadata_only_image_keeps_no_extra_copy(self):
        self._enable("Confidencial", image={"mode": "metadata"})

        attachment, _ = self._generate_image()

        self.assertNotIn(CLEAN_ORIGINAL_KEY, attachment.metadata)
        self.assertEqual(clean_original_path(attachment), attachment.file.path)
        with attachment.file.open("rb") as f:
            self.assertEqual(Image.open(f).text["Author"], "Acme Org")

    def test_image_untouched_when_image_mode_is_off(self):
        self._enable("Confidencial")

        attachment, _ = self._generate_image()

        with attachment.file.open("rb") as f:
            self.assertEqual(f.read(), _photo())
        self.assertEqual(os.path.splitext(attachment.file.name)[1], ".png")

    def test_conversation_without_organization_uses_the_organization_from_the_agent_task(self):
        self._enable("Confidencial")
        app_chat = Conversation.objects.create(user=self.owner, title="App chat")
        self.addCleanup(
            lambda: [
                _delete_attachment_file(a)
                for a in MessageAttachment.objects.filter(conversation=app_chat)
            ]
        )

        result = _generate_document_file_impl(
            document_string="# Report",
            extension="md",
            output_filename="report.docx",
            conversation_id=str(app_chat.id),
            user_id=self.owner.id,
            agent_slug=None,
            organization_id=str(self.org.id),
        )

        self.assertEqual(result.watermark, "visible")
        self.assertEqual(_part_texts(self._read(result.attachment_id))[0], "Confidencial")

    def test_tool_results_report_the_watermark_status(self):
        self._enable("Confidencial", image={"mode": "metadata"}, docx={"mode": "off"}, xlsx={"mode": "metadata"})

        docx_result = _generate_document_file_impl(
            document_string="# Report",
            extension="md",
            output_filename="report.docx",
            conversation_id=str(self.conversation.id),
            user_id=self.owner.id,
            agent_slug=None,
        )
        xlsx_result = _generate_excel_file_impl(
            sheets_json='[{"name": "Datos", "headers": ["a"], "rows": [["1"]]}]',
            output_filename="datos.xlsx",
            conversation_id=str(self.conversation.id),
            user_id=self.owner.id,
            agent_slug=None,
        )

        self.assertEqual(docx_result.watermark, "none")
        self.assertEqual(xlsx_result.watermark, "metadata")
        self.assertIn("watermark", docx_result.model_json_schema()["properties"])
