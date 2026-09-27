# magicpin Vera Challenge — Hybrid Bot

Architecture: versioned in-memory context store → trigger priority/dedup/consent gate → deterministic grounded composer → optional LiteLLM rewrite → multi-turn state machine. The deterministic path works without any API key; an LLM can improve wording while the rule engine keeps routing, consent, suppression, and intent transitions deterministic.

## Run

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload
```

Open `http://127.0.0.1:8080/v1/healthz` and `http://127.0.0.1:8080/docs`.

To load the provided seed data locally in another terminal:

```bash
python scripts/load_local_dataset.py
```

To use the official simulator, keep the bot running on port 8080, open `judge_simulator.py`, set its `LLM_PROVIDER`, `LLM_API_KEY` and optionally `LLM_MODEL`, then run:

```bash
python judge_simulator.py
```

## Optional LLM

Set `LLM_MODEL` to a LiteLLM-supported provider/model and set that provider's API key environment variable. If the model call fails or is slow, the code automatically falls back to deterministic composition.

## Deploy

Deploy the repository on Render/Railway/Fly.io using the Dockerfile or start command:

```bash
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Set `TEAM_NAME`, `TEAM_MEMBERS`, `CONTACT_EMAIL` and optional LLM environment variables in the host dashboard. Submit the resulting public HTTPS base URL.

---

## V2 hidden-judge-resistant upgrade

This version adds a schema-agnostic fallback for trigger kinds that were never seen in the starter dataset. Known trigger kinds still get tailored strategies, but unknown kinds are handled by extracting only scalar facts supplied in the trigger payload and current merchant/customer context.

Key safeguards:
- deterministic send/suppress/consent/stop/wait decisions
- unknown-trigger fallback instead of hard failure or generic hallucination
- numeric/date/currency grounding checks on optional LLM rewrites
- category taboo check
- one-primary-question/CTA check on LLM rewrites
- optional LLM reply classification only after deterministic patterns fail
- 8 second default LLM timeout so the HTTP budget is protected

### Extra local test

After installing requirements, run:

```powershell
$env:PYTHONPATH="."
python scripts/hidden_judge_test.py
```

You should see `HIDDEN TRIGGER TEST PASSED` and `REPLY TEST PASSED`.
