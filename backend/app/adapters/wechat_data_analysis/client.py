"""Fail-closed upstream diagnostics; no unreviewed data endpoints."""
from urllib.parse import urlsplit

import httpx

DIAGNOSTIC_PATHS = frozenset({"/api/health", "/openapi.json"})
# Classification is conservative and scoped to the inspected public 2.10.0
# source. The installed executable has not been matched to that source.
AUDIT_CLASSES = {
    "/api/chat/accounts": "D",
    "/api/chat/account_info": "D",
    "/api/chat/contacts": "D",
    "/api/chat/sessions": "D",
    "/api/chat/contacts/profile": "D",
    "/api/chat/contacts/group_members": "D",
    "/api/chat/messages": "D",
    "/api/chat/messages/daily_counts": "D",
}
EXPECTED = {
    "/api/chat/accounts": (),
    "/api/chat/account_info": ("account",),
    "/api/chat/contacts": ("account", "source"),
    "/api/chat/sessions": ("account", "source"),
    "/api/chat/contacts/profile": ("account", "username", "source"),
    "/api/chat/contacts/group_members": ("account", "username", "source"),
    "/api/chat/messages": ("account", "username", "source", "order", "limit", "offset"),
    "/api/chat/messages/daily_counts": ("account", "username", "year", "month", "source"),
    "/api/chat/search": ("account", "q", "source"),
    "/api/wrapped/annual/meta": ("account", "source"),
    "/api/wrapped/annual/cards/{card_id}": ("account", "source"),
}


def validate_url(url: str) -> str:
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("无效的 API 地址") from exc
    if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or
            parsed.username or parsed.password or parsed.path not in ("", "/") or
            parsed.query or parsed.fragment or not port):
        raise ValueError("只允许 http://127.0.0.1:端口，不允许路径或凭据")
    return f"http://127.0.0.1:{port}"


class UpstreamClient:
    def __init__(self, url: str):
        self.url = validate_url(url)

    async def get(self, path: str):
        if path not in DIAGNOSTIC_PATHS:
            raise PermissionError("接口未通过安全审计，已阻止")
        async with httpx.AsyncClient(timeout=5, trust_env=False, follow_redirects=False) as client:
            response = await client.get(self.url + path)
            response.raise_for_status()
            return response.json()

    async def diagnose(self):
        health = await self.get("/api/health")
        spec = await self.get("/openapi.json")
        version = spec.get("info", {}).get("version")
        endpoints = []
        for path, required in EXPECTED.items():
            operation = spec.get("paths", {}).get(path, {}).get("get")
            names = {p.get("name") for p in (operation or {}).get("parameters", [])}
            missing = sorted(set(required) - names)
            endpoints.append({"path": path, "present": operation is not None,
                              "missing_parameters": missing, "enabled": False,
                              "audit_class": AUDIT_CLASSES.get(path, "C")})
        return {"healthy": health.get("status") in ("healthy", "ok"), "version": version,
                "compatibility": "未验证：需要源码与发行版本匹配的副作用审计",
                "endpoints": endpoints}
