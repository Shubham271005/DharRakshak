"""Single-worker inbound phone demo. Run with uvicorn backend.phone:app."""
import asyncio
import logging
import os
import secrets
from dataclasses import dataclass, field

from fastapi import FastAPI, HTTPException, Request, Response
from twilio.request_validator import RequestValidator
from twilio.twiml.voice_response import VoiceResponse

from backend.services import chat, llm
from shared.contract import ChatRequest, ChatTurn

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
logger = logging.getLogger("uvicorn.error")
PROMPTS = {
    "hi": {
        "ask": "अपनी फसल का नाम और समस्या बताइए।",
        "website": "अपनी फसल की समस्या का हल विस्तार से जानने के लिए धर रक्षक की वेबसाइट पर जाएँ।",
        "more": "अगला सवाल पूछिए, जवाब फिर सुनने के लिए एक, या कॉल खत्म करने के लिए शून्य दबाइए।",
        "retry": "सुनाई नहीं दिया। फिर से बोलिए।",
        "wait": "कृपया थोड़ा इंतज़ार करें।",
        "error": "अभी सलाह नहीं मिल पा रही है। कृपया बाद में फिर कॉल करें।",
        "bye": "धन्यवाद। नमस्ते।",
    },
    "en": {
        "ask": "Tell me your crop and what you see.",
        "website": "For more information and step-by-step guidance, visit the DharRakshak website.",
        "more": "Ask another question, press one to repeat, or zero to finish.",
        "retry": "I missed that. Please say it again.",
        "wait": "One moment please.",
        "error": "Advice is unavailable right now. Please call again later.",
        "bye": "Thank you for calling. Goodbye.",
    },
}


@dataclass
class Call:
    path: str = "/phone"
    hops: int = 0
    lang: str = "hi"
    history: list[ChatTurn] = field(default_factory=list)
    pending: asyncio.Task | None = None
    misses: int = 0
    website_mentioned: bool = False


calls: dict[str, Call] = {}


def say(node, lang, words):
    node.say(words, voice="Polly.Aditi", language=f"{lang}-IN")


def listen(response, call):
    gather = response.gather(input="dtmf speech", num_digits=1, language=f"{call.lang}-IN",
                             timeout=6, speech_timeout=3, action=f"{call.path}/ask",
                             action_on_empty_result=True)
    if not call.history:
        say(gather, call.lang, PROMPTS[call.lang]["ask"])
    elif not call.history[-1].text.rstrip().endswith(("?", "？")):
        say(gather, call.lang, PROMPTS[call.lang]["more"])


async def get_answer(question, *, finish=False):
    try:
        result = await asyncio.wait_for(asyncio.to_thread(chat.answer, question, None, finish=finish), 20)
        return result.reply[:2000]
    except (llm.LLMUnavailable, asyncio.TimeoutError):
        return None


async def signed_form(request):
    token = os.getenv("TWILIO_AUTH_TOKEN")
    base = os.getenv("PHONE_PUBLIC_URL", "").rstrip("/")
    if not token or not base:
        raise HTTPException(503)
    form = await request.form()
    signature = request.headers.get("X-Twilio-Signature", "")
    if not RequestValidator(token).validate(base + request.url.path, form, signature):
        raise HTTPException(403)
    if not form.get("CallSid"):
        raise HTTPException(400)
    return form


@app.post("/phone/{step}")
async def handle(step: str, request: Request):
    form = await signed_form(request)
    return await respond(step, form["CallSid"], form, "/phone")


# Trial calls pass through Twilio's TwiML interceptor. Keep this opt-in
# endpoint separate from the normal signed webhook. Each call gets its own
# unguessable callback URL, even when the proxy omits CallSid.
@app.api_route("/trial/{key}/start", methods=["POST", "GET"])
async def trial_start(key: str):
    expected = os.getenv("PHONE_TRIAL_KEY", "")
    if len(expected) < 32 or not secrets.compare_digest(key.encode(), expected.encode()):
        raise HTTPException(403)
    sid = secrets.token_urlsafe(32)
    base = os.environ["PHONE_PUBLIC_URL"].rstrip("/")
    logger.info("Trial phone menu requested")
    return await respond("start", sid, {}, f"{base}/trial-call/{sid}")


@app.api_route("/trial-call/{sid}/{step}", methods=["POST", "GET"])
async def trial_callback(sid: str, step: str, request: Request):
    call = calls.get(sid)
    if not call or call.path == "/phone" or step not in {"language", "ask", "poll", "end"}:
        raise HTTPException(403)
    form = request.query_params if request.method == "GET" else await request.form()
    logger.info("Trial phone step=%s digit=%s speech=%s", step, bool(form.get("Digits")),
                bool(form.get("SpeechResult")))
    call.hops += 1
    return await respond(step, sid, form, call.path)


async def respond(step, sid, form, path):
    digit = form.get("Digits")
    speech = form.get("SpeechResult", "").strip()[:1000]
    response = VoiceResponse()
    if step == "end":
        calls.pop(sid, None)
        return Response(status_code=204)

    if step == "start":
        if sid not in calls and len(calls) < 50:
            calls[sid] = Call(path=path)
            asyncio.get_running_loop().call_later(600, calls.pop, sid, None)
            menu = response.gather(num_digits=1, timeout=4, action=f"{path}/language",
                                   action_on_empty_result=True)
            say(menu, "hi", "नमस्ते। धर रक्षक में आपका स्वागत है। हिंदी के लिए एक दबाइए।")
            say(menu, "en", "For English, press two.")
        else:
            response.hangup()
        return Response(str(response), media_type="application/xml")

    call = calls.get(sid)
    if not call:
        response.hangup()
        return Response(str(response), media_type="application/xml")

    def finish(key):
        calls.pop(sid, None)
        say(response, call.lang, PROMPTS[call.lang][key])
        response.hangup()

    prompts = PROMPTS[call.lang]
    if step == "ask" and not call.pending and speech and not digit and len(call.history) < 20:
        call.misses = 0
        question = ChatRequest(crop_id="anonymous", message=speech, lang=call.lang, history=call.history)
        call.history.append(ChatTurn(role="user", text=speech))
        call.pending = asyncio.create_task(get_answer(question, finish=call.hops >= 7))

    if call.pending and step in {"ask", "poll"}:
        # Trial allows ten callbacks and five seconds per response. Deliver fast
        # answers immediately and keep the task alive when it needs another hop.
        pending = call.pending
        if call.hops:
            await asyncio.wait([pending], timeout=2)
            if call.pending is not pending:
                return Response(str(response), media_type="application/xml")
        if not call.pending.done():
            if step == "ask":
                say(response, call.lang, prompts["wait"])
            response.pause(length=1 if step == "ask" else 2)
            response.redirect(f"{path}/poll")
        else:
            reply = call.pending.result()
            call.pending = None
            if reply:
                call.history.append(ChatTurn(role="assistant", text=reply))
                say(response, call.lang, reply)
                if not call.website_mentioned and not reply.rstrip().endswith(("?", "？")):
                    say(response, call.lang, prompts["website"])
                    call.website_mentioned = True
                if call.hops >= 9:
                    finish("bye")
                else:
                    listen(response, call)
            else:
                finish("error")
    elif step == "language":
        call.lang = "en" if digit == "2" else "hi"
        listen(response, call)
    elif step != "ask":
        response.hangup()
    elif digit == "0":
        finish("bye")
    elif digit == "1" and call.history:
        say(response, call.lang, call.history[-1].text)
        listen(response, call)
    elif len(call.history) >= 20 or call.misses >= 2:
        finish("bye")
    else:
        call.misses += 1
        say(response, call.lang, prompts["retry"])
        listen(response, call)
    return Response(str(response), media_type="application/xml")
