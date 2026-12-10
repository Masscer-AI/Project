"""
Tool for reading message attachments by ID and answering questions about them.

Supports images, Word text, other documents, audio transcripts, and video
transcripts with one frame about every two seconds.
"""

from __future__ import annotations

import base64
import logging
import os
import shutil
import tempfile
from io import BytesIO
from typing import TYPE_CHECKING

from openai import OpenAI
from pydantic import BaseModel, Field

from api.privacy.gate import responses_create

from api.messaging.models import attachment_display_name

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

_AUDIO_EXTENSIONS = frozenset({
    "mp3",
    "wav",
    "ogg",
    "oga",
    "m4a",
    "aac",
    "flac",
    "opus",
    "wma",
    "mpga",
})
_VIDEO_EXTENSIONS = frozenset({
    "mp4",
    "m4v",
    "mov",
    "webm",
    "mkv",
    "avi",
    "mpeg",
    "mpg",
})
_MEDIA_EXTENSIONS = _AUDIO_EXTENSIONS | _VIDEO_EXTENSIONS
_FRAME_INTERVAL_SECONDS = 2.0
_MAX_VIDEO_FRAMES = 30
_WHISPER_MAX_BYTES = 25 * 1024 * 1024


def _file_extension(filename: str) -> str:
    name = (filename or "").rsplit("/", 1)[-1]
    if "." not in name:
        return ""
    return name.rsplit(".", 1)[-1].lower()[:32]


def _model_can_read_file(mime: str, filename: str) -> bool:
    mime_l = (mime or "").split(";")[0].strip().lower()
    if mime_l.startswith("video/") or mime_l.startswith("audio/"):
        return False
    return _file_extension(filename) not in _MEDIA_EXTENSIONS


def _is_unsupported_file_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return "unsupported mime type" in text or "invalid file data" in text


def _unsupported_file_result(filename: str, mime: str) -> ReadAttachmentResult:
    extension = _file_extension(filename) or "none"
    return ReadAttachmentResult(
        answer=(
            f"This file cannot be read. Name: {filename}. "
            f"Extension: {extension}. Format: {mime}. "
            "Video and audio files are not supported."
        ),
        message="Unsupported file type",
    )


def _mime_value(mime: str) -> str:
    return (mime or "").split(";")[0].strip().lower()


def _is_audio(mime: str, filename: str) -> bool:
    mime_l = _mime_value(mime)
    if mime_l.startswith("audio/"):
        return True
    if mime_l.startswith("video/") or mime_l.startswith("image/"):
        return False
    return _file_extension(filename) in _AUDIO_EXTENSIONS


def _is_video(mime: str, filename: str) -> bool:
    mime_l = _mime_value(mime)
    if mime_l.startswith("video/"):
        return True
    if mime_l.startswith("audio/") or mime_l.startswith("image/"):
        return False
    return _file_extension(filename) in _VIDEO_EXTENSIONS


def _log_attachment_file(level: int, message: str, att, filename: str, mime: str, size_bytes: int, error: str = "") -> None:
    logger.log(
        level,
        "%s attachment_id=%s filename=%s extension=%s content_type=%s sent_mime=%s size_bytes=%s error=%s",
        message,
        att.id,
        filename,
        _file_extension(filename) or "-",
        getattr(att, "content_type", None) or "-",
        mime or "-",
        size_bytes,
        (error or "-")[:500],
    )


def _spill_attachment(att, filename: str) -> str:
    if not att.file:
        raise ValueError(f"File content not available for attachment {att.id}")
    suffix = "." + (_file_extension(filename) or "bin")
    fd, path = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    try:
        with att.file.open("rb") as src, open(path, "wb") as dst:
            shutil.copyfileobj(src, dst)
    except Exception:
        if os.path.exists(path):
            os.remove(path)
        raise
    return path


def _write_wav(path: str, *, video: bool) -> str:
    wav_path = f"{path}.wav"
    if video:
        from moviepy import VideoFileClip

        clip = VideoFileClip(path)
        try:
            if clip.audio is None:
                raise ValueError("Video has no audio track")
            clip.audio.write_audiofile(wav_path, logger=None)
        finally:
            clip.close()
    else:
        from moviepy import AudioFileClip

        clip = AudioFileClip(path)
        try:
            clip.write_audiofile(wav_path, logger=None)
        finally:
            clip.close()
    return wav_path


def _transcribe_file(path: str, *, video: bool) -> str:
    from api.utils.transcription import SUPPORTED_AUDIO_FORMATS, transcription_service

    size = os.path.getsize(path)
    if size > _WHISPER_MAX_BYTES:
        raise ValueError(f"File is {size} bytes, over the 25MB transcription limit")
    wav_path = None
    try:
        target = path
        if _file_extension(path) not in SUPPORTED_AUDIO_FORMATS:
            wav_path = _write_wav(path, video=video)
            target = wav_path
            if os.path.getsize(target) > _WHISPER_MAX_BYTES:
                raise ValueError("Extracted audio is over the 25MB transcription limit")
        text = transcription_service.transcribe_to_text(target, delete_after=False)
        return (text or "").strip()
    finally:
        if wav_path and os.path.exists(wav_path):
            os.remove(wav_path)


def _sample_times(duration: float) -> tuple[list[float], float]:
    if duration <= 0:
        return [0.0], _FRAME_INTERVAL_SECONDS
    interval = _FRAME_INTERVAL_SECONDS
    times = []
    cursor = 0.0
    while cursor < duration and len(times) < _MAX_VIDEO_FRAMES:
        times.append(cursor)
        cursor += interval
    if times and times[-1] + interval < duration - 0.05 and len(times) == _MAX_VIDEO_FRAMES:
        interval = duration / _MAX_VIDEO_FRAMES
        last = max(duration - 0.05, 0)
        times = [min(index * interval, last) for index in range(_MAX_VIDEO_FRAMES)]
    return times or [0.0], interval


def _video_frames(path: str) -> tuple[list[tuple[float, bytes]], float]:
    from moviepy import VideoFileClip
    from PIL import Image

    clip = VideoFileClip(path)
    try:
        duration = float(clip.duration or 0)
        times, interval = _sample_times(duration)
        frames: list[tuple[float, bytes]] = []
        for timestamp in times:
            sample_at = min(timestamp, max(duration - 0.05, 0)) if duration else 0
            try:
                array = clip.get_frame(sample_at)
            except Exception:
                logger.warning(
                    "read_attachment skipped a video frame at %.2fs path=%s",
                    timestamp,
                    os.path.basename(path),
                )
                continue
            image = Image.fromarray(array).convert("RGB")
            image.thumbnail((768, 768))
            buffer = BytesIO()
            image.save(buffer, format="JPEG", quality=75)
            frames.append((timestamp, buffer.getvalue()))
        return frames, interval
    finally:
        clip.close()


def _ask(content: list, instructions: str) -> str:
    client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
    response = responses_create(
        client,
        model="gpt-4o",
        instructions=instructions,
        input=[{"role": "user", "content": content}],
    )
    return _extract_output_text(response) or "Could not extract a response from the model."


def _process_audio(att, question: str) -> ReadAttachmentResult:
    filename = attachment_display_name(att, f"file_{att.id}")
    mime = att.content_type or "application/octet-stream"
    path = _spill_attachment(att, filename)
    try:
        size = os.path.getsize(path)
        try:
            transcript = _transcribe_file(path, video=False)
        except Exception as exc:
            _log_attachment_file(
                logging.ERROR,
                "read_attachment audio transcription failed",
                att,
                filename,
                mime,
                size,
                error=str(exc),
            )
            raise ValueError(f"Failed to transcribe audio: {exc}") from exc
        logger.info(
            "read_attachment transcribed audio attachment_id=%s filename=%s extension=%s content_type=%s size_bytes=%s transcript_chars=%s",
            att.id,
            filename,
            _file_extension(filename) or "-",
            mime,
            size,
            len(transcript),
        )
        if not transcript:
            return ReadAttachmentResult(
                answer=f"No speech was detected in {filename}.",
                message="No speech detected",
            )
        try:
            answer = _ask(
                [{
                    "type": "input_text",
                    "text": (
                        f"{question}\n\n<TRANSCRIPT filename=\"{filename}\">\n"
                        f"{transcript[:120000]}\n</TRANSCRIPT>"
                    ),
                }],
                "Answer the user's question using the audio transcript. If the transcript does not contain the answer, say so.",
            )
        except Exception as exc:
            _log_attachment_file(
                logging.ERROR,
                "read_attachment audio analysis failed",
                att,
                filename,
                mime,
                size,
                error=str(exc),
            )
            raise ValueError(f"Failed to analyze audio: {exc}") from exc
        return ReadAttachmentResult(answer=answer, message=f"Transcribed and analyzed {filename}")
    finally:
        if os.path.exists(path):
            os.remove(path)


def _process_video(att, question: str) -> ReadAttachmentResult:
    filename = attachment_display_name(att, f"file_{att.id}")
    mime = att.content_type or "application/octet-stream"
    path = _spill_attachment(att, filename)
    try:
        size = os.path.getsize(path)
        transcript = ""
        transcript_error = ""
        try:
            transcript = _transcribe_file(path, video=True)
        except Exception as exc:
            transcript_error = str(exc)
            _log_attachment_file(
                logging.WARNING,
                "read_attachment video transcription failed",
                att,
                filename,
                mime,
                size,
                error=transcript_error,
            )
        frames: list[tuple[float, bytes]] = []
        interval = _FRAME_INTERVAL_SECONDS
        frame_error = ""
        try:
            frames, interval = _video_frames(path)
        except Exception as exc:
            frame_error = str(exc)
            _log_attachment_file(
                logging.WARNING,
                "read_attachment video frames failed",
                att,
                filename,
                mime,
                size,
                error=frame_error,
            )
        logger.info(
            "read_attachment prepared video attachment_id=%s filename=%s extension=%s content_type=%s size_bytes=%s transcript_chars=%s frames=%s frame_interval_seconds=%s",
            att.id,
            filename,
            _file_extension(filename) or "-",
            mime,
            size,
            len(transcript),
            len(frames),
            round(interval, 2),
        )
        if not transcript and not frames:
            raise ValueError(
                f"Failed to read video {filename}. transcription={transcript_error or '-'}; frames={frame_error or '-'}"
            )
        notes = []
        if transcript_error:
            notes.append(f"Transcript unavailable: {transcript_error}")
        if frame_error:
            notes.append(f"Frames unavailable: {frame_error}")
        note = "\n".join(notes)
        text = (
            f"{question}\n\n"
            f"<TRANSCRIPT filename=\"{filename}\">\n{transcript[:120000] or '(no speech detected)'}\n</TRANSCRIPT>\n\n"
            f"Frames are JPEGs in time order, about one every {interval:.1f} seconds."
        )
        if note:
            text = f"{text}\n\n{note}"
        content: list = [{"type": "input_text", "text": text}]
        for timestamp, jpeg in frames:
            encoded = base64.b64encode(jpeg).decode("ascii")
            content.append({
                "type": "input_text",
                "text": f"Frame at {timestamp:.1f} seconds.",
            })
            content.append({
                "type": "input_image",
                "image_url": f"data:image/jpeg;base64,{encoded}",
            })
        try:
            answer = _ask(
                content,
                "Answer the user's question using the video transcript and the frames. Frames are in time order. If the answer is not in the transcript or the frames, say so.",
            )
        except Exception as exc:
            _log_attachment_file(
                logging.ERROR,
                "read_attachment video analysis failed",
                att,
                filename,
                mime,
                size,
                error=str(exc),
            )
            raise ValueError(f"Failed to analyze video: {exc}") from exc
        return ReadAttachmentResult(answer=answer, message=f"Transcribed and analyzed {filename}")
    finally:
        if os.path.exists(path):
            os.remove(path)


class ReadAttachmentParams(BaseModel):
    """Parameters for the read_attachment tool."""

    attachment_id: str = Field(
        description=(
            "The UUID of the attachment to read. Use an ID from list_attachments "
            "or from the current message."
        )
    )
    question: str = Field(
        description="A specific question about the document or image content. Be precise."
    )

class DocumentAnswer(BaseModel):
    """Schema for document answer from OpenAI."""

    answer: str

class ReadAttachmentResult(BaseModel):
    """Result returned by read_attachment."""

    answer: str = Field(description="The answer to the question based on the attachment content")
    message: str = Field(
        default="Successfully analyzed attachment",
        description="Status message",
    )

def _read_attachment_impl(
    attachment_id: str,
    question: str,
    conversation_id: str,
    user_id: int | None,
    organization_id: int | None = None,
    include_compliance_evidence: bool = False,
) -> ReadAttachmentResult:
    """
    Read an attachment and answer a question about it.

    Validates that the attachment is in the current conversation, or belongs
    to the same user (cross-conversation).
    For images: uses vision API. Word is extracted to text. Other documents use input_file.
    """
    from api.ai_layers.tools.attachment_access import user_can_access_attachment
    from api.messaging.models import MessageAttachment

    try:
        att = MessageAttachment.objects.get(id=attachment_id)
    except MessageAttachment.DoesNotExist:
        raise ValueError(f"Attachment {attachment_id} not found")

    if not user_can_access_attachment(
        att,
        user_id=user_id,
        conversation_id=conversation_id,
        organization_id=organization_id,
        include_compliance_evidence=include_compliance_evidence,
    ):
        raise ValueError(f"Attachment {attachment_id} is not accessible")

    kind = getattr(att, "kind", None) or "file"
    if kind == "rag_document":
        return _process_rag_document(att, question)
    if kind == "website":
        return _process_website(att, question)

    filename = attachment_display_name(att, f"file_{att.id}")
    mime = att.content_type or ""
    if _is_audio(mime, filename):
        return _process_audio(att, question)
    if _is_video(mime, filename):
        return _process_video(att, question)
    if mime.startswith("image/"):
        return _process_image(att, question)
    return _process_document(att, question)

def _process_image(att, question: str) -> ReadAttachmentResult:
    """Process image via vision API."""
    import os

    client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))

    if not att.file:
        raise ValueError(f"File content not available for attachment {att.id}")

    with att.file.open("rb") as f:
        raw = f.read()
    b64 = base64.b64encode(raw).decode("ascii")
    mime = att.content_type or "image/png"
    data_url = f"data:{mime};base64,{b64}"

    content = [
        {"type": "input_text", "text": question},
        {"type": "input_image", "image_url": data_url},
    ]

    try:
        response = responses_create(client, 
            model="gpt-4o",
            instructions="Answer the user's question about the image. Be concise and accurate. Extract specific information when requested. If the information is not visible, say so clearly.",
            input=[{"role": "user", "content": content}],
        )
        answer_text = _extract_output_text(response)
        if not answer_text:
            answer_text = "Could not extract a response from the model."
        return ReadAttachmentResult(
            answer=answer_text,
            message=f"Successfully analyzed image",
        )
    except Exception as e:
        logger.exception("Error analyzing image %s", att.id)
        raise ValueError(f"Failed to analyze image: {str(e)}")

def _process_document(att, question: str) -> ReadAttachmentResult:
    """Answer from extracted text, or from the file when the text cannot be read."""
    import os

    client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))

    if not att.file:
        raise ValueError(f"File content not available for attachment {att.id}")

    with att.file.open("rb") as f:
        raw = f.read()
    mime = att.content_type or "application/octet-stream"
    filename = attachment_display_name(att, f"file_{att.id}")

    spreadsheet_text = _extract_spreadsheet_text_for_model(raw, filename, mime)
    text_body = _extract_text_file_for_model(raw, filename, mime)
    is_xml = mime in {"application/xml", "text/xml"} or filename.lower().endswith(".xml")
    if text_body is not None and not is_xml:
        content = [
            {
                "type": "input_text",
                "text": (
                    f"{question}\n\n<TEXT filename=\"{filename}\">\n"
                    f"{text_body[:120000]}\n</TEXT>"
                ),
            }
        ]
    elif is_xml:
        xml_text = raw.decode("utf-8", errors="replace")
        content = [
            {
                "type": "input_text",
                "text": (
                    f"{question}\n\n<XML filename=\"{filename}\">\n"
                    f"{xml_text[:120000]}\n</XML>"
                ),
            }
        ]
    elif spreadsheet_text:
        content = [
            {
                "type": "input_text",
                "text": (
                    f"{question}\n\n<SPREADSHEET filename=\"{filename}\">\n"
                    f"{spreadsheet_text}\n</SPREADSHEET>"
                ),
            }
        ]
    elif (docx_text := _extract_docx_text_for_model(raw, filename, mime)):
        content = [
            {
                "type": "input_text",
                "text": (
                    f"{question}\n\n<DOCX filename=\"{filename}\">\n"
                    f"{docx_text[:120000]}\n</DOCX>"
                ),
            }
        ]
    else:
        if not _model_can_read_file(mime, filename):
            _log_attachment_file(
                logging.WARNING,
                "read_attachment skipped unsupported file",
                att,
                filename,
                mime,
                len(raw),
            )
            return _unsupported_file_result(filename, mime)
        b64 = base64.b64encode(raw).decode("ascii")
        content = [
            {"type": "input_text", "text": question},
            {
                "type": "input_file",
                "filename": filename,
                "file_data": f"data:{mime};base64,{b64}",
            },
        ]

    try:
        response = responses_create(client, 
            model="gpt-4o",
            instructions="Answer the user's question about the document. Be concise and accurate. Extract specific information when requested. If the information is not in the document, state that clearly.",
            input=[{"role": "user", "content": content}],
        )
        answer_text = _extract_output_text(response)
        if not answer_text:
            answer_text = "Could not extract a response from the model."
        return ReadAttachmentResult(
            answer=answer_text,
            message=f"Successfully analyzed {filename}",
        )
    except Exception as e:
        if _is_unsupported_file_error(e):
            _log_attachment_file(
                logging.WARNING,
                "read_attachment model rejected file",
                att,
                filename,
                mime,
                len(raw),
                error=str(e),
            )
            return _unsupported_file_result(filename, mime)
        logger.exception(
            "read_attachment failed to analyze document attachment_id=%s filename=%s extension=%s content_type=%s sent_mime=%s size_bytes=%s",
            att.id,
            filename,
            _file_extension(filename) or "-",
            getattr(att, "content_type", None) or "-",
            mime or "-",
            len(raw),
        )
        raise ValueError(f"Failed to analyze document: {str(e)}")


_TEXT_FILE_EXTENSIONS = {
    "csv",
    "tsv",
    "json",
    "jsonl",
    "ndjson",
    "md",
    "markdown",
    "txt",
    "text",
    "log",
    "yml",
    "yaml",
    "html",
    "htm",
    "css",
    "js",
    "jsx",
    "mjs",
    "cjs",
    "ts",
    "tsx",
    "py",
    "sql",
    "ini",
    "cfg",
    "conf",
    "toml",
    "env",
    "rst",
    "tex",
    "sh",
    "bash",
    "bat",
    "ps1",
    "svg",
    "graphql",
    "gql",
}


def _extract_docx_text_for_model(raw: bytes, filename: str, mime: str) -> str | None:
    """Word text for the model. None keeps the file path for unreadable documents."""
    from api.privacy.docx_text import docx_plain_text

    text = docx_plain_text(raw, filename, mime)
    if not text:
        return None
    return text


def _extract_text_file_for_model(raw: bytes, filename: str, mime: str) -> str | None:
    name = (filename or "").lower()
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    mime_l = (mime or "").lower()
    if ext not in _TEXT_FILE_EXTENSIONS and not mime_l.startswith("text/"):
        if mime_l not in {"application/json", "application/ld+json", "application/csv"}:
            return None
    return raw.decode("utf-8", errors="replace")


def _extract_spreadsheet_text_for_model(raw: bytes, filename: str, mime: str) -> str | None:
    """Flatten .xls/.xlsx bytes to text when OpenAI input_file would not help."""
    name = (filename or "").lower()
    mime_l = (mime or "").lower()
    is_zip = raw.startswith(b"PK\x03\x04")
    is_ole = raw.startswith(b"\xd0\xcf\x11\xe0")
    looks_xlsx = (
        name.endswith(".xlsx")
        or name.endswith(".xlsm")
        or "spreadsheetml" in mime_l
        or (is_zip and any(token in name for token in ("xls", "sheet", "excel")))
    )
    looks_xls = (
        name.endswith(".xls")
        or "ms-excel" in mime_l
        or "msexcel" in mime_l
        or (is_ole and not name.endswith(".doc"))
    )
    if is_zip:
        looks_xls = False
    if not looks_xlsx and not looks_xls:
        return None
    try:
        from api.utils.spreadsheet_tools import (
            extract_xls_text_from_bytes,
            extract_xlsx_text_from_bytes,
        )

        if looks_xlsx:
            return extract_xlsx_text_from_bytes(raw)
        return extract_xls_text_from_bytes(raw)
    except Exception:
        logger.debug("Could not flatten spreadsheet %s for read_attachment", filename)
        return None


def _search_document_collection(doc, question: str) -> str:
    """
    If the document's collection has a ChromaDB index, run a semantic search
    scoped to this document and return the matching chunks as extra context.
    Returns an empty string when ChromaDB is unavailable or nothing is found.
    """
    try:
        from api.rag.managers import chroma_client

        if not chroma_client:
            return ""

        collection = getattr(doc, "collection", None)
        if not collection or not collection.slug:
            return ""

        results = chroma_client.get_results(
            collection_name=collection.slug,
            query_texts=[question],
            n_results=6,
            where={"extra": doc.get_representation()},
        )

        if not results:
            return ""

        chunks: list[str] = []
        for doc_list in (results.get("documents") or []):
            for text in doc_list:
                if text:
                    chunks.append(text.strip())

        if not chunks:
            metadatas = results.get("metadatas") or []
            for meta_list in metadatas:
                for meta in meta_list:
                    content = meta.get("content", "") if isinstance(meta, dict) else ""
                    if content:
                        chunks.append(content.strip())

        if not chunks:
            return ""

        formatted = "\n---\n".join(chunks)
        return (
            f"\n\n<SEMANTIC_SEARCH_RESULTS query=\"{question}\">\n"
            f"{formatted}\n"
            f"</SEMANTIC_SEARCH_RESULTS>"
        )
    except Exception:
        logger.debug("Collection search failed for document %s", doc.id, exc_info=True)
        return ""

def _process_rag_document(att, question: str) -> ReadAttachmentResult:
    """Process a RAG document: full text + semantic search on its collection."""
    import os

    client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))

    doc = getattr(att, "rag_document", None)
    if doc is None:
        raise ValueError(f"RAG document not available for attachment {att.id}")

    text = getattr(doc, "text", "") or ""
    name = getattr(doc, "name", None) or f"document_{doc.id}"

    max_chars = 120_000
    if len(text) > max_chars:
        text = text[:max_chars]

    collection_context = _search_document_collection(doc, question)

    content = [
        {
            "type": "input_text",
            "text": (
                f"Document name: {name}\n\n"
                f"Document text:\n{text}\n\n"
                f"{collection_context}\n\n"
                f"Question: {question}"
            ),
        }
    ]

    try:
        response = responses_create(client, 
            model="gpt-4o",
            instructions=(
                "Answer the user's question using the provided document text and "
                "any semantic search results from the document's vector index. "
                "Be concise and accurate. If the answer is not in the text, say so clearly."
            ),
            input=[{"role": "user", "content": content}],
        )
        answer_text = _extract_output_text(response)
        if not answer_text:
            answer_text = "Could not extract a response from the model."
        return ReadAttachmentResult(
            answer=answer_text,
            message="Successfully analyzed RAG document",
        )
    except Exception as e:
        logger.exception("Error analyzing RAG document attachment %s", att.id)
        raise ValueError(f"Failed to analyze RAG document: {str(e)}")

def _process_website(att, question: str) -> ReadAttachmentResult:
    """Fetch a website URL and answer a question about its content."""
    import os

    client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))

    url = getattr(att, "url", None) or ""
    if not url:
        raise ValueError(f"URL not available for attachment {att.id}")

    metadata = getattr(att, "metadata", None) or {}
    text = metadata.get("content") if isinstance(metadata, dict) else None

    if not text:
        import re
        import requests
        from html import unescape

        try:
            resp = requests.get(
                url,
                headers={"User-Agent": "masscer/1.0 (+https://masscer.local)"},
                timeout=20,
            )
            resp.raise_for_status()
            html = resp.text or ""
        except Exception as e:
            logger.exception("Error fetching website %s", url)
            raise ValueError(f"Failed to fetch website: {str(e)}")

        html = re.sub(r"(?is)<(script|style|noscript).*?>.*?</\\1>", " ", html)
        html = re.sub(r"(?is)<br\\s*/?>", "\n", html)
        text = re.sub(r"(?is)<.*?>", " ", html)
        text = unescape(text)
        text = re.sub(r"[ \\t\\r\\f\\v]+", " ", text)
        text = re.sub(r"\\n\\s*\\n+", "\n\n", text).strip()

    max_chars = 120_000
    if len(text) > max_chars:
        text = text[:max_chars]

    content = [
        {
            "type": "input_text",
            "text": (
                f"Website URL: {url}\n\n"
                f"Website text:\n{text}\n\n"
                f"Question: {question}"
            ),
        }
    ]

    try:
        response = responses_create(client, 
            model="gpt-4o",
            instructions=(
                "Answer the user's question using only the provided website text. "
                "Be concise and accurate. If the answer is not in the text, say so clearly."
            ),
            input=[{"role": "user", "content": content}],
        )
        answer_text = _extract_output_text(response)
        if not answer_text:
            answer_text = "Could not extract a response from the model."
        return ReadAttachmentResult(
            answer=answer_text,
            message="Successfully analyzed website",
        )
    except Exception as e:
        logger.exception("Error analyzing website attachment %s", att.id)
        raise ValueError(f"Failed to analyze website: {str(e)}")

def _extract_output_text(response) -> str:
    """Extract text content from an OpenAI Responses API response."""
    output_text = getattr(response, "output_text", None)
    if isinstance(output_text, str) and output_text:
        return output_text.strip()

    chunks = []
    for item in getattr(response, "output", []) or []:
        if getattr(item, "type", "") == "message":
            for content in getattr(item, "content", []) or []:
                if getattr(content, "type", "") in ("output_text", "text"):
                    text = getattr(content, "text", "")
                    if text:
                        chunks.append(text)
    return "".join(chunks).strip()

def get_tool(
    conversation_id: str | None = None,
    user_id: int | None = None,
    organization_id: int | str | None = None,
    include_compliance_evidence: bool = False,
    **kwargs,
) -> dict:
    """
    Return an AgentTool dict for the read_attachment tool.

    When conversation_id and user_id are provided, the tool validates access.
    """
    org_id = None
    if organization_id is not None and organization_id != "":
        try:
            org_id = int(organization_id)
        except (TypeError, ValueError):
            org_id = None

    def read_attachment(attachment_id: str, question: str) -> ReadAttachmentResult:
        return _read_attachment_impl(
            attachment_id=attachment_id,
            question=question,
            conversation_id=conversation_id or "",
            user_id=user_id,
            organization_id=org_id,
            include_compliance_evidence=include_compliance_evidence,
        )

    return {
        "name": "read_attachment",
        "description": (
            "Read an attachment by its ID and answer a question about it. "
            "Use attachment IDs from list_attachments (including files from other "
            "conversations owned by this user) or from the current message. "
            "Provide the attachment_id and a specific question."
        ),
        "parameters": ReadAttachmentParams,
        "function": read_attachment,
    }
