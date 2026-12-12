import time
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient
from twilio.request_validator import RequestValidator

from backend import phone


@pytest.fixture
def dial(monkeypatch):
    base = "https://demo.example"
    monkeypatch.setenv("PHONE_PUBLIC_URL", base)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "test")
    with TestClient(phone.app) as client:
        def post(step, sid="CA123", **fields):
            path = "/phone/" + step
            data = {"CallSid": sid, **fields}
            signature = RequestValidator("test").compute_signature(base + path, data)
            result = client.post(path, data=data, headers={"X-Twilio-Signature": signature})
            assert result.is_success
            return ElementTree.fromstring(result.content) if result.content else None

        assert client.post("/phone/start", data={"CallSid": "x"}).status_code == 403
        yield post
    phone.calls.clear()


def poll(dial):
    for _ in range(100):
        result = dial("poll")
        if result.find("Redirect") is None:
            return result
        time.sleep(0.01)
    pytest.fail("no answer")


def test_conversation(dial, monkeypatch):
    requests = []

    def complete(messages, **kwargs):
        requests.append(messages)
        return "Check the upper & lower leaves.", "test"

    monkeypatch.setattr(phone.llm, "chat_complete", complete)
    assert dial("start").find("Gather").get("action") == "/phone/language"
    assert dial("language", Digits="2").find("Gather").get("language") == "en-IN"
    for question in ["My wheat is yellow", "What about the stems?"]:
        assert dial("ask", SpeechResult=question).findtext("Redirect") == "/phone/poll"
        result = poll(dial)
        assert result.findtext("Say") == "Check the upper & lower leaves."
        assert len(result.findall("Say")) == (2 if len(requests) == 1 else 1)
    assert requests[1][-3]["content"] == "My wheat is yellow"
    assert "Anonymous phone" in requests[0][2]["content"]
    assert dial("ask", Digits="1").findtext("Say") == "Check the upper & lower leaves."
    assert dial("ask", Digits="0").find("Hangup") is not None
    assert not phone.calls


def test_hindi_and_silence(dial):
    dial("start")
    assert dial("language").find("Gather").get("language") == "hi-IN"
    for _ in range(2):
        assert dial("ask").find("Gather") is not None
    assert dial("ask").find("Hangup") is not None


def test_no_key(dial, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "")
    dial("start")
    dial("language", Digits="1")
    dial("ask", SpeechResult="गेहूं की पत्तियां पीली हैं")
    assert poll(dial).findtext("Say") == phone.PROMPTS["hi"]["error"]
    assert not phone.calls


def test_trial_proxy_without_signature_or_call_sid(monkeypatch):
    monkeypatch.setenv("PHONE_PUBLIC_URL", "https://demo.example")
    monkeypatch.setenv("PHONE_TRIAL_KEY", "a" * 43)
    with TestClient(phone.app) as client:
        assert client.post("/trial/wrong/start").status_code == 403
        start = client.post("/trial/" + "a" * 43 + "/start")
        action = ElementTree.fromstring(start.content).find("Gather").get("action")
        assert action.startswith("https://demo.example/trial-call/")
        answer = client.post(action, data={"Digits": "2"})
        gather = ElementTree.fromstring(answer.content).find("Gather")
        assert gather.get("language") == "en-IN"
        ask = gather.get("action")
        assert client.post(ask, data={"Digits": "0"}).is_success
        assert client.post(ask).status_code == 403


def test_trial_clarifies_then_resolves(monkeypatch):
    monkeypatch.setenv("PHONE_PUBLIC_URL", "https://demo.example")
    monkeypatch.setenv("PHONE_TRIAL_KEY", "b" * 43)
    prompts = []
    replies = iter(["Which crop?", "Is there standing water?", "Clear blocked drains."])

    def complete(messages, **kwargs):
        prompts.append(messages)
        return next(replies), "test"

    monkeypatch.setattr(phone.llm, "chat_complete", complete)
    with TestClient(phone.app) as client:
        start = client.post("/trial/" + "b" * 43 + "/start")
        language = ElementTree.fromstring(start.content).find("Gather").get("action")
        menu = client.post(language, data={"Digits": "2"})
        ask = ElementTree.fromstring(menu.content).find("Gather").get("action")
        for speech in ["Yellow leaves", "Wheat", "Yes"]:
            result = ElementTree.fromstring(client.post(ask, data={"SpeechResult": speech}).content)
            assert result.find("Redirect") is None
            if speech != "Yes":
                assert result.find("Gather/Say") is None
                assert len(result.findall("Say")) == 1
        assert "No more questions" in prompts[-1][2]["content"]
        assert prompts[-1][-2]["content"] == "Is there standing water?"
        assert result.findtext("Say") == "Clear blocked drains."
        assert "DharRakshak" in result.findall("Say")[1].text
        assert result.find("Gather/Say") is not None
        client.post(ask, data={"Digits": "0"})


def test_main_backend_serves_phone(monkeypatch):
    """The Render backend (backend.main) answers Twilio's signed webhook too."""
    from backend.main import app

    base = "https://dharrakshak-api.onrender.com"
    monkeypatch.setenv("PHONE_PUBLIC_URL", base)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "test")
    client = TestClient(app)
    data = {"CallSid": "CA-main"}
    signature = RequestValidator("test").compute_signature(base + "/phone/start", data)
    result = client.post("/phone/start", data=data, headers={"X-Twilio-Signature": signature})
    assert result.status_code == 200
    assert ElementTree.fromstring(result.content).find("Gather") is not None
    assert client.post("/phone/start", data=data).status_code == 403  # unsigned
    phone.calls.clear()
