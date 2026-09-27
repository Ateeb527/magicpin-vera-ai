from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def main():
    assert client.get("/v1/healthz").status_code == 200
    payload = {
        "scope": "category",
        "context_id": "demo",
        "version": 1,
        "payload": {"slug": "demo", "voice": {}, "peer_stats": {}, "digest": []},
        "delivered_at": "2026-04-26T10:00:00Z",
    }
    assert client.post("/v1/context", json=payload).status_code == 200
    assert client.post("/v1/context", json=payload).status_code == 200
    stale = {**payload, "version": 1}
    assert client.post("/v1/context", json=stale).status_code == 200
    print("Smoke test passed")


if __name__ == "__main__":
    main()
