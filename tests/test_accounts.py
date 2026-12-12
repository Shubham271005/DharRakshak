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
    check(client, first)
    check(client, first)
    fake_model.confidence = 0.1
    check(client, second)
    assert not client.get("/api/account/me", headers=neighbour[0]).json()["alerts"]
    fake_model.confidence = 0.95
    check(client, second)
    check(client, first)
    for headers, _ in [first, second, neighbour, opted_out]:
        messages = client.get("/api/account/me", headers=headers).json()["alerts"]
        assert len(messages) == 1
        assert "Wet conditions" in messages[0]["message"]
    assert not client.get("/api/account/me", headers=distant[0]).json()["alerts"]
    while warnings.deliver_one():
        pass
    assert sorted(sent) == ["+919000000001", "+919000000002", "+919000000003"]
    with connect() as db:
        assert db.execute("SELECT count(*) FROM warnings WHERE delivery='accepted'").fetchone()[0] == 3
