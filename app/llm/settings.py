"""LLM settings and the provider they describe."""

from dataclasses import dataclass
from typing import Annotated, Literal

import httpx2
from pydantic import AfterValidator, BaseModel, SecretStr

from app.llm.claude import ClaudeProvider
from app.llm.demo import DemoProvider
from app.llm.errors import KeyMissingError
from app.llm.openai_compatible import GEMINI_URL, OPENAI_URL, OpenAiProvider
from app.llm.prices import Price
from app.llm.provider import Provider, Report

SECTION = "llm"
ANSWER_TIMEOUT = 900.0  # seconds; see MAX_TOKENS in claude.py

ProviderName = Literal["claude", "openai", "gemini", "demo"]

# The kinds of stages that may have a model of their own. The stories get the main model.
STORIES = "stories"
CHEAPER_KINDS = ("recognition", "events", "assessment")


@dataclass(frozen=True)
class Service:
    """A real provider as the settings page shows it."""

    label: str
    models: tuple[str, ...]  # suggestions; the first one is the default


SERVICES: dict[str, Service] = {
    "claude": Service(
        "Claude (Anthropic)", ("claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5")
    ),
    "openai": Service("OpenAI", ("gpt-6.3-astra", "gpt-6.2-sol")),
    "gemini": Service("Gemini (Google)", ("gemini-helium", "gemini-4-carbon")),
}


def _check_key(key: SecretStr) -> SecretStr:
    # Anything else cannot be sent in an HTTP header.
    if not all("!" <= char <= "~" for char in key.get_secret_value()):
        raise ValueError("the key has unexpected characters")
    return key


Key = Annotated[SecretStr, AfterValidator(_check_key)]


class LlmSettings(BaseModel):
    """The chosen provider, and a model and a key for each. An empty key means not set."""

    provider: ProviderName = "claude"
    claude_model: str = SERVICES["claude"].models[0]
    claude_key: Key = SecretStr("")
    openai_model: str = SERVICES["openai"].models[0]
    openai_key: Key = SecretStr("")
    gemini_model: str = SERVICES["gemini"].models[0]
    gemini_key: Key = SecretStr("")
    # By "<service>_<kind>". A kind that is not here uses the main model of the service.
    stage_models: dict[str, str] = {
        "claude_recognition": "claude-haiku-5-5",
        "claude_events": "claude-sonnet-5-6",
    }
    prices: dict[str, Price] = {}  # by model, only where they differ from KNOWN_PRICES


def has_key(settings: LlmSettings) -> bool:
    """Whether the chosen provider has the key it needs. The demo provider needs none."""
    name = settings.provider
    return name == "demo" or bool(getattr(settings, f"{name}_key").get_secret_value())


def choose_model(settings: LlmSettings, kind: str) -> str:
    """Return the model of the chosen service for a kind of stages; empty for the demo provider."""
    name = settings.provider
    main_model = getattr(settings, f"{name}_model", "")
    return settings.stage_models.get(f"{name}_{kind}") or main_model


def create_provider(
    settings: LlmSettings,
    kind: str = STORIES,
    timeout: float = ANSWER_TIMEOUT,
    transport: httpx2.BaseTransport | None = None,
    report: Report = lambda usage: None,
) -> Provider:
    """Build the chosen provider for a kind of stages. Raises KeyMissingError when it has no key.

    report gets the usage of every answer that is billed. The demo provider costs nothing.
    """
    name = settings.provider
    if name == "demo":
        return DemoProvider()
    if not has_key(settings):
        raise KeyMissingError
    key: str = getattr(settings, f"{name}_key").get_secret_value()
    model = choose_model(settings, kind)
    if name == "claude":
        return ClaudeProvider(key, model, timeout, transport, report)
    url = OPENAI_URL if name == "openai" else GEMINI_URL
    return OpenAiProvider(name, url, key, model, timeout, transport, report)
