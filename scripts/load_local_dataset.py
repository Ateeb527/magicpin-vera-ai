from __future__ import annotations

import json
import os
from pathlib import Path

import httpx

BASE = os.getenv("BOT_URL", "http://127.0.0.1:8080")
ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "dataset"


def post(scope: str, context_id: str, payload: dict, version: int = 1):
    r = httpx.post(
        BASE + "/v1/context",
        json={
            "scope": scope,
            "context_id": context_id,
            "version": version,
            "payload": payload,
            "delivered_at": "2026-04-26T10:00:00Z",
        },
        timeout=10,
    )
    r.raise_for_status()


def main():
    for p in (DATASET / "categories").glob("*.json"):
        data = json.loads(p.read_text(encoding="utf-8"))
        post("category", data["slug"], data)

    merchants = json.loads((DATASET / "merchants_seed.json").read_text(encoding="utf-8"))["merchants"]
    customers = json.loads((DATASET / "customers_seed.json").read_text(encoding="utf-8"))["customers"]
    triggers = json.loads((DATASET / "triggers_seed.json").read_text(encoding="utf-8"))["triggers"]

    for m in merchants:
        post("merchant", m["merchant_id"], m)
    for c in customers:
        post("customer", c["customer_id"], c)
    for t in triggers:
        post("trigger", t["id"], t)

    print(httpx.get(BASE + "/v1/healthz").json())
    sample = [t["id"] for t in triggers[:5]]
    out = httpx.post(BASE + "/v1/tick", json={"now": "2026-04-26T10:30:00Z", "available_triggers": sample}).json()
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
