"""Phone verification, revocable sessions and nearby warning preferences."""
import hashlib
import os
import secrets
import time

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from backend.db import connect
from backend.services import geocoding, ratelimit

router = APIRouter(prefix="/api/account")


class Phone(BaseModel):
    phone: str = Field(pattern=r"^\+91[6-9][0-9]{9}$")


class Verification(Phone):
    code: str = Field(pattern=r"^[0-9]{4,10}$")


class Preferences(BaseModel):
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    village: str = Field("", max_length=120)
    sms: bool


def twilio(resource, data):
    account = os.getenv("TWILIO_ACCOUNT_SID")
    token = os.getenv("TWILIO_AUTH_TOKEN")
    service = os.getenv("TWILIO_VERIFY_SERVICE_SID")
    if not all((account, token, service)):
        raise HTTPException(503, "SMS verification is not configured.")
    try:
        response = httpx.post(f"https://verify.twilio.com/v2/Services/{service}/{resource}",
                              auth=(account, token), data=data, timeout=10)
        if response.status_code == 429:
            raise HTTPException(429, "Too many attempts. Please try again later.")
        if resource == "VerificationCheck" and response.status_code in (400, 404):
            return "invalid"
        if response.status_code in (400, 403):
            raise HTTPException(400, "Cannot send to this number. The trial requires a verified Indian mobile.")
        response.raise_for_status()
        return response.json()["status"]
    except (httpx.HTTPError, ValueError, KeyError):
        raise HTTPException(503, "SMS verification is unavailable. Please try again.") from None


def limit(request, bucket):
    try:
        ratelimit.check(bucket, request.client.host if request.client else "unknown")
    except ratelimit.RateLimited:
        raise HTTPException(429, "Too many attempts. Please wait a minute.") from None


@router.post("/send")
def send(body: Phone, request: Request):
    limit(request, "otp_send")
    now = int(time.time())
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM challenges WHERE started < ?", (now - 600,))
        row = db.execute("SELECT started FROM challenges WHERE phone=?", (body.phone,)).fetchone()
        if row and row["started"] > now - 60:
            raise HTTPException(429, "Wait a minute before requesting another code.")
        db.execute("REPLACE INTO challenges VALUES (?, ?, 0)", (body.phone, now))
    if twilio("Verifications", {"To": body.phone, "Channel": "sms"}) != "pending":
        raise HTTPException(503, "Could not start verification.")
    return {"sent": True}


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


@router.post("/verify")
def verify(body: Verification, request: Request):
    limit(request, "otp_check")
    now = int(time.time())
    with connect() as db:
        challenge = db.execute(
            """UPDATE challenges SET attempts=attempts+1
               WHERE phone=? AND started>? AND attempts<5 RETURNING started""",
            (body.phone, now - 600),
        ).fetchone()
    if not challenge:
        raise HTTPException(400, "Request a new code.")
    if twilio("VerificationCheck", {"To": body.phone, "Code": body.code}) != "approved":
        raise HTTPException(400, "Incorrect or expired code.")
    token = secrets.token_urlsafe(32)
    with connect() as db:
        if not db.execute("DELETE FROM challenges WHERE phone=? AND started=?",
                          (body.phone, challenge["started"])).rowcount:
            raise HTTPException(400, "Request a new code.")
        row = db.execute("SELECT farmer_id FROM accounts WHERE phone=?", (body.phone,)).fetchone()
        if row:
            owner = row["farmer_id"]
        else:
            owner = secrets.token_hex(16)
            db.execute("INSERT INTO farmers(farmer_id,name) VALUES (?, 'Farmer')", (owner,))
            db.execute("INSERT INTO accounts(farmer_id,phone) VALUES (?,?)", (owner, body.phone))
        db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
        db.execute("INSERT INTO sessions VALUES (?,?,?)", (digest(token), owner, now + 7 * 86400))
    return {"token": token}


DEMO_PHONE = "demo"  # placeholder; the demo account never receives SMS


@router.post("/demo")
def demo(request: Request):
    """Sign in as the shared demo farmer (sample crop, loan and history), no OTP.
    Location is asked again on every demo sign-in."""
    from backend.repository import DEMO_FARMER_ID

    limit(request, "otp_check")
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    with connect() as db:
        db.execute("INSERT OR IGNORE INTO accounts(farmer_id,phone) VALUES (?,?)", (DEMO_FARMER_ID, DEMO_PHONE))
        db.execute("UPDATE accounts SET configured=0, sms=0 WHERE farmer_id=?", (DEMO_FARMER_ID,))
        db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
        db.execute("INSERT INTO sessions VALUES (?,?,?)", (digest(token), DEMO_FARMER_ID, now + 86400))
    return {"token": token}


def require_account(request: Request):
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    with connect() as db:
        row = db.execute("SELECT farmer_id FROM sessions WHERE hash=? AND expires>?",
                         (digest(token), time.time())).fetchone()
    if not row:
        raise HTTPException(401, "Sign in to continue.")
    return row["farmer_id"]


@router.post("/logout")
def logout(request: Request):
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE hash=?", (digest(token),))
    return {"ok": True}


@router.get("/me")
def profile(owner: str = Depends(require_account)):
    with connect() as db:
        row = db.execute("SELECT latitude,longitude,village,sms,configured,phone FROM accounts WHERE farmer_id=?",
                         (owner,)).fetchone()
        alerts = db.execute("""SELECT id,message,created FROM warnings WHERE farmer_id=? AND created>?
                               ORDER BY created DESC LIMIT 10""", (owner, time.time() - 72 * 3600)).fetchall()
    user = dict(row)
    is_demo = user.pop("phone") == DEMO_PHONE
    return {**user, "demo": is_demo, "alerts": [dict(a) for a in alerts],
            "sms_available": bool(os.getenv("TWILIO_MESSAGING_SERVICE_SID"))}


@router.post("/preferences")
def preferences(body: Preferences, owner: str = Depends(require_account)):
    lat, lon = body.latitude, body.longitude
    village = body.village.strip()
    if (lat is None) != (lon is None):
        raise HTTPException(422, "Both coordinates are required.")
    if lat is None and village:
        try:
            place = geocoding.geocode(village)
        except (geocoding.LocationNotFound, geocoding.GeocodingUnavailable):
            raise HTTPException(422, "Try a nearby town and district, or use GPS.") from None
        lat, lon = place.latitude, place.longitude
    if body.sms and lat is None:
        raise HTTPException(422, "Choose a location for nearby alerts.")
    with connect() as db:
        is_demo = db.execute("SELECT 1 FROM accounts WHERE farmer_id=? AND phone=?", (owner, DEMO_PHONE)).fetchone()
        if is_demo:
            body.sms = False  # no real number to text

        if not body.sms:
            db.execute("UPDATE warnings SET delivery='in_app' WHERE farmer_id=? AND delivery='pending'", (owner,))
        if lat is None:
            db.execute("DELETE FROM reports WHERE farmer_id=?", (owner,))
            db.execute("DELETE FROM warnings WHERE farmer_id=?", (owner,))
        db.execute("""UPDATE accounts SET latitude=?,longitude=?,village=?,sms=?,configured=1
                      WHERE farmer_id=?""", (lat, lon, village, body.sms, owner))
    return profile(owner)
