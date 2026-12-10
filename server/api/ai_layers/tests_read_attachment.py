import io
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase


class _File:
    def __init__(self, data: bytes, name: str):
        self._data = data
        self.name = name

    def open(self, mode="rb"):
        return io.BytesIO(self._data)


def _attachment(content_type: str, name: str, data: bytes = b"\x00\x00binary"):
    return SimpleNamespace(
        id="95801e9e-a512-423c-9608-3e055305d0da",
        content_type=content_type,
        metadata={"name": name},
        file=_File(data, name),
        kind="file",
    )


class ReadAttachmentFileRejectionTests(SimpleTestCase):
    def test_short_video_samples_every_two_seconds(self):
        from api.ai_layers.tools.read_attachment import _sample_times

        times, interval = _sample_times(10)
        self.assertEqual(interval, 2.0)
        self.assertEqual(times, [0.0, 2.0, 4.0, 6.0, 8.0])

    def test_long_video_spreads_frames_across_the_whole_file(self):
        from api.ai_layers.tools.read_attachment import _MAX_VIDEO_FRAMES, _sample_times

        times, interval = _sample_times(120)
        self.assertEqual(len(times), _MAX_VIDEO_FRAMES)
        self.assertGreater(interval, 2.0)
        self.assertEqual(times[0], 0.0)
        self.assertGreater(times[-1], 100)
    def _model_reply(self):
        from types import SimpleNamespace

        return SimpleNamespace(output_text="The speaker says hello.")

    def test_audio_is_transcribed_and_sent_as_text(self):
        from api.ai_layers.tools.read_attachment import _process_audio

        att = _attachment("audio/mpeg", "voice.mp3", data=b"ID3fake")
        with patch(
            "api.ai_layers.tools.read_attachment._transcribe_file",
            return_value="hello from the recording",
        ) as transcribe:
            with patch(
                "api.ai_layers.tools.read_attachment.responses_create",
                return_value=self._model_reply(),
            ) as create:
                result = _process_audio(att, "what was said?")
        transcribe.assert_called_once()
        self.assertFalse(transcribe.call_args.kwargs["video"])
        content = create.call_args.kwargs["input"][0]["content"]
        self.assertEqual(content[0]["type"], "input_text")
        self.assertIn("hello from the recording", content[0]["text"])
        self.assertNotIn("file_data", str(content))
        self.assertIn("hello", result.answer)
        self.assertIn("voice.mp3", result.message)

    def test_video_is_transcribed_and_sends_frames(self):
        from api.ai_layers.tools.read_attachment import _process_video

        att = _attachment("video/mp4", "clip.mp4")
        with patch(
            "api.ai_layers.tools.read_attachment._transcribe_file",
            return_value="a person explains the form",
        ) as transcribe:
            with patch(
                "api.ai_layers.tools.read_attachment._video_frames",
                return_value=([(0.0, b"jpeg-0"), (2.0, b"jpeg-2")], 2.0),
            ):
                with patch(
                    "api.ai_layers.tools.read_attachment.responses_create",
                    return_value=self._model_reply(),
                ) as create:
                    result = _process_video(att, "what happens in the video?")
        self.assertTrue(transcribe.call_args.kwargs["video"])
        content = create.call_args.kwargs["input"][0]["content"]
        types = [part["type"] for part in content]
        self.assertEqual(types, ["input_text", "input_text", "input_image", "input_text", "input_image"])
        self.assertIn("a person explains the form", content[0]["text"])
        self.assertIn("Frame at 0.0 seconds.", content[1]["text"])
        self.assertIn("Frame at 2.0 seconds.", content[3]["text"])
        self.assertTrue(content[2]["image_url"].startswith("data:image/jpeg;base64,"))
        self.assertIn(result.message, f"Transcribed and analyzed {att.metadata['name']}")

    def test_empty_audio_does_not_call_the_model(self):
        from api.ai_layers.tools.read_attachment import _process_audio

        att = _attachment("audio/wav", "silence.wav", data=b"RIFFfake")
        with patch("api.ai_layers.tools.read_attachment._transcribe_file", return_value=""):
            with patch("api.ai_layers.tools.read_attachment.responses_create") as create:
                result = _process_audio(att, "what was said?")
        create.assert_not_called()
        self.assertEqual(result.message, "No speech detected")

    def test_video_still_sends_frames_when_transcription_fails(self):
        from api.ai_layers.tools.read_attachment import _process_video

        att = _attachment("video/mp4", "clip.mp4")
        with patch(
            "api.ai_layers.tools.read_attachment._transcribe_file",
            side_effect=ValueError("whisper down"),
        ):
            with patch(
                "api.ai_layers.tools.read_attachment._video_frames",
                return_value=([(0.0, b"jpeg-0")], 2.0),
            ):
                with patch(
                    "api.ai_layers.tools.read_attachment.responses_create",
                    return_value=self._model_reply(),
                ) as create:
                    with self.assertLogs("api.ai_layers.tools.read_attachment", level="WARNING"):
                        _process_video(att, "what is on screen?")
        content = create.call_args.kwargs["input"][0]["content"]
        self.assertIn("whisper down", content[0]["text"])
        self.assertIn("input_image", [part["type"] for part in content])

    def test_model_rejection_returns_file_details(self):
        from api.ai_layers.tools.read_attachment import _process_document

        att = _attachment("application/pdf", "notes.pdf", data=b"%PDF-1.4 fake")
        error = Exception(
            "Invalid file data: unsupported MIME type 'application/pdf'."
        )
        with patch(
            "api.ai_layers.tools.read_attachment.responses_create",
            side_effect=error,
        ):
            with self.assertLogs("api.ai_layers.tools.read_attachment", level="WARNING") as logs:
                result = _process_document(att, "summarize")
        self.assertEqual(result.message, "Unsupported file type")
        joined = "\n".join(logs.output)
        self.assertIn(str(att.id), joined)
        self.assertIn("filename=notes.pdf", joined)
        self.assertIn("extension=pdf", joined)
        self.assertIn("content_type=application/pdf", joined)
        self.assertIn("sent_mime=application/pdf", joined)

    def test_other_model_errors_still_raise(self):
        from api.ai_layers.tools.read_attachment import _process_document

        att = _attachment("application/pdf", "notes.pdf", data=b"%PDF-1.4 fake")
        with patch(
            "api.ai_layers.tools.read_attachment.responses_create",
            side_effect=RuntimeError("connection reset"),
        ):
            with self.assertLogs("api.ai_layers.tools.read_attachment", level="ERROR"):
                with self.assertRaises(ValueError):
                    _process_document(att, "summarize")
