import os

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from app.adapters.wechat_data_analysis.client import UpstreamClient

app = FastAPI(title="WeChat Wrapped Studio", version="0.1.0")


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
