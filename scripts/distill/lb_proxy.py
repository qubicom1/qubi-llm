# -*- coding: utf-8 -*-
"""Teacher 라운드로빈 로드밸런서 (9999 → 9000,9010). 생성/판정 요청을 양쪽 GPU로 분산.
- 라운드로빈 + 페일오버: 백엔드가 죽거나 404(서빙명 플립)/5xx면 다음 백엔드 재시도.
- 스트리밍 패스스루(SSE/JSON 모두). 응답 헤더 X-LB-Backend 로 분산 확인 가능.
실행: python -m uvicorn lb_proxy:app --app-dir scripts --host 127.0.0.1 --port 9999
env: LB_BACKENDS="http://localhost:9000,http://localhost:9010" (base url, 콤마구분)."""
import os, itertools, httpx
from fastapi import FastAPI, Request
from fastapi.responses import Response, StreamingResponse
from starlette.background import BackgroundTask

BACKENDS = [b.strip().rstrip("/") for b in
            os.environ.get("LB_BACKENDS", "http://localhost:9000,http://localhost:9010").split(",")
            if b.strip()]
_rr = itertools.cycle(range(len(BACKENDS)))
app = FastAPI()
_client = httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=10.0))


@app.get("/health")
async def health():
    st = {}
    for be in BACKENDS:
        try:
            r = await _client.get(be + "/health", timeout=3)
            st[be] = r.status_code
        except Exception as e:
            st[be] = f"down({type(e).__name__})"
    return {"ok": True, "backends": st}


@app.api_route("/{path:path}", methods=["GET", "POST"])
async def proxy(path: str, request: Request):
    body = await request.body()
    n = len(BACKENDS)
    start = next(_rr)
    last_err = "none"
    for k in range(n):
        be = BACKENDS[(start + k) % n]
        try:
            rq = _client.build_request(
                request.method, f"{be}/{path}", content=body,
                headers={"content-type": request.headers.get("content-type", "application/json")})
            r = await _client.send(rq, stream=True)
            if r.status_code == 404 or r.status_code >= 500:
                last_err = f"{be}->{r.status_code}"
                await r.aclose()
                continue  # 페일오버(플립/백엔드 이상)
            hdrs = {"X-LB-Backend": be}
            return StreamingResponse(
                r.aiter_raw(), status_code=r.status_code,
                media_type=r.headers.get("content-type", "application/json"),
                headers=hdrs, background=BackgroundTask(r.aclose))
        except Exception as e:
            last_err = f"{be}!{type(e).__name__}"
            continue
    return Response(content=('{"error":"all backends failed: %s"}' % last_err).encode(),
                    status_code=502, media_type="application/json")
