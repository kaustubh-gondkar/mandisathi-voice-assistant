"""Environment-driven settings; no network clients are constructed here."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    agmarknet_api_key: str = ""
    agmarknet_url: str = (
        "https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070"
    )
    agmarknet_timeout_seconds: float = Field(default=10.0, gt=0)
    agmarknet_cache_ttl_seconds: int = Field(default=300, gt=0)
    agmarknet_cache_size: int = Field(default=256, gt=0)
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "openai/gpt-6-luna"
