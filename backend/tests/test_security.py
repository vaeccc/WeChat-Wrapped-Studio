import pytest
from fastapi.testclient import TestClient

from app.adapters.wechat_data_analysis.client import EXPECTED, UpstreamClient, validate_url
from app.main import app


@pytest.mark.parametrize("url", ["http://localhost:10392", "http://127.0.0.2:1",
    "http://127.0.0.1.evil:80", "http://user@127.0.0.1:80", "https://127.0.0.1:80",
    "http://127.0.0.1:80/x", "http://127.0.0.1:80?x=1"])
def test_url_rejected(url):
    with pytest.raises(ValueError):
        validate_url(url)


def test_valid_url():
    assert validate_url("http://127.0.0.1:10392/") == "http://127.0.0.1:10392"


def test_blocked_endpoint():
    import asyncio
    with pytest.raises(PermissionError):
        asyncio.run(UpstreamClient("http://127.0.0.1:10392").get("/api/chat/accounts"))


@pytest.mark.parametrize("path", list(EXPECTED) + ["/api/chat/realtime/sync", "/api/chat/exports"])
def test_all_data_endpoints_are_blocked(path):
    import asyncio

    with pytest.raises(PermissionError):
        asyncio.run(UpstreamClient("http://127.0.0.1:10392").get(path))


def test_dns_rebinding_host():
    with TestClient(app, base_url="http://127.0.0.1:18765") as client:
        assert client.get("/api/health", headers={"host": "evil.test"}).status_code == 403
        assert client.get("/api/health").json() == {"status": "ok"}


def test_diagnostic_offline(monkeypatch):
    async def mock_get(self, path):
        if path == "/api/health":
            return {"status": "healthy"}
        return {"info": {"version": "test"}, "paths": {}}
    monkeypatch.setattr(UpstreamClient, "get", mock_get)
    with TestClient(app, base_url="http://127.0.0.1:18765") as client:
        result = client.get("/api/sources/diagnose").json()
    assert result["healthy"] and result["version"] == "test"
    assert all(not e["enabled"] and not e["present"] for e in result["endpoints"])
    classes = {item["path"]: item["audit_class"] for item in result["endpoints"]}
    assert all(classes[path] == "D" for path in (
        "/api/chat/accounts", "/api/chat/account_info", "/api/chat/contacts",
        "/api/chat/sessions", "/api/chat/contacts/profile", "/api/chat/contacts/group_members",
        "/api/chat/messages", "/api/chat/messages/daily_counts",
    ))
    assert "A" not in classes.values()
