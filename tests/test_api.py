import base64
import io
import json
import os
import unittest
import wave
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app
from app.providers import CHAT, RECOGNIZE, SYNTHESIZE, Providers
from app.support import sentiment

KEY = "local-test-only-" + "x" * 16
HEADERS = {"X-API-Key": KEY}
TEXT = "/v1/support/text"
VOICE = "/v1/support/voice"


def wav(seconds=1, channels=1, rate=16000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
        w.writeframes(bytes(int(seconds * rate) * 2 * channels))
    return buf.getvalue()


def config(**kwargs):
    with patch.dict(os.environ, {}, clear=True):
        return Settings(_env_file=None, **kwargs)


def upload(client, data):
    return client.post(VOICE, headers=HEADERS, files={"audio": ("sample.wav", data, "audio/wav")})


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.client = self.enterContext(TestClient(create_app(config())))

    def test_schema_and_ui(self):
        self.assertIn("Support playground", self.client.get("/").text)
        self.assertIn("capture", self.client.get("/static/ui.js").text)
        self.assertEqual(set(self.client.get("/openapi.json").json()["paths"]), {TEXT, VOICE, "/health"})

    def test_complaint(self):
        r = self.client.post(TEXT, json={"message": " I was charged twice! ", "speak": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["cache-control"], "no-store")
        data = r.json()
        self.assertEqual(data["sentiment"], "negative")
        self.assertEqual(data["style"], "Empathetic")
        self.assertEqual(data["storage"], "disabled")
        self.assertEqual(data["playback"], "browser")
        self.assertIn("billing", data["reply"])

    def test_sentiment_examples(self):
        for msg, label in [
            ("Not happy", "negative"), ("I'm not frustrated.", "positive"),
            ("Thanks, but the order never arrived", "negative"),
            ("How do I track my order?", "neutral"), ("Excellent service!", "positive"),
            ("It doesn't work", "negative"), ("It's not good.", "negative"),
        ]:
            with self.subTest(message=msg):
                self.assertEqual(sentiment(msg).name, label)

    def test_invalid_text(self):
        for msg in ["   ", None, "private-data" * 200]:
            response = self.client.post(TEXT, json={"message": msg})
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("private-data", response.text)

    def test_large_body(self):
        self.assertEqual(self.client.post(TEXT, content=b"x" * 33000).status_code, 413)

    def test_demo_voice_explains_setup(self):
        self.assertEqual(upload(self.client, wav()).status_code, 503)

    def test_missing_cloud_config(self):
        with self.assertRaises(ValidationError):
            config(reply_mode="openrouter", openrouter_model="test", openrouter_api_key="private")
        with self.assertRaises(ValidationError):
            config(firestore_enabled=True, support_api_key=KEY)

    def test_key_required(self):
        with TestClient(create_app(config(support_api_key=KEY))) as c:
            self.assertNotIn(KEY, c.get("/health").text)
            self.assertEqual(c.post(TEXT, json={"message": "Hello"}).status_code, 401)
            self.assertEqual(c.post(TEXT, headers=HEADERS, json={"message": "Hello"}).status_code, 200)


class CloudTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.fail = set()
        self.stt = {"results": [
            {"alternatives": [{"transcript": "I was charged twice."}]},
            {"alternatives": [{"transcript": "Please help!"}]},
        ]}
        self.settings = config(google_cloud_project="relay-test", support_api_key=KEY,
                               openrouter_api_key="mock-token", openrouter_model="mock/model",
                               reply_mode="openrouter", speech_mode="google", firestore_enabled=True)
        self.enterContext(patch.object(Providers, "google_headers", return_value={"authorization": "Bearer mock-google"}))
        app = create_app(self.settings, transport=httpx.MockTransport(self.handle))
        self.client = self.enterContext(TestClient(app))

    def handle(self, req):
        url = str(req.url)
        body = json.loads(req.content)
        self.calls.append((url, body))
        if url in self.fail:
            return httpx.Response(403, json={"error": "private-debug-info"})
        if url == CHAT:
            self.assertEqual(req.headers["authorization"], "Bearer mock-token")
            return httpx.Response(200, json={"choices": [{"message": {"content": "Sorry. Please check billing."}}]})
        self.assertEqual(req.headers["authorization"], "Bearer mock-google")
        if url == RECOGNIZE:
            return httpx.Response(200, json=self.stt)
        if url == SYNTHESIZE:
            return httpx.Response(200, json={"audioContent": "SUQz"})
        self.assertEqual(url, self.firestore_url)
        return httpx.Response(200, json={"name": "support_events/example"})

    firestore_url = "https://firestore.googleapis.com/v1/projects/relay-test/databases/(default)/documents/support_events"

    def test_full_voice_contract(self):
        audio = wav()
        response = upload(self.client, audio)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["transcript"], "I was charged twice. Please help!")
        self.assertEqual(result["playback"], "google")
        self.assertEqual(result["audio_mp3_base64"], "SUQz")
        self.assertEqual(result["storage"], "saved")
        self.assertEqual([x[0] for x in self.calls], [RECOGNIZE, CHAT, SYNTHESIZE, self.firestore_url])
        self.assertEqual(base64.b64decode(self.calls[0][1]["audio"]["content"]), audio)
        messages = self.calls[1][1]["messages"]
        self.assertIn("negative", messages[0]["content"])
        self.assertEqual(messages[1]["content"], result["transcript"])
        self.assertEqual(self.calls[2][1]["input"]["text"], result["reply"])
        fields = self.calls[3][1]["fields"]
        self.assertEqual(fields["request_id"]["stringValue"], result["request_id"])
        self.assertNotIn("transcript", fields)
        self.assertNotIn("reply", fields)
        self.assertNotIn("audio", fields)

    def test_opt_in_text_storage(self):
        self.settings.store_transcripts = True
        r = self.client.post(TEXT, headers=HEADERS, json={"message": "Thanks!"})
        self.assertEqual([x[0] for x in self.calls], [CHAT, self.firestore_url])
        self.assertEqual(r.json()["sentiment"], "positive")
        self.assertEqual(self.calls[-1][1]["fields"]["transcript"]["stringValue"], "Thanks!")

    def test_wav_rejections_are_local(self):
        for sample, code in [(b"bad", 415), (wav(channels=2), 415), (wav(rate=6000), 415),
                             (wav()[:-10], 415), (wav(46), 422), (wav(0.1), 422),
                             (b"x" * 4500000, 413)]:
            self.assertEqual(upload(self.client, sample).status_code, code)
        self.assertFalse(self.calls)

    def test_silence(self):
        self.stt = {}
        self.assertEqual(upload(self.client, wav()).status_code, 422)
        self.assertEqual(len(self.calls), 1)

    def test_no_cloud_call_without_key(self):
        response = self.client.post(VOICE, files={"audio": ("voice.wav", wav())})
        self.assertEqual(response.status_code, 401)
        self.assertFalse(self.calls)

    def test_optional_failures_keep_text(self):
        self.fail.update([SYNTHESIZE, self.firestore_url])
        r = upload(self.client, wav())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["playback"], "unavailable")
        self.assertEqual(r.json()["storage"], "failed")
        self.assertEqual(len(r.json()["warnings"]), 2)
        self.assertIn("billing", r.json()["reply"])
        self.assertNotIn("private-debug-info", r.text)

    def test_model_failure(self):
        self.fail.add(CHAT)
        r = upload(self.client, wav())
        self.assertEqual(r.status_code, 502)
        self.assertEqual(len(self.calls), 2)
        self.assertNotIn("private-debug-info", r.text)

    def test_transcription_failure(self):
        self.fail.add(RECOGNIZE)
        self.assertEqual(upload(self.client, wav()).status_code, 502)
        self.assertEqual(len(self.calls), 1)


if __name__ == "__main__":
    unittest.main()
