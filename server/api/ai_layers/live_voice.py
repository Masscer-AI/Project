from api.messaging.models import Message
from api.messaging.tasks import get_user_organization

LIVE_MODEL = "gpt-live-1"
LIVE_VOICE = "marin"
LIVE_MODELS = {"gpt-live-1": "GPT-Live 1", "gpt-live-1.2": "GPT-Live 1.2"}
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
RECENT_MESSAGES = 10
MESSAGE_CHARS = 600
PROMPT_CHARS = 12000
SPOKEN_MESSAGES = 40
SPOKEN_CHARS = 8000
SPOKEN_SOURCE = "live_voice"


def billing_organization_id(conversation):
    if conversation.organization_id:
        return conversation.organization_id
    organization = get_user_organization(conversation.user)
    return organization.id if organization else None


def recent_messages(conversation) -> list[dict]:
    latest = conversation.messages.order_by("-id")[:RECENT_MESSAGES]
    return [
        {"role": message.type, "text": message.text[:MESSAGE_CHARS]}
        for message in reversed(latest)
        if message.text
    ]


def session_context(user, conversation, agent) -> dict:
    return {
        "user_id": user.id,
        "conversation_id": str(conversation.id),
        "agent_slug": agent.slug,
        "agent_name": agent.name,
        "agent_description": agent.description,
        "agent_prompt": agent.format_prompt().strip()[:PROMPT_CHARS],
        "live_model": agent.live_model or LIVE_MODEL,
        "voice": agent.live_voice or LIVE_VOICE,
        "delegate_model": DELEGATE_MODEL,
        "delegate_reasoning": DELEGATE_REASONING,
        "max_seconds": MAX_SESSION_SECONDS,
        "recent_messages": recent_messages(conversation),
    }


def spoken_messages(rows) -> list[dict] | None:
    if not isinstance(rows, list) or not 0 < len(rows) <= SPOKEN_MESSAGES:
        return None
    messages = []
    for row in rows:
        if not isinstance(row, dict) or row.get("role") not in ("user", "assistant"):
            return None
        text = row.get("text")
        if not isinstance(text, str) or not text.strip():
            return None
        messages.append({"role": row["role"], "text": text.strip()[:SPOKEN_CHARS]})
    return messages


def save_spoken_messages(conversation, agent, messages: list[dict]) -> list[int]:
    saved = []
    for message in messages:
        versions = []
        if message["role"] == "assistant":
            versions = [
                {
                    "agent_slug": agent.slug,
                    "agent_name": agent.name,
                    "type": "assistant",
                    "text": message["text"],
                }
            ]
        saved.append(
            Message.objects.create(
                conversation=conversation,
                type=message["role"],
                text=message["text"],
                versions=versions,
                metadata={"source": SPOKEN_SOURCE},
            ).id
        )
    return saved


def live_options() -> dict:
    return {
        "default_model": LIVE_MODEL,
        "default_voice": LIVE_VOICE,
        "models": [{"id": id, "name": name} for id, name in LIVE_MODELS.items()],
        "voices": [
            {"id": id, "name": name, "accent": accent, "gender": gender}
            for id, name, accent, gender in LIVE_VOICES
        ],
    }
