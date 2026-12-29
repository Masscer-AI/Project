import json
import logging

from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from api.ai_layers.access import accessible_agents_qs, get_user_organization
from api.ai_layers.agent_phrases import (
    MAX_PHRASE_CHARS,
    edit_phrase,
    phrases_generating,
    queue_phrases,
    speaking_voice,
)
from api.ai_layers.models import Agent, AgentPhrase
from api.authenticate.decorators.token_required import token_required
from api.authenticate.services import FeatureFlagService
from api.voices.preview import absolute_media_url

logger = logging.getLogger(__name__)


def _phrase_data(phrase: AgentPhrase, voice) -> dict:
    playable = phrase.audio and voice is not None and phrase.voice_id == voice.id
    return {
        "id": phrase.id,
        "moment": phrase.moment,
        "language": phrase.language,
        "text": phrase.text,
        "is_custom": phrase.is_custom,
        "audio_url": absolute_media_url(phrase.audio.url) if playable else None,
    }


def _phrases_response(agent: Agent, status: int = 200) -> JsonResponse:
    voice = speaking_voice(agent)
    return JsonResponse(
        {
            "has_voice": voice is not None,
            "generating": phrases_generating(agent),
            "phrases": [_phrase_data(phrase, voice) for phrase in agent.phrases.all()],
        },
        status=status,
    )


def _agent_for(user, slug: str) -> Agent:
    return get_object_or_404(
        accessible_agents_qs(user).select_related("default_voice"), slug=slug
    )


def _can_edit(user, agent: Agent) -> bool:
    if agent.user_id == user.id:
        return True
    organization = get_user_organization(user)
    if organization is None or agent.organization_id != organization.id:
        return False
    enabled, _reason = FeatureFlagService.is_feature_enabled(
        "edit-organization-agent", organization=organization, user=user
    )
    return enabled


def _edit_refusal(user, agent: Agent) -> JsonResponse | None:
    if not _can_edit(user, agent):
        return JsonResponse(
            {"error": "You don't have permission to edit this agent"}, status=403
        )
    if speaking_voice(agent) is None:
        return JsonResponse({"error": "This agent has no voice"}, status=400)
    return None


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class AgentPhrasesView(View):
    def get(self, request, slug):
        return _phrases_response(_agent_for(request.user, slug))

    def post(self, request, slug):
        agent = _agent_for(request.user, slug)
        refusal = _edit_refusal(request.user, agent)
        if refusal is not None:
            return refusal
        if not phrases_generating(agent):
            queue_phrases(agent, request.user, rewrite=True)
        return _phrases_response(agent, status=202)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class AgentPhraseView(View):
    def put(self, request, slug, phrase_id):
        agent = _agent_for(request.user, slug)
        refusal = _edit_refusal(request.user, agent)
        if refusal is not None:
            return refusal
        phrase = get_object_or_404(agent.phrases, id=phrase_id)
        try:
            text = json.loads(request.body)["text"].strip()
        except (ValueError, KeyError, TypeError, AttributeError):
            return JsonResponse({"error": "text is required"}, status=400)
        if not 0 < len(text) <= MAX_PHRASE_CHARS:
            return JsonResponse(
                {"error": f"text must have 1 to {MAX_PHRASE_CHARS} characters"},
                status=400,
            )
        voice = speaking_voice(agent)
        try:
            edit_phrase(phrase, voice, text)
        except Exception:
            logger.exception("Could not record phrase %s", phrase.id)
            return JsonResponse({"error": "Could not record the phrase"}, status=502)
        return JsonResponse(_phrase_data(phrase, voice))
