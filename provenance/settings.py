"""Connection settings accepted by the standalone provenance clients."""

from __future__ import annotations

from dataclasses import dataclass

OPENAI_DEFAULT_BASE_URL = "https://api.openai.com/v1"
OPENAI_DEFAULT_TIMEOUT = 30.0
CMD_DEFAULT_MAX_IMAGES = 1
CMD_MAX_IMAGES_CEILING = 5
SIGHTENGINE_ENDPOINT = "https://api.sightengine.com/1.0/check.json"
# One-shot genai endpoint; the model selector is sent as the "models" field.
SIGHTENGINE_MODEL = "genai"


@dataclass(frozen=True, slots=True)
class OpenAISettings:
    api_key: str = ""
    api_base: str = OPENAI_DEFAULT_BASE_URL
    timeout_seconds: float = OPENAI_DEFAULT_TIMEOUT
    proxy: str = ""
    use_env_proxy: bool = True
    ssl_verify: bool = True
    ca_bundle: str = ""


@dataclass(frozen=True, slots=True)
class SightengineSettings:
    enabled: bool = False
    api_user: str = ""
    api_secret: str = ""
