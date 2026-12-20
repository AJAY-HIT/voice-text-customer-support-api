import io
import secrets
import struct
import wave
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

import httpx
from fastapi import Depends, FastAPI, File, HTTPException, Request, Security, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import APIKeyHeader
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .config import Settings
from .providers import ProviderError, Providers
from .support import demo_reply, sentiment

STATIC = Path(__file__).with_name("static")
MAX_SECONDS = 45
MAX_WAV = 48000 * 2 * MAX_SECONDS + 65536
api_header = APIKeyHeader(name="X-API-Key", auto_error=False)


class TextRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    message: str = Field(min_length=1, max_length=2000)
    speak: bool = False


class Answer(BaseModel):
    request_id: str
    channel: Literal["text", "voice"]
    transcript: str
    sentiment: Literal["positive", "negative", "neutral"]
    style: str
    reply: str
    engine: Literal["demo", "openrouter"]
    playback: Literal["none", "browser", "google", "unavailable"]
    audio_mp3_base64: str | None = None
    storage: Literal["disabled", "saved", "failed"]
    warnings: list[str]


class LimitBody:
    """Bound the request before JSON or multipart parsing, including chunked bodies."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await self.app(scope, receive, send)
        limit = MAX_WAV + 65536 if scope["path"].rstrip("/").endswith("/voice") else 32768
        buf = bytearray()
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            if len(buf) + len(event["body"]) > limit:
                return await JSONResponse({"detail": "Request too large."}, 413)(scope, receive, send)
            buf.extend(event["body"])
            if not event.get("more_body"):
                break

        async def replay():
            nonlocal buf
            if buf is None:
                return await receive()
            data, buf = buf, None
            return {"type": "http.request", "body": bytes(data), "more_body": False}

        await self.app(scope, replay, send)


def validate_wav(data: bytes):
    if len(data) > MAX_WAV:
        raise HTTPException(413, "WAV exceeds the recording size limit.")
    try:
        with wave.open(io.BytesIO(data), "rb") as reader:
            rate, frames = reader.getframerate(), reader.getnframes()
            if (reader.getnchannels() != 1 or reader.getsampwidth() != 2 or
                    reader.getcomptype() != "NONE" or not 8000 <= rate <= 48000):
                raise ValueError
            if frames < rate / 4 or frames > rate * MAX_SECONDS:
                raise HTTPException(422, "Record between 0.25 and 45 seconds.")
            if len(reader.readframes(frames)) != frames * 2:
                raise ValueError
    except (wave.Error, EOFError, ValueError, struct.error, OverflowError, OSError):
        raise HTTPException(415, "Use a valid mono 16-bit PCM WAV at 8–48 kHz.") from None


def respond(text: str, channel: str, speak: bool, providers: Providers) -> Answer:
    cfg = providers.settings
    tone = sentiment(text)
    if cfg.reply_mode == "openrouter":
        try:
            reply = providers.complete(text, tone)
        except ProviderError:
            raise HTTPException(502, "OpenRouter could not produce an answer. Check the model and credentials.") from None
    else:
        reply = demo_reply(text, tone)
    warnings = []
    audio = None
    playback = cfg.speech_mode if speak else "none"
    if playback == "google":
        try:
            audio = providers.synthesize(reply)
        except ProviderError:
            playback = "unavailable"
            warnings.append("Google speech playback is unavailable. The text reply is still available.")
    event = dict(request_id=uuid4().hex, channel=channel, sentiment=tone.name,
                 style=tone.style, engine=cfg.reply_mode, playback=playback)
    storage = "disabled"
    if cfg.firestore_enabled:
        fields = event.copy()
        if cfg.store_transcripts:
            fields.update(transcript=text, reply=reply)
        try:
            providers.save(fields)
            storage = "saved"
        except ProviderError:
            storage = "failed"
            warnings.append("The interaction could not be saved to Firestore.")
    return Answer(**event, transcript=text, reply=reply, audio_mp3_base64=audio,
                  storage=storage, warnings=warnings)


def create_app(settings: Settings | None = None, transport=None) -> FastAPI:
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        with httpx.Client(timeout=httpx.Timeout(45, connect=8), transport=transport,
                          trust_env=cfg.google_needed or cfg.reply_mode == "openrouter") as client:
            app.state.providers = Providers(cfg, client)
            yield

    app = FastAPI(title="Relay · Voice and Text Customer Support API", version="1.0.0",
                  description="Single-turn English support. Use X-API-Key when enabled.", lifespan=lifespan)
    app.add_middleware(LimitBody)

    @app.middleware("http")
    async def privacy_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        return JSONResponse({"detail": "Check the request format. Send 1–2000 characters or a WAV file named audio."}, 422)

    def connect(request: Request, key: Annotated[str | None, Security(api_header)] = None):
        expected = cfg.support_api_key.get_secret_value()
        if expected and not secrets.compare_digest((key or "").encode(), expected.encode()):
            raise HTTPException(401, "Enter a valid support API key.")
        return request.app.state.providers

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(STATIC / "index.html")

    @app.get("/health")
    def health():
        """Configuration summary only. Does not contact or bill any service."""
        return dict(status="ok", engine=cfg.reply_mode, speech=cfg.speech_mode,
                    language=cfg.speech_language, firestore=cfg.firestore_enabled,
                    transcripts=cfg.store_transcripts, key_required=bool(cfg.support_api_key.get_secret_value()))

    @app.post("/v1/support/text", response_model=Answer)
    def text_support(body: TextRequest, providers: Providers = Depends(connect)):
        """Generate a reply. Set speak=true to request playback."""
        return respond(body.message, "text", body.speak, providers)

    @app.post("/v1/support/voice", response_model=Answer)
    def voice_support(audio: Annotated[UploadFile, File(description="Mono PCM16 WAV, 8–48 kHz, ≤45 s")],
                      providers: Providers = Depends(connect)):
        """Transcribe a WAV with Google Speech-to-Text and request a spoken reply."""
        if cfg.speech_mode != "google":
            raise HTTPException(503, "Set SPEECH_MODE=google to use WAV input. Browser dictation uses the text route.")
        data = audio.file.read(MAX_WAV + 1)
        validate_wav(data)
        try:
            transcript = providers.transcribe(data)
        except ProviderError:
            raise HTTPException(502, "Google could not transcribe this recording. Check the audio and cloud setup.") from None
        if not transcript:
            raise HTTPException(422, "No speech detected. Try a clearer recording.")
        if len(transcript) > 2000:
            raise HTTPException(422, "Transcript exceeds 2000 characters.")
        return respond(transcript, "voice", True, providers)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
