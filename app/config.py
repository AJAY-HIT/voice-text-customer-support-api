from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True, env_ignore_empty=True)
    reply_mode: Literal["demo", "openrouter"] = "demo"
    speech_mode: Literal["browser", "google"] = "browser"
    firestore_enabled: bool = False
    store_transcripts: bool = False
    google_cloud_project: str = Field(default="", pattern=r"^([a-z][a-z0-9-]{4,28}[a-z0-9])?$")
    speech_language: Literal["en-IN", "en-US", "en-GB"] = "en-IN"
    openrouter_model: str = ""
    openrouter_api_key: SecretStr = SecretStr("")
    support_api_key: SecretStr = SecretStr("")

    @property
    def google_needed(self):
        return self.speech_mode == "google" or self.firestore_enabled

    @model_validator(mode="after")
    def validate_config(self):
        if self.google_needed and not self.google_cloud_project:
            raise ValueError("Set GOOGLE_CLOUD_PROJECT to your project ID.")
        if self.reply_mode == "openrouter" and not (
            self.openrouter_api_key.get_secret_value().strip() and self.openrouter_model.strip()
        ):
            raise ValueError("Set OPENROUTER_API_KEY and OPENROUTER_MODEL.")
        key = self.support_api_key.get_secret_value()
        if self.google_needed or self.reply_mode == "openrouter" or key:
            if len(key) < 24 or not key.isascii() or not key.isprintable() or " " in key:
                raise ValueError("Set SUPPORT_API_KEY to at least 24 printable ASCII characters without spaces.")
        if self.store_transcripts and not self.firestore_enabled:
            raise ValueError("STORE_TRANSCRIPTS requires FIRESTORE_ENABLED.")
        return self
