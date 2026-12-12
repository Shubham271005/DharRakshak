"""Exercise real authentication and weather-aware alerts against isolated test farms."""
import pytest
from fastapi.testclient import TestClient

from backend.db import connect
from backend.main import app
from backend.services import accounts, warnings


@pytest.fixture
def signed_api(db_file, fake_model, monkeypatch):

    def verify(resource, data):
        if resource == "Verifications":
            return "pending"
        return "approved" if data["Code"] == "123456" else "pending"

    monkeypatch.setattr(accounts, "twilio", verify)
    with TestClient(app) as client:
        yield client


def login(client, index):
    phone = {"phone": f"+91900000000{index}"}
    assert client.post("/api/account/send", json=phone).is_success
    result = client.post("/api/account/verify", json={**phone, "code": "123456"})
    assert result.is_success
    return {"Authorization": "Bearer " + result.json()["token"]}


def farm(client, index, lat, sms=True):
    headers = login(client, index)
    location = {"latitude": lat, "longitude": 77.02}
    assert client.post("/api/account/preferences", headers=headers, json={**location, "sms": sms}).is_success
    crop = client.post("/api/crops", headers=headers, json={
        **location, "farmer_id": "farmer-demo-001", "farmer_name": "Test", "crop_type": "tomato",
        "stage": "vegetative", "area_acres": 1, "sowing_date": "2025-01-01", "location_name": "Farm",
    }).json()
    assert crop["farmer_id"] != "farmer-demo-001"
    return headers, crop["crop_id"]


def check(client, farmer):
    headers, crop = farmer
    result = client.post(f"/api/crops/{crop}/analyze", headers=headers,
                         files={"image": ("leaf.png", b"\x89PNG\r\n\x1a\n", "image/png")})
    assert result.is_success, result.text


def test_sessions(signed_api):
    client = signed_api
    assert client.get("/api/crops").status_code == 401
    first, crop = farm(client, 1, 29)
    second = login(client, 2)
    assert client.get("/api/crops", headers=second).json() == []
    assert client.get(f"/api/crops/{crop}", headers=second).status_code == 404
    assert client.get(f"/api/crops/{crop}/history", headers=second).status_code == 404
    assert client.post("/api/account/preferences", headers=second,
                       json={"sms": False, "village": "Sonipat"}).json()["latitude"] == 28.99
    client.post("/api/account/logout", headers=first)
    assert client.get("/api/account/me", headers=first).status_code == 401


def test_otp_attempts_and_replay(signed_api):
    client = signed_api
    phone = {"phone": "+919000000001"}
    assert client.post("/api/account/send", json=phone).is_success
    assert client.post("/api/account/send", json=phone).status_code == 429
    for _ in range(5):
        assert client.post("/api/account/verify", json={**phone, "code": "444444"}).status_code == 400
    assert client.post("/api/account/verify", json={**phone, "code": "123456"}).status_code == 400
    login(client, 2)
    assert client.post("/api/account/verify", json={"phone": "+919000000002", "code": "123456"}).status_code == 400


def test_weather_cluster(signed_api, fake_model, monkeypatch):
    client = signed_api
    first = farm(client, 1, 29)
    second = farm(client, 2, 29.01)
    neighbour = farm(client, 3, 29.02)
    distant = farm(client, 4, 30)
    opted_out = farm(client, 5, 29.01, sms=False)
    sent = []

    def submit(url, **kwargs):
        sent.append(kwargs["data"]["To"])
        return warnings.httpx.Response(201)

    monkeypatch.setattr(warnings.httpx, "post", submit)
    monkeypatch.setenv("TWILIO_MESSAGING_SERVICE_SID", "fake")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "fake")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "fake")
    alerts = lambda farmer: client.get("/api/account/me", headers=farmer[0]).json()["alerts"]

    # An uncertain detection warns nobody.
    fake_model.confidence = 0.1
    check(client, first)
    assert not any(alerts(f) for f in [first, second, neighbour, distant, opted_out])

    # One confident detection warns every other farmer within 5 km, once.
    fake_model.confidence = 0.95
    check(client, first)
    check(client, first)
    for farmer in [second, neighbour, opted_out]:
        messages = alerts(farmer)
        assert len(messages) == 1
        assert "Wet conditions" in messages[0]["message"]
    assert not alerts(first)  # the reporter already sees their own result
    assert not alerts(distant)
    while warnings.deliver_one():
        pass
    assert sorted(sent) == ["+919000000002", "+919000000003"]  # opted-out farmer: in-app only
    with connect() as db:
        assert db.execute("SELECT count(*) FROM warnings WHERE delivery='accepted'").fetchone()[0] == 2


def test_demo_login(signed_api, monkeypatch):
    client = signed_api
    token = client.post("/api/account/demo").json()["token"]
    demo = {"Authorization": "Bearer " + token}
    me = client.get("/api/account/me", headers=demo).json()
    assert me["demo"] is True and me["configured"] == 0  # location is asked first
    crops = client.get("/api/crops", headers=demo).json()
    assert [c["profile"]["crop_id"] for c in crops] == ["crop-demo-001"]
    assert client.get("/api/crops/crop-demo-001/loan", headers=demo).is_success

    monkeypatch.setenv("TWILIO_MESSAGING_SERVICE_SID", "fake")
    saved = client.post("/api/account/preferences", headers=demo,
                        json={"latitude": 29, "longitude": 77.02, "sms": True}).json()
    assert saved["configured"] == 1 and saved["sms"] == 0  # no real number to text

    # A new demo sign-in asks for the location again.
    again = {"Authorization": "Bearer " + client.post("/api/account/demo").json()["token"]}
    assert client.get("/api/account/me", headers=again).json()["configured"] == 0
    assert not client.get("/api/account/me", headers=farm(client, 1, 29)[0]).json()["demo"]


def test_alert_sms_from_plain_number(signed_api, monkeypatch):
    """A Twilio trial has no Messaging Services: alerts go From a plain number."""
    client = signed_api
    reporter, nearby_farmer = farm(client, 1, 29), farm(client, 2, 29.01)
    assert not client.get("/api/account/me", headers=nearby_farmer[0]).json()["sms_available"]
    monkeypatch.setenv("TWILIO_SMS_FROM", "+15550001111")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "fake")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "fake")
    assert client.get("/api/account/me", headers=nearby_farmer[0]).json()["sms_available"]
    sent = []
    monkeypatch.setattr(warnings.httpx, "post", lambda url, **kw: sent.append(kw["data"]) or warnings.httpx.Response(201))
    check(client, reporter)
    while warnings.deliver_one():
        pass
    assert sent == [{"From": "+15550001111", "To": "+919000000002", "Body": sent[0]["Body"]}]
