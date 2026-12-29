from api.ai_layers.access import accessible_agents_qs
from api.ai_layers.models import AgentKind
from api.messaging.tasks import get_user_organization
from api.preferences.models import UserPreferences

LIVE_MODEL = "gpt-live-1.2"
LIVE_VOICE = "marin"
LIVE_MODELS = {"gpt-live-1": "GPT-Live 1", "gpt-live-1.2": "GPT-Live 1.2"}
LIVE_VIDEO_MODELS = {"gpt-live-1.2"}
LIVE_VOICES = [
    ("marin", "Marin", None, None),
    ("gleam", "Gleam", "north-american", "feminine"),
    ("meridian", "Meridian", "north-american", "masculine"),
    ("delta", "Delta", "southern-us", "feminine"),
    ("cinder", "Cinder", "southern-us", "masculine"),
    ("vesper", "Vesper", "british", "masculine"),
    ("willow", "Willow", "irish", "feminine"),
    ("stone", "Stone", "irish", "masculine"),
    ("quartz", "Quartz", "australian", "feminine"),
    ("ripple", "Ripple", "australian", "masculine"),
    ("beacon", "Beacon", "filipino", "masculine"),
    ("bossa", "Bossa", "brazilian", "feminine"),
    ("tempo", "Tempo", "brazilian", "masculine"),
    ("brise", "Brise", "french", "feminine"),
    ("sillage", "Sillage", "french", "masculine"),
    ("nuri", "Nuri", "german", "feminine"),
    ("juni", "Juni", "german", "feminine"),
    ("flitz", "Flitz", "german", "masculine"),
    ("nira", "Nira", "hindi", "feminine"),
    ("harema", "Harema", "japanese", "feminine"),
    ("shida", "Shida", "japanese", "masculine"),
    ("noeul", "Noeul", "korean", "feminine"),
]
LIVE_VOICE_IDS = {voice[0] for voice in LIVE_VOICES}
DELEGATE_MODEL = "gpt-6-luna"
DELEGATE_REASONING = "low"
MAX_SESSION_SECONDS = 3600
MAX_AGENTS = 40
DESCRIPTION_CHARS = 300


def billing_organization_id(user):
    organization = get_user_organization(user)
    return organization.id if organization else None


def live_agents_qs(user):
    return accessible_agents_qs(user).filter(
        agent_kind=AgentKind.CONVERSATIONAL_AGENT
    )


def live_agents(user) -> list[dict]:
    return [
        {
            "slug": agent.slug,
            "name": agent.name,
            "description": agent.description.strip()[:DESCRIPTION_CHARS],
        }
        for agent in live_agents_qs(user).order_by("name", "id")[:MAX_AGENTS]
    ]


def session_context(user, agents: list[dict]) -> dict:
    preferences = UserPreferences.objects.filter(user=user).first()
    live_model = (preferences and preferences.live_model) or LIVE_MODEL
    return {
        "user_id": user.id,
        "agents": agents,
        "live_model": live_model,
        "video": live_model in LIVE_VIDEO_MODELS,
        "voice": (preferences and preferences.live_voice) or LIVE_VOICE,
        "delegate_model": DELEGATE_MODEL,
        "delegate_reasoning": DELEGATE_REASONING,
        "max_seconds": MAX_SESSION_SECONDS,
    }


def live_options() -> dict:
    return {
        "default_model": LIVE_MODEL,
        "default_voice": LIVE_VOICE,
        "models": [
            {"id": id, "name": name, "video": id in LIVE_VIDEO_MODELS}
            for id, name in LIVE_MODELS.items()
        ],
        "voices": [
            {"id": id, "name": name, "accent": accent, "gender": gender}
            for id, name, accent, gender in LIVE_VOICES
        ],
    }
