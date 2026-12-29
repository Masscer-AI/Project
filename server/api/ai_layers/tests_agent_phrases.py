import json
import shutil
import tempfile
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings

from api.ai_layers.agent_phrases import refresh_agent_phrases
from api.ai_layers.models import Agent, AgentPhrase
from api.ai_layers.tests_agent_description import _seed_llm
from api.authenticate.models import Token
from api.preferences.notification_settings import normalize_notification_settings
from api.voices.models import Voice, VoiceProvider, VoiceScope

QUEUE = "api.ai_layers.tasks.refresh_agent_phrases_task.delay"
SPEECH = "api.ai_layers.agent_phrases.synthesize_speech_bytes"
MEDIA_ROOT = tempfile.mkdtemp()
FIELDS = ["es_start", "es_finish", "es_fail", "en_start", "en_finish", "en_fail"]


def _completion(tag):
    completion = MagicMock()
    completion.usage.input_tokens = 40
    completion.usage.output_tokens = 25
    completion.output_text = json.dumps(
        {field: [f"{tag} {field} {number}" for number in range(3)] for field in FIELDS}
    )
    return completion


@override_settings(
    MEDIA_ROOT=MEDIA_ROOT,
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        },
    },
)
class AgentPhraseTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.llm = _seed_llm()
        self.user = User.objects.create_user(username="phrase-owner", password="x")
        self.coral, self.sage = [
            Voice.objects.create(
                name=name,
                slug=f"{name}-phrases",
                provider=VoiceProvider.OPENAI,
                provider_voice_id=f"{name}-phrases",
                scope=VoiceScope.SYSTEM,
            )
            for name in ("coral", "sage")
        ]
        self.agent = Agent.objects.create(
            name="Tax Helper",
            slug="tax-helper-phrases",
            salute="hi",
            act_as="You help with taxes.",
            description="Helps with taxes.",
            user=self.user,
            llm=self.llm,
            model_slug=self.llm.slug,
            default_voice=self.coral,
        )
        self.headers = self._headers(self.user)
        self.url = f"/v1/ai_layers/agents/{self.agent.slug}/phrases/"
        write = patch("api.ai_layers.agent_phrases.responses_create")
        speak = patch(SPEECH, return_value=(b"mp3", "tts"))
        bill = patch("api.ai_layers.agent_phrases.register_llm_interaction")
        self.write, self.speak, self.bill = write.start(), speak.start(), bill.start()
        self.write.return_value = _completion("first")
        for mocked in (write, speak, bill):
            self.addCleanup(mocked.stop)
        self.addCleanup(cache.delete, f"agent_phrases_generating_{self.agent.id}")

    def _headers(self, user):
        return {"HTTP_AUTHORIZATION": f"Token {Token.objects.create(user=user).key}"}

    def _refresh(self, **options):
        with self.captureOnCommitCallbacks(execute=True):
            refresh_agent_phrases(self.agent.id, self.user.id, **options)

    def _save(self, **changes):
        return self.client.put(
            f"/v1/ai_layers/agents/{self.agent.slug}/",
            {"llm": {"slug": self.llm.slug}, **changes},
            content_type="application/json",
            **self.headers,
        )

    def _edit(self, phrase, text, headers=None):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.put(
                f"{self.url}{phrase.id}/",
                {"text": text},
                content_type="application/json",
                **(headers or self.headers),
            )

    def _set_voice(self, voice):
        self.agent.default_voice = voice
        self.agent.save(update_fields=["default_voice"])

    def test_writes_and_records_three_phrases_for_each_moment_and_language(self):
        self._refresh()
        phrases = AgentPhrase.objects.filter(agent=self.agent)
        self.assertEqual(phrases.count(), 18)
        self.assertEqual(phrases.filter(language="es", moment="start").count(), 3)
        self.assertTrue(all(p.audio and p.voice == self.coral for p in phrases))
        self.bill.assert_called_once_with(
            self.user.id, 40, 25, "gpt-5.6-luna", organization_id=None
        )

    def test_nothing_is_generated_again_when_nothing_changed(self):
        self._refresh()
        self.speak.reset_mock()
        self._refresh()
        self.assertEqual(self.write.call_count, 1)
        self.speak.assert_not_called()

    def test_a_new_voice_keeps_the_texts_and_replaces_the_audio(self):
        self._refresh()
        before = {p.id: (p.text, p.audio.name) for p in self.agent.phrases.all()}
        storage = self.agent.phrases.first().audio.storage
        self._set_voice(self.sage)
        self._refresh()
        self.assertEqual(self.write.call_count, 1)
        for phrase in self.agent.phrases.all():
            text, old_audio = before[phrase.id]
            self.assertEqual(phrase.text, text)
            self.assertEqual(phrase.voice, self.sage)
            self.assertNotEqual(phrase.audio.name, old_audio)
            self.assertFalse(storage.exists(old_audio))

    def test_a_new_prompt_rewrites_everything_except_edited_phrases(self):
        self._refresh()
        edited = self.agent.phrases.first()
        self.assertEqual(self._edit(edited, "Voy con ello").status_code, 200)
        old_audio = self.agent.phrases.last().audio.name
        storage = edited.audio.storage
        self.agent.act_as = "You review contracts."
        self.agent.save(update_fields=["act_as"])
        self.write.return_value = _completion("second")
        self._refresh()
        self.assertEqual(self.agent.phrases.count(), 18)
        self.assertEqual(self.agent.phrases.filter(text__startswith="second").count(), 17)
        self.assertEqual(self.agent.phrases.get(is_custom=True).text, "Voy con ello")
        self.assertFalse(storage.exists(old_audio))

    def test_rewrite_asks_for_new_texts_with_the_same_prompt(self):
        self._refresh()
        self.write.return_value = _completion("second")
        self._refresh(rewrite=True)
        self.assertEqual(self.agent.phrases.filter(text__startswith="second").count(), 18)

    def test_a_failed_recording_is_retried_without_writing_again(self):
        self.speak.side_effect = RuntimeError("provider down")
        self._refresh()
        self.assertEqual(self.agent.phrases.filter(audio="").count(), 18)
        self.speak.side_effect = None
        self._refresh()
        self.assertEqual(self.agent.phrases.filter(audio="").count(), 0)
        self.assertEqual(self.write.call_count, 1)

    def test_a_result_for_an_older_voice_is_thrown_away(self):
        def change_voice(*_, **__):
            Agent.objects.filter(id=self.agent.id).update(default_voice=self.sage)
            return _completion("first")

        self.write.side_effect = change_voice
        self._refresh()
        self.assertEqual(self.agent.phrases.count(), 0)

    def test_an_agent_without_a_voice_gets_no_phrases(self):
        self._set_voice(None)
        self._refresh()
        self.write.assert_not_called()

    @patch(QUEUE)
    def test_saving_queues_only_when_something_is_outdated(self, queue):
        self.assertEqual(self._save(name="Renamed").status_code, 200)
        queue.assert_called_once_with(self.agent.id, self.user.id, False)
        self._refresh()
        queue.reset_mock()
        self._save(name="Renamed again")
        queue.assert_not_called()
        self._save(default_voice_id=str(self.sage.id))
        queue.assert_called_once()

    @patch(QUEUE)
    def test_saving_without_a_voice_queues_nothing(self, queue):
        self._save(default_voice_id=None)
        queue.assert_not_called()

    def test_audio_in_another_voice_is_not_offered(self):
        self._refresh()
        body = self.client.get(self.url, **self.headers).json()
        self.assertTrue(all(phrase["audio_url"] for phrase in body["phrases"]))
        self._set_voice(self.sage)
        body = self.client.get(self.url, **self.headers).json()
        self.assertFalse(any(phrase["audio_url"] for phrase in body["phrases"]))
        self._set_voice(None)
        self.assertFalse(self.client.get(self.url, **self.headers).json()["has_voice"])

    @patch(QUEUE)
    def test_regenerating_twice_queues_once(self, queue):
        for _ in range(2):
            response = self.client.post(self.url, **self.headers)
            self.assertEqual(response.status_code, 202)
            self.assertTrue(response.json()["generating"])
        queue.assert_called_once_with(self.agent.id, self.user.id, True)

    def test_invalid_edits_are_refused(self):
        self._refresh()
        phrase = self.agent.phrases.first()
        for text in ("", "   ", "x" * 161, 5, None):
            self.assertEqual(self._edit(phrase, text).status_code, 400)
        self.speak.side_effect = RuntimeError("provider down")
        self.assertEqual(self._edit(phrase, "Voy con ello").status_code, 502)
        phrase.refresh_from_db()
        self.assertFalse(phrase.is_custom)

    def test_other_people_cannot_read_or_change_them(self):
        self._refresh()
        stranger = self._headers(User.objects.create_user("phrase-stranger"))
        phrase = self.agent.phrases.first()
        self.assertEqual(self.client.get(self.url, **stranger).status_code, 404)
        self.assertEqual(self.client.post(self.url, **stranger).status_code, 404)
        self.assertEqual(self._edit(phrase, "Hola", stranger).status_code, 404)

    def test_older_notification_settings_get_the_voice_defaults(self):
        settings = normalize_notification_settings({"volume": 0.3})
        self.assertTrue(settings["agent_voice"])
        self.assertEqual(settings["agent_voice_volume"], 0.8)
