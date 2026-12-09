"""Which organization's anonymization setting applies to the current model call.

A call with no organization stays anonymized. Callers that know the organization
open a scope so nested tools use the same choice and the next task does not
inherit it.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from typing import Iterator


class _PrivacyScope:
    def __init__(self) -> None:
        self.organization_id = None
        self._cached_for = None
        self._cached_enabled: bool | None = None
        self.replacements: list[dict] = []
        self._seen_replacements: set[tuple[str, str, str]] = set()
        self.skipped_files = 0
        self.model_calls = 0
        self.enabled: bool | None = None

    def set_organization(self, organization_id) -> None:
        if organization_id != self.organization_id:
            self._cached_enabled = None
        self.organization_id = organization_id

    def note_model_call(self, enabled: bool) -> None:
        self.model_calls += 1
        if self.enabled is None:
            self.enabled = enabled
        elif not enabled:
            self.enabled = False

    def record_replacement(self, kind: str, value: str, token: str) -> None:
        key = (kind, value, token)
        if key in self._seen_replacements:
            return
        self._seen_replacements.add(key)
        self.replacements.append({"kind": kind, "value": value, "token": token})

    def record_skipped_file(self) -> None:
        self.skipped_files += 1

    def pop_log(self) -> dict | None:
        if self.model_calls == 0 and not self.replacements and self.skipped_files == 0:
            return None
        payload = {
            "enabled": True if self.enabled is None else self.enabled,
            "replacements": list(self.replacements),
            "skipped_files": self.skipped_files,
            "organization_id": (
                str(self.organization_id) if self.organization_id is not None else None
            ),
        }
        self.replacements = []
        self._seen_replacements = set()
        self.skipped_files = 0
        self.model_calls = 0
        self.enabled = None
        return payload

    def anonymization_enabled(self) -> bool:
        if (
            self._cached_enabled is not None
            and self._cached_for == self.organization_id
        ):
            return self._cached_enabled
        enabled = organization_anonymizes_model_inputs(self.organization_id)
        self._cached_for = self.organization_id
        self._cached_enabled = enabled
        return enabled


_scope: ContextVar[_PrivacyScope | None] = ContextVar("privacy_scope", default=None)


def organization_anonymizes_model_inputs(organization_id) -> bool:
    """Missing organization or missing policy means anonymize."""
    if organization_id is None:
        return True
    from api.data_governance.models import OrganizationDataPolicy

    enabled = (
        OrganizationDataPolicy.objects.filter(organization_id=organization_id)
        .values_list("anonymize_model_inputs", flat=True)
        .first()
    )
    if enabled is None:
        return True
    return bool(enabled)


def anonymization_enabled() -> bool:
    scope = _scope.get()
    if scope is None:
        return True
    return scope.anonymization_enabled()


def note_model_call(enabled: bool) -> None:
    scope = _scope.get()
    if scope is not None:
        scope.note_model_call(enabled)


def record_replacement(kind: str, value: str, token: str) -> None:
    scope = _scope.get()
    if scope is not None:
        scope.record_replacement(kind, value, token)


def record_skipped_file() -> None:
    scope = _scope.get()
    if scope is not None:
        scope.record_skipped_file()


def pop_anonymization_log() -> dict | None:
    scope = _scope.get()
    if scope is None:
        return None
    return scope.pop_log()


def store_anonymization_log(session) -> bool:
    """Attach this task's detection map to an agent session. Clears the buffer."""
    log = pop_anonymization_log()
    if log is None:
        return False
    session.anonymization_log = log
    return True


def set_privacy_organization(organization_id) -> None:
    """Update the organization on a scope a task already opened."""
    scope = _scope.get()
    if scope is None:
        return
    scope.set_organization(organization_id)


@contextmanager
def using_privacy_organization(organization_id) -> Iterator[None]:
    scope = _scope.get()
    if scope is None:
        box = _PrivacyScope()
        box.set_organization(organization_id)
        token = _scope.set(box)
        try:
            yield
        finally:
            _scope.reset(token)
        return
    previous = scope.organization_id
    scope.set_organization(organization_id)
    try:
        yield
    finally:
        scope.set_organization(previous)


def bind_privacy_scope(fn):
    """Open a scope for a whole Celery task. Nested tools then see set_privacy_organization."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        box = _PrivacyScope()
        token = _scope.set(box)
        try:
            return fn(*args, **kwargs)
        finally:
            _scope.reset(token)

    return wrapper
