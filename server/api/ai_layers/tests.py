from typing import Any
from unittest.mock import Mock, patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from api.authenticate.models import Organization

class MasscerHelpCatalogTests(SimpleTestCase):
    def test_help_topics_json_validates(self):
        from api.ai_layers.masscer_help import load_help_topic_catalog, reload_help_topic_catalog_for_tests

        reload_help_topic_catalog_for_tests()
        catalog = load_help_topic_catalog()
        self.assertGreaterEqual(catalog.version, 1)
        self.assertGreater(len(catalog.topics), 0)
        invite = catalog.by_id("invite_user")
        self.assertIsNotNone(invite)
        self.assertIn("activeTab=members", invite.build_app_url())

    def test_platform_tools_include_masscer_help(self):
        from api.ai_layers.platform_tools import list_platform_tools

        names = list_platform_tools()
        self.assertIn("get_masscer_help_topic", names)
        self.assertIn("list_masscer_help_topics", names)
        self.assertNotIn("request_signature", names)

    def test_compliance_tools_include_request_signature(self):
        from api.ai_layers.compliance_tools import list_compliance_tools
        from api.ai_layers.tools import USER_REQUIRED_TOOL_NAMES, list_registered_tools

        names = list_compliance_tools()
        for required in (
            "request_signature",
            "read_attachment",
            "list_attachments",
            "generate_gamma_attachment",
            "generate_document_file",
            "list_knowledge_base_documents",
            "read_knowledge_base_document",
            "memory_search",
            "list_document_templates",
            "render_document_template",
            "list_user_assignments",
            "list_folio_documents",
            "update_folio_document",
            "update_folio_status",
        ):
            self.assertIn(required, names)
        self.assertNotIn("create_speech", names)
        self.assertNotIn("request_signature", list_registered_tools())
        self.assertNotIn("request_signature", USER_REQUIRED_TOOL_NAMES)

    def test_compliance_system_prompt_loads_cumplimiento_115(self):
        from api.ai_layers.compliance_assistant import (
            COMPLIANCE_ASSISTANT_NAME,
            COMPLIANCE_ASSISTANT_SYSTEM_PROMPT,
        )

        self.assertEqual(COMPLIANCE_ASSISTANT_NAME, "MASSCER CUMPLIMIENTO 115")
        self.assertIn("MASSCER CUMPLIMIENTO 115", COMPLIANCE_ASSISTANT_SYSTEM_PROMPT)
        self.assertNotIn("{{act_as}}", COMPLIANCE_ASSISTANT_SYSTEM_PROMPT)
        self.assertNotIn("{{context}}", COMPLIANCE_ASSISTANT_SYSTEM_PROMPT)

class MasscerHelpTopicToolTests(TestCase):
    def test_get_masscer_help_topic_returns_url_and_steps(self):
        from api.ai_layers.tools.get_masscer_help_topic import _get_masscer_help_topic_impl

        result = _get_masscer_help_topic_impl("invite_user", user_id=None)
        self.assertEqual(result.id, "invite_user")
        self.assertIn("/organization", result.app_url)
        self.assertGreater(len(result.steps), 0)
        self.assertTrue(result.access_allowed)

    def test_list_masscer_help_topics(self):
        from api.ai_layers.tools.list_masscer_help_topics import _list_masscer_help_topics_impl

        result = _list_masscer_help_topics_impl()
        ids = {t.id for t in result.topics}
        self.assertIn("invite_user", ids)
        self.assertIn("create_agent", ids)

class ConversationTaggingToolsRegistryTests(SimpleTestCase):
    def test_tagging_tools_are_registered(self):
        from api.ai_layers.tools import list_available_tools

        names = list_available_tools()
        for required in (
            "query_organization_tags",
            "create_organization_tag",
            "change_conversation_tags",
            "change_conversation_summary",
            "get_tag_context",
            "query_conversation",
            "list_conversations",
        ):
            self.assertIn(required, names)
        self.assertIn("create_completion", names)
        self.assertIn("generate_document_file", names)

    def test_document_maker_plugin_removed(self):
        from api.ai_layers.plugins.registry import PLUGIN_DEFINITIONS

        self.assertNotIn("document-maker", PLUGIN_DEFINITIONS)

class PluginRegistryTests(SimpleTestCase):
    def test_format_plugins_instruction_empty_when_none(self):
        from api.ai_layers.plugins import format_plugins_instruction

        self.assertEqual(format_plugins_instruction(None), "")
        self.assertEqual(format_plugins_instruction([]), "")

    def test_format_plugins_instruction_includes_enabled_plugin(self):
        from api.ai_layers.plugins import format_plugins_instruction

        rendered = format_plugins_instruction(["calculator"])
        self.assertIn("# Plugins enabled", rendered)
        self.assertIn("slug: calculator", rendered)
        self.assertIn("JSON Structure", rendered)

    def test_format_plugins_instruction_ignores_unknown(self):
        from api.ai_layers.plugins import format_plugins_instruction

        self.assertEqual(format_plugins_instruction(["not-a-real-plugin"]), "")

class AgentSessionExecutionLogTests(SimpleTestCase):
    def test_extract_tool_calls_pairs_function_calls_with_outputs(self):
        from api.ai_layers.serializers import extract_tool_calls_from_messages

        messages = [
            {"role": "user", "content": "hello"},
            {
                "type": "function_call",
                "call_id": "call_1",
                "name": "search_docs",
                "arguments": '{"query":"pricing"}',
            },
            {
                "type": "function_call",
                "call_id": "call_2",
                "name": "web_search",
                "arguments": {"query": "weather"},
            },
            {
                "type": "function_call_output",
                "call_id": "call_1",
                "output": '{"documents":[{"id":1}]}',
            },
            {
                "type": "function_call_output",
                "call_id": "call_2",
                "output": '{"error":"network timeout"}',
            },
        ]

        tool_calls = extract_tool_calls_from_messages(messages)

        self.assertEqual(len(tool_calls), 2)
        self.assertEqual(tool_calls[0]["order"], 1)
        self.assertEqual(tool_calls[0]["iteration"], 1)
        self.assertEqual(tool_calls[0]["tool_name"], "search_docs")
        self.assertEqual(tool_calls[0]["arguments"], {"query": "pricing"})
        self.assertEqual(tool_calls[0]["result"], {"documents": [{"id": 1}]})
        self.assertEqual(tool_calls[0]["error"], None)

        self.assertEqual(tool_calls[1]["order"], 2)
        self.assertEqual(tool_calls[1]["iteration"], 1)
        self.assertEqual(tool_calls[1]["tool_name"], "web_search")
        self.assertEqual(tool_calls[1]["arguments"], {"query": "weather"})
        self.assertEqual(tool_calls[1]["error"], "network timeout")

    def test_extract_tool_calls_infers_new_iteration_for_later_batch(self):
        from api.ai_layers.serializers import extract_tool_calls_from_messages

        messages = [
            {
                "type": "function_call",
                "call_id": "call_1",
                "name": "search_docs",
                "arguments": "{}",
            },
            {
                "type": "function_call_output",
                "call_id": "call_1",
                "output": '{"ok":true}',
            },
            {
                "type": "message",
                "content": [{"type": "output_text", "text": "thinking"}],
            },
            {
                "type": "function_call",
                "call_id": "call_2",
                "name": "fetch_page",
                "arguments": "{}",
            },
            {
                "type": "function_call_output",
                "call_id": "call_2",
                "output": '{"ok":true}',
            },
        ]

        tool_calls = extract_tool_calls_from_messages(messages)

        self.assertEqual([call["iteration"] for call in tool_calls], [1, 2])

class VertexGeminiTextHelpersTests(SimpleTestCase):
    def test_messages_to_contents_maps_assistant_to_model(self):
        from google.genai import types as genai_types

        from api.utils.vertex_gemini_text import _openai_style_messages_to_contents

        contents = _openai_style_messages_to_contents(
            [
                {"role": "user", "content": "Hi"},
                {"role": "assistant", "content": "Hello"},
            ],
            genai_types=genai_types,
        )
        self.assertEqual(len(contents), 2)
        self.assertEqual(contents[0].role, "user")
        self.assertEqual(contents[1].role, "model")

    def test_extract_text_concatenates_parts(self):
        from types import SimpleNamespace

        from api.utils.vertex_gemini_text import _extract_text_from_response

        part = SimpleNamespace(text="ab")
        content = SimpleNamespace(parts=[part])
        cand = SimpleNamespace(content=content)
        resp = SimpleNamespace(candidates=[cand])
        self.assertEqual(_extract_text_from_response(resp), "ab")

    def test_default_model_constant(self):
        from api.utils.vertex_gemini_text import DEFAULT_VERTEX_TEXT_MODEL

        self.assertEqual(DEFAULT_VERTEX_TEXT_MODEL, "gemini-3.5-flash-lite")

class VertexGeminiAgentLoopParallelFunctionCallTests(SimpleTestCase):
    def test_parallel_tool_responses_batched_in_single_user_turn(self):
        from google.genai import types as genai_types

        from api.ai_layers.vertex_gemini_agent_loop import VertexGeminiAgentLoop

        fc1 = genai_types.FunctionCall(name="tool_a", args={"x": 1})
        fc2 = genai_types.FunctionCall(name="tool_b", args={"y": 2})
        parallel_model_turn = genai_types.Content(
            role="model",
            parts=[
                genai_types.Part(function_call=fc1),
                genai_types.Part(function_call=fc2),
            ],
        )
        parallel_response = Mock()
        parallel_response.candidates = [Mock(content=parallel_model_turn)]
        parallel_response.usage_metadata = None

        final_model_turn = genai_types.Content(
            role="model",
            parts=[genai_types.Part.from_text(text="Done")],
        )
        final_response = Mock()
        final_response.candidates = [Mock(content=final_model_turn)]
        final_response.usage_metadata = None

        captured_contents: list[list[Any]] = []

        def fake_generate(*, model, contents, config):
            captured_contents.append(list(contents))
            if len(captured_contents) == 1:
                return parallel_response
            return final_response

        mock_client = Mock()
        mock_client.models.generate_content.side_effect = fake_generate

        def tool_a(**_kwargs):
            return {"ok": True, "tool": "a"}

        def tool_b(**_kwargs):
            return {"ok": True, "tool": "b"}

        schema = {"type": "object", "properties": {}}
        loop = VertexGeminiAgentLoop(
            tools=[
                {
                    "name": "tool_a",
                    "description": "tool a",
                    "parameters": schema,
                    "function": tool_a,
                },
                {
                    "name": "tool_b",
                    "description": "tool b",
                    "parameters": schema,
                    "function": tool_b,
                },
            ],
            instructions="test",
            model="gemini-test",
        )

        with patch(
            "api.ai_layers.vertex_gemini_agent_loop.VertexGeminiText"
        ) as mock_vx_cls:
            mock_vx_cls.return_value._get_client.return_value = mock_client
            result = loop.run([{"role": "user", "content": "run tools"}])

        self.assertEqual(result.output, "Done")
        self.assertEqual(len(captured_contents), 2)

        follow_up_contents = captured_contents[1]
        user_turns_with_function_responses = [
            c
            for c in follow_up_contents
            if getattr(c, "role", None) == "user"
            and any(
                getattr(p, "function_response", None) is not None
                for p in (getattr(c, "parts", None) or [])
            )
        ]
        self.assertEqual(len(user_turns_with_function_responses), 1)
        fr_parts = [
            p
            for p in user_turns_with_function_responses[0].parts
            if getattr(p, "function_response", None) is not None
        ]
        self.assertEqual(len(fr_parts), 2)
        names = {p.function_response.name for p in fr_parts}
        self.assertEqual(names, {"tool_a", "tool_b"})

class CreateImageModelCatalogTests(SimpleTestCase):
    def test_catalog_exposes_default_and_supported_slugs(self):
        from api.ai_layers.tools.create_image import (
            ALL_IMAGE_MODELS,
            DEFAULT_IMAGE_MODEL,
            IMAGE_GENERATION_MODELS,
            OPENAI_IMAGE_MODELS,
            GOOGLE_IMAGE_MODELS,
        )

        self.assertEqual(DEFAULT_IMAGE_MODEL, "gpt-image-2.5-flare")
        slugs = {m["slug"] for m in IMAGE_GENERATION_MODELS}
        self.assertEqual(slugs, {"gpt-image-2.5-flare", "gemini-3.1-flash-lite-image"})
        self.assertEqual(ALL_IMAGE_MODELS, slugs)
        self.assertIn("gpt-image-2.5-flare", OPENAI_IMAGE_MODELS)
        self.assertIn("gemini-3.1-flash-lite-image", GOOGLE_IMAGE_MODELS)
        self.assertNotIn("gpt-image-1.5", ALL_IMAGE_MODELS)

    def test_dynamic_descriptions_include_catalog_slugs(self):
        from api.ai_layers.tools.create_image import (
            get_tool,
            image_models_agent_instructions_snippet,
            image_models_param_description,
            image_models_tool_description_snippet,
        )

        for text in (
            image_models_param_description(),
            image_models_tool_description_snippet(),
            image_models_agent_instructions_snippet(),
        ):
            self.assertIn("gpt-image-2.5-flare", text)
            self.assertIn("gemini-3.1-flash-lite-image", text)
            self.assertIn("clear rendered text", text)
            self.assertIn("blazingly fast", text)

        tool = get_tool(conversation_id="00000000-0000-0000-0000-000000000001")
        self.assertIn("gpt-image-2.5-flare", tool["description"])
        self.assertIn("gemini-3.1-flash-lite-image", tool["description"])
        self.assertIsNone(tool["parameters"].model_fields["model"].default)

class CreateImageToolBehaviorTests(TestCase):
    def setUp(self):
        from api.ai_layers.models import Agent, LanguageModel
        from api.consumption.models import Currency
        from api.messaging.models import Conversation
        from api.providers.models import AIProvider

        Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
        provider = AIProvider.objects.create(name="OpenAI-img")
        self.llm = LanguageModel.objects.create(
            provider=provider, slug="gpt-img-test", name="GPT Img Test"
        )
        self.user = User.objects.create_user(username="img_tool_user", password="x")
        self.org = Organization.objects.create(name="Img Tool Org", owner=self.user)
        self.agent = Agent.objects.create(
            name="Img Tool Agent",
            salute="hi",
            organization=self.org,
            llm=self.llm,
            model_slug=self.llm.slug,
            model_provider="openai",
        )
        self.conversation = Conversation.objects.create(
            user=self.user, organization=self.org
        )

    @patch("api.ai_layers.tools.create_image.OpenAI")
    @patch("api.authenticate.services.FeatureFlagService.is_feature_enabled")
    def test_create_image_defaults_to_gpt_image_2(self, is_feature_enabled_mock, openai_cls_mock):
        from api.ai_layers.tools.create_image import _create_image_impl

        is_feature_enabled_mock.return_value = (True, "ok")

        client_inst = Mock()
        openai_cls_mock.return_value = client_inst
        img_obj = Mock(
            b64_json=(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
            )
        )
        client_inst.images.generate.return_value = Mock(data=[img_obj])

        result = _create_image_impl(
            prompt="default model please",
            model=None,
            aspect_ratio="square",
            guidance_attachments=[],
            conversation_id=str(self.conversation.id),
            user_id=self.user.id,
            agent_slug=self.agent.slug,
        )

        self.assertEqual(result.model, "gpt-image-2.5-flare")
        client_inst.images.generate.assert_called_once()
        self.assertEqual(client_inst.images.generate.call_args.kwargs["model"], "gpt-image-2.5-flare")

    @patch("api.ai_layers.tools.create_image._generate_image_google")
    @patch("api.authenticate.services.FeatureFlagService.is_feature_enabled")
    def test_create_image_accepts_gemini_model(self, is_feature_enabled_mock, google_gen_mock):
        from api.ai_layers.tools.create_image import _create_image_impl

        is_feature_enabled_mock.return_value = (True, "ok")
        google_gen_mock.return_value = (b"\x89PNG\r\n\x1a\n", "image/png")

        result = _create_image_impl(
            prompt="fast gemini image",
            model="gemini-3.1-flash-lite-image",
            aspect_ratio="square",
            guidance_attachments=[],
            conversation_id=str(self.conversation.id),
            user_id=self.user.id,
            agent_slug=self.agent.slug,
        )

        self.assertEqual(result.model, "gemini-3.1-flash-lite-image")
        google_gen_mock.assert_called_once()

    def test_create_image_rejects_unsupported_model(self):
        from api.ai_layers.tools.create_image import _create_image_impl

        with self.assertRaises(ValueError) as ctx:
            _create_image_impl(
                prompt="nope",
                model="gpt-image-1.5",
                aspect_ratio="square",
                guidance_attachments=[],
                conversation_id=str(self.conversation.id),
                user_id=self.user.id,
                agent_slug=self.agent.slug,
            )
        self.assertIn("Unsupported image model", str(ctx.exception))

class GenerateVideoModelTests(TestCase):
    def setUp(self):
        from api.ai_layers.models import Agent, LanguageModel
        from api.consumption.models import Currency
        from api.messaging.models import Conversation
        from api.providers.models import AIProvider

        Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
        provider = AIProvider.objects.create(name="OpenAI-vid")
        self.llm = LanguageModel.objects.create(
            provider=provider, slug="gpt-vid-test", name="GPT Vid Test"
        )
        self.user = User.objects.create_user(username="vid_tool_user", password="x")
        self.org = Organization.objects.create(name="Vid Tool Org", owner=self.user)
        self.agent = Agent.objects.create(
            name="Vid Tool Agent",
            salute="hi",
            organization=self.org,
            llm=self.llm,
            model_slug=self.llm.slug,
            model_provider="openai",
        )
        self.conversation = Conversation.objects.create(
            user=self.user, organization=self.org
        )

    def _impl(self, **kwargs):
        from api.ai_layers.tools.generate_video import _generate_video_impl

        params = {
            "prompt": "ocean waves",
            "image_attachment_id": "",
            "aspect_ratio": "landscape",
            "conversation_id": str(self.conversation.id),
            "user_id": self.user.id,
            "agent_slug": self.agent.slug,
        }
        params.update(kwargs)
        return _generate_video_impl(**params)

    @patch("api.ai_layers.tools.generate_video._omni_interaction")
    @patch("api.ai_layers.tools.generate_video._generate_video_veo", return_value=(b"veo-bytes", 8.0))
    @patch("api.authenticate.services.FeatureFlagService.is_feature_enabled", return_value=(True, "ok"))
    def test_default_model_calls_veo(self, _flag, veo_mock, omni_mock):
        result = self._impl()
        self.assertEqual(result.model, "veo-3.1-generate-001")
        veo_mock.assert_called_once()
        omni_mock.assert_not_called()

    @patch("api.ai_layers.tools.generate_video._generate_video_veo")
    @patch("api.authenticate.services.FeatureFlagService.is_feature_enabled", return_value=(True, "ok"))
    def test_reference_images_require_omni(self, _flag, veo_mock):
        with self.assertRaises(ValueError) as ctx:
            self._impl(reference_attachment_ids=["00000000-0000-0000-0000-000000000099"])
        self.assertIn("gemini-omni-1.1-flash-preview", str(ctx.exception))
        veo_mock.assert_not_called()

    @patch("api.ai_layers.tools.generate_video._omni_interaction")
    @patch("api.ai_layers.tools.generate_video._generate_video_veo")
    @patch("api.authenticate.services.FeatureFlagService.is_feature_enabled", return_value=(True, "ok"))
    def test_omni_model_stores_interaction_id(self, _flag, veo_mock, omni_mock):
        import base64
        from types import SimpleNamespace

        from api.messaging.models import MessageAttachment

        omni_mock.return_value = SimpleNamespace(
            id="int-omni-1",
            status="completed",
            output_video=SimpleNamespace(
                type="video",
                data=base64.b64encode(b"omni-bytes").decode("ascii"),
            ),
            steps=[],
        )
        result = self._impl(model="gemini-omni-1.1-flash-preview", duration_seconds=6)
        self.assertEqual(result.model, "gemini-omni-1.1-flash-preview")
        self.assertEqual(result.duration_seconds, 6.0)
        veo_mock.assert_not_called()
        create_kwargs = omni_mock.call_args.kwargs
        self.assertEqual(create_kwargs["model"], "gemini-omni-1.1-flash-preview")
        self.assertEqual(create_kwargs["generation_config"]["video_config"]["task"], "text_to_video")
        self.assertEqual(create_kwargs["response_format"]["duration"], "6s")
        self.assertTrue(create_kwargs["store"])
        attachment = MessageAttachment.objects.get(id=result.attachment_id)
        self.assertEqual(attachment.metadata["omni_interaction_id"], "int-omni-1")

class EditVideoToolTests(TestCase):
    def setUp(self):
        from django.core.files.base import ContentFile

        from api.ai_layers.models import Agent, LanguageModel
        from api.consumption.models import Currency
        from api.messaging.models import Conversation, MessageAttachment
        from api.providers.models import AIProvider

        Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
        provider = AIProvider.objects.create(name="OpenAI-edit-vid")
        llm = LanguageModel.objects.create(
            provider=provider, slug="gpt-edit-vid", name="GPT Edit Vid"
        )
        self.user = User.objects.create_user(username="edit_vid_user", password="x")
        self.org = Organization.objects.create(name="Edit Vid Org", owner=self.user)
        self.agent = Agent.objects.create(
            name="Edit Vid Agent",
            salute="hi",
            organization=self.org,
            llm=llm,
            model_slug=llm.slug,
            model_provider="openai",
        )
        self.conversation = Conversation.objects.create(
            user=self.user, organization=self.org
        )
        self.omni_video = MessageAttachment.objects.create(
            conversation=self.conversation,
            user=self.user,
            kind="file",
            file=ContentFile(b"source-mp4", name="source.mp4"),
            content_type="video/mp4",
            metadata={
                "omni_interaction_id": "int-source",
                "duration_seconds": 8,
                "aspect_ratio": "portrait",
                "model": "gemini-omni-1.1-flash-preview",
            },
        )
        self.long_video = MessageAttachment.objects.create(
            conversation=self.conversation,
            user=self.user,
            kind="file",
            file=ContentFile(b"long-mp4", name="long.mp4"),
            content_type="video/mp4",
            metadata={"duration_seconds": 11, "aspect_ratio": "landscape"},
        )

    def _edit(self, **kwargs):
        from api.ai_layers.tools.edit_video import _edit_video_impl

        params = {
            "prompt": "make the sky purple",
            "video_attachment_id": str(self.omni_video.id),
            "action": "edit",
            "reference_attachment_ids": [],
            "duration_seconds": None,
            "conversation_id": str(self.conversation.id),
            "user_id": self.user.id,
            "agent_slug": self.agent.slug,
        }
        params.update(kwargs)
        return _edit_video_impl(**params)

    @patch("api.ai_layers.tools.generate_video._omni_interaction")
    @patch("api.authenticate.services.FeatureFlagService.is_feature_enabled", return_value=(True, "ok"))
    def test_edit_uses_previous_interaction_id(self, _flag, omni_mock):
        import base64
        from types import SimpleNamespace

        omni_mock.return_value = SimpleNamespace(
            id="int-edited",
            status="completed",
            output_video=SimpleNamespace(
                type="video",
                data=base64.b64encode(b"edited-bytes").decode("ascii"),
            ),
            steps=[],
        )
        result = self._edit(action="extend")
        self.assertEqual(result.model, "gemini-omni-1.1-flash-preview")
        self.assertEqual(result.aspect_ratio, "portrait")
        create_kwargs = omni_mock.call_args.kwargs
        self.assertEqual(create_kwargs["previous_interaction_id"], "int-source")
        self.assertNotIn("generation_config", create_kwargs)
        self.assertNotIn("aspect_ratio", create_kwargs["response_format"])
        self.assertFalse(any(block.get("type") == "video" for block in create_kwargs["input"]))

    @patch("api.ai_layers.tools.generate_video._omni_interaction")
    @patch("api.authenticate.services.FeatureFlagService.is_feature_enabled", return_value=(True, "ok"))
    def test_edit_rejects_uploaded_clip_over_ten_seconds(self, _flag, omni_mock):
        with self.assertRaises(ValueError) as ctx:
            self._edit(video_attachment_id=str(self.long_video.id))
        self.assertIn("10 seconds", str(ctx.exception))
        omni_mock.assert_not_called()

class OmniMissingVideoTests(SimpleTestCase):
    def test_missing_video_error_describes_the_reply(self):
        from types import SimpleNamespace

        from api.ai_layers.tools.generate_video import _video_bytes_from_interaction

        interaction = SimpleNamespace(
            id="int-empty",
            status="completed",
            errors=[SimpleNamespace(code="safety", message="blocked the clip")],
            output_text="I cannot make that clip.",
            output_video=SimpleNamespace(
                type="video",
                mime_type="video/mp4",
                uri="gs://bucket/clip.mp4",
                data=None,
                resolution="720p",
            ),
            output_image=None,
            output_audio=None,
            steps=[
                SimpleNamespace(
                    type="model_output",
                    content=[SimpleNamespace(type="text", text="I cannot make that clip.")],
                )
            ],
            usage=SimpleNamespace(
                total_input_tokens=10,
                total_output_tokens=20,
                total_tokens=30,
                output_tokens_by_modality=[SimpleNamespace(modality="text", tokens=20)],
            ),
        )
        with self.assertRaises(ValueError) as ctx:
            _video_bytes_from_interaction(interaction)
        message = str(ctx.exception)
        self.assertIn("status=completed", message)
        self.assertIn("id=int-empty", message)
        self.assertIn("gs://bucket/clip.mp4", message)
        self.assertIn("data=none", message)
        self.assertIn("I cannot make that clip.", message)
        self.assertIn("safety: blocked the clip", message)
        self.assertIn("output_tokens=text=20", message)

class ToolAttachmentExtractionTests(SimpleTestCase):
    def test_extract_edit_video_attachments(self):
        from api.ai_layers.tasks import _extract_generate_video_attachments

        tool_calls = [
            {
                "tool_name": "edit_video",
                "result": (
                    '{"attachment_id":"7b2a85f8-0b74-4a0f-b5a0-548df74dc5be",'
                    '"name":"clip","content":"https://example.com/clip.mp4"}'
                ),
            }
        ]
        attachments, attachment_ids = _extract_generate_video_attachments(tool_calls)
        self.assertEqual(attachment_ids, ["7b2a85f8-0b74-4a0f-b5a0-548df74dc5be"])
        self.assertEqual(attachments[0]["content"], "https://example.com/clip.mp4")

    def test_extract_render_document_template_attachments(self):
        from api.ai_layers.tasks import _extract_render_document_template_attachments

        tool_calls = [
            {
                "tool_name": "render_document_template",
                "result": (
                    '{"attachment_id":"7b2a85f8-0b74-4a0f-b5a0-548df74dc5be",'
                    '"name":"contract.docx","content":"https://example.com/contract.docx"}'
                ),
            },
            {
                "tool_name": "create_image",
                "result": '{"attachment_id":"ignore","content":"https://example.com/image.png"}',
            },
        ]

        attachments, attachment_ids = _extract_render_document_template_attachments(tool_calls)

        self.assertEqual(
            attachments,
            [
                {
                    "type": "document",
                    "content": "https://example.com/contract.docx",
                    "name": "contract.docx",
                    "attachment_id": "7b2a85f8-0b74-4a0f-b5a0-548df74dc5be",
                }
            ],
        )
        self.assertEqual(attachment_ids, ["7b2a85f8-0b74-4a0f-b5a0-548df74dc5be"])

    def test_extract_generate_document_file_attachments(self):
        from api.ai_layers.tasks import _extract_generate_document_file_attachments

        tool_calls = [
            {
                "tool_name": "generate_document_file",
                "result": (
                    '{"attachment_id":"a1b2c3d4-e5f6-7890-abcd-ef1234567890",'
                    '"name":"report.docx","content":"https://example.com/report.docx"}'
                ),
            },
            {
                "tool_name": "render_document_template",
                "result": '{"attachment_id":"x","content":"https://example.com/x.docx"}',
            },
        ]

        attachments, attachment_ids = _extract_generate_document_file_attachments(
            tool_calls
        )

        self.assertEqual(
            attachments,
            [
                {
                    "type": "document",
                    "content": "https://example.com/report.docx",
                    "name": "report.docx",
                    "attachment_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
                }
            ],
        )
        self.assertEqual(
            attachment_ids, ["a1b2c3d4-e5f6-7890-abcd-ef1234567890"]
        )

    def test_extract_generate_excel_file_attachments(self):
        from api.ai_layers.tasks import _extract_generate_excel_file_attachments

        tool_calls = [
            {
                "tool_name": "generate_excel_file",
                "result": (
                    '{"attachment_id":"b2c3d4e5-f6a7-8901-bcde-f12345678901",'
                    '"name":"budget.xlsx","content":"https://example.com/budget.xlsx"}'
                ),
            }
        ]

        attachments, attachment_ids = _extract_generate_excel_file_attachments(
            tool_calls
        )

        self.assertEqual(
            attachments,
            [
                {
                    "type": "document",
                    "content": "https://example.com/budget.xlsx",
                    "name": "budget.xlsx",
                    "attachment_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
                }
            ],
        )
        self.assertEqual(
            attachment_ids, ["b2c3d4e5-f6a7-8901-bcde-f12345678901"]
        )

    def test_extract_generate_text_file_attachments(self):
        from api.ai_layers.tasks import _extract_generate_text_file_attachments

        tool_calls = [
            {
                "tool_name": "generate_text_file",
                "result": (
                    '{"attachment_id":"c3d4e5f6-a7b8-9012-cdef-123456789012",'
                    '"name":"export.csv","content":"https://example.com/export.csv"}'
                ),
            }
        ]

        attachments, attachment_ids = _extract_generate_text_file_attachments(
            tool_calls
        )

        self.assertEqual(
            attachments,
            [
                {
                    "type": "document",
                    "content": "https://example.com/export.csv",
                    "name": "export.csv",
                    "attachment_id": "c3d4e5f6-a7b8-9012-cdef-123456789012",
                }
            ],
        )
        self.assertEqual(
            attachment_ids, ["c3d4e5f6-a7b8-9012-cdef-123456789012"]
        )

class GenerateDocumentFileToolTests(SimpleTestCase):
    @patch("api.ai_layers.models.Agent")
    @patch("api.messaging.models.MessageAttachment")
    @patch("api.utils.document_tools.convert_document_string_to_docx_bytes")
    @patch("api.messaging.models.Conversation")
    def test_impl_creates_attachment(
        self, mock_conversation_cls, mock_convert, mock_attachment_cls, mock_agent
    ):
        from api.ai_layers.tools.generate_document_file import _generate_document_file_impl

        mock_conversation_cls.objects.select_related.return_value.get.return_value = (
            Mock(id="conv-1", organization=None)
        )
        mock_convert.return_value = b"docx-bytes"
        att = Mock()
        att.id = "att-uuid"
        att.file.url = "/media/message_attachments/2026/05/report.docx"
        mock_attachment_cls.objects.create.return_value = att

        result = _generate_document_file_impl(
            document_string="# Title\n\nBody",
            extension="md",
            output_filename="report.docx",
            conversation_id="conv-1",
            user_id=None,
            agent_slug="test-agent",
        )

        self.assertEqual(result.attachment_id, "att-uuid")
        self.assertEqual(result.name, "report.docx")
        self.assertIn("report.docx", result.content)
        mock_convert.assert_called_once_with("# Title\n\nBody", "md")
        mock_attachment_cls.objects.create.assert_called_once()

class GenerateExcelFileToolTests(SimpleTestCase):
    @patch("api.ai_layers.models.Agent")
    @patch("api.messaging.models.MessageAttachment")
    @patch("api.ai_layers.tools.generate_excel_file.build_xlsx_bytes_from_sheets")
    @patch("api.messaging.models.Conversation")
    def test_impl_creates_attachment(
        self, mock_conversation_cls, mock_build, mock_attachment_cls, mock_agent
    ):
        from api.ai_layers.tools.generate_excel_file import _generate_excel_file_impl

        mock_conversation_cls.objects.select_related.return_value.get.return_value = (
            Mock(id="conv-1", organization=None)
        )
        mock_build.return_value = b"PK\x03\x04fake-xlsx"
        att = Mock()
        att.id = "att-uuid"
        att.file.url = "/media/message_attachments/2026/05/budget.xlsx"
        mock_attachment_cls.objects.create.return_value = att

        result = _generate_excel_file_impl(
            sheets_json='[{"name":"Sales","headers":["Month"],"rows":[["Jan"]]}]',
            output_filename="budget.xlsx",
            conversation_id="conv-1",
            user_id=None,
            agent_slug="test-agent",
        )

        self.assertEqual(result.attachment_id, "att-uuid")
        self.assertEqual(result.name, "budget.xlsx")
        self.assertIn("budget.xlsx", result.content)
        mock_build.assert_called_once()
        mock_attachment_cls.objects.create.assert_called_once()

    def test_generate_excel_file_is_registered(self):
        from api.ai_layers.tools import list_available_tools

        self.assertIn("generate_excel_file", list_available_tools())


class GenerateTextFileToolTests(SimpleTestCase):
    @patch("api.ai_layers.models.Agent")
    @patch("api.messaging.models.MessageAttachment")
    @patch("api.messaging.models.Conversation")
    def test_impl_creates_utf8_attachment(
        self, mock_conversation_cls, mock_attachment_cls, mock_agent
    ):
        from api.ai_layers.tools.generate_text_file import _generate_text_file_impl

        mock_conversation_cls.objects.select_related.return_value.get.return_value = (
            Mock(id="conv-1")
        )
        att = Mock()
        att.id = "att-uuid"
        att.file.url = "/media/message_attachments/2026/05/export.csv"
        mock_attachment_cls.objects.create.return_value = att
        mock_attachment_cls.Visibility.PERSONAL = "personal"

        result = _generate_text_file_impl(
            content="a,b\n1,2",
            extension="csv",
            filename="export",
            conversation_id="conv-1",
            user_id=None,
            agent_slug="test-agent",
        )

        self.assertEqual(result.attachment_id, "att-uuid")
        self.assertEqual(result.name, "export.csv")
        self.assertEqual(result.extension, "csv")
        self.assertEqual(result.content_type, "text/csv")
        kwargs = mock_attachment_cls.objects.create.call_args.kwargs
        self.assertEqual(kwargs["content_type"], "text/csv")
        self.assertEqual(kwargs["kind"], "file")
        file_obj = kwargs["file"]
        file_obj.seek(0)
        self.assertEqual(file_obj.read(), b"a,b\n1,2")

    def test_rejects_binary_extension(self):
        from api.ai_layers.tools.generate_text_file import (
            GenerateTextFileParams,
            _generate_text_file_impl,
        )
        from pydantic import ValidationError

        with self.assertRaises(ValidationError):
            GenerateTextFileParams(content="x", extension="exe", filename="payload")
        with self.assertRaises(ValueError):
            _generate_text_file_impl(
                content="x",
                extension="docx",
                filename="doc",
                conversation_id="conv-1",
                user_id=None,
                agent_slug=None,
            )

    def test_svg_is_not_image_content_type(self):
        from api.ai_layers.tools.generate_text_file import content_type_for_text_extension

        self.assertEqual(content_type_for_text_extension("svg"), "application/xml")

    def test_generate_text_file_is_registered(self):
        from api.ai_layers.tools import list_available_tools

        self.assertIn("generate_text_file", list_available_tools())

    def test_list_search_tools_registered(self):
        from api.ai_layers.tools import list_available_tools, resolve_tools

        names = list_available_tools()
        self.assertIn("list_search", names)
        self.assertIn("read_list", names)
        self.assertIn("search_watchlists", names)
        self.assertNotIn("list_organization_lists", names)

        search_only = {
            t["name"]
            for t in resolve_tools(
                ["list_search"],
                organization_id=1,
                conversation_id="conv-1",
            )
        }
        self.assertEqual(search_only, {"list_search", "list_organization_lists"})

        read_only = {
            t["name"]
            for t in resolve_tools(
                ["read_list"],
                organization_id=1,
                conversation_id="conv-1",
            )
        }
        self.assertEqual(read_only, {"read_list", "list_organization_lists"})

        both = {
            t["name"]
            for t in resolve_tools(
                ["list_search", "read_list"],
                organization_id=1,
                conversation_id="conv-1",
            )
        }
        self.assertEqual(
            both,
            {"list_search", "read_list", "list_organization_lists"},
        )

class GenerateGammaAttachmentToolTests(SimpleTestCase):
    def test_generate_gamma_attachment_is_registered(self):
        from api.ai_layers.tools import list_available_tools

        names = list_available_tools()
        self.assertIn("generate_gamma_attachment", names)
        self.assertNotIn("generate_gamma_presentation", names)
        self.assertIn("memory_search", names)
        self.assertNotIn("rag_query", names)

    def test_legacy_name_canonicalizes(self):
        from api.ai_layers.tools import canonical_tool_name, resolve_allowed_tools

        self.assertEqual(
            canonical_tool_name("generate_gamma_presentation"),
            "generate_gamma_attachment",
        )
        self.assertEqual(canonical_tool_name("rag_query"), "memory_search")
        self.assertEqual(
            resolve_allowed_tools(["generate_gamma_presentation"], user=object()),
            ["generate_gamma_attachment"],
        )
        self.assertEqual(
            resolve_allowed_tools(["rag_query"], user=object()),
            ["memory_search"],
        )

    def test_whatsapp_capabilities_rewrite_legacy_name(self):
        from api.whatsapp.capability_tools import filter_capabilities_for_whatsapp

        filtered = filter_capabilities_for_whatsapp(
            [
                {
                    "name": "generate_gamma_presentation",
                    "type": "internal_tool",
                    "enabled": True,
                },
                {
                    "name": "rag_query",
                    "type": "internal_tool",
                    "enabled": True,
                },
            ]
        )
        names = [c["name"] for c in filtered]
        self.assertIn("generate_gamma_attachment", names)
        self.assertNotIn("generate_gamma_presentation", names)
        self.assertIn("memory_search", names)
        self.assertNotIn("rag_query", names)

    def test_extract_generate_gamma_attachment_attachments(self):
        from api.ai_layers.tasks import _extract_generate_gamma_attachment_attachments

        tool_calls = [
            {
                "tool_name": "generate_gamma_attachment",
                "result": (
                    '{"attachment_id":"c3d4e5f6-a7b8-9012-cdef-123456789012",'
                    '"name":"deck.pdf","content":"https://example.com/deck.pdf",'
                    '"content_type":"application/pdf","export_format":"pdf",'
                    '"format":"presentation"}'
                ),
            },
            {
                "tool_name": "generate_gamma_presentation",
                "result": (
                    '{"attachment_id":"aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",'
                    '"name":"legacy.pdf","content":"https://example.com/legacy.pdf",'
                    '"content_type":"application/pdf"}'
                ),
            },
            {
                "tool_name": "generate_document_file",
                "result": '{"attachment_id":"x","content":"https://example.com/x.docx"}',
            },
        ]

        attachments, attachment_ids = (
            _extract_generate_gamma_attachment_attachments(tool_calls)
        )

        self.assertEqual(
            attachments,
            [
                {
                    "type": "document",
                    "content": "https://example.com/deck.pdf",
                    "name": "deck.pdf",
                    "attachment_id": "c3d4e5f6-a7b8-9012-cdef-123456789012",
                },
                {
                    "type": "document",
                    "content": "https://example.com/legacy.pdf",
                    "name": "legacy.pdf",
                    "attachment_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                },
            ],
        )
        self.assertEqual(
            attachment_ids,
            [
                "c3d4e5f6-a7b8-9012-cdef-123456789012",
                "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            ],
        )

    @patch.dict("os.environ", {"GAMMA_API_KEY": "test-gamma-key"})
    @patch("api.ai_layers.tools.generate_gamma_presentation.time.sleep", return_value=None)
    @patch("api.ai_layers.tools.generate_gamma_presentation.requests.get")
    @patch("api.ai_layers.tools.generate_gamma_presentation.requests.post")
    @patch("api.ai_layers.models.Agent")
    @patch("api.messaging.models.MessageAttachment")
    @patch("api.messaging.models.Conversation")
    def test_impl_creates_attachment(
        self,
        mock_conversation_cls,
        mock_attachment_cls,
        mock_agent,
        mock_post,
        mock_get,
        _mock_sleep,
    ):
        from api.ai_layers.tools.generate_gamma_presentation import (
            _generate_gamma_attachment_impl,
        )

        mock_conversation_cls.objects.select_related.return_value.get.return_value = (
            Mock(id="conv-1", organization=None)
        )
        att = Mock()
        att.id = "att-uuid"
        att.file.url = "/media/message_attachments/2026/07/deck.pdf"
        mock_attachment_cls.objects.create.return_value = att

        create_resp = Mock()
        create_resp.status_code = 200
        create_resp.json.return_value = {"generationId": "gen-123"}
        create_resp.text = ""
        mock_post.return_value = create_resp

        status_resp = Mock()
        status_resp.status_code = 200
        status_resp.json.return_value = {
            "generationId": "gen-123",
            "status": "completed",
            "exportUrl": "https://gamma.example/export.pdf",
            "gammaUrl": "https://gamma.app/docs/abc",
            "gammaId": "g_abc",
        }
        status_resp.text = ""

        download_resp = Mock()
        download_resp.status_code = 200
        download_resp.content = b"%PDF-1.4 fake"

        mock_get.side_effect = [status_resp, download_resp]

        result = _generate_gamma_attachment_impl(
            input_text="Renewable energy overview",
            title="Energy",
            num_cards=8,
            text_mode="generate",
            language="en",
            additional_instructions="",
            export_format="pdf",
            output_filename="deck.pdf",
            conversation_id="conv-1",
            user_id=None,
            agent_slug="test-agent",
        )

        self.assertEqual(result.attachment_id, "att-uuid")
        self.assertEqual(result.name, "deck.pdf")
        self.assertEqual(result.orientation, "horizontal")
        self.assertEqual(result.format, "presentation")
        self.assertEqual(result.export_format, "pdf")
        self.assertEqual(result.content_type, "application/pdf")
        self.assertIn("deck.pdf", result.content)
        self.assertEqual(result.generation_id, "gen-123")
        mock_post.assert_called_once()
        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(payload["format"], "presentation")
        self.assertEqual(payload["cardOptions"]["dimensions"], "16x9")
        self.assertEqual(mock_get.call_count, 2)
        mock_attachment_cls.objects.create.assert_called_once()
        create_kwargs = mock_attachment_cls.objects.create.call_args.kwargs
        self.assertEqual(create_kwargs["content_type"], "application/pdf")
        self.assertEqual(create_kwargs["kind"], "file")

    @patch.dict("os.environ", {"GAMMA_API_KEY": "test-gamma-key"})
    @patch("api.ai_layers.tools.generate_gamma_presentation.time.sleep", return_value=None)
    @patch("api.ai_layers.tools.generate_gamma_presentation.requests.get")
    @patch("api.ai_layers.tools.generate_gamma_presentation.requests.post")
    @patch("api.ai_layers.models.Agent")
    @patch("api.messaging.models.MessageAttachment")
    @patch("api.messaging.models.Conversation")
    def test_impl_vertical_orientation_uses_a4_document(
        self,
        mock_conversation_cls,
        mock_attachment_cls,
        mock_agent,
        mock_post,
        mock_get,
        _mock_sleep,
    ):
        from api.ai_layers.tools.generate_gamma_presentation import (
            _generate_gamma_attachment_impl,
        )

        mock_conversation_cls.objects.select_related.return_value.get.return_value = (
            Mock(id="conv-1", organization=None)
        )
        att = Mock()
        att.id = "att-doc"
        att.file.url = "/media/message_attachments/2026/07/brief.pdf"
        mock_attachment_cls.objects.create.return_value = att

        create_resp = Mock()
        create_resp.status_code = 200
        create_resp.json.return_value = {"generationId": "gen-doc"}
        create_resp.text = ""
        mock_post.return_value = create_resp

        status_resp = Mock()
        status_resp.status_code = 200
        status_resp.json.return_value = {
            "generationId": "gen-doc",
            "status": "completed",
            "exportUrl": "https://gamma.example/export.pdf",
        }
        status_resp.text = ""
        download_resp = Mock()
        download_resp.status_code = 200
        download_resp.content = b"%PDF-1.4 fake"
        mock_get.side_effect = [status_resp, download_resp]

        result = _generate_gamma_attachment_impl(
            input_text="Weekly tax brief",
            title="Expreso Fiscal",
            num_cards=6,
            text_mode="generate",
            language="es-mx",
            additional_instructions="",
            export_format="pdf",
            output_filename="brief.pdf",
            conversation_id="conv-1",
            user_id=None,
            agent_slug=None,
            orientation="vertical",
        )

        self.assertEqual(result.orientation, "vertical")
        self.assertEqual(result.format, "document")
        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(payload["format"], "document")
        self.assertEqual(payload["cardOptions"]["dimensions"], "a4")
        self.assertEqual(payload["exportAs"], "pdf")
        self.assertEqual(
            mock_attachment_cls.objects.create.call_args.kwargs["metadata"]["orientation"],
            "vertical",
        )
        self.assertEqual(
            mock_attachment_cls.objects.create.call_args.kwargs["metadata"]["format"],
            "document",
        )
        self.assertEqual(
            mock_attachment_cls.objects.create.call_args.kwargs["metadata"]["dimensions"],
            "a4",
        )

    @patch.dict("os.environ", {"GAMMA_API_KEY": ""})
    @patch("api.messaging.models.Conversation")
    def test_impl_requires_api_key(self, mock_conversation_cls):
        from api.ai_layers.tools.generate_gamma_presentation import (
            _generate_gamma_attachment_impl,
        )

        mock_conversation_cls.objects.select_related.return_value.get.return_value = (
            Mock(id="conv-1", organization=None)
        )
        with self.assertRaises(ValueError) as ctx:
            _generate_gamma_attachment_impl(
                input_text="Topic",
                title="",
                num_cards=10,
                text_mode="generate",
                language="en",
                additional_instructions="",
                export_format="pdf",
                output_filename="",
                conversation_id="conv-1",
                user_id=None,
                agent_slug=None,
            )
        self.assertIn("GAMMA_API_KEY", str(ctx.exception))

class SendEmailToolTests(SimpleTestCase):
    def test_agent_from_local_part_truncates_and_sanitizes(self):
        from api.ai_layers.tools.send_email import _agent_from_local_part

        self.assertEqual(
            _agent_from_local_part("my-sales-agent-abc123def456"),
            "my-sales-agent-abc123def4",
        )
        self.assertEqual(_agent_from_local_part(""), "agent")
        self.assertEqual(_agent_from_local_part("!!!"), "agent")

    def test_get_tool_requires_organization_id(self):
        from api.ai_layers.tools.send_email import get_tool

        with patch("django.contrib.auth.models.User") as mock_user_cls:
            mock_user_cls.objects.get.return_value = Mock(email="user@example.com")
            with self.assertRaises(ValueError) as ctx:
                get_tool(
                    conversation_id="conv-1",
                    user_id=1,
                    agent_slug="agent-1",
                )
        self.assertIn("organization_id", str(ctx.exception).lower())

    def test_get_tool_requires_user_email(self):
        from api.ai_layers.tools.send_email import get_tool

        with patch("django.contrib.auth.models.User") as mock_user_cls:
            mock_user_cls.objects.get.return_value = Mock(email="")
            with self.assertRaises(ValueError) as ctx:
                get_tool(
                    conversation_id="conv-1",
                    user_id=1,
                    agent_slug="agent-1",
                    organization_id=1,
                )
        self.assertIn("email", str(ctx.exception).lower())

    @patch("api.ai_layers.tools.send_email.create_email_thread")
    @patch("api.ai_layers.tools.send_email.EmailService")
    @patch("api.ai_layers.tools.send_email.resolve_email_recipients")
    @patch("api.ai_layers.tools.send_email.Organization")
    @patch("api.ai_layers.models.Agent")
    @override_settings(RESEND_FROM_DOMAIN="mail.example.com")
    def test_impl_sends_email_with_agent_from_and_attachments(
        self,
        mock_agent_cls,
        mock_org_cls,
        mock_resolve,
        mock_email_service_cls,
        mock_create_thread,
    ):
        from api.ai_layers.tools.send_email import EmailRecipient, _send_email_impl

        mock_org_cls.objects.filter.return_value.first.return_value = Mock(id=1)
        agent = Mock()
        agent.name = "Sales Bot"
        agent.slug = "my-sales-agent-abc123def456"
        mock_agent_cls.objects.filter.return_value.first.return_value = agent
        mock_resolve.return_value = ([Mock(id=7, email="user@example.com")], 0)
        mock_create_thread.return_value = Mock(token="a" * 24)
        email_service = mock_email_service_cls.return_value

        with patch("api.ai_layers.tools.send_email._load_email_attachment") as mock_load:
            mock_load.return_value = {
                "filename": "report.docx",
                "content": "YmFzZTY0",
            }
            result = _send_email_impl(
                subject="Your report",
                html="<p>Report</p>",
                recipients=[EmailRecipient(type="user", identifier=1)],
                attachment_ids=["att-1"],
                conversation_id="conv-1",
                user_id=1,
                agent_slug="my-sales-agent-abc123def456",
                organization_id=1,
            )

        self.assertTrue(result.sent)
        self.assertEqual(result.recipient_count, 1)
        self.assertEqual(result.attachment_count, 1)
        email_service.send_email.assert_called_once_with(
            to=["user@example.com"],
            html="<p>Report</p>",
            subject="Your report",
            from_email="my-sales-agent-abc123def4@mail.example.com",
            from_name="Sales Bot",
            attachments=[{"filename": "report.docx", "content": "YmFzZTY0"}],
            reply_to=f"my-sales-agent-abc123def4+{'a' * 24}@mail.example.com",
        )
        self.assertEqual(
            mock_create_thread.call_args.kwargs["recipient_user_ids"], [7]
        )

    @patch("api.ai_layers.tools.send_email.create_email_thread")
    @patch("api.ai_layers.tools.send_email.EmailService")
    @patch("api.ai_layers.tools.send_email.resolve_email_recipients")
    @patch("api.ai_layers.tools.send_email.Organization")
    @patch("api.ai_layers.models.Agent")
    def test_impl_batches_recipients_over_fifty(
        self,
        mock_agent_cls,
        mock_org_cls,
        mock_resolve,
        mock_email_service_cls,
        mock_create_thread,
    ):
        from api.ai_layers.tools.send_email import EmailRecipient, _send_email_impl

        mock_org_cls.objects.filter.return_value.first.return_value = Mock(id=1)
        mock_agent_cls.objects.filter.return_value.first.return_value = Mock(
            name="Bot",
            slug="bot",
        )
        users = [Mock(id=i, email=f"user{i}@example.com") for i in range(55)]
        mock_resolve.return_value = (users, 0)
        mock_create_thread.return_value = Mock(token="b" * 24)
        email_service = mock_email_service_cls.return_value

        result = _send_email_impl(
            subject="Bulk",
            html="<p>Hi</p>",
            recipients=[EmailRecipient(type="organization")],
            attachment_ids=[],
            conversation_id="conv-1",
            user_id=1,
            agent_slug="bot",
            organization_id=1,
        )

        self.assertEqual(result.recipient_count, 55)
        self.assertEqual(email_service.send_email.call_count, 2)
        first_batch = email_service.send_email.call_args_list[0].kwargs["to"]
        second_batch = email_service.send_email.call_args_list[1].kwargs["to"]
        self.assertEqual(len(first_batch), 50)
        self.assertEqual(len(second_batch), 5)

    def test_load_email_attachment_rejects_inaccessible(self):
        from api.ai_layers.tools.send_email import _load_email_attachment

        att = Mock()
        att.conversation_id = "other-conv"
        att.user_id = None
        att.kind = "file"
        att.file = Mock()
        att.metadata = {}

        with patch("api.messaging.models.MessageAttachment") as mock_attachment_cls:
            mock_attachment_cls.objects.get.return_value = att
            with patch(
                "api.ai_layers.tools.attachment_access.user_can_access_attachment",
                return_value=False,
            ):
                with self.assertRaises(ValueError) as ctx:
                    _load_email_attachment(
                        "att-1",
                        conversation_id="conv-1",
                        user_id=1,
                        organization_id=1,
                    )
        self.assertIn("not accessible", str(ctx.exception))

    def test_send_email_tools_are_registered(self):
        from api.ai_layers.tools import list_available_tools

        names = list_available_tools()
        self.assertIn("send_email", names)
        self.assertIn("list_organization_members", names)
        self.assertIn("list_organization_roles", names)
        self.assertNotIn("send_email_to_user", names)

class OrgMembershipHelpersTests(TestCase):
    def setUp(self):
        from api.ai_layers.models import LanguageModel
        from api.authenticate.models import Role, RoleAssignment, UserProfile
        from api.consumption.models import Currency
        from api.providers.models import AIProvider

        Currency.objects.get_or_create(
            name="Compute Unit", defaults={"one_usd_is": 1000}
        )
        provider = AIProvider.objects.create(name="OpenAI-org-members")
        LanguageModel.objects.create(
            provider=provider, slug="gpt-org-members", name="GPT Org Members"
        )

        self.owner = User.objects.create_user(
            username="owner",
            email="owner@example.com",
            password="x",
        )
        self.member = User.objects.create_user(
            username="member",
            email="member@example.com",
            password="x",
        )
        self.role_user = User.objects.create_user(
            username="roleuser",
            email="roleuser@example.com",
            password="x",
        )
        self.no_email_user = User.objects.create_user(
            username="noemail",
            email="",
            password="x",
        )
        self.org = Organization.objects.create(name="Acme", owner=self.owner)
        member_profile, _ = UserProfile.objects.get_or_create(user=self.member)
        member_profile.organization = self.org
        member_profile.is_active = True
        member_profile.name = "Member One"
        member_profile.save()
        self.role = Role.objects.create(
            organization=self.org,
            name="Managers",
            enabled=True,
        )
        RoleAssignment.objects.create(
            user=self.role_user,
            organization=self.org,
            role=self.role,
            from_date=timezone.now().date(),
        )
        RoleAssignment.objects.create(
            user=self.no_email_user,
            organization=self.org,
            role=self.role,
            from_date=timezone.now().date(),
        )

    def test_iter_organization_member_users_includes_owner_profile_and_role_users(self):
        from api.authenticate.org_membership import iter_organization_member_users

        ids = {u.id for u in iter_organization_member_users(self.org)}
        self.assertEqual(
            ids,
            {self.owner.id, self.member.id, self.role_user.id, self.no_email_user.id},
        )

    def test_resolve_email_recipients_dedupes_and_skips_no_email(self):
        from api.ai_layers.tools.send_email import EmailRecipient, resolve_email_recipients

        users, skipped = resolve_email_recipients(
            [
                EmailRecipient(type="organization"),
                EmailRecipient(type="user", identifier=self.member.id),
            ],
            self.org,
        )
        self.assertEqual(skipped, 1)
        self.assertEqual(
            {user.email for user in users},
            {
                "owner@example.com",
                "member@example.com",
                "roleuser@example.com",
            },
        )

    def test_resolve_email_recipients_accepts_dict_entries(self):
        from api.ai_layers.tools.send_email import resolve_email_recipients

        users, skipped = resolve_email_recipients(
            [{"type": "organization"}],
            self.org,
        )
        self.assertEqual(skipped, 1)
        self.assertEqual(
            {user.email for user in users},
            {
                "owner@example.com",
                "member@example.com",
                "roleuser@example.com",
            },
        )

    def test_resolve_email_recipients_rejects_outside_user(self):
        from api.ai_layers.tools.send_email import EmailRecipient, resolve_email_recipients

        outsider = User.objects.create_user(
            username="outsider",
            email="outsider@example.com",
            password="x",
        )
        with self.assertRaises(ValueError) as ctx:
            resolve_email_recipients(
                [EmailRecipient(type="user", identifier=outsider.id)],
                self.org,
            )
        self.assertIn("not a member", str(ctx.exception).lower())

    def test_list_organization_members_marks_current_user(self):
        from api.ai_layers.tools.list_organization_members import (
            _list_organization_members_impl,
        )

        result = _list_organization_members_impl(self.org.id, self.member.id)
        current = [m for m in result.members if m.is_current_user]
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0].user_id, self.member.id)

    def test_list_organization_members_includes_owner_phones_without_org_fk(self):
        """Owner may lack profile.organization; phones still come from user.profile."""
        from api.ai_layers.tools.list_organization_members import (
            _list_organization_members_impl,
        )
        from api.authenticate.models import UserProfile

        owner_profile, _ = UserProfile.objects.get_or_create(user=self.owner)
        owner_profile.organization = None
        owner_profile.phone_numbers = [
            {"country_code": "1", "number": "2025550100", "is_default": True}
        ]
        owner_profile.save()

        result = _list_organization_members_impl(self.org.id, self.owner.id)
        owner = next(m for m in result.members if m.user_id == self.owner.id)
        self.assertEqual(len(owner.phone_numbers), 1)
        self.assertEqual(owner.phone_numbers[0].number, "2025550100")
        self.assertTrue(owner.is_owner)

    def test_list_organization_roles_counts_active_members(self):
        from api.ai_layers.tools.list_organization_roles import (
            _list_organization_roles_impl,
        )

        result = _list_organization_roles_impl(self.org.id)
        role = next(r for r in result.roles if r.name == "Managers")
        self.assertEqual(role.active_member_count, 2)
        self.assertIn(self.role_user.id, role.member_user_ids)

class AgentTaskConversationMetadataTests(TestCase):
    """related_agents metadata is written on agent-task POST (not via conversation PUT)."""

    @patch("api.ai_layers.views.conversation_agent_task.delay")
    def test_post_persists_related_agents_metadata(self, mock_delay):
        mock_delay.return_value = Mock(id="celery-task-1")
        user = User.objects.create_user(username="u1", email="u1@e.com", password="x")
        client = APIClient()
        client.force_authenticate(user=user)

        from api.ai_layers.models import Agent, LanguageModel
        from api.messaging.models import Conversation
        from api.providers.models import AIProvider

        provider = AIProvider.objects.create(name="OpenAI")
        llm = LanguageModel.objects.create(
            provider=provider,
            slug="gpt-test-meta",
            name="GPT Test",
        )
        agent = Agent.objects.create(
            name="Test Agent",
            salute="hi",
            act_as="help",
            user=user,
            llm=llm,
            model_slug=llm.slug,
            model_provider="openai",
        )
        conv = Conversation.objects.create(user=user)

        response = client.post(
            "/v1/ai_layers/agent-task/conversation/",
            {
                "conversation_id": str(conv.id),
                "agent_slugs": [agent.slug],
                "user_inputs": [{"type": "input_text", "text": "hello"}],
                "tool_names": [],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 202, response.json() if response.status_code != 202 else "")
        conv.refresh_from_db()
        self.assertEqual(conv.metadata.get("related_agents"), [{"id": agent.id}])

    @patch("api.ai_layers.tasks.conversation_agent_task.delay")
    def test_agent_task_status_reflects_active_cache_and_cancel(self, mock_delay):
        mock_delay.return_value = Mock(id="celery-task-status-1")
        user = User.objects.create_user(
            username="status-u", email="status@e.com", password="x"
        )
        client = APIClient()
        client.force_authenticate(user=user)

        from api.ai_layers.agent_task_helpers import (
            clear_agent_task_active,
            is_agent_task_marked_active,
            mark_agent_task_active,
        )
        from api.ai_layers.models import Agent, AgentSession, LanguageModel
        from api.messaging.models import Conversation
        from api.providers.models import AIProvider

        provider = AIProvider.objects.create(name="OpenAI")
        llm = LanguageModel.objects.create(
            provider=provider,
            slug="gpt-test-status",
            name="GPT Status",
        )
        agent = Agent.objects.create(
            name="Status Agent",
            salute="hi",
            act_as="help",
            user=user,
            llm=llm,
            model_slug=llm.slug,
            model_provider="openai",
        )
        conv = Conversation.objects.create(user=user)

        idle = client.get(
            f"/v1/ai_layers/agent-task/status/?conversation_id={conv.id}"
        )
        self.assertEqual(idle.status_code, 200)
        self.assertFalse(idle.json()["active"])

        post = client.post(
            "/v1/ai_layers/agent-task/conversation/",
            {
                "conversation_id": str(conv.id),
                "agent_slugs": [agent.slug],
                "user_inputs": [{"type": "input_text", "text": "hello"}],
                "tool_names": [],
            },
            format="json",
        )
        self.assertEqual(post.status_code, 202, post.json())
        self.assertTrue(is_agent_task_marked_active(str(conv.id)))

        active = client.get(
            f"/v1/ai_layers/agent-task/status/?conversation_id={conv.id}"
        )
        self.assertEqual(active.status_code, 200)
        self.assertTrue(active.json()["active"])

        cancel = client.post(
            "/v1/ai_layers/agent-task/cancel/",
            {"conversation_id": str(conv.id)},
            format="json",
        )
        self.assertEqual(cancel.status_code, 200)
        self.assertFalse(is_agent_task_marked_active(str(conv.id)))

        after_cancel = client.get(
            f"/v1/ai_layers/agent-task/status/?conversation_id={conv.id}"
        )
        self.assertEqual(after_cancel.status_code, 200)
        self.assertFalse(after_cancel.json()["active"])

        from datetime import timedelta

        mark_agent_task_active(str(conv.id))
        session = AgentSession.objects.create(
            conversation=conv,
            task_type="chat_message",
            inputs={},
            outputs={},
            ended_at=timezone.now() - timedelta(seconds=120),
        )
        healed = client.get(
            f"/v1/ai_layers/agent-task/status/?conversation_id={conv.id}"
        )
        self.assertEqual(healed.status_code, 200)
        self.assertFalse(healed.json()["active"])
        self.assertFalse(is_agent_task_marked_active(str(conv.id)))
        session.delete()
        clear_agent_task_active(str(conv.id))

    @patch("api.ai_layers.views.conversation_agent_task.delay")
    @patch("api.ai_layers.views.handle_inbound_during_takeover")
    @patch("api.ai_layers.views.get_active_takeover")
    def test_post_skips_agent_and_persists_inbound_when_takeover_active(
        self, mock_get_takeover, mock_handle_takeover, mock_delay
    ):
        mock_delay.return_value = Mock(id="celery-task-1")
        user = User.objects.create_user(username="u2", email="u2@e.com", password="x")
        client = APIClient()
        client.force_authenticate(user=user)

        from api.ai_layers.models import Agent, LanguageModel
        from api.messaging.models import Conversation
        from api.providers.models import AIProvider

        provider = AIProvider.objects.create(name="OpenAI-2")
        llm = LanguageModel.objects.create(
            provider=provider,
            slug="gpt-test-meta-2",
            name="GPT Test 2",
        )
        agent = Agent.objects.create(
            name="Test Agent 2",
            salute="hi",
            act_as="help",
            user=user,
            llm=llm,
            model_slug=llm.slug,
            model_provider="openai",
        )
        conv = Conversation.objects.create(user=user)
        mock_takeover = Mock(user_id=999, status="ACTIVE")
        mock_get_takeover.return_value = mock_takeover

        payload = {
            "conversation_id": str(conv.id),
            "agent_slugs": [agent.slug],
            "user_inputs": [{"type": "input_text", "text": "hello takeover"}],
            "tool_names": [],
        }
        response = client.post(
            "/v1/ai_layers/agent-task/conversation/",
            payload,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            202,
            response.json() if response.status_code != 202 else "",
        )
        self.assertEqual(response.json().get("takeover"), True)
        self.assertEqual(response.json().get("agent_skipped"), True)
        mock_get_takeover.assert_called_once_with(conv)
        mock_handle_takeover.assert_called_once()
        mock_delay.assert_not_called()

class CreateCompletionToolTests(TestCase):
    @patch("api.authenticate.services.FeatureFlagService.is_feature_enabled")
    def test_create_completion_saves_pending(self, mock_ff):
        mock_ff.return_value = (True, "ok")
        from api.ai_layers.tools.create_completion import _create_completion_impl
        from api.ai_layers.models import Agent, LanguageModel
        from api.messaging.models import Conversation
        from api.providers.models import AIProvider
        from api.finetuning.models import Completion, CompletionAssignment

        user = User.objects.create_user(username="ccu", email="ccu@e.com", password="x")
        provider = AIProvider.objects.create(name="OpenAI-cc")
        llm = LanguageModel.objects.create(provider=provider, slug="gpt-cc", name="GPT")
        agent = Agent.objects.create(
            name="CCA",
            salute="h",
            act_as="h",
            user=user,
            llm=llm,
            model_slug=llm.slug,
            model_provider="openai",
        )
        conv = Conversation.objects.create(user=user)

        result = _create_completion_impl(
            prompt="What is X?",
            answer="X is Y.",
            user_id=user.id,
            agent_slug=agent.slug,
            conversation_id=str(conv.id),
        )
        self.assertFalse(result.approved)
        c = Completion.objects.get(id=result.completion_id)
        self.assertEqual(c.prompt, "What is X?")
        self.assertEqual(c.answer, "X is Y.")
        self.assertFalse(c.approved)
        self.assertTrue(
            CompletionAssignment.objects.filter(completion=c, agent=agent).exists()
        )

    @patch("api.authenticate.services.FeatureFlagService.is_feature_enabled")
    def test_create_completion_requires_train_agents_flag(self, mock_ff):
        mock_ff.return_value = (False, "no")
        from api.ai_layers.tools.create_completion import _create_completion_impl
        from api.ai_layers.models import Agent, LanguageModel
        from api.messaging.models import Conversation
        from api.providers.models import AIProvider

        user = User.objects.create_user(username="ccu2", email="ccu2@e.com", password="x")
        provider = AIProvider.objects.create(name="OpenAI-cc2")
        llm = LanguageModel.objects.create(provider=provider, slug="gpt-cc2", name="GPT")
        agent = Agent.objects.create(
            name="CCA2",
            salute="h",
            act_as="h",
            user=user,
            llm=llm,
            model_slug=llm.slug,
            model_provider="openai",
        )
        conv = Conversation.objects.create(user=user)

        with self.assertRaises(ValueError) as ctx:
            _create_completion_impl(
                prompt="P",
                answer="A",
                user_id=user.id,
                agent_slug=agent.slug,
                conversation_id=str(conv.id),
            )
        self.assertIn("train-agents", str(ctx.exception).lower())

    def test_extract_create_completion_refs_from_tool_calls(self):
        import json

        from api.ai_layers.tasks import _extract_create_completion_refs_from_tool_calls
        from api.ai_layers.models import Agent, LanguageModel
        from api.providers.models import AIProvider
        from api.finetuning.models import Completion, CompletionAssignment

        user = User.objects.create_user(username="ccu3", email="ccu3@e.com", password="x")
        provider = AIProvider.objects.create(name="OpenAI-cc3")
        llm = LanguageModel.objects.create(provider=provider, slug="gpt-cc3", name="GPT")
        agent = Agent.objects.create(
            name="CCA3",
            salute="h",
            act_as="h",
            user=user,
            llm=llm,
            model_slug=llm.slug,
            model_provider="openai",
        )
        c = Completion.objects.create(prompt="p", answer="a", approved=False)
        CompletionAssignment.objects.create(completion=c, agent=agent)
        tool_calls = [
            {
                "tool_name": "create_completion",
                "result": json.dumps(
                    {"completion_id": c.id, "approved": False, "message": "ok"}
                ),
            }
        ]
        atts = _extract_create_completion_refs_from_tool_calls(tool_calls)
        self.assertEqual(len(atts), 1)
        self.assertEqual(atts[0]["type"], "completion")
        self.assertEqual(atts[0]["completion_id"], c.id)

    def test_extract_referenced_completions_from_text(self):
        from api.ai_layers.tasks import _extract_referenced_completions_from_text
        from api.ai_layers.models import Agent, LanguageModel
        from api.providers.models import AIProvider
        from api.finetuning.models import Completion, CompletionAssignment

        user = User.objects.create_user(username="ccu4", email="ccu4@e.com", password="x")
        provider = AIProvider.objects.create(name="OpenAI-cc4")
        llm = LanguageModel.objects.create(provider=provider, slug="gpt-cc4", name="GPT")
        agent = Agent.objects.create(
            name="CCA4",
            salute="h",
            act_as="h",
            user=user,
            llm=llm,
            model_slug=llm.slug,
            model_provider="openai",
        )
        c = Completion.objects.create(prompt="long prompt " * 20, answer="a", approved=False)
        CompletionAssignment.objects.create(completion=c, agent=agent)
        text = f"Edit [here](completion:{c.id})"
        atts = _extract_referenced_completions_from_text(text, user)
        self.assertEqual(len(atts), 1)
        self.assertEqual(atts[0]["completion_id"], c.id)
        self.assertEqual(atts[0]["type"], "completion")

    @patch("api.finetuning.models.chroma_client")
    def test_pending_completion_save_does_not_call_upsert(self, mock_chroma):
        from api.ai_layers.models import Agent, LanguageModel
        from api.providers.models import AIProvider
        from api.finetuning.models import Completion, CompletionAssignment

        user = User.objects.create_user(username="ccu5", email="ccu5@e.com", password="x")
        provider = AIProvider.objects.create(name="OpenAI-cc5")
        llm = LanguageModel.objects.create(provider=provider, slug="gpt-cc5", name="GPT")
        agent = Agent.objects.create(
            name="CCA5",
            salute="h",
            act_as="h",
            user=user,
            llm=llm,
            model_slug=llm.slug,
            model_provider="openai",
        )
        c = Completion.objects.create(prompt="p", answer="a", approved=False)
        CompletionAssignment.objects.create(completion=c, agent=agent)
        self.assertFalse(mock_chroma.upsert_chunk.called)

class WhatsappCrossThreadToolsTests(SimpleTestCase):
    def test_query_conversation_get_tool_whatsapp_org_scoped(self):
        from api.ai_layers.tools.query_conversation import get_tool

        tool = get_tool(
            conversation_id="00000000-0000-4000-8000-000000000001",
            organization_id=1,
            user_id=None,
            is_whatsapp_visitor=True,
        )
        self.assertEqual(tool["name"], "query_conversation")
        self.assertIsNotNone(tool["function"])
        self.assertIn("organization", tool["description"].lower())

class GetTagContextOrganizationScopeTests(TestCase):
    def setUp(self):
        from api.authenticate.models import Organization
        from api.ai_layers.tools.get_tag_context import _get_tag_context_organization_impl
        from api.messaging.models import Conversation, Tag
        from api.whatsapp.conversations import get_or_create_whatsapp_conversation
        from api.whatsapp.models import WSNumber
        from api.ai_layers.models import Agent, LanguageModel
        from api.consumption.models import Currency
        from api.providers.models import AIProvider

        self._get_tag_context_organization_impl = _get_tag_context_organization_impl
        Currency.objects.get_or_create(
            name="Compute Unit", defaults={"one_usd_is": 1000}
        )
        provider = AIProvider.objects.create(name="OpenAI-tag-ctx")
        LanguageModel.objects.create(
            provider=provider, slug="gpt-tag-ctx", name="GPT"
        )
        self.owner = User.objects.create_user(username="tag_ctx_owner", password="x")
        self.org = Organization.objects.create(name="Tag Ctx Org", owner=self.owner)
        self.tag = Tag.objects.create(
            title="Startup IA",
            organization=self.org,
            enabled=True,
        )
        self.agent = Agent.objects.create(
            name="Tag Agent", salute="hi", user=self.owner
        )
        self.app_conv = Conversation.objects.create(
            user=self.owner,
            organization=None,
            title="App thread with tag",
            tags=[self.tag.id],
        )
        self.ws = WSNumber.objects.create(
            user=self.owner,
            organization=self.org,
            agent=self.agent,
            number="5550003333",
            platform_id="pnid-tag-ctx",
        )
        self.wa_conv = get_or_create_whatsapp_conversation(self.ws, "593964105554")

    def test_finds_app_chats_without_conversation_organization_id(self):
        result = self._get_tag_context_organization_impl(
            tag_id=self.tag.id,
            organization_id=self.org.id,
            current_conversation_id=str(self.wa_conv.id),
        )
        ids = {c.conversation_id for c in result.conversations}
        self.assertIn(str(self.app_conv.id), ids)
        self.assertNotIn(str(self.wa_conv.id), ids)

class SameUserConversationAccessTests(TestCase):
    """Linked WSContact.user shares conversation access with web chat for that user."""

    def setUp(self):
        from api.authenticate.models import Organization, UserProfile
        from api.ai_layers.models import Agent, LanguageModel
        from api.consumption.models import Currency
        from api.messaging.models import Conversation, Tag
        from api.providers.models import AIProvider
        from api.whatsapp.conversations import get_or_create_whatsapp_conversation
        from api.whatsapp.models import WSContact, WSNumber

        Currency.objects.get_or_create(
            name="Compute Unit", defaults={"one_usd_is": 1000}
        )
        provider = AIProvider.objects.create(name="OpenAI-same-user")
        LanguageModel.objects.create(
            provider=provider, slug="gpt-same-user", name="GPT"
        )
        self.owner = User.objects.create_user(username="same_user_owner", password="x")
        self.member = User.objects.create_user(username="same_user_member", password="x")
        self.org = Organization.objects.create(name="Same User Org", owner=self.owner)
        profile, _ = UserProfile.objects.get_or_create(user=self.member)
        profile.organization = self.org
        profile.save(update_fields=["organization"])

        self.tag = Tag.objects.create(
            title="Shared Topic",
            organization=self.org,
            enabled=True,
        )
        self.agent = Agent.objects.create(
            name="Same User Agent", salute="hi", user=self.owner
        )
        self.app_conv = Conversation.objects.create(
            user=self.member,
            organization=self.org,
            title="Member web chat",
            summary="web summary",
            tags=[self.tag.id],
            status="active",
        )
        self.ws = WSNumber.objects.create(
            user=self.owner,
            organization=self.org,
            agent=self.agent,
            number="5550004444",
            platform_id="pnid-same-user",
        )
        self.wa_active = get_or_create_whatsapp_conversation(self.ws, "5939000111222")
        self.wa_active.title = "Member WhatsApp"
        self.wa_active.summary = "wa summary"
        self.wa_active.tags = [self.tag.id]
        self.wa_active.save(update_fields=["title", "summary", "tags", "updated_at"])

        contact = WSContact.objects.get(pk=self.wa_active.ws_contact_id)
        contact.user = self.member
        contact.save(update_fields=["user", "updated_at"])

        self.wa_inactive = Conversation.objects.create(
            ws_number=self.ws,
            ws_contact=contact,
            whatsapp_user_number=self.wa_active.whatsapp_user_number,
            user=None,
            organization=self.org,
            status="inactive",
            title="Old WhatsApp",
            tags=[self.tag.id],
        )

    def test_list_conversations_web_includes_linked_active_whatsapp(self):
        from api.ai_layers.tools.list_conversations import _list_conversations_impl

        result = _list_conversations_impl(
            user_id=self.member.id,
            organization_id=self.org.id,
            current_conversation_id=str(self.app_conv.id),
        )
        ids = {c.conversation_id for c in result.conversations}
        self.assertIn(str(self.app_conv.id), ids)
        self.assertIn(str(self.wa_active.id), ids)
        self.assertNotIn(str(self.wa_inactive.id), ids)
        wa_item = next(
            c for c in result.conversations if c.conversation_id == str(self.wa_active.id)
        )
        self.assertEqual(wa_item.channel, "whatsapp")
        self.assertFalse(wa_item.is_current)

    def test_list_conversations_from_linked_whatsapp_matches_web(self):
        from api.ai_layers.tools.list_conversations import _list_conversations_impl

        from_web = _list_conversations_impl(
            user_id=self.member.id,
            organization_id=self.org.id,
            current_conversation_id=str(self.app_conv.id),
        )
        from_wa = _list_conversations_impl(
            user_id=self.member.id,
            organization_id=self.org.id,
            current_conversation_id=str(self.wa_active.id),
        )
        self.assertEqual(
            {c.conversation_id for c in from_web.conversations},
            {c.conversation_id for c in from_wa.conversations},
        )
        current = next(
            c
            for c in from_wa.conversations
            if c.conversation_id == str(self.wa_active.id)
        )
        self.assertTrue(current.is_current)

    def test_list_conversations_unavailable_for_unlinked_visitor(self):
        from api.ai_layers.tools.list_conversations import get_tool

        with self.assertRaises(ValueError):
            get_tool(
                conversation_id=str(self.wa_active.id),
                organization_id=self.org.id,
                user_id=None,
                is_whatsapp_visitor=True,
            )

    def test_get_tag_context_user_scope_includes_linked_whatsapp(self):
        from api.ai_layers.tools.get_tag_context import _get_tag_context_impl

        result = _get_tag_context_impl(
            tag_id=self.tag.id,
            user_id=self.member.id,
            organization_id=self.org.id,
            current_conversation_id=str(self.app_conv.id),
        )
        ids = {c.conversation_id for c in result.conversations}
        self.assertIn(str(self.wa_active.id), ids)
        self.assertIn(str(self.wa_inactive.id), ids)
        self.assertNotIn(str(self.app_conv.id), ids)

    def test_query_conversation_web_can_read_linked_whatsapp(self):
        from api.ai_layers.tools.query_conversation import _user_can_access_conversation

        self.assertTrue(
            _user_can_access_conversation(
                conv=self.wa_active,
                user_id=self.member.id,
                organization_id=self.org.id,
                has_organization_conversations_access=False,
            )
        )
        self.assertFalse(
            _user_can_access_conversation(
                conv=self.wa_active,
                user_id=self.owner.id,
                organization_id=self.org.id,
                has_organization_conversations_access=False,
            )
        )

    def test_query_conversation_get_tool_linked_uses_user_scope(self):
        from api.ai_layers.tools.query_conversation import get_tool
        from api.ai_layers.tools.list_conversations import get_tool as list_get_tool

        tool = get_tool(
            conversation_id=str(self.wa_active.id),
            organization_id=self.org.id,
            user_id=self.member.id,
            is_whatsapp_visitor=False,
        )
        self.assertIn("whatsapp", tool["description"].lower())

        list_tool = list_get_tool(
            conversation_id=str(self.wa_active.id),
            organization_id=self.org.id,
            user_id=self.member.id,
            is_whatsapp_visitor=False,
        )
        self.assertEqual(list_tool["name"], "list_conversations")

    def test_unlinked_query_conversation_stays_org_embedded(self):
        from api.ai_layers.tools.query_conversation import get_tool

        tool = get_tool(
            conversation_id=str(self.wa_active.id),
            organization_id=self.org.id,
            user_id=None,
            is_whatsapp_visitor=True,
        )
        self.assertIn("organization", tool["description"].lower())

class AgentSessionExecutionLogAccessTests(TestCase):
    def setUp(self):
        from api.authenticate.models import Organization, Token
        from api.ai_layers.models import Agent, AgentSession
        from api.messaging.models import Conversation, Message
        from api.whatsapp.conversations import get_or_create_whatsapp_conversation
        from api.whatsapp.models import WSNumber

        self.client = APIClient()
        self.owner = User.objects.create_user(
            username="exec_log_owner", password="x"
        )
        self.org = Organization.objects.create(name="Exec Log Org", owner=self.owner)
        self.agent = Agent.objects.create(
            name="WA Exec Log", salute="hi", user=self.owner
        )
        self.ws = WSNumber.objects.create(
            user=self.owner,
            organization=self.org,
            agent=self.agent,
            number="5550002222",
            platform_id="pnid-exec-log",
        )
        self.conv = get_or_create_whatsapp_conversation(self.ws, "5493333444555")
        self.assistant = Message.objects.create(
            conversation=self.conv,
            type="assistant",
            text="WhatsApp reply",
        )
        AgentSession.objects.create(
            conversation=self.conv,
            assistant_message=self.assistant,
            event_log=[{"type": "tool_call_start", "tool_name": "memory_search"}],
        )
        self.login_token = Token.objects.create(user=self.owner)

    def test_whatsapp_assistant_message_execution_log_accessible(self):
        res = self.client.get(
            "/api/v1/ai_layers/agent-sessions/execution-log/",
            {"assistant_message_id": self.assistant.id},
            HTTP_AUTHORIZATION=f"Token {self.login_token.key}",
        )
        self.assertEqual(res.status_code, 200, res.content)
        payload = res.json()
        self.assertEqual(len(payload["sessions"]), 1)
        self.assertEqual(len(payload["sessions"][0]["event_log"]), 1)

class PlatformAssistantTests(TestCase):
    def setUp(self):
        from api.authenticate.models import Organization, Token, UserProfile
        from api.ai_layers.models import Agent, AgentKind, LanguageModel
        from api.ai_layers.platform_assistant import provision_platform_assistant
        from api.messaging.models import Conversation
        from api.providers.models import AIProvider

        self.owner = User.objects.create_user(
            username="plat_owner", email="plat_owner@e.com", password="x"
        )
        self.member = User.objects.create_user(
            username="plat_member", email="plat_member@e.com", password="x"
        )
        self.org = Organization.objects.create(name="Platform Org", owner=self.owner)
        UserProfile.objects.update_or_create(
            user=self.member,
            defaults={"organization": self.org},
        )
        self.platform_agent, _ = provision_platform_assistant(self.org)

        provider = AIProvider.objects.create(name="OpenAI-plat")
        self.llm = LanguageModel.objects.create(
            provider=provider, slug="gpt-plat", name="GPT Plat"
        )
        self.conv_agent = Agent.objects.create(
            name="Conv Agent",
            salute="hi",
            act_as="help",
            user=self.owner,
            llm=self.llm,
            model_slug=self.llm.slug,
            model_provider="openai",
        )
        self.conv = Conversation.objects.create(user=self.owner)
        self.owner_token = Token.objects.create(user=self.owner)
        self.member_token = Token.objects.create(user=self.member)
        self.client = APIClient()

    def test_provision_platform_assistant_has_title_prompt(self):
        from api.ai_layers.platform_assistant import (
            PLATFORM_ASSISTANT_CONVERSATION_TITLE_PROMPT,
            provision_platform_assistant,
        )

        agent, _ = provision_platform_assistant(self.org)
        self.assertTrue(agent.conversation_title_prompt)
        self.assertEqual(
            agent.conversation_title_prompt,
            PLATFORM_ASSISTANT_CONVERSATION_TITLE_PROMPT,
        )

    def test_provision_platform_assistant_idempotent(self):
        from api.ai_layers.platform_assistant import provision_platform_assistant

        agent2, created = provision_platform_assistant(self.org)
        self.assertFalse(created)
        self.assertEqual(agent2.id, self.platform_agent.id)
        self.assertEqual(
            Agent.objects.filter(
                organization=self.org,
                agent_kind=AgentKind.PLATFORM_ASSISTANT,
            ).count(),
            1,
        )

    def test_accessible_agents_qs_owner_includes_platform_assistant(self):
        from api.ai_layers.access import accessible_agents_qs

        slugs = set(accessible_agents_qs(self.owner).values_list("slug", flat=True))
        self.assertIn(self.platform_agent.slug, slugs)

    def test_accessible_agents_qs_owner_without_profile_org_includes_platform(self):
        """Org owners must see platform assistant even if profile.organization is unset."""
        from api.authenticate.models import UserProfile
        from api.ai_layers.access import accessible_agents_qs

        UserProfile.objects.filter(user=self.owner).update(organization=None)
        slugs = set(accessible_agents_qs(self.owner).values_list("slug", flat=True))
        self.assertIn(self.platform_agent.slug, slugs)

    @patch("api.authenticate.services.FeatureFlagService.is_feature_enabled")
    def test_accessible_agents_qs_member_excluded_without_flag(self, mock_ff):
        from api.ai_layers.access import accessible_agents_qs

        def _side_effect(name, organization=None, user=None):
            if name == "platform-assistant":
                return False, "not-assigned"
            return False, "not-assigned"

        mock_ff.side_effect = _side_effect
        slugs = set(accessible_agents_qs(self.member).values_list("slug", flat=True))
        self.assertNotIn(self.platform_agent.slug, slugs)

    @patch("api.ai_layers.views.conversation_agent_task.delay")
    def test_conversation_endpoint_rejects_platform_assistant(self, mock_delay):
        self.client.force_authenticate(user=self.owner)
        response = self.client.post(
            "/v1/ai_layers/agent-task/conversation/",
            {
                "conversation_id": str(self.conv.id),
                "agent_slugs": [self.platform_agent.slug],
                "user_inputs": [{"type": "input_text", "text": "hello"}],
                "tool_names": [],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        mock_delay.assert_not_called()

    @patch("api.ai_layers.views.platform_assistant_task.delay")
    def test_platform_endpoint_accepts_owner(self, mock_delay):
        mock_delay.return_value = Mock(id="celery-plat-1")
        self.client.force_authenticate(user=self.owner)
        response = self.client.post(
            "/v1/ai_layers/agent-task/platform/",
            {
                "conversation_id": str(self.conv.id),
                "agent_slug": self.platform_agent.slug,
                "user_inputs": [{"type": "input_text", "text": "help me onboard"}],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 202, response.json())
        mock_delay.assert_called_once()

    @patch("api.authenticate.services.FeatureFlagService.is_feature_enabled")
    def test_platform_endpoint_forbidden_without_flag(self, mock_ff):
        mock_ff.return_value = (False, "not-assigned")
        self.client.force_authenticate(user=self.member)
        response = self.client.post(
            "/v1/ai_layers/agent-task/platform/",
            {
                "conversation_id": str(self.conv.id),
                "agent_slug": self.platform_agent.slug,
                "user_inputs": [{"type": "input_text", "text": "help"}],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_put_platform_assistant_forbidden(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.put(
            f"/v1/ai_layers/agents/{self.platform_agent.slug}/",
            {"name": "Hacked"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_unique_platform_assistant_per_org_constraint(self):
        from django.db import IntegrityError

        with self.assertRaises(IntegrityError):
            Agent.objects.create(
                name="Duplicate Platform",
                salute="hi",
                act_as="help",
                organization=self.org,
                agent_kind=AgentKind.PLATFORM_ASSISTANT,
                slug="duplicate-platform-assistant",
                llm=self.llm,
                model_slug=self.llm.slug,
            )

class ComplianceAssistantTests(TestCase):
    def setUp(self):
        from api.authenticate.models import Organization, Token, UserProfile
        from api.ai_layers.models import Agent, LanguageModel
        from api.ai_layers.compliance_assistant import provision_compliance_assistant
        from api.consumption.models import Currency
        from api.messaging.models import Conversation
        from api.providers.models import AIProvider

        Currency.objects.get_or_create(
            name="Compute Unit", defaults={"one_usd_is": 1000}
        )
        provider = AIProvider.objects.create(name="OpenAI-comp")
        self.llm = LanguageModel.objects.create(
            provider=provider, slug="gpt-comp", name="GPT Comp"
        )

        self.owner = User.objects.create_user(
            username="comp_owner", email="comp_owner@e.com", password="x"
        )
        self.member = User.objects.create_user(
            username="comp_member", email="comp_member@e.com", password="x"
        )
        self.outsider = User.objects.create_user(
            username="comp_out", email="comp_out@e.com", password="x"
        )
        self.org = Organization.objects.create(
            name="Compliance Org",
            owner=self.owner,
            pld_access_enabled=True,
        )
        self.other_org = Organization.objects.create(
            name="Other Org", owner=self.outsider
        )
        UserProfile.objects.update_or_create(
            user=self.owner,
            defaults={"organization": self.org},
        )
        UserProfile.objects.update_or_create(
            user=self.member,
            defaults={"organization": self.org},
        )
        self.owner = User.objects.select_related("profile").get(pk=self.owner.pk)
        self.member = User.objects.select_related("profile").get(pk=self.member.pk)
        self.compliance_agent, _ = provision_compliance_assistant(self.org)

        self.conv_agent = Agent.objects.create(
            name="Conv Agent Comp",
            salute="hi",
            act_as="help",
            user=self.owner,
            llm=self.llm,
            model_slug=self.llm.slug,
            model_provider="openai",
        )
        self.conv = Conversation.objects.create(user=self.owner)
        self.owner_token = Token.objects.create(user=self.owner)
        self.member_token = Token.objects.create(user=self.member)
        self.outsider_token = Token.objects.create(user=self.outsider)
        self.client = APIClient()

    def test_provision_compliance_assistant_idempotent(self):
        from api.ai_layers.compliance_assistant import provision_compliance_assistant
        from api.ai_layers.models import Agent, AgentKind

        agent2, created = provision_compliance_assistant(self.org)
        self.assertFalse(created)
        self.assertEqual(agent2.id, self.compliance_agent.id)
        self.assertEqual(
            Agent.objects.filter(
                organization=self.org,
                agent_kind=AgentKind.COMPLIANCE_ASSISTANT,
            ).count(),
            1,
        )

    def test_provision_refreshes_stale_code_managed_fields(self):
        from api.ai_layers.compliance_assistant import (
            COMPLIANCE_ASSISTANT_NAME,
            COMPLIANCE_ASSISTANT_SYSTEM_PROMPT,
            provision_compliance_assistant,
        )

        self.compliance_agent.name = "Old Compliance Name"
        self.compliance_agent.system_prompt = "old prompt"
        self.compliance_agent.save(update_fields=["name", "system_prompt"])

        agent, created = provision_compliance_assistant(self.org)
        self.assertFalse(created)
        agent.refresh_from_db()
        self.assertEqual(agent.name, COMPLIANCE_ASSISTANT_NAME)
        self.assertEqual(agent.system_prompt, COMPLIANCE_ASSISTANT_SYSTEM_PROMPT)

    def test_runtime_context_keeps_raw_invitee_fields(self):
        from api.ai_layers.compliance_assistant import (
            COMPLIANCE_ASSISTANT_INSTRUCTIONS,
            COMPLIANCE_ASSISTANT_MODEL_SLUG,
            build_compliance_runtime_context,
        )

        self.assertEqual(self.compliance_agent.model_slug, COMPLIANCE_ASSISTANT_MODEL_SLUG)
        self.owner.profile.name = "ACME SA"
        self.owner.profile.intake = {
            "person_type": "persona_moral",
            "counterparty_role": "proveedor",
            "relationship_status": "nuevo",
            "rfc": "XAXX010101000",
        }
        self.owner.profile.save(update_fields=["name", "intake"])

        context = build_compliance_runtime_context(self.org, user=self.owner)
        self.assertIn(f"Organization id: {self.org.id}", context)
        self.assertNotIn(self.org.name, context)
        self.assertNotIn("Member count", context)
        self.assertIn("person_type: persona_moral", context)
        self.assertIn("rfc: XAXX010101000", context)
        self.assertIn("relationship_status: nuevo", context)
        self.assertNotIn(str(self.org.id), COMPLIANCE_ASSISTANT_INSTRUCTIONS)
        self.assertNotIn("{{context}}", COMPLIANCE_ASSISTANT_INSTRUCTIONS)

    def test_org_create_does_not_provision_compliance_assistant(self):
        from api.ai_layers.models import Agent, AgentKind

        self.assertFalse(
            Agent.objects.filter(
                organization=self.other_org,
                agent_kind=AgentKind.COMPLIANCE_ASSISTANT,
            ).exists()
        )

    def test_accessible_agents_qs_includes_when_provisioned(self):
        from api.ai_layers.access import accessible_agents_qs

        owner_slugs = set(accessible_agents_qs(self.owner).values_list("slug", flat=True))
        member_slugs = set(
            accessible_agents_qs(self.member).values_list("slug", flat=True)
        )
        outsider_slugs = set(
            accessible_agents_qs(self.outsider).values_list("slug", flat=True)
        )
        self.assertIn(self.compliance_agent.slug, owner_slugs)
        self.assertNotIn(self.compliance_agent.slug, member_slugs)
        self.assertNotIn(self.compliance_agent.slug, outsider_slugs)

        listed = self.client.get(
            "/v1/auth/organizations/",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(listed.status_code, 200)
        rows = listed.json()
        self.assertTrue(any(row.get("has_compliance_assistant") for row in rows))

    def test_accessible_agents_qs_includes_member_with_compliance_flag(self):
        from django.utils import timezone

        from api.ai_layers.access import accessible_agents_qs
        from api.authenticate.models import Role, RoleAssignment

        role = Role.objects.create(
            organization=self.org,
            name="Compliance",
            enabled=True,
            capabilities=["organization-compliance-access"],
        )
        RoleAssignment.objects.create(
            user=self.member,
            organization=self.org,
            role=role,
            from_date=timezone.now().date(),
        )
        member_slugs = set(
            accessible_agents_qs(self.member).values_list("slug", flat=True)
        )
        self.assertIn(self.compliance_agent.slug, member_slugs)

    def test_accessible_agents_qs_owner_without_profile_org(self):
        from api.authenticate.models import UserProfile
        from api.ai_layers.access import accessible_agents_qs

        UserProfile.objects.filter(user=self.owner).update(organization=None)
        slugs = set(accessible_agents_qs(self.owner).values_list("slug", flat=True))
        self.assertIn(self.compliance_agent.slug, slugs)

    def test_accessible_agents_qs_excludes_when_not_provisioned(self):
        from api.ai_layers.access import accessible_agents_qs

        slugs = set(accessible_agents_qs(self.outsider).values_list("slug", flat=True))
        self.assertFalse(any(s.startswith("masscer-compliance-") for s in slugs))

    @patch("api.ai_layers.views.conversation_agent_task.delay")
    def test_conversation_endpoint_rejects_compliance_assistant(self, mock_delay):
        self.client.force_authenticate(user=self.owner)
        response = self.client.post(
            "/v1/ai_layers/agent-task/conversation/",
            {
                "conversation_id": str(self.conv.id),
                "agent_slugs": [self.compliance_agent.slug],
                "user_inputs": [{"type": "input_text", "text": "hello"}],
                "tool_names": [],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        mock_delay.assert_not_called()

    @patch("api.ai_layers.views.compliance_assistant_task.delay")
    def test_compliance_endpoint_accepts_when_provisioned(self, mock_delay):
        mock_delay.return_value = Mock(id="celery-comp-1")
        self.client.force_authenticate(user=self.owner)
        response = self.client.post(
            "/v1/ai_layers/agent-task/compliance/",
            {
                "conversation_id": str(self.conv.id),
                "agent_slug": self.compliance_agent.slug,
                "user_inputs": [{"type": "input_text", "text": "sign this"}],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 202)
        mock_delay.assert_called_once()

    def test_compliance_endpoint_404_when_not_provisioned(self):
        self.client.force_authenticate(user=self.outsider)
        response = self.client.post(
            "/v1/ai_layers/agent-task/compliance/",
            {
                "conversation_id": str(self.conv.id),
                "agent_slug": self.compliance_agent.slug,
                "user_inputs": [{"type": "input_text", "text": "sign this"}],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 404)

    def test_compliance_endpoint_404_when_pld_access_disabled(self):
        self.org.pld_access_enabled = False
        self.org.save(update_fields=["pld_access_enabled"])
        response = self.client.post(
            "/v1/ai_layers/agent-task/compliance/",
            {
                "conversation_id": str(self.conv.id),
                "agent_slug": self.compliance_agent.slug,
                "user_inputs": [{"type": "input_text", "text": "sign this"}],
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(response.status_code, 404)

    def test_put_compliance_assistant_forbidden(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.put(
            f"/v1/ai_layers/agents/{self.compliance_agent.slug}/",
            {"name": "Hacked"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_delete_compliance_assistant_forbidden(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.delete(
            f"/v1/ai_layers/agents/{self.compliance_agent.slug}/",
        )
        self.assertEqual(response.status_code, 403)

    def test_unique_compliance_assistant_per_org_constraint(self):
        from django.db import IntegrityError
        from api.ai_layers.models import Agent, AgentKind

        with self.assertRaises(IntegrityError):
            Agent.objects.create(
                name="Duplicate Compliance",
                salute="hi",
                act_as="help",
                organization=self.org,
                agent_kind=AgentKind.COMPLIANCE_ASSISTANT,
                slug="duplicate-compliance-assistant",
                llm=self.llm,
                model_slug=self.llm.slug,
            )

    def test_sticky_compliance_conversation_get_or_create(self):
        from api.messaging.models import Conversation

        first = self.client.get(
            "/v1/ai_layers/compliance/conversation/",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(first.status_code, 200)
        conv_id = first.json()["id"]
        self.assertEqual(first.json().get("metadata", {}).get("surface"), "compliance")

        second = self.client.get(
            "/v1/ai_layers/compliance/conversation/",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["id"], conv_id)
        self.assertEqual(
            Conversation.objects.filter(
                user=self.owner, metadata__surface="compliance"
            ).count(),
            1,
        )

        member_resp = self.client.get(
            "/v1/ai_layers/compliance/conversation/",
            HTTP_AUTHORIZATION=f"Token {self.member_token.key}",
        )
        self.assertEqual(member_resp.status_code, 404)

    def test_sticky_compliance_conversation_member_with_flag(self):
        from django.utils import timezone

        from api.authenticate.models import Role, RoleAssignment

        role = Role.objects.create(
            organization=self.org,
            name="Compliance sticky",
            enabled=True,
            capabilities=["organization-compliance-access"],
        )
        RoleAssignment.objects.create(
            user=self.member,
            organization=self.org,
            role=role,
            from_date=timezone.now().date(),
        )
        member_resp = self.client.get(
            "/v1/ai_layers/compliance/conversation/",
            HTTP_AUTHORIZATION=f"Token {self.member_token.key}",
        )
        self.assertEqual(member_resp.status_code, 200)

    def test_restart_compliance_conversation_archives_sticky_thread(self):
        from api.messaging.models import Conversation

        first = self.client.get(
            "/v1/ai_layers/compliance/conversation/",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(first.status_code, 200)
        old_id = first.json()["id"]

        restarted = self.client.post(
            "/v1/ai_layers/compliance/conversation/",
            {},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(restarted.status_code, 200)
        new_id = restarted.json()["id"]
        self.assertNotEqual(new_id, old_id)
        self.assertEqual(restarted.json().get("metadata", {}).get("surface"), "compliance")

        old = Conversation.objects.get(id=old_id)
        self.assertEqual(old.status, "archived")
        self.assertIsNotNone(old.archived_at)

        again = self.client.get(
            "/v1/ai_layers/compliance/conversation/",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json()["id"], new_id)

    def test_sticky_compliance_conversation_404_when_pld_access_disabled(self):
        self.org.pld_access_enabled = False
        self.org.save(update_fields=["pld_access_enabled"])
        response = self.client.get(
            "/v1/ai_layers/compliance/conversation/",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(response.status_code, 404)

    def test_sticky_compliance_conversation_404_when_not_provisioned(self):
        response = self.client.get(
            "/v1/ai_layers/compliance/conversation/",
            HTTP_AUTHORIZATION=f"Token {self.outsider_token.key}",
        )
        self.assertEqual(response.status_code, 404)

    def test_empty_conversation_reuse_skips_compliance_thread(self):
        sticky = self.client.get(
            "/v1/ai_layers/compliance/conversation/",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(sticky.status_code, 200)
        sticky_id = sticky.json()["id"]

        created = self.client.post(
            "/v1/messaging/conversations",
            {},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertIn(created.status_code, (200, 201))
        self.assertNotEqual(created.json()["id"], sticky_id)

        from api.messaging.models import Message

        Message.objects.create(conversation=self.conv, type="user", text="hello")
        listed = self.client.get(
            "/v1/messaging/conversations",
            {"scope": "personal", "status": "all"},
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(listed.status_code, 200)
        listed_ids = {row["id"] for row in listed.json()["results"]}
        self.assertIn(str(self.conv.id), listed_ids)
        self.assertNotIn(sticky_id, listed_ids)


class MCPAccessTests(SimpleTestCase):
    def test_sanitize_mcp_tool_name(self):
        from api.ai_layers.mcp_access import sanitize_mcp_tool_name, tool_name_to_agent_slug

        self.assertEqual(sanitize_mcp_tool_name("my-agent"), "ask_my_agent")
        self.assertEqual(tool_name_to_agent_slug("ask_my_agent"), "my_agent")

    def test_resolve_mcp_tool_names_basic_preset(self):
        from api.ai_layers.mcp_access import MCP_BASIC_TOOL_NAMES, resolve_mcp_tool_names
        from api.ai_layers.models import MCPClient

        client = MCPClient(allowed_tool_names=[])
        self.assertEqual(resolve_mcp_tool_names(client), list(MCP_BASIC_TOOL_NAMES))

    def test_normalize_mcp_tool_names_rejects_unknown(self):
        from api.ai_layers.mcp_access import normalize_mcp_tool_names

        names, err = normalize_mcp_tool_names(["not_a_real_tool"])
        self.assertIsNone(names)
        self.assertIn("Unknown tool", err)

    def test_mcp_tool_preset_groups_cover_all_registered_tools(self):
        from api.ai_layers.mcp_access import mcp_all_tool_names, mcp_tool_preset_groups
        from api.ai_layers.tools import list_available_tools

        all_tools = set(list_available_tools())
        grouped = {tool for group in mcp_tool_preset_groups() for tool in group["items"]}
        self.assertEqual(grouped, all_tools)
        self.assertEqual(mcp_all_tool_names(), sorted(all_tools))
        self.assertIn("send_email", all_tools)
        self.assertIn("list_organization_members", all_tools)
        self.assertIn("send_ws_template_message", all_tools)
        self.assertIn("list_whatsapp_resources", all_tools)
        self.assertIn("list_whatsapp_templates", all_tools)
        self.assertIn("update_attachment_visibility", all_tools)
        documents = next(
            group["items"]
            for group in mcp_tool_preset_groups()
            if group["group"] == "documents"
        )
        self.assertIn("update_attachment_visibility", documents)
        self.assertIn("generate_text_file", documents)

    @override_settings(FRONTEND_URL="")
    def test_serialize_attachments_for_mcp_strips_internal_fields(self):
        from api.ai_layers.mcp_access import serialize_attachments_for_mcp

        result = serialize_attachments_for_mcp(
            None,
            [
                {
                    "attachment_id": "550e8400-e29b-41d4-a716-446655440000",
                    "type": "audio_generation",
                    "name": "clip.mp3",
                    "content": "/media/attachments/clip.mp3",
                    "download_url": "http://internal:8001/attachments/550e8400/",
                }
            ],
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(
            result[0],
            {
                "attachment_id": "550e8400-e29b-41d4-a716-446655440000",
                "type": "audio_generation",
                "name": "clip.mp3",
            },
        )

    @override_settings(FRONTEND_URL="https://app.example.com")
    def test_serialize_attachments_for_mcp_adds_signed_download_url(self):
        from urllib.parse import parse_qs, urlparse

        from api.ai_layers.mcp_access import (
            serialize_attachments_for_mcp,
            verify_mcp_attachment_download_token,
        )

        aid = "550e8400-e29b-41d4-a716-446655440000"
        result = serialize_attachments_for_mcp(
            None,
            [{"attachment_id": aid, "type": "audio_generation", "name": "clip.mp3"}],
        )
        self.assertEqual(len(result), 1)
        att = result[0]
        self.assertTrue(att["download_url"].startswith(
            f"https://app.example.com/v1/ai_layers/mcp/attachments/{aid}/?token="
        ))
        self.assertIn("expires_at", att)
        token = parse_qs(urlparse(att["download_url"]).query)["token"][0]
        self.assertEqual(verify_mcp_attachment_download_token(token), aid)

class MCPGatewayTests(TestCase):
    def setUp(self):
        from api.ai_layers.models import Agent, LanguageModel, MCPClient
        from api.authenticate.models import Token
        from api.providers.models import AIProvider

        self.user = User.objects.create_user(
            username="mcp_user", email="mcp@e.com", password="x"
        )
        self.other = User.objects.create_user(
            username="mcp_other", email="other@e.com", password="x"
        )
        provider = AIProvider.objects.create(name="OpenAI-mcp")
        llm = LanguageModel.objects.create(
            provider=provider, slug="gpt-mcp", name="GPT MCP"
        )
        self.agent = Agent.objects.create(
            name="MCP Agent",
            slug="mcp-agent",
            salute="hi",
            act_as="helpful assistant",
            user=self.user,
            llm=llm,
            model_slug=llm.slug,
            model_provider="openai",
        )
        self.private_other = Agent.objects.create(
            name="Other Agent",
            slug="other-agent",
            salute="hi",
            act_as="secret",
            user=self.other,
            llm=llm,
            model_slug=llm.slug,
            model_provider="openai",
        )
        self.mcp_client = MCPClient.objects.create(name="Test MCP", user=self.user)
        self.mcp_client.allowed_agents.add(self.agent)
        self.login_token = Token.objects.create(user=self.user, token_type="permanent")
        self.client = APIClient()

    def test_list_agents_requires_bearer(self):
        res = self.client.get("/v1/ai_layers/mcp/agents/")
        self.assertEqual(res.status_code, 401)

    def test_list_agents_returns_allowed_agent(self):
        res = self.client.get(
            "/v1/ai_layers/mcp/agents/",
            HTTP_AUTHORIZATION=f"Bearer {self.mcp_client.key}",
        )
        self.assertEqual(res.status_code, 200, res.content)
        agents = res.json()["agents"]
        self.assertEqual(len(agents), 1)
        self.assertEqual(agents[0]["slug"], "mcp-agent")
        self.assertEqual(agents[0]["tool_name"], "ask_mcp_agent")

    def test_revoked_credential_rejected(self):
        self.mcp_client.revoked = True
        self.mcp_client.save(update_fields=["revoked"])
        res = self.client.get(
            "/v1/ai_layers/mcp/agents/",
            HTTP_AUTHORIZATION=f"Bearer {self.mcp_client.key}",
        )
        self.assertEqual(res.status_code, 401)

    def test_gateway_accepts_oauth_access_token(self):
        from datetime import timedelta

        from django.utils import timezone

        from api.mcp_oauth.crypto import generate_token, hash_secret
        from api.mcp_oauth.models import OAuthAccessToken, OAuthClient

        oauth_client, _ = OAuthClient.create_manual(
            client_name="Gateway OAuth",
            redirect_uris=["https://claude.ai/api/mcp/auth_callback"],
            owner_user=self.user,
            confidential=False,
        )
        raw_access = generate_token(48)
        OAuthAccessToken.objects.create(
            token_hash=hash_secret(raw_access),
            client=oauth_client,
            user=self.user,
            mcp_client=self.mcp_client,
            scope="mcp",
            resource="https://app.masscer-ai.com/mcp",
            expires_at=timezone.now() + timedelta(hours=1),
        )
        res = self.client.get(
            "/v1/ai_layers/mcp/agents/",
            HTTP_AUTHORIZATION=f"Bearer {raw_access}",
        )
        self.assertEqual(res.status_code, 200, res.content)
        agents = res.json()["agents"]
        self.assertEqual(len(agents), 1)
        self.assertEqual(agents[0]["slug"], "mcp-agent")

    @patch("api.ai_layers.tasks.conversation_agent_task")
    def test_run_agent_dispatches_task(self, mock_task):
        from api.ai_layers.mcp_access import MCP_BASIC_TOOL_NAMES

        mock_task.delay.return_value = Mock(id="task-abc-123")

        res = self.client.post(
            "/v1/ai_layers/mcp/run/",
            {"agent_slug": "mcp-agent", "message": "Hello MCP"},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {self.mcp_client.key}",
        )
        self.assertEqual(res.status_code, 202, res.content)
        payload = res.json()
        self.assertEqual(payload["task_id"], "task-abc-123")
        self.assertIn("conversation_id", payload)
        from api.messaging.models import Conversation

        conversation = Conversation.objects.get(id=payload["conversation_id"])
        self.assertFalse(conversation.title)
        mock_task.delay.assert_called_once()
        kwargs = mock_task.delay.call_args.kwargs
        self.assertEqual(kwargs["tool_names"], list(MCP_BASIC_TOOL_NAMES))

    @patch("api.ai_layers.tasks.conversation_agent_task")
    def test_run_agent_uses_credential_tool_allowlist(self, mock_task):
        from api.ai_layers.mcp_access import MCP_MEDIA_TOOL_NAMES

        self.mcp_client.allowed_tool_names = list(MCP_MEDIA_TOOL_NAMES)
        self.mcp_client.save(update_fields=["allowed_tool_names"])
        mock_task.delay.return_value = Mock(id="task-media-1")

        res = self.client.post(
            "/v1/ai_layers/mcp/run/",
            {"agent_slug": "mcp-agent", "message": "draw a cat"},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {self.mcp_client.key}",
        )
        self.assertEqual(res.status_code, 202, res.content)
        kwargs = mock_task.delay.call_args.kwargs
        self.assertEqual(kwargs["tool_names"], list(MCP_MEDIA_TOOL_NAMES))

    def test_run_agent_denies_inaccessible_slug(self):
        res = self.client.post(
            "/v1/ai_layers/mcp/run/",
            {"agent_slug": "other-agent", "message": "nope"},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {self.mcp_client.key}",
        )
        self.assertEqual(res.status_code, 404)

    @override_settings(FRONTEND_URL="https://app.masscer-ai.com")
    @patch("api.ai_layers.mcp_views.user_can_manage_integrations", return_value=True)
    def test_create_credential_via_user_token(self, _can_manage):
        res = self.client.post(
            "/v1/ai_layers/mcp/credentials/",
            {"name": "Cursor", "allowed_agent_slugs": ["mcp-agent"]},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.login_token.key}",
        )
        self.assertEqual(res.status_code, 201, res.content)
        data = res.json()
        self.assertIn("key", data)
        self.assertIn("mcp_config", data)
        self.assertEqual(data["mcp_url"], "https://app.masscer-ai.com/mcp/")
        self.assertEqual(
            data["mcp_config"]["mcpServers"]["masscer-Cursor"]["url"],
            "https://app.masscer-ai.com/mcp/",
        )

    @patch("api.ai_layers.mcp_views.user_can_manage_integrations", return_value=False)
    def test_create_credential_requires_integrations_capability(self, _can_manage):
        res = self.client.post(
            "/v1/ai_layers/mcp/credentials/",
            {"name": "Cursor", "allowed_agent_slugs": ["mcp-agent"]},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.login_token.key}",
        )
        self.assertEqual(res.status_code, 403, res.content)

    @patch("api.ai_layers.mcp_views.user_can_manage_integrations", return_value=True)
    def test_create_credential_with_custom_tools(self, _can_manage):
        res = self.client.post(
            "/v1/ai_layers/mcp/credentials/",
            {
                "name": "Media Cursor",
                "allowed_agent_slugs": ["mcp-agent"],
                "allowed_tool_names": ["create_image", "read_attachment"],
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.login_token.key}",
        )
        self.assertEqual(res.status_code, 201, res.content)
        data = res.json()
        self.assertEqual(
            sorted(data["allowed_tool_names"]),
            sorted(["create_image", "read_attachment"]),
        )

    @patch("api.ai_layers.mcp_views.AsyncResult")
    def test_mcp_task_result_includes_attachments(self, mock_async_result):
        from django.core.cache import cache

        attachment_id = "11111111-1111-1111-1111-111111111111"
        cache.set(
            "mcp_task_task-with-atts",
            {
                "user_id": self.user.id,
                "mcp_client_id": str(self.mcp_client.id),
                "conversation_id": "conv-1",
            },
            timeout=60,
        )
        mock_async_result.return_value.ready.return_value = True
        mock_async_result.return_value.failed.return_value = False
        mock_async_result.return_value.result = {
            "status": "completed",
            "output": "Here is your image",
            "message_id": 42,
            "attachments": [
                {
                    "type": "image/png",
                    "name": "cat.png",
                    "attachment_id": attachment_id,
                }
            ],
        }

        with override_settings(FRONTEND_URL="https://app.example.com"):
            res = self.client.get(
                "/v1/ai_layers/mcp/result/task-with-atts/",
                HTTP_AUTHORIZATION=f"Bearer {self.mcp_client.key}",
            )
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()
        self.assertEqual(len(data["attachments"]), 1)
        att = data["attachments"][0]
        self.assertEqual(att["attachment_id"], attachment_id)
        self.assertEqual(att["name"], "cat.png")
        self.assertNotIn("content", att)
        self.assertIn("download_url", att)
        self.assertIn("expires_at", att)
        self.assertTrue(
            att["download_url"].startswith(
                f"https://app.example.com/v1/ai_layers/mcp/attachments/{attachment_id}/?token="
            )
        )

    def test_mcp_download_attachment_requires_bearer(self):
        from api.messaging.models import Conversation, MessageAttachment
        from django.core.files.uploadedfile import SimpleUploadedFile

        conversation = Conversation.objects.create(
            user=self.user,
            metadata={"source": "mcp"},
        )
        attachment = MessageAttachment.objects.create(
            conversation=conversation,
            kind="file",
            file=SimpleUploadedFile("test.png", b"png-bytes", content_type="image/png"),
            content_type="image/png",
            metadata={"name": "test.png"},
        )
        res = self.client.get(f"/v1/ai_layers/mcp/attachments/{attachment.id}/")
        self.assertEqual(res.status_code, 401)

    def test_mcp_download_attachment_success(self):
        from api.messaging.models import Conversation, MessageAttachment
        from django.core.files.uploadedfile import SimpleUploadedFile

        conversation = Conversation.objects.create(
            user=self.user,
            metadata={"source": "mcp"},
        )
        attachment = MessageAttachment.objects.create(
            conversation=conversation,
            kind="file",
            file=SimpleUploadedFile("test.png", b"png-bytes", content_type="image/png"),
            content_type="image/png",
            metadata={"name": "test.png"},
        )
        res = self.client.get(
            f"/v1/ai_layers/mcp/attachments/{attachment.id}/",
            HTTP_AUTHORIZATION=f"Bearer {self.mcp_client.key}",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.content, b"png-bytes")

    def test_mcp_download_attachment_with_signed_token(self):
        from api.ai_layers.mcp_access import mint_mcp_attachment_download_token
        from api.messaging.models import Conversation, MessageAttachment
        from django.core.files.uploadedfile import SimpleUploadedFile

        conversation = Conversation.objects.create(
            user=self.user,
            metadata={"source": "mcp"},
        )
        attachment = MessageAttachment.objects.create(
            conversation=conversation,
            kind="file",
            file=SimpleUploadedFile("test.png", b"signed-png", content_type="image/png"),
            content_type="image/png",
            metadata={"name": "test.png"},
        )
        token, _expires = mint_mcp_attachment_download_token(str(attachment.id))
        res = self.client.get(
            f"/v1/ai_layers/mcp/attachments/{attachment.id}/?token={token}"
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.content, b"signed-png")

    def test_mcp_download_attachment_rejects_token_for_other_id(self):
        from api.ai_layers.mcp_access import mint_mcp_attachment_download_token
        from api.messaging.models import Conversation, MessageAttachment
        from django.core.files.uploadedfile import SimpleUploadedFile
        from uuid import uuid4

        conversation = Conversation.objects.create(
            user=self.user,
            metadata={"source": "mcp"},
        )
        attachment = MessageAttachment.objects.create(
            conversation=conversation,
            kind="file",
            file=SimpleUploadedFile("test.png", b"x", content_type="image/png"),
            content_type="image/png",
        )
        token, _ = mint_mcp_attachment_download_token(str(uuid4()))
        res = self.client.get(
            f"/v1/ai_layers/mcp/attachments/{attachment.id}/?token={token}"
        )
        self.assertEqual(res.status_code, 401)

    def test_mcp_download_attachment_denies_other_user(self):
        from api.messaging.models import Conversation, MessageAttachment
        from django.core.files.uploadedfile import SimpleUploadedFile

        conversation = Conversation.objects.create(
            user=self.other,
            metadata={"source": "mcp"},
        )
        attachment = MessageAttachment.objects.create(
            conversation=conversation,
            kind="file",
            file=SimpleUploadedFile("secret.png", b"x", content_type="image/png"),
            content_type="image/png",
        )
        res = self.client.get(
            f"/v1/ai_layers/mcp/attachments/{attachment.id}/",
            HTTP_AUTHORIZATION=f"Bearer {self.mcp_client.key}",
        )
        self.assertEqual(res.status_code, 403)

    @patch("api.notify.actions.notify_user")
    @patch("api.consumption.actions._check_org_subscription", return_value=(True, None))
    @patch("api.ai_layers.agent_loop.AgentLoop")
    @patch("api.ai_layers.tools.resolve_tools")
    def test_mcp_basic_credential_no_document_auto_inject(
        self, mock_resolve_tools, mock_agent_loop, _billing, _notify
    ):
        from api.ai_layers.agent_loop import AgentLoopResult
        from api.ai_layers.mcp_access import MCP_BASIC_TOOL_NAMES
        from api.ai_layers.tasks import conversation_agent_task
        from api.messaging.models import Conversation

        captured: list[list[str]] = []

        def capture(names, **kwargs):
            captured.append(list(names))
            return []

        mock_resolve_tools.side_effect = capture
        mock_agent_loop.create.return_value.run.return_value = AgentLoopResult(
            output="ok",
            messages=[],
            iterations=1,
            tool_calls=[],
        )

        conversation = Conversation.objects.create(
            user=self.user,
            metadata={"source": "mcp", "mcp_client_id": str(self.mcp_client.id)},
        )

        result = conversation_agent_task(
            conversation_id=str(conversation.id),
            user_inputs=[{"type": "input_text", "text": "hello"}],
            tool_names=list(MCP_BASIC_TOOL_NAMES),
            agent_slugs=[self.agent.slug],
            user_id=self.user.id,
        )
        self.assertEqual(result["status"], "completed")
        self.assertTrue(captured)
        self.assertNotIn("generate_document_file", captured[0])
        self.assertNotIn("generate_excel_file", captured[0])
        self.assertNotIn("generate_text_file", captured[0])

    @patch("api.ai_layers.mcp_views.user_can_manage_integrations", return_value=True)
    def test_revoke_credential(self, _can_manage):
        res = self.client.delete(
            f"/v1/ai_layers/mcp/credentials/{self.mcp_client.id}/",
            HTTP_AUTHORIZATION=f"Token {self.login_token.key}",
        )
        self.assertEqual(res.status_code, 200)
        self.mcp_client.refresh_from_db()
        self.assertTrue(self.mcp_client.revoked)

class ListAttachmentsToolTests(TestCase):
    def setUp(self):
        from django.core.files.base import ContentFile

        from api.ai_layers.models import LanguageModel
        from api.authenticate.models import Organization
        from api.consumption.models import Currency
        from api.messaging.models import Conversation, MessageAttachment
        from api.providers.models import AIProvider

        Currency.objects.get_or_create(
            name="Compute Unit", defaults={"one_usd_is": 1000}
        )
        provider = AIProvider.objects.create(name="OpenAI-list-att")
        LanguageModel.objects.create(
            provider=provider, slug="gpt-list-att", name="GPT List Att"
        )
        self.user = User.objects.create_user(username="list-att-owner", password="x")
        self.other = User.objects.create_user(username="list-att-other", password="x")
        self.org = Organization.objects.create(name="List Att Org", owner=self.user)
        self.conv_a = Conversation.objects.create(
            user=self.user, organization=self.org, title="Chat A"
        )
        self.conv_b = Conversation.objects.create(
            user=self.user, organization=self.org, title="Chat B"
        )
        self.conv_other = Conversation.objects.create(
            user=self.other, organization=self.org, title="Other"
        )

        png = ContentFile(b"png-bytes", name="photo.png")
        pdf = ContentFile(b"%PDF-1.4", name="report.pdf")
        mp3 = ContentFile(b"id3", name="voice.mp3")

        self.image_a = MessageAttachment.objects.create(
            conversation=self.conv_a,
            user=self.user,
            kind="file",
            file=png,
            content_type="image/png",
        )
        self.image_b = MessageAttachment.objects.create(
            conversation=self.conv_b,
            user=self.user,
            kind="file",
            file=ContentFile(b"png-b", name="other-chat.png"),
            content_type="image/png",
        )
        self.doc_b = MessageAttachment.objects.create(
            conversation=self.conv_b,
            user=self.user,
            kind="file",
            file=pdf,
            content_type="application/pdf",
        )
        self.audio_a = MessageAttachment.objects.create(
            conversation=self.conv_a,
            user=self.user,
            kind="file",
            file=mp3,
            content_type="audio/mpeg",
        )
        self.other_image = MessageAttachment.objects.create(
            conversation=self.conv_other,
            user=self.other,
            kind="file",
            file=ContentFile(b"secret", name="secret.png"),
            content_type="image/png",
        )

    def test_lists_images_across_user_conversations(self):
        from api.ai_layers.tools.list_attachments import _list_attachments_impl

        result = _list_attachments_impl(
            kind="image",
            user_id=self.user.id,
            conversation_id=str(self.conv_a.id),
            organization_id=self.org.id,
        )
        ids = {item.attachment_id for item in result.attachments}
        self.assertIn(str(self.image_a.id), ids)
        self.assertIn(str(self.image_b.id), ids)
        self.assertNotIn(str(self.other_image.id), ids)
        self.assertNotIn(str(self.doc_b.id), ids)
        current = next(
            item
            for item in result.attachments
            if item.attachment_id == str(self.image_a.id)
        )
        other_chat = next(
            item
            for item in result.attachments
            if item.attachment_id == str(self.image_b.id)
        )
        self.assertTrue(current.is_current)
        self.assertFalse(other_chat.is_current)
        self.assertEqual(other_chat.conversation_id, str(self.conv_b.id))
        self.assertEqual(other_chat.kind, "image")

    def test_kind_document_excludes_media(self):
        from api.ai_layers.tools.list_attachments import _list_attachments_impl

        result = _list_attachments_impl(
            kind="document",
            user_id=self.user.id,
            conversation_id=str(self.conv_a.id),
            organization_id=self.org.id,
        )
        ids = {item.attachment_id for item in result.attachments}
        self.assertEqual(ids, {str(self.doc_b.id)})
        self.assertEqual(result.attachments[0].kind, "document")

    def test_query_filters_document_filenames_case_insensitively(self):
        from api.ai_layers.tools.list_attachments import _list_attachments_impl

        result = _list_attachments_impl(
            kind="document",
            query="REPORT",
            user_id=self.user.id,
            conversation_id=str(self.conv_a.id),
            organization_id=self.org.id,
        )

        self.assertEqual(
            [item.attachment_id for item in result.attachments],
            [str(self.doc_b.id)],
        )
        self.assertEqual(result.total, 1)
        self.assertIsNone(result.next_offset)

    def test_offset_retrieves_next_attachment_page(self):
        from django.core.files.base import ContentFile

        from api.ai_layers.tools.list_attachments import _list_attachments_impl
        from api.messaging.models import MessageAttachment

        for index in range(51):
            MessageAttachment.objects.create(
                conversation=self.conv_a,
                user=self.user,
                kind="file",
                file=ContentFile(
                    b"%PDF-1.4",
                    name=f"pagination-document-{index}.pdf",
                ),
                content_type="application/pdf",
            )

        first_page = _list_attachments_impl(
            kind="document",
            query="pagination-document",
            user_id=self.user.id,
            conversation_id=str(self.conv_a.id),
            organization_id=self.org.id,
        )
        second_page = _list_attachments_impl(
            kind="document",
            query="pagination-document",
            offset=first_page.next_offset,
            user_id=self.user.id,
            conversation_id=str(self.conv_a.id),
            organization_id=self.org.id,
        )

        self.assertEqual(first_page.total, 51)
        self.assertEqual(len(first_page.attachments), 50)
        self.assertEqual(first_page.next_offset, 50)
        self.assertEqual(len(second_page.attachments), 1)
        self.assertIsNone(second_page.next_offset)
        self.assertFalse(
            {
                item.attachment_id for item in first_page.attachments
            }
            & {item.attachment_id for item in second_page.attachments}
        )

    def test_from_date_filters_older_rows(self):
        from datetime import timedelta

        from api.ai_layers.tools.list_attachments import _list_attachments_impl
        from api.messaging.models import MessageAttachment

        old_at = timezone.now() - timedelta(days=10)
        MessageAttachment.objects.filter(pk=self.image_a.id).update(created_at=old_at)

        result = _list_attachments_impl(
            kind="image",
            from_date=(timezone.now() - timedelta(days=1)).date().isoformat(),
            user_id=self.user.id,
            conversation_id=str(self.conv_a.id),
            organization_id=self.org.id,
        )
        ids = {item.attachment_id for item in result.attachments}
        self.assertNotIn(str(self.image_a.id), ids)
        self.assertIn(str(self.image_b.id), ids)

    def test_anonymous_falls_back_to_current_conversation(self):
        from api.ai_layers.tools.list_attachments import _list_attachments_impl

        result = _list_attachments_impl(
            kind="image",
            user_id=None,
            conversation_id=str(self.conv_a.id),
        )
        ids = {item.attachment_id for item in result.attachments}
        self.assertEqual(ids, {str(self.image_a.id)})

    def test_read_attachment_allows_same_user_other_conversation(self):
        from api.ai_layers.tools.read_attachment import (
            ReadAttachmentResult,
            _read_attachment_impl,
        )

        with patch(
            "api.ai_layers.tools.read_attachment._process_image",
            return_value=ReadAttachmentResult(answer="ok"),
        ) as mock_process:
            result = _read_attachment_impl(
                attachment_id=str(self.image_b.id),
                question="what is this?",
                conversation_id=str(self.conv_a.id),
                user_id=self.user.id,
                organization_id=self.org.id,
            )
        self.assertEqual(result.answer, "ok")
        mock_process.assert_called_once()

    def test_read_attachment_rejects_other_user(self):
        from api.ai_layers.tools.read_attachment import _read_attachment_impl

        with self.assertRaises(ValueError) as ctx:
            _read_attachment_impl(
                attachment_id=str(self.other_image.id),
                question="what is this?",
                conversation_id=str(self.conv_a.id),
                user_id=self.user.id,
                organization_id=self.org.id,
            )
        self.assertIn("not accessible", str(ctx.exception))

    def test_send_email_allows_same_user_other_conversation(self):
        from api.ai_layers.tools.send_email import _load_email_attachment

        loaded = _load_email_attachment(
            str(self.doc_b.id),
            conversation_id=str(self.conv_a.id),
            user_id=self.user.id,
            organization_id=self.org.id,
        )
        self.assertTrue(loaded["filename"].endswith(".pdf"))
        self.assertTrue(loaded["content"])

    def test_send_email_rejects_other_user_attachment(self):
        from api.ai_layers.tools.send_email import _load_email_attachment

        with self.assertRaises(ValueError) as ctx:
            _load_email_attachment(
                str(self.other_image.id),
                conversation_id=str(self.conv_a.id),
                user_id=self.user.id,
                organization_id=self.org.id,
            )
        self.assertIn("not accessible", str(ctx.exception))

    def test_get_tool_requires_kind(self):
        from api.ai_layers.tools.list_attachments import ListAttachmentsParams

        with self.assertRaises(Exception):
            ListAttachmentsParams()
        params = ListAttachmentsParams(kind="audio")
        self.assertEqual(params.kind, "audio")
        self.assertIsNone(params.from_date)
