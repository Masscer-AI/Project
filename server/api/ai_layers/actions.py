from api.utils.openai_functions import (
    generate_image,
    create_completion_openai,
)
from .models import Agent, LanguageModel, LanguageModelList, LanguageModelListMembership
from api.utils.color_printer import printer

MANDATORY_MODELS = ["llama3.2:1b"]
DEFAULT_LISTS = ["default", "advanced"]
ADVANCED_LISTS = ["advanced"]


def _sync_language_model_lists(language_model, list_slugs):
    slugs = [str(s).strip() for s in (list_slugs or []) if str(s).strip()]
    if not slugs:
        raise ValueError(
            f"Language model '{language_model.slug}' must have at least one list."
        )
    lists = []
    for slug in slugs:
        lm_list, created = LanguageModelList.objects.get_or_create(
            slug=slug, defaults={"name": slug}
        )
        lists.append(lm_list)
        if created:
            printer.green(f"LanguageModelList '{slug}' created.")
    desired_ids = {lst.id for lst in lists}
    existing = LanguageModelListMembership.objects.filter(
        language_model=language_model
    )
    existing_ids = set(existing.values_list("list_id", flat=True))
    for lst in lists:
        if lst.id not in existing_ids:
            LanguageModelListMembership.objects.create(
                list=lst, language_model=language_model
            )
    existing.exclude(list_id__in=desired_ids).delete()


def _upsert_language_model(provider, model, provider_label):
    context_window = model.get("context_window")
    if not isinstance(context_window, int) or context_window < 1:
        raise ValueError(
            f"Language model '{model['slug']}' needs a context_window in tokens."
        )
    language_model, created = LanguageModel.objects.get_or_create(
        provider=provider,
        slug=model["slug"],
        defaults={
            "name": model["name"],
            "pricing": model["pricing"],
            "is_reasoning_model": model.get("is_reasoning_model", False),
            "reasoning_levels": list(model.get("reasoning_levels") or []),
            "context_window": context_window,
        },
    )
    if created:
        printer.green(
            f"LanguageModel '{model['name']}' created for provider '{provider_label}'."
        )
    else:
        updated = False
        if language_model.pricing != model["pricing"]:
            language_model.pricing = model["pricing"]
            updated = True
        if language_model.is_reasoning_model != model.get("is_reasoning_model", False):
            language_model.is_reasoning_model = model.get("is_reasoning_model", False)
            updated = True
        reasoning_levels = list(model.get("reasoning_levels") or [])
        if language_model.reasoning_levels != reasoning_levels:
            language_model.reasoning_levels = reasoning_levels
            updated = True
        if language_model.context_window != context_window:
            language_model.context_window = context_window
            updated = True
        if updated:
            language_model.save()
            printer.yellow(
                f"Updated LanguageModel '{model['name']}' ({provider_label})."
            )
    _sync_language_model_lists(language_model, model.get("lists"))
    return language_model


def check_models_for_providers():
    from api.providers.models import AIProvider

    openai_models_objects = [
        {
            "name": "GPT-6 Luna",
            "slug": "gpt-6-luna",
            "context_window": 1_050_000,
            "lists": DEFAULT_LISTS,
            "is_reasoning_model": True,
            "reasoning_levels": ["none", "low", "medium", "high", "xhigh", "max"],
            "pricing": {
                "text": {
                    "prompt": "0.10 USD / 1000000",
                    "output": "0.50 USD / 1000000",
                }
            },
        },
        {
            "name": "GPT-6.1 Sol",
            "slug": "gpt-6.1-sol",
            "context_window": 1_050_000,
            "lists": DEFAULT_LISTS,
            "is_reasoning_model": True,
            "reasoning_levels": ["low", "medium", "high", "xhigh", "max"],
            "pricing": {
                "text": {
                    "prompt": "2.00 USD / 1000000",
                    "output": "10.00 USD / 1000000",
                }
            },
        },
        {
            "name": "GPT-6.2 Sol",
            "slug": "gpt-6.2-sol",
            "context_window": 1_050_000,
            "lists": DEFAULT_LISTS,
            "is_reasoning_model": True,
            "reasoning_levels": ["low", "medium", "high", "xhigh", "max"],
            "pricing": {
                "text": {
                    "prompt": "2.00 USD / 1000000",
                    "output": "10.00 USD / 1000000",
                }
            },
        },
        {
            "name": "GPT-6 Astra",
            "slug": "gpt-6-astra",
            "context_window": 1_050_000,
            "lists": ADVANCED_LISTS,
            "is_reasoning_model": True,
            "reasoning_levels": ["low", "medium", "high", "xhigh", "max"],
            "pricing": {
                "text": {
                    "prompt": "10.00 USD / 1000000",
                    "output": "50.00 USD / 1000000",
                }
            },
        },
        {
            "name": "GPT-6.2 Astra",
            "slug": "gpt-6.2-astra",
            "context_window": 1_050_000,
            "lists": ADVANCED_LISTS,
            "is_reasoning_model": True,
            "reasoning_levels": ["low", "medium", "high", "xhigh", "max"],
            "pricing": {
                "text": {
                    "prompt": "8.00 USD / 1000000",
                    "output": "40.00 USD / 1000000",
                }
            },
        },
        {
            "name": "GPT-6.3 Astra",
            "slug": "gpt-6.3-astra",
            "context_window": 1_050_000,
            "lists": ADVANCED_LISTS,
            "is_reasoning_model": True,
            "reasoning_levels": ["low", "medium", "high", "xhigh", "max"],
            "pricing": {
                "text": {
                    "prompt": "8.00 USD / 1000000",
                    "output": "40.00 USD / 1000000",
                }
            },
        },
    ]

    google_models_objects = [
        {
            "name": "Gemini 3.5 Flash-Lite",
            "slug": "gemini-3.5-flash-lite",
            "context_window": 1_048_576,
            "lists": DEFAULT_LISTS,
            "is_reasoning_model": True,
            "reasoning_levels": ["minimal", "low", "medium", "high"],
            "pricing": {
                "text": {
                    "prompt": "0.30 USD / 1000000",
                    "output": "2.50 USD / 1000000",
                }
            },
        },
        {
            "name": "Gemini 4 Hydrogen",
            "slug": "gemini-4-hydrogen",
            "context_window": 1_048_576,
            "lists": DEFAULT_LISTS,
            "is_reasoning_model": True,
            "reasoning_levels": ["low", "medium", "high", "xhigh"],
            "pricing": {
                "text": {
                    "prompt": "1.50 USD / 1000000",
                    "output": "7.50 USD / 1000000",
                }
            },
        },
        {
            "name": "Gemini 4 Argon",
            "slug": "gemini-4-argon",
            "context_window": 1_048_576,
            "lists": ADVANCED_LISTS,
            "is_reasoning_model": True,
            "reasoning_levels": ["low", "medium", "high"],
            "pricing": {
                "text": {
                    "prompt": "2.00 USD / 1000000",
                    "output": "10.00 USD / 1000000",
                }
            },
        },
        {
            "name": "Gemini 4 Carbon",
            "slug": "gemini-4-carbon",
            "context_window": 1_048_576,
            "lists": ADVANCED_LISTS,
            "is_reasoning_model": True,
            "reasoning_levels": ["low", "medium", "high"],
            "pricing": {
                "text": {
                    "prompt": "2.00 USD / 1000000",
                    "output": "10.00 USD / 1000000",
                }
            },
        },
        {
            "name": "Gemini 3.8 Flash",
            "slug": "gemini-3.8-flash",
            "context_window": 1_048_576,
            "lists": DEFAULT_LISTS,
            "is_reasoning_model": True,
            "reasoning_levels": ["low", "medium", "high"],
            "pricing": {
                "text": {
                    "prompt": "1.50 USD / 1000000",
                    "output": "7.50 USD / 1000000",
                }
            },
        },
    ]

    try:
        openai_provider = AIProvider.objects.get(name__iexact="openai")
    except AIProvider.DoesNotExist:
        printer.red("AIProvider 'openai' does not exist.")
        openai_provider = None

    try:
        google_provider = AIProvider.objects.get(name__iexact="google")
    except AIProvider.DoesNotExist:
        printer.red("AIProvider 'google' does not exist.")
        google_provider = None

    if openai_provider:
        for model in openai_models_objects:
            _upsert_language_model(openai_provider, model, "OpenAI")

    if google_provider:
        for model in google_models_objects:
            _upsert_language_model(google_provider, model, "Google")

    printer.success("All LLMs are now in the DB!")
    return {model["slug"] for model in openai_models_objects + google_models_objects}


def sync_language_models_and_agents():
    catalog_slugs = check_models_for_providers()
    replacement = LanguageModel.objects.filter(slug="gpt-6.1-sol").first()
    if replacement:
        Agent.objects.filter(llm__slug="gpt-6-sol").update(
            llm=replacement,
            model_slug=replacement.slug,
        )
    extra = LanguageModel.objects.exclude(slug__in=catalog_slugs)
    removed = extra.count()
    extra.delete()

    default_llm = LanguageModel.objects.filter(slug="gpt-6-luna").first()
    assigned = 0
    if default_llm:
        assigned = Agent.objects.filter(llm__isnull=True).update(
            llm=default_llm,
            model_slug=default_llm.slug,
        )
    from api.ai_layers.cache_utils import bump_agent_list_version_for_all_users

    bump_agent_list_version_for_all_users()
    return {
        "removed": removed,
        "assigned": assigned,
        "model_slug": default_llm.slug if default_llm else None,
    }

def answer_agent_inquiry(agent_slug: str, context: str, user_message: str):
    """
    Answer an user message based on the agent configuration
    """
    agent = Agent.objects.get(slug=agent_slug)
    answer = agent.answer(context=context, user_message=user_message)
    return answer

def generate_agent_profile_picture(agent_id: int):
    """
    Generate a profile picture for the agent
    """
    printer.blue(f"Generating profile picture for agent with id {agent_id}")
    agent = Agent.objects.get(id=agent_id)
    prompt = agent.format_prompt(context="This is a test prompt")

    _system = f"""You are an artist, designer and web developer. Your task is to provide the description of an antropomorphic representation of an AI Agent based in the system prompt of that AI Agent.
    
    This is the system prompt of the AI agent:
    ---
    {prompt}
    ---

    Based on the description above, generate a  60 words (max) description of a movie characters representing the AI agent in a frontal view to the camera in an artistical way.
    """

    from api.privacy.scope import using_privacy_organization

    with using_privacy_organization(agent.organization_id):
        prompt = create_completion_openai(
            system_prompt=_system,
            user_message="",
            model="gpt-4o-mini",
        )

        image_url = generate_image(prompt, model="dall-e-3", size="1024x1024")
    agent.profile_picture_url = image_url
    agent.save()
    printer.cyan(f"Profile picture generated for agent {agent.name}")
    return image_url
