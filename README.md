# Relay · Voice and Text Customer Support API

A single-turn FastAPI service that answers English customer requests. Send text or record a short voice message, inspect the estimated sentiment, and play the reply. The web playground and API documentation run on the same server.

**Try it first.** Start the demo below. Select **Billing** and click **Generate reply**. The duplicate-charge example should produce a negative label and an empathetic reply. Compare **Delivery** and **Feedback** to see the tone change.

| Feature | Default demo | Configured integrations |
| --- | --- | --- |
| Input | Typed text or browser dictation | Google Cloud Speech-to-Text for WAV recordings |
| Sentiment | Local English phrase and negation rules | Same rules guide the LLM prompt |
| Answer | Templates for billing, returns, access and delivery | OpenRouter chat completions with your chosen model |
| Playback | Browser speech synthesis | Google Cloud Text-to-Speech MP3 in the browser |
| Persistence | Off | Firestore event metadata, optional transcript and reply |

The demo's text path works without external services. Browser dictation and playback depend on browser support and may use an online speech provider. The WAV endpoint requires Google speech. No credentials are included.

## Quick start

Use Python 3.12. Open a terminal in the extracted folder containing this README.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

**Linux or macOS**

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

Open the [playground](http://127.0.0.1:8000/) or [Swagger UI](http://127.0.0.1:8000/docs). Use Ctrl+C to stop the server. On Windows, use `.\.venv\Scripts\python.exe` in place of `python` in the following commands.

For browser dictation, select **Voice → Start dictation**, allow microphone access, speak, review the transcript, then generate a reply. Select **Play reply** for browser speech. If dictation is unavailable, use typed input or configure Google speech for audio uploads. Use synthetic examples and avoid personal information.

## Pipeline

```mermaid
flowchart TD
    A[Text or browser dictation] --> B[Text validation]
    C[Recording or WAV upload] --> D[PCM validation]
    D --> E[Google Speech-to-Text]
    E --> F[English sentiment rules]
    B --> F
    F --> G{Reply engine}
    G --> H[OpenRouter with tone guidance]
    G --> I[Demo templates]
    H --> J[Reply]
    I --> J
    J --> K[Optional Google MP3 synthesis]
    J --> L[Optional Firestore event]
    J --> M[Text and playback controls]
    K --> M
```

The classifier takes the longest matching phrase, adjusts for nearby negation and downweights earlier cues after a contrast such as “but”. Negative messages prompt empathy, neutral messages get direct guidance, and positive messages get a warm acknowledgment. The classifier sees the transcript only. It does not analyze vocal pitch or infer emotion from audio. Sarcasm, mixed feelings and unfamiliar phrases can be misclassified. Inspect or extend the cues in [app/support.py](app/support.py).

## Enable cloud services

Enable each integration independently. Start with one at a time to make setup errors easier to isolate. Providers can charge for requests.

1. Copy `.env.example` to `.env` in the project root. In PowerShell use `Copy-Item .env.example .env`. In Bash use `cp .env.example .env`.
2. Generate a private access key with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Set `SUPPORT_API_KEY` to that value in the local file. Any cloud feature requires this key. Enter only this key in the playground or Swagger's **Authorize** box. Provider keys stay on the server.
3. Edit the chosen settings below and restart Uvicorn. The [health endpoint](http://127.0.0.1:8000/health) shows configured modes without contacting providers.

### OpenRouter

Get an [OpenRouter key](https://openrouter.ai/keys) and copy a chat-capable model ID from the [model catalog](https://openrouter.ai/models). Set `REPLY_MODE=openrouter`, `OPENROUTER_API_KEY` and `OPENROUTER_MODEL`. A test text request should return `engine: openrouter`. Check the chosen model's availability and spend settings before use. The server sends the customer text and a tone instruction to the [chat completions API](https://openrouter.ai/docs/api/reference/overview).

### Google Cloud

1. Install the additional dependency with `python -m pip install -r requirements-cloud.txt`. Set `GOOGLE_CLOUD_PROJECT` to the project ID. Use a project with the necessary services and billing configured.
2. For local development, install the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install). Authenticate with [Application Default Credentials](https://cloud.google.com/docs/authentication/provide-credentials-adc). Replace PROJECT_ID with the same project ID.

```bash
gcloud auth application-default login
gcloud auth application-default set-quota-project PROJECT_ID
gcloud services enable speech.googleapis.com texttospeech.googleapis.com firestore.googleapis.com --project PROJECT_ID
```

3. Use an identity authorized to consume the enabled APIs and create Firestore documents if storage is enabled. Use an attached service account on Google Cloud. Keep credentials outside this repository.
4. For voice, set `SPEECH_MODE=google`. Use `SPEECH_LANGUAGE=en-IN` (default), `en-GB` or `en-US`. Record on localhost or HTTPS, or upload a WAV. Review the clip and click **Send recording**. Expect a transcript, reply and MP3 player. The server sends the WAV to [Speech-to-Text](https://cloud.google.com/speech-to-text/docs/reference/rest/v1/speech/recognize) and the reply to [Text-to-Speech](https://cloud.google.com/text-to-speech/docs/reference/rest/v1/text/synthesize). Playback takes place on the client.
5. For storage, create a Firestore Native mode database named `(default)` and set `FIRESTORE_ENABLED=true`. Each successful response attempts to [create one document](https://firebase.google.com/docs/firestore/reference/rest/v1/projects.databases.documents/createDocument) in `support_events`. Look for the returned request ID in the document fields. Metadata includes timestamp, channel, reply style, estimated sentiment, engine and playback mode. Raw audio is never stored in Firestore. `STORE_TRANSCRIPTS=true` additionally saves the text and reply. Leave it off unless you have consent and an appropriate retention policy.

**Test the full integration.** Enable Google speech, OpenRouter and Firestore. Record “My order never arrived.” Expect `channel=voice`, `sentiment=negative`, `engine=openrouter`, `playback=google`, `storage=saved` and an empty warnings list. Play the MP3 and verify the Firestore event. Automated tests simulate these services and do not validate live credentials.

## REST examples

| Route | Input | Result |
| --- | --- | --- |
| GET /health | None | Mode summary and whether a key is required |
| POST /v1/support/text | JSON message, 1–2000 characters, optional boolean speak | Text and optional playback |
| POST /v1/support/voice | Multipart field audio, mono 16-bit PCM WAV at 8–48 kHz, 0.25–45 seconds | Transcript, answer and requested Google MP3 |

In Bash, run this in demo mode. For authenticated text requests add the same X-API-Key header used in the voice example.

```bash
curl -s http://127.0.0.1:8000/v1/support/text \
  -H 'Content-Type: application/json' \
  -d '{"message":"My order never arrived.","speak":true}'
```

For Google voice mode, set the shell variable SUPPORT_API_KEY to the same private key as the server. The shell does not automatically load the local .env file.

```bash
curl -s http://127.0.0.1:8000/v1/support/voice \
  -H "X-API-Key: $SUPPORT_API_KEY" \
  -F "audio=@sample.wav;type=audio/wav" > response.json
python -c "import json,base64,pathlib; d=json.load(open('response.json',encoding='utf-8')); print(d.get('reply'), d.get('warnings',d.get('detail'))); a=d.get('audio_mp3_base64'); a and pathlib.Path('reply.mp3').write_bytes(base64.b64decode(a))"
```

The API returns a unique request ID, transcript, sentiment, style, engine, channel, reply, playback mode, optional base64 MP3, storage status and warnings. A browser-mode reply uses the client's speech engine and has no MP3. Each request is independent.

| Issue | What to check |
| --- | --- |
| 401 | Supply the server's X-API-Key, distinct from the OpenRouter key. |
| 413 or 415 | Shorten the recording or export mono 16-bit PCM WAV. Renaming an MP3 does not convert it. |
| 422 | Check message length, multipart field name, speech clarity and duration. |
| 502 | Check the selected model, Google ADC, enabled APIs, billing and provider access. |
| 503 on voice | Set SPEECH_MODE=google or use browser dictation with the text API. |
| 200 with warnings | A reply was generated but playback or storage failed. Inspect playback and storage before assuming success. |

## Development

Run `python -m unittest discover -s tests -v` for the API suite. It uses a mock HTTP transport and fake Google credentials. For an additional check, start a default demo server and run `node tests/playground.mjs` with Node 22.12+ in another terminal. This exercises the UI handlers using a DOM test double and checks WAV encoding. Test the microphone and speakers separately on the target device.

Docker option for a local demo:

```bash
docker build -t relay-support .
docker run --rm -p 127.0.0.1:8000:8080 relay-support
```

The Docker image excludes credentials. Local host ADC is not automatically available inside the container.

## Scope and privacy

This is a portfolio prototype. It cannot look up customer accounts, process refunds or create tickets. A generated answer can be wrong. Review replies before acting on them. The shared key is intended for trusted testers. Before a public deployment, add per-user authentication, rate limits and cost controls, HTTPS, retention controls, abuse monitoring and human escalation. Avoid logging request bodies. Review the data policies of your speech and model providers before sending any real customer data.

## Community and license

[How to contribute](CONTRIBUTING.md) · [Report a security concern](SECURITY.md) · [MIT license](LICENSE)
