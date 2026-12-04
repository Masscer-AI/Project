"""
Inbound access control for WhatsApp business lines.

Restricted modes match the Meta sender phone against UserProfile.phone_numbers
for users in the allowed set (org / roles / single user).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from django.contrib.auth.models import User

from api.authenticate.org_membership import (
    active_role_assignments_for_org,
    iter_organization_member_users,
    user_belongs_to_organization,
)
from api.authenticate.phone_numbers import (
    parse_phone_numbers,
    whatsapp_phone_match_keys,
)
from api.whatsapp.conversations import (
    get_or_create_ws_contact,
    resolved_organization_for_ws_number,
)
from api.whatsapp.models import WSContact, WSNumber

_DIGITS_RE = re.compile(r"[^\d]")

WHATSAPP_RESTRICTED_ACCESS_REPLY = (
    "Sorry, this agent has a restricted access, if you thing this is a mistake, "
    "contact your organization administrator."
)


@dataclass(frozen=True)
class WhatsAppSenderAccessResult:
    allowed: bool
    user: User | None = None


def _digits_only(value: str) -> str:
    return _DIGITS_RE.sub("", value or "")


def _profile_whatsapp_match_set(user: User) -> set[str]:
    """Profile phones expanded for Meta Mexico (521…) ↔ E.164 (52…) equivalence."""
    try:
        profile = user.profile
    except Exception:
        return set()
    return parse_phone_numbers(
        getattr(profile, "_phone_numbers", None)
    ).as_whatsapp_match_set()


def _match_user_by_phone(candidates: list[User], phone_digits: str) -> User | None:
    inbound_keys = whatsapp_phone_match_keys(phone_digits)
    if not inbound_keys:
        return None
    for user in candidates:
        if inbound_keys & _profile_whatsapp_match_set(user):
            return user
    return None


def _candidate_users_for_roles(ws_number: WSNumber, organization) -> list[User]:
    """Role assignees plus the organization owner (owner always has access)."""
    role_ids = list(ws_number.allowed_roles.values_list("id", flat=True))
    user_ids: set[int] = set()
    if organization.owner_id:
        user_ids.add(organization.owner_id)
    if role_ids:
        user_ids.update(
            assignment.user_id
            for assignment in active_role_assignments_for_org(organization)
            if assignment.role_id in role_ids
        )
    if not user_ids:
        return []
    return list(User.objects.filter(id__in=user_ids).order_by("id"))


def resolve_whatsapp_sender_access(
    ws_number: WSNumber,
    phone_digits: str,
) -> WhatsAppSenderAccessResult:
    """
    Decide whether ``phone_digits`` may message ``ws_number``.

    On restricted allow, ``user`` is the matched organization member (for autolink).
    Public allows with ``user=None``.
    """
    mode = (ws_number.access_mode or WSNumber.ACCESS_MODE_PUBLIC).strip()
    phone = _digits_only(phone_digits)

    if mode == WSNumber.ACCESS_MODE_PUBLIC:
        return WhatsAppSenderAccessResult(allowed=True, user=None)

    org = resolved_organization_for_ws_number(ws_number)
    if not org:
        return WhatsAppSenderAccessResult(allowed=False, user=None)

    if mode == WSNumber.ACCESS_MODE_ORGANIZATION:
        candidates = iter_organization_member_users(org)
        matched = _match_user_by_phone(candidates, phone)
        if matched:
            return WhatsAppSenderAccessResult(allowed=True, user=matched)
        return WhatsAppSenderAccessResult(allowed=False, user=None)

    if mode == WSNumber.ACCESS_MODE_ROLES:
        candidates = _candidate_users_for_roles(ws_number, org)
        matched = _match_user_by_phone(candidates, phone)
        if matched:
            return WhatsAppSenderAccessResult(allowed=True, user=matched)
        return WhatsAppSenderAccessResult(allowed=False, user=None)

    if mode == WSNumber.ACCESS_MODE_USER:
        access_user = ws_number.access_user
        if not access_user or not user_belongs_to_organization(access_user, org):
            return WhatsAppSenderAccessResult(allowed=False, user=None)
        matched = _match_user_by_phone([access_user], phone)
        if matched:
            return WhatsAppSenderAccessResult(allowed=True, user=matched)
        return WhatsAppSenderAccessResult(allowed=False, user=None)

    return WhatsAppSenderAccessResult(allowed=False, user=None)


def member_for_whatsapp_phone(organization, phone_digits: str) -> User | None:
    """Organization member whose profile phones match this WhatsApp number."""
    if organization is None:
        return None
    phone = _digits_only(phone_digits)
    if not phone:
        return None
    return _match_user_by_phone(iter_organization_member_users(organization), phone)


def conversation_member(conversation) -> User | None:
    """
    Member behind a WhatsApp thread.

    A linked contact wins. Otherwise match the visitor phone against member
    profile numbers in the conversation's organization.
    """
    contact = getattr(conversation, "ws_contact", None)
    if contact is not None and getattr(contact, "user_id", None):
        return contact.user
    phone = (getattr(conversation, "whatsapp_user_number", None) or "").strip()
    if not phone:
        return None
    org = getattr(conversation, "organization", None)
    if org is None:
        ws_number = getattr(conversation, "ws_number", None)
        org = getattr(ws_number, "organization", None) if ws_number is not None else None
    return member_for_whatsapp_phone(org, phone)


def link_unlinked_contacts_for_profile(profile) -> int:
    """
    Point unlinked WhatsApp contacts at this member when their number was just
    saved on the profile. Contacts already linked to someone else stay put.
    Only lines this member can see (their organization, or a line they own).
    """
    from django.db.models import Q

    from api.whatsapp.conversations import organization_ids_accessible_by_user

    user_id = getattr(profile, "user_id", None)
    if not user_id:
        return 0
    keys = parse_phone_numbers(
        getattr(profile, "_phone_numbers", None)
    ).as_whatsapp_match_set()
    if not keys:
        return 0

    user = profile.user
    org_ids = organization_ids_accessible_by_user(user)
    scope = Q(ws_number__user_id=user_id)
    if org_ids:
        scope |= Q(ws_number__organization_id__in=org_ids)

    return WSContact.objects.filter(
        user_id__isnull=True,
        number__in=list(keys),
    ).filter(scope).update(user_id=user_id)


def ensure_ws_contact_for_inbound(
    ws_number: WSNumber,
    phone_digits: str,
    *,
    user: User | None = None,
) -> WSContact:
    """
    Get or create the stable contact for this inbound phone.

    When ``user`` is provided and the contact has no linked user yet, autolink it.
    """
    contact = get_or_create_ws_contact(ws_number, phone_digits)
    if user is not None and contact.user_id is None:
        contact.user = user
        contact.save(update_fields=["user", "updated_at"])
    return contact
