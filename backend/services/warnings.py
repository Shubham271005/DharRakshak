"""Warn nearby farmers about confident disease detections and deliver the warnings."""
import asyncio
import logging
import math
import os
import time

import httpx

from backend.db import connect
from backend.engines.facts import Facts
from backend.ml.classifier_labels import load_labels

log = logging.getLogger(__name__)
RADIUS_KM = 5
WINDOW = 72 * 3600
COOLDOWN = 24 * 3600


def sms_sender():
    """Who sends alert SMS: a Messaging Service, or (e.g. on a Twilio trial,
    where Messaging Services are unavailable) a plain Twilio number."""
    if os.getenv("TWILIO_MESSAGING_SERVICE_SID"):
        return {"MessagingServiceSid": os.environ["TWILIO_MESSAGING_SERVICE_SID"]}
    if os.getenv("TWILIO_SMS_FROM"):
        return {"From": os.environ["TWILIO_SMS_FROM"]}
    return None


def nearby(lat, lon, row):
    if row["latitude"] is None:
        return False
    phi, other = math.radians(lat), math.radians(row["latitude"])
    delta = math.radians(row["longitude"] - lon)
    a = math.sin((phi - other) / 2) ** 2 + math.cos(phi) * math.cos(other) * math.sin(delta / 2) ** 2
    return a <= math.sin(RADIUS_KM / (2 * 6371)) ** 2


def warning_text(facts, lang):
    name = facts.top.name.in_lang(lang)
    if facts.weather_sensitive_disease and (facts.wet_recently or facts.rain_expected):
        reason = "Wet conditions may increase spread."
        hindi = "नमी या बारिश से फैलाव का खतरा बढ़ सकता है।"
        marathi = "ओलाव्यामुळे प्रसार वाढू शकतो."
        punjabi = "ਨਮੀ ਕਾਰਨ ਫੈਲਣ ਦਾ ਖ਼ਤਰਾ ਵਧ ਸਕਦਾ ਹੈ।"
    elif facts.top.disease_type == "pest" and facts.hot_and_dry:
        reason = "Hot, dry weather may increase pest risk."
        hindi = "गर्मी और सूखे से कीट का खतरा बढ़ सकता है।"
        marathi = "उष्ण व कोरड्या हवेमुळे किडीचा धोका वाढू शकतो."
        punjabi = "ਗਰਮ ਤੇ ਸੁੱਕੇ ਮੌਸਮ ਵਿੱਚ ਕੀੜਿਆਂ ਦਾ ਖ਼ਤਰਾ ਵਧ ਸਕਦਾ ਹੈ।"
    else:
        reason = f"Local humidity {round(facts.weather.avg_humidity_pct)}%."
        hindi = f"स्थानीय नमी {round(facts.weather.avg_humidity_pct)}%।"
        marathi = f"स्थानिक आर्द्रता {round(facts.weather.avg_humidity_pct)}%."
        punjabi = f"ਸਥਾਨਕ ਨਮੀ {round(facts.weather.avg_humidity_pct)}%।"
    if lang == "mr":
        return f"धर रक्षक: जवळच्या शेतांत {name} ची संभाव्य लक्षणे. {marathi} आज पाने तपासा."
    if lang == "pa":
        return f"ਧਰ ਰਕਸ਼ਕ: ਨੇੜਲੇ ਖੇਤਾਂ ਵਿੱਚ {name} ਦੇ ਸੰਭਾਵੀ ਲੱਛਣ। {punjabi} ਅੱਜ ਪੱਤੇ ਵੇਖੋ।"
    if lang in ("hi", "bgc", "bho"):
        return f"धर रक्षक: पास के खेतों में {name} के संभावित लक्षण। {hindi} आज पत्तियाँ जाँचें।"
    return f"DharRakshak: Nearby farms show possible signs of {name}. {reason} Check leaves today."


def record(db, crop, result):
    if result.is_demo or result.uncertain or result.crop_mismatch or not result.predictions:
        return
    prediction = result.predictions[0]
    info = next((item for item in load_labels() if item.label == prediction.label), None)
    if not info or info.healthy or info.crop != crop.crop_type:
        return
    if not db.execute("SELECT 1 FROM accounts WHERE farmer_id=? AND latitude IS NOT NULL",
                      (crop.farmer_id,)).fetchone():
        return
    now = int(time.time())
    lat, lon = crop.location.latitude, crop.location.longitude
    db.execute("DELETE FROM reports WHERE created<?", (now - WINDOW,))
    db.execute("INSERT INTO reports VALUES (?,?,?,?,?,?)",
               (result.analysis_id, crop.farmer_id, info.label, lat, lon, now))
    if not result.weather or result.weather.source.value != "open_meteo":
        return
    # One confident (not uncertain) detection is enough to warn every other
    # farmer within RADIUS_KM; the reporter already sees their own result.
    facts = Facts(crop, info, prediction.confidence, False, False, result.weather)
    recipients = db.execute("""SELECT a.*, f.preferred_language FROM accounts a JOIN farmers f USING(farmer_id)
                               WHERE a.latitude IS NOT NULL AND a.farmer_id<>? AND NOT EXISTS (
                                 SELECT 1 FROM warnings w WHERE w.farmer_id=a.farmer_id
                                 AND w.label=? AND w.created>?)""", (crop.farmer_id, info.label, now - COOLDOWN))
    for row in recipients.fetchall():
        if nearby(lat, lon, row):
            delivery = "pending" if row["sms"] and sms_sender() else "in_app"
            db.execute("INSERT INTO warnings(farmer_id,label,created,message,delivery) VALUES (?,?,?,?,?)",
                       (row["farmer_id"], info.label, now, warning_text(facts, row["preferred_language"]), delivery))


def deliver_one():
    sender = sms_sender()
    account = os.getenv("TWILIO_ACCOUNT_SID")
    token = os.getenv("TWILIO_AUTH_TOKEN")
    if not all((sender, account, token)):
        return False
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        item = db.execute("""SELECT w.id,w.message,a.phone FROM warnings w JOIN accounts a USING(farmer_id)
                             WHERE w.delivery='pending' AND a.sms=1 AND w.created>? ORDER BY w.id LIMIT 1""",
                          (time.time() - COOLDOWN,)).fetchone()
        if not item:
            return False
        db.execute("UPDATE warnings SET delivery='sending', attempts=attempts+1 WHERE id=?", (item["id"],))
    try:
        response = httpx.post(f"https://api.twilio.com/2010-04-01/Accounts/{account}/Messages.json",
                              auth=(account, token), timeout=10,
                              data={**sender, "To": item["phone"], "Body": item["message"]})
        status = "accepted" if response.is_success else "failed"
    except httpx.HTTPError:
        # An ambiguous network failure may already have queued the SMS.
        status = "unknown"
    with connect() as db:
        db.execute("UPDATE warnings SET delivery=? WHERE id=?", (status, item["id"]))
    return True


async def deliver():
    while True:
        try:
            if await asyncio.to_thread(deliver_one):
                continue
        except Exception:
            log.exception("Warning delivery interrupted")
        await asyncio.sleep(5)
