"""Small synchronous REST adapters. FastAPI runs the handlers in worker threads."""
import base64
import threading
from datetime import datetime, timezone

import httpx

from .config import Settings
from .support import Tone, system_prompt

RECOGNIZE = "https://speech.googleapis.com/v1/speech:recognize"
SYNTHESIZE = "https://texttospeech.googleapis.com/v1/text:synthesize"
CHAT = "https://openrouter.ai/api/v1/chat/completions"


class ProviderError(Exception):
    """Never pass upstream payloads, authorization headers or transcripts to error logs."""


class Providers:
    def __init__(self, settings: Settings, client: httpx.Client):
        self.settings = settings
        self.client = client
        self._lock = threading.Lock()
        self._credentials = None

    def google_headers(self):
        try:
            import google.auth
            from google.auth.transport.requests import Request
            headers = {"x-goog-user-project": self.settings.google_cloud_project}
            with self._lock:
                if self._credentials is None:
                    self._credentials, _ = google.auth.default(
                        scopes=["https://www.googleapis.com/auth/cloud-platform"],
                        quota_project_id=self.settings.google_cloud_project,
                    )
                if not self._credentials.valid:
                    self._credentials.refresh(Request())
                self._credentials.apply(headers)
            return headers
        except Exception as exc:
            raise ProviderError("Google authentication unavailable") from exc

    def post(self, url, body, headers):
        try:
            response = self.client.post(url, json=body, headers=headers)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or "error" in data:
                raise ValueError("Invalid response")
            return data
        except (httpx.HTTPError, ValueError) as exc:
            raise ProviderError("Provider request failed") from exc

    def transcribe(self, wav: bytes) -> str:
        data = self.post(RECOGNIZE, {
            "config": {"languageCode": self.settings.speech_language,
                       "enableAutomaticPunctuation": True},
            "audio": {"content": base64.b64encode(wav).decode("ascii")},
        }, self.google_headers())
        # Google infers the encoding and sample rate from the validated WAV header.
        try:
            segments = [r["alternatives"][0]["transcript"].strip() for r in data.get("results", [])]
            return " ".join(segments).strip()
        except (TypeError, KeyError, IndexError, AttributeError) as exc:
            raise ProviderError("Malformed transcript") from exc

    def complete(self, text: str, tone: Tone) -> str:
        data = self.post(CHAT, {
            "model": self.settings.openrouter_model,
            "messages": [{"role": "system", "content": system_prompt(tone)},
                         {"role": "user", "content": text}],
            "temperature": 0.3, "max_tokens": 300,
        }, {"Authorization": "Bearer " + self.settings.openrouter_api_key.get_secret_value()})
        try:
            choice = data["choices"][0]
            result = choice["message"]["content"].strip()
            if not result or len(result.encode()) > 4800 or choice.get("finish_reason") == "length":
                raise ProviderError("Incomplete answer")
            return result
        except (TypeError, KeyError, IndexError, AttributeError) as exc:
            raise ProviderError("Malformed answer") from exc

    def synthesize(self, reply: str) -> str:
        data = self.post(SYNTHESIZE, {
            "input": {"text": reply},
            "voice": {"languageCode": self.settings.speech_language},
            "audioConfig": {"audioEncoding": "MP3"},
        }, self.google_headers())
        try:
            audio = data["audioContent"]
            if not base64.b64decode(audio, validate=True):
                raise ValueError("Empty audio")
            return audio
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError("Malformed audio") from exc

    def save(self, record: dict):
        project = self.settings.google_cloud_project
        url = (f"https://firestore.googleapis.com/v1/projects/{project}/databases/"
               "(default)/documents/support_events")
        fields = {k: {"stringValue": v} for k, v in record.items()}
        fields["created_at"] = {"timestampValue": datetime.now(timezone.utc).isoformat()}
        self.post(url, {"fields": fields}, self.google_headers())
