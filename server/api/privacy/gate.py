from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from typing import Any

logger = logging.getLogger(__name__)

# SAT publishes these generic RFCs with a check digit the algorithm does not produce.
_GENERIC_RFCS = frozenset({"XAXX010101000", "XEXX010101000"})

_RFC_ALPHABET = "0123456789ABCDEFGHIJKLMN&OPQRSTUVWXYZ Ñ"
_CURP_ALPHABET = "0123456789ABCDEFGHIJKLMNÑOPQRSTUVWXYZ"
_CURP_STATES = (
    "AS|BC|BS|CC|CL|CM|CS|CH|DF|DG|GT|GR|HG|JC|MC|MN|MS|NT|NL|OC|"
    "PL|QT|QR|SP|SL|SR|TC|TS|TL|VZ|YN|ZS|NE"
)
_BASE64_CHARS = set(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/="
)
_BINARY_KEYS = frozenset({
    "file_data",
    "image_url",
    "b64_json",
    "inline_data",
    "image_bytes",
    "mime_type",
    "thought_signature",
})
_MEDIA_TYPES = frozenset({
    "image",
    "video",
    "audio",
    "input_file",
    "input_image",
})

_EMAIL_RE = re.compile(
    r"(?<![\w.+-])[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}(?![\w.-])"
)
_CURP_RE = re.compile(
    rf"(?<![A-Z0-9Ñ])[A-ZÑ]{{4}}\d{{6}}[HM](?:{_CURP_STATES})[A-ZÑ]{{3}}[A-Z0-9]\d(?![A-Z0-9])",
    re.IGNORECASE,
)
_CLAVE_RE = re.compile(
    r"(?<![A-Z0-9])[A-Z]{6}\d{8}[HM]\d{3}(?![A-Z0-9])",
    re.IGNORECASE,
)
_RFC_RE = re.compile(
    r"(?<![A-ZÑ&0-9])([A-ZÑ&]{3,4})[\s-]?(\d{6})[\s-]?([A-Z0-9]{3})(?![A-Z0-9])",
    re.IGNORECASE,
)
_CLABE_RE = re.compile(r"(?<!\d)\d{18}(?!\d)")
_CARD_RE = re.compile(
    r"(?<!\d)(?:\d{4}[\s\-]){3}\d{4}(?!\d)|(?<!\d)\d{15,16}(?!\d)"
)
_PHONE_RE = re.compile(
    r"(?<!\w)(?:"
    r"\+\d{1,3}(?:[\s.\-]*\d){8,14}"
    r"|"
    r"(?:\+\s*52[\s.\-]*)?(?:1[\s.\-]*)?\(?\d{2,3}\)?(?:[\s.\-]+\d{4}){2}"
    r")(?!\d)"
)


def _digits(text: str) -> str:
    return "".join(ch for ch in text if ch.isdigit())


def _valid_date(yymmdd: str) -> bool:
    if len(yymmdd) != 6 or not yymmdd.isdigit():
        return False
    month = int(yymmdd[2:4])
    day = int(yymmdd[4:6])
    return 1 <= month <= 12 and 1 <= day <= 31


def _rfc_digit(body: str) -> str:
    padded = body.rjust(12)
    total = sum(_RFC_ALPHABET.index(ch) * (13 - index) for index, ch in enumerate(padded))
    remainder = total % 11
    if remainder == 0:
        return "0"
    if remainder == 1:
        return "A"
    return str(11 - remainder)


def _curp_digit(body: str) -> str:
    total = sum(_CURP_ALPHABET.index(ch) * (18 - index) for index, ch in enumerate(body))
    return str((10 - (total % 10)) % 10)


def _clabe_digit(body: str) -> str:
    weights = (3, 7, 1)
    total = sum(int(ch) * weights[index % 3] for index, ch in enumerate(body))
    return str((10 - (total % 10)) % 10)


def _luhn(number: str) -> bool:
    digits = [int(ch) for ch in number]
    checksum = 0
    parity = len(digits) % 2
    for index, digit in enumerate(digits):
        if index % 2 == parity:
            digit *= 2
            if digit > 9:
                digit -= 9
        checksum += digit
    return checksum % 10 == 0


def _email_ok(_raw: str) -> bool:
    return True


def _curp_ok(raw: str) -> bool:
    text = raw.upper()
    if len(text) != 18 or not _valid_date(text[4:10]):
        return False
    try:
        return _curp_digit(text[:17]) == text[17]
    except ValueError:
        return False


def _clave_ok(raw: str) -> bool:
    text = re.sub(r"\s+", "", raw).upper()
    return len(text) == 18 and _valid_date(text[6:12])


def _rfc_ok(raw: str) -> bool:
    compact = re.sub(r"[\s-]", "", raw).upper()
    if compact in _GENERIC_RFCS:
        return True
    if len(compact) not in (12, 13):
        return False
    letters = 4 if len(compact) == 13 else 3
    if not _valid_date(compact[letters:letters + 6]):
        return False
    try:
        return _rfc_digit(compact[:-1]) == compact[-1]
    except ValueError:
        return False


def _clabe_ok(raw: str) -> bool:
    digits = _digits(raw)
    if len(digits) != 18:
        return False
    return _clabe_digit(digits[:17]) == digits[17]


def _card_ok(raw: str) -> bool:
    digits = _digits(raw)
    return len(digits) in (15, 16) and _luhn(digits)


def _phone_ok(raw: str) -> bool:
    count = len(_digits(raw))
    return 10 <= count <= 15


_RECOGNIZERS = (
    ("EMAIL", _EMAIL_RE, _email_ok),
    ("CURP", _CURP_RE, _curp_ok),
    ("CLAVE", _CLAVE_RE, _clave_ok),
    ("RFC", _RFC_RE, _rfc_ok),
    ("CLABE", _CLABE_RE, _clabe_ok),
    ("CARD", _CARD_RE, _card_ok),
    ("PHONE", _PHONE_RE, _phone_ok),
)


def _opaque_string(text: str) -> bool:
    if text.startswith("data:"):
        return True
    if len(text) < 64 or "@" in text or any(ch.isspace() for ch in text):
        return False
    return all(ch in _BASE64_CHARS for ch in text)


def _spans(text: str) -> list[tuple[int, int, str, str]]:
    found: list[tuple[int, int, str, str]] = []
    for kind, pattern, accept in _RECOGNIZERS:
        for match in pattern.finditer(text):
            raw = match.group(0)
            if accept(raw):
                found.append((match.start(), match.end(), kind, raw))
    found.sort(key=lambda item: (item[0], item[0] - item[1]))
    chosen: list[tuple[int, int, str, str]] = []
    cursor = 0
    for start, end, kind, raw in found:
        if start < cursor:
            continue
        chosen.append((start, end, kind, raw))
        cursor = end
    return chosen


class Gate:
    def __init__(self) -> None:
        self._by_value: dict[tuple[str, str], str] = {}
        self._by_token: dict[str, str] = {}
        self._counts: dict[str, int] = {}

    def __bool__(self) -> bool:
        return bool(self._by_token)

    def token_for(self, kind: str, value: str) -> str:
        key = (kind, value)
        existing = self._by_value.get(key)
        if existing is not None:
            return existing
        count = self._counts.get(kind, 0) + 1
        self._counts[kind] = count
        token = f"[{kind}_{count}]"
        self._by_value[key] = token
        self._by_token[token] = value
        from api.privacy.scope import record_replacement

        record_replacement(kind, value, token)
        return token

    def redact(self, value: Any) -> Any:
        redacted = _transform(value, self, restore=False, seen=set())
        if self._counts:
            logger.debug("privacy gate redacted %s", dict(self._counts))
        return redacted

    def restore(self, value: Any) -> Any:
        if not self._by_token:
            return value
        return _transform(value, self, restore=True, seen=set())

    def restore_text(self, text: str) -> str:
        if not self._by_token or "[" not in text:
            return text
        restored = text
        for token in sorted(self._by_token, key=len, reverse=True):
            if token in restored:
                restored = restored.replace(token, self._by_token[token])
        return restored

    def redact_text(self, text: str) -> str:
        if _opaque_string(text):
            return text
        spans = _spans(text)
        if not spans:
            return text
        pieces: list[str] = []
        cursor = 0
        for start, end, kind, raw in spans:
            pieces.append(text[cursor:start])
            pieces.append(self.token_for(kind, raw))
            cursor = end
        pieces.append(text[cursor:])
        return "".join(pieces)


def _transform(value: Any, gate: Gate, *, restore: bool, seen: set[int]) -> Any:
    if isinstance(value, str):
        if restore:
            return gate.restore_text(value)
        return gate.redact_text(value)
    if value is None or isinstance(value, (int, float, bool, bytes, bytearray)):
        return value
    if isinstance(value, dict):
        return _transform_dict(value, gate, restore=restore, seen=seen)
    if isinstance(value, list):
        return _transform_sequence(value, gate, restore=restore, seen=seen)
    if isinstance(value, tuple):
        items = list(value)
        mapped = _transform_sequence(items, gate, restore=restore, seen=seen)
        if mapped is items:
            return value
        return tuple(mapped)
    fields = getattr(type(value), "model_fields", None)
    if isinstance(fields, dict):
        return _transform_model(value, fields, gate, restore=restore, seen=seen)
    return value


def _transform_dict(value: dict, gate: Gate, *, restore: bool, seen: set[int]) -> Any:
    marker = id(value)
    if marker in seen:
        return value
    seen.add(marker)
    try:
        type_label = value.get("type")
        media = isinstance(type_label, str) and type_label in _MEDIA_TYPES
        changed = False
        output: dict[Any, Any] = {}
        for key, item in value.items():
            if (isinstance(key, str) and key in _BINARY_KEYS) or (media and key == "data"):
                if not restore and (
                    key in {"file_data", "image_url"} or (media and key == "data")
                ):
                    from api.privacy.scope import record_skipped_file

                    record_skipped_file()
                output[key] = item
                continue
            mapped = _transform(item, gate, restore=restore, seen=seen)
            if mapped is not item:
                changed = True
            output[key] = mapped
        if not changed:
            return value
        return output
    finally:
        seen.discard(marker)


def _transform_sequence(value: list, gate: Gate, *, restore: bool, seen: set[int]) -> Any:
    marker = id(value)
    if marker in seen:
        return value
    seen.add(marker)
    try:
        changed = False
        output = []
        for item in value:
            mapped = _transform(item, gate, restore=restore, seen=seen)
            if mapped is not item:
                changed = True
            output.append(mapped)
        if not changed:
            return value
        return output
    finally:
        seen.discard(marker)


def _transform_model(value: Any, fields: dict, gate: Gate, *, restore: bool, seen: set[int]) -> Any:
    marker = id(value)
    if marker in seen:
        return value
    seen.add(marker)
    try:
        updates: dict[str, Any] = {}
        for name in fields:
            if name in _BINARY_KEYS:
                continue
            current = getattr(value, name)
            mapped = _transform(current, gate, restore=restore, seen=seen)
            if mapped is not current:
                updates[name] = mapped
        if not updates:
            return value
        try:
            return value.model_copy(update=updates)
        except Exception:
            if not restore:
                raise
            for name, mapped in updates.items():
                try:
                    setattr(value, name, mapped)
                except Exception:
                    logger.warning(
                        "privacy gate could not restore %s.%s",
                        type(value).__name__,
                        name,
                    )
            return value
    finally:
        seen.discard(marker)


def _call(client_method, **kwargs):
    from api.privacy.scope import anonymization_enabled, note_model_call

    enabled = anonymization_enabled()
    note_model_call(enabled)
    if not enabled:
        return client_method(**kwargs)
    gate = Gate()
    redacted = gate.redact(kwargs)
    response = client_method(**redacted)
    return gate.restore(response)


def responses_create(client, **kwargs):
    return _call(client.responses.create, **kwargs)


def generate_content(client, **kwargs):
    return _call(client.models.generate_content, **kwargs)


def generate_videos(client, **kwargs):
    return _call(client.models.generate_videos, **kwargs)


def interactions_create(client, **kwargs):
    return _call(client.interactions.create, **kwargs)


def images_generate(client, **kwargs):
    return _call(client.images.generate, **kwargs)


def images_edit(client, **kwargs):
    return _call(client.images.edit, **kwargs)


def chat_completions_create(client, **kwargs):
    return _call(client.chat.completions.create, **kwargs)


def generate_content_stream(client, **kwargs) -> Iterator[Any]:
    from api.privacy.scope import anonymization_enabled, note_model_call

    enabled = anonymization_enabled()
    note_model_call(enabled)
    if not enabled:
        yield from client.models.generate_content_stream(**kwargs)
        return
    gate = Gate()
    redacted = gate.redact(kwargs)
    for chunk in client.models.generate_content_stream(**redacted):
        yield gate.restore(chunk)
