# DharRakshak — Team Dynaminds 

*From crop symptoms to smarter farming decisions.*

**🌐 Live demo: https://dharrakshak.vercel.app**  ·  API: https://dharrakshak-api.onrender.com/docs

> The free backend sleeps after 15 minutes idle — the first load can take 30–60 seconds.

DharRakshak is an AI crop assistant for Indian farmers. A farmer photographs a leaf. The app identifies **possible** problems with an image model tuned for real field photos, combines that with **real local weather** and the crop's growth stage, and gives a **risk estimate**, **ranked next steps** and a plain-language **"Why?"**. It works in **English, Hindi, Marathi, Punjabi, Haryanvi and Bhojpuri**. It also tracks **loan documents** (sample data) and has a **multilingual chatbot you can talk to**.

## Features

| | Feature | How |
|---|---|---|
| F1 | Leaf symptom analysis | MobileNetV2 chosen by evaluation on **real field photos** (60% top-1 / 85% top-3, against 12% before), crop-aware ranking, quality checks, honest uncertainty. See the [model card](docs/MODEL_CARD.md). |
| F2 | Crop profile + action cards | Saved profile, 3 ranked safe next steps |
| F3 | Context-aware risk | Rules combining the photo, Open-Meteo weather and crop stage → low / moderate / elevated (estimate) |
| F4 | Explainability | Every point in the risk score has a reason sentence, plus a "verify" line |
| F5 | Finance & loans | Loan status, repayments, document checklist you can tick, schemes. **Mock data, no bank integration** |
| F6 | Languages | English, हिंदी, मराठी, ਪੰਜਾਬੀ, हरियाणवी, भोजपुरी everywhere: UI, predictions, risk, cards, explanations, finance, chat. Fixed text is translated into reviewable JSON, and the chatbot answers live in the chosen language. |
| F7 | Chatbot + voice | Groq LLM grounded in the farmer's data. Push-to-talk: Groq Whisper speech-to-text (en/hi/mr/pa; Haryanvi and Bhojpuri via Hindi), answers read aloud with the device's voice for that language |

## Tech stack

- **Backend:** Python 3.11+, FastAPI, SQLite, PyTorch (CPU)
- **Frontend:** React 19, Vite, Tailwind CSS v4
- **AI:** MobileNetV2 plant-disease classifier via Hugging Face `transformers` + OpenCV preprocessing ([model card](docs/MODEL_CARD.md)), transparent decision rules ([rules](docs/DECISION_RULES.md)), Groq `openai/gpt-oss-120b` (fallback `qwen/qwen3.8-27b`) for chat and translation, `whisper-large-v3` for speech-to-text
- **Data:** Open-Meteo weather and geocoding (free, no key). Loan data is sample data only.

---

## Call DharRakshak from a keypad phone

The caller dials a Twilio voice number, presses **1 for Hindi** (default) or **2 for English**, and speaks. Try “मेरे गेहूं की पत्तियां पीली हो रही हैं। क्या देखूं?” After the spoken reply, ask a follow-up, press **1** to replay or **0** to hang up. The caller needs only an ordinary voice call. Confirm that the demo handset can reach the chosen number and check calling charges.

The phone service runs separately from the website. Twilio handles speech recognition and playback. The existing Groq chatbot receives the transcript and conversation history without a saved farmer profile. No caller photos, local weather or loan records are available. The demo keeps up to ten questions per call in memory for up to ten minutes and uses a single worker.

**On Render (always on):** the main backend also serves the phone webhooks. Set `PHONE_PUBLIC_URL=https://dharrakshak-api.onrender.com` and `TWILIO_AUTH_TOKEN` on the Render service, then point the Twilio number's **A call comes in** to `https://dharrakshak-api.onrender.com/phone/start` and **Call status changes** to `.../phone/end` (both HTTP POST). The free plan sleeps when idle, so open the website a minute before a demo call.

**On a laptop instead:**

1. With Python 3.11+ in your virtual environment, run `python -m pip install -r requirements-phone.txt`. The photo model and frontend are optional for phone calls.
2. Start a public HTTPS tunnel to port 8090 (for example, `ngrok http 8090`). In the repo's ignored `.env`, set `PHONE_PUBLIC_URL` to the exact HTTPS origin, `TWILIO_AUTH_TOKEN` to the number owner's Twilio account auth token, and `GROQ_API_KEY` to your Groq key.
3. Run `python -m uvicorn backend.phone:app --host 127.0.0.1 --port 8090 --workers 1`. Restart after changing the environment.
4. In Twilio Console, open the voice number's configuration. Set **A call comes in** to **Webhook**, HTTP **POST**, at `https://YOUR-HOST/phone/start`. Set **Call status changes** to HTTP **POST** at `https://YOUR-HOST/phone/end` for cleanup on disconnect. Save and dial. Update both URLs and the environment when the tunnel hostname changes.

For a rehearsal without a phone number or credentials, install pytest and run `python -m pytest --noconftest tests/test_phone.py -q`. This simulates signed Twilio callbacks and checks the generated spoken instructions with a simulated model response. A real call requires the provider account, reachable number and Groq key.

## First-time setup (once per laptop)

You need **Python 3.11+**, **Node.js 20+** and internet for the first setup.

```bash
git clone <repo-url> && cd DharRakshak

# 1. Python environment
python -m venv .venv
source .venv/bin/activate                 # Windows: .venv\Scripts\activate
# Linux only: small CPU-only PyTorch first (avoids a ~2 GB GPU download)
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt

# 2. Image model weights — already in the repo
#    (models/plant-disease-mobilenetv2/mobilenetv2_plant.onnx, about 9 MB). Nothing to download.
#    Optional: fetch the higher-accuracy Hugging Face models with
#    python scripts/download_model.py --all

# 3. API key for the chatbot + voice
cp .env.example .env                      # then open .env and paste your Groq key
#   GROQ_API_KEY=gsk_...                  (get one at https://console.groq.com/keys)

# 4. Frontend packages
cd frontend && npm install && cd ..
```

## Farmer login and nearby warnings

Set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` and `TWILIO_VERIFY_SERVICE_SID` in the backend environment. Sign in with an Indian mobile number and the SMS code. On trial, use verified recipients. Sessions last up to seven days in the same browser tab. Existing demo records stay separate from phone accounts.

After sign-in, choose GPS at the farm or enter a village for nearby alerts. You can skip or change this later. Register a crop and check a leaf. Two different participating accounts with matching crop and condition labels within 5 km and 72 hours trigger an estimated warning when live weather is available. The system excludes uncertain, mismatched, healthy and demo results. It uses the existing rain, humidity and heat rules and limits each condition to one warning per recipient per 24 hours.

Warnings appear in the app. For SMS delivery, set `TWILIO_MESSAGING_SERVICE_SID` only when a sender supporting custom messages is available and messaging costs are authorized. Only farmers who opt in receive texts. Leave it empty for the free trial. Use persistent SQLite storage to retain accounts and warnings across deployments.

## Run the app

**macOS / Linux, one command:**
```bash
./scripts/run_demo.sh
```
Then open **http://localhost:5173**. Press **Ctrl+C** to stop.

**Windows, or if you prefer two terminals:**
```bash
# Terminal 1: backend (API docs at http://localhost:8000/docs)
source .venv/bin/activate                 # Windows: .venv\Scripts\activate
uvicorn backend.main:app --port 8000

# Terminal 2: frontend
cd frontend
echo VITE_API_MODE=api > .env             # use mock for offline sample-data mode
npm run dev                               # opens http://localhost:5173
```

The sidebar shows **Connected to server** when the frontend can reach the backend.

## Useful commands

| Command | What it does |
|---|---|
| `pytest` | Runs the backend test suite. No network or API key needed. |
| `python scripts/reset_db.py` | Wipes the database back to the demo farmer. Do this before the demo. |
| `python scripts/try_model.py photo.jpg` | Tries the image model on photos |
| `python scripts/fetch_field_images.py` + `python scripts/eval_model.py` | Measures accuracy on real field photos (PlantDoc), exactly as the app runs |
| `python scripts/eval_pipeline.py` | Compares models × preprocessing settings |
| `python scripts/translate_content.py` | Fills in Marathi, Punjabi, Haryanvi and Bhojpuri for any new text (uses Groq) |
| `python scripts/fetch_eval_images.py` + `python scripts/eval_model.py` | Measures model accuracy on labelled test photos |
| `python scripts/check_sample_data.py` | Checks the sample data matches the data contract |

## Before the demo

1. Run `python scripts/reset_db.py`.
2. Test your demo leaf photos with `scripts/try_model.py`. Use clear photos of a single leaf.
3. Open the app in **Chrome**, allow the microphone, and ask one question by voice.
4. Read [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

## Project layout

```
backend/        FastAPI app: routes (main.py), database, image model (ml/),
                decision engines (engines/), weather, geocoding, chat and voice (services/)
frontend/       React app: screens/, components/, api/client.js (all data access)
shared/         Data contract (contract.py), sample data, rule content (content/),
                UI translations (i18n/)
docs/           Contract, architecture, model card, decision rules, demo script
scripts/        Setup, run, evaluation and maintenance scripts
tests/          Backend tests
```

See [ROADMAP.md](ROADMAP.md) for how the project was built, component by component.

## Honesty rules

- Model outputs are *possible* conditions, never confirmed diagnoses.
- Risk is always an *estimate*.
- Weather is real (Open-Meteo), and shown as unavailable rather than made up.
- Loan data is **sample data**. There is no bank integration.
- No pesticide names or doses anywhere. The chatbot refuses, and a filter blocks dose-like replies.

## Deploy (free): backend on Render, frontend on Vercel

**1. Backend on Render** (free plan; the model runs with ONNX Runtime and uses about 120 MB of RAM):
1. Open **https://render.com/deploy?repo=https://github.com/Shubham271005/DharRakshak** and sign in with GitHub.
2. Render reads `render.yaml`. Paste your **GROQ_API_KEY** when asked, then click **Apply**.
3. Wait for the build (about 3–5 minutes). Your API is at `https://dharrakshak-api.onrender.com`; check `/api/health`.

The free plan sleeps after 15 minutes idle, so the first request then takes 30–60 seconds. Data resets on restart (the demo farmer is re-created).

**2. Frontend on Vercel:**
1. Go to **vercel.com → Add New → Project → Import** `DharRakshak` → **Deploy**. `vercel.json` already sets the build.
2. If Render's address differs from the one above, set `VITE_API_BASE` in Vercel → Settings → Environment Variables, then redeploy.

Optional: `deploy/hf-space/` + `scripts/deploy_hf_space.py` deploy the full PyTorch backend to a Hugging Face Docker Space (requires HF PRO).
