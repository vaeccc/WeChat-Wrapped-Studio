import os
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from app.adapters.local_snapshot.cache import read_cached_report
from app.adapters.local_snapshot.reader import load_real_snapshot, report_for_scope
from app.adapters.wechat_data_analysis.client import UpstreamClient

app = FastAPI(title="WeChat Wrapped Studio", version="0.1.0")
_PROJECT_ROOT = Path(__file__).resolve().parents[2]


@app.middleware("http")
async def local_only(request: Request, call_next):
    # Host validation prevents DNS rebinding; no CORS or cross-origin writes.
    host = request.headers.get("host", "").lower()
    if host not in {"127.0.0.1:18765", "localhost:18765"}:
        return JSONResponse(status_code=403, content={"detail": "仅允许本机访问"})
    if request.client and request.client.host not in {"127.0.0.1", "::1", "testclient"}:
        return JSONResponse(status_code=403, content={"detail": "仅允许本机访问"})
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/health")
async def health():
    return {"status": "ok"}


@app.get("/api/sources/diagnose")
async def diagnose(url: str = Query(default="")):
    try:
        client = UpstreamClient(url or os.getenv("WECHAT_API_URL", "http://127.0.0.1:10392"))
        return await client.diagnose()
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise HTTPException(502, "上游服务或 OpenAPI 不可用") from exc


@app.get("/api/local-data/real-report")
def local_real_report(
    year: int = Query(default=2025, ge=2025, le=2025),
    kind: str = Query(default="all", pattern="^(all|person|group)$"),
    conversation_id: str | None = Query(default=None, max_length=32),
):
    """Read an existing frozen snapshot locally and return aggregate report data only."""
    root = _PROJECT_ROOT / ".runtime" / "stage1d-private"
    try:
        cached = read_cached_report(
            _PROJECT_ROOT / ".runtime" / "stage1e-real-report-cache.json",
            kind=kind,
            conversation_id=conversation_id,
            source_root=root,
        )
        if cached is not None:
            return cached
        snapshot = load_real_snapshot(str(root), year)
        return report_for_scope(snapshot, kind=kind, conversation_id=conversation_id)
    except ValueError as exc:
        message = str(exc)
        if message in {
            "no valid frozen local snapshot was found",
            "private snapshot directory is unavailable",
        }:
            raise HTTPException(404, "没有可用的本地冻结数据库副本") from None
        raise HTTPException(400, "本地报告范围无效或副本读取未通过校验") from None
