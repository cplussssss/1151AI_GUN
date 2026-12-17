#!/usr/bin/env python3
"""GEO 品牌助理：網頁後端（FastAPI）。

執行：python app.py   然後打開 http://127.0.0.1:8000
沒有 Cloudflare 金鑰或設定 LLM_MODE=mock 時，會用模擬模式跑完整流程。
"""
import asyncio
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT))

from core.llm import LLM  # noqa: E402
from core.mcp_hub import Hub, ToolDenied  # noqa: E402
from core.pipeline import Pipeline  # noqa: E402

if not (ROOT / "data" / "brand.db").exists():
    import seed_data
    seed_data.build()

state: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    hub, llm = Hub(), LLM()
    await hub.start()
    state.update(hub=hub, llm=llm, pipeline=Pipeline(hub, llm), tools=await hub.tools())
    hub.log("系統", "phase", f"已連上 {len(hub.clients)} 個 MCP 連線；LLM：{llm.label}")
    try:
        yield
    finally:
        await hub.close()


app = FastAPI(title="GEO 品牌助理", lifespan=lifespan)


@app.middleware("http")
async def no_cache(request: Request, call_next):
    resp = await call_next(request)
    if request.url.path.startswith("/site/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.exception_handler(ToolDenied)
async def denied(_: Request, exc: ToolDenied):
    return JSONResponse({"detail": str(exc)}, status_code=403)


def pipe() -> Pipeline:
    return state["pipeline"]


async def guarded(coro):
    try:
        return await coro
    except ToolDenied:
        raise
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:  # 讓前端看得到原因
        raise HTTPException(500, f"{type(exc).__name__}：{exc}") from exc


class MeasureIn(BaseModel):
    mode: str = "site"


class ApproveIn(BaseModel):
    draft_ids: list[str]


class RuleToggleIn(BaseModel):
    rule_id: str
    enabled: bool


class RuleAddIn(BaseModel):
    rule_type: str
    text: str
    keywords: list[str]


class UploadIn(BaseModel):
    files: list[dict] | None = None
    screenshot: dict | None = None
    visible_text: str = ""
    brand: str = ""
    questions: list[str] = []
    competitors: list[str] = []


class ExportIn(BaseModel):
    submission_id: str
    draft_ids: list[str]
    replace_images: bool = False


class SelectIn(BaseModel):
    brand_id: str


class BrandIn(BaseModel):
    brand: dict
    brand_id: str = ""


@app.get("/")
async def index():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/brand")
async def brand_page():
    return FileResponse(ROOT / "web" / "brand.html")


@app.get("/demo")
async def demo_page():
    return FileResponse(ROOT / "web" / "demo.html")


@app.get("/api/status")
async def status():
    llm: LLM = state["llm"]
    return {"llm": llm.label, "mock": llm.is_mock, "tools": state["tools"]}


@app.get("/api/state")
async def get_state():
    p = pipe()
    return {"baseline": p.baseline, "latest": p.latest, "memory": p.memory,
            "analysis": p.analysis, "compare": p.compare()}


@app.get("/api/brand")
async def brand():
    return await guarded(pipe().brand_overview())


@app.post("/api/brand/rule")
async def toggle_rule(body: RuleToggleIn):
    return await guarded(pipe().set_rule(body.rule_id, body.enabled))


@app.post("/api/brand/rule/add")
async def add_rule(body: RuleAddIn):
    return await guarded(pipe().add_rule(body.rule_type, body.text, body.keywords))


@app.post("/api/measure")
async def measure(body: MeasureIn):
    if body.mode not in ("site", "memory"):
        raise HTTPException(400, "mode 只能是 site 或 memory")
    result = await guarded(pipe().measure(body.mode))
    return {"result": result, "compare": pipe().compare()}


@app.post("/api/analyze")
async def analyze():
    return await guarded(pipe().analyze())


@app.post("/api/approve")
async def approve(body: ApproveIn):
    return await guarded(pipe().approve(body.draft_ids))


@app.post("/api/reset")
async def reset():
    pipe().reset()
    return {"ok": True}


@app.post("/api/upload/check")
async def check_upload(body: UploadIn):
    return await guarded(pipe().check_upload(
        body.files, body.screenshot, body.visible_text[:20000], body.brand[:60],
        [q[:200] for q in body.questions], [c[:20000] for c in body.competitors]))


@app.post("/api/upload/export")
async def export_upload(body: ExportIn):
    return await guarded(pipe().export_upload(body.submission_id, body.draft_ids, body.replace_images))


@app.get("/api/upload/{submission_id}/fixed.html")
async def download_fixed(submission_id: str):
    html = await guarded(pipe().fixed_html(submission_id))
    # 內容來自使用者上傳：一律當附件下載，不在本站的網域執行
    return Response(html, media_type="text/html; charset=utf-8", headers={
        "Content-Disposition": 'attachment; filename="fixed.html"', "Content-Security-Policy": "sandbox",
        "X-Content-Type-Options": "nosniff"})


@app.post("/api/brand/select")
async def select_brand(body: SelectIn):
    return await guarded(pipe().select_brand(body.brand_id))


@app.post("/api/brand/save")
async def save_brand(body: BrandIn):
    return await guarded(pipe().save_brand(body.brand, body.brand_id))


@app.get("/api/trace")
async def trace(since: int = 0):
    return [t for t in state["hub"].trace if t["seq"] > since]


app.mount("/web", StaticFiles(directory=ROOT / "web"), name="web")
app.mount("/site", StaticFiles(directory=ROOT / "site", html=True), name="site")


def main() -> None:
    port = int(os.getenv("PORT", "8000"))
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    print(f"GEO 品牌助理已啟動：http://127.0.0.1:{port}")
    asyncio.run(uvicorn.Server(config).serve())


if __name__ == "__main__":
    main()
