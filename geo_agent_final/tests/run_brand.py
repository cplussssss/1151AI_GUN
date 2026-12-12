#!/usr/bin/env python3
"""測試「換一個品牌」：建立品牌 → 檢查網頁 → 套用 → 再檢查（模擬模式）。
python tests/run_brand.py
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["LLM_MODE"] = "mock"
TMP = tempfile.mkdtemp()  # 測試用的品牌和紀錄都寫到暫存資料夾
os.environ["BRAND_DIR"] = str(Path(TMP) / "brands")
os.environ["UPLOAD_DIR"] = str(Path(TMP) / "uploads")
os.environ["REPORT_DB"] = str(Path(TMP) / "report.db")

from core.llm import LLM  # noqa: E402
from core.mcp_hub import Hub, ToolDenied  # noqa: E402
from core.pipeline import Pipeline  # noqa: E402

FULL = {"name": "山嵐皮件", "name_en": "Mistra Leather", "domain": "手工皮件店", "business_type": "Store",
        "city": "台中市", "district": "西區", "street": "美村路 500 號", "telephone": "04-1234-5678",
        "opens": "13:00", "closes": "21:30", "closed_days": ["Tuesday", "Wednesday"],
        "products": [{"name": "短夾", "price": "1280"}],
        "custom_facts": [{"label": "保固", "value": "手工車縫保固一年", "keywords": ["保固", "一年"]}],
        "key_messages": ["台灣手工"], "forbidden": ["便宜"]}
PAGE = "<html><head><title>首頁</title></head><body><main><p>便宜好皮件</p></main></body></html>"
LEAKS = ["雲葉", "奶茶", "02-2345", "Cloudleaf", "大安"]


async def check_and_fix(p: Pipeline) -> tuple[dict, str]:
    r = await p.check_upload([{"name": "index.html", "content": PAGE}], None, "")
    ids = [d["id"] for d in r["drafts"] if d["status"] in ("ready", "conflict")]
    await p.export_upload(r["submission_id"], ids)
    return r, await p.fixed_html(r["submission_id"])


async def main() -> None:
    hub = Hub()
    await hub.start()
    try:
        p = Pipeline(hub, LLM())
        await p.save_brand(FULL, "")
        overview = await p.brand_overview()
        print("事實：", [f["label"] for f in overview["facts"]])
        r, fixed = await check_and_fix(p)
        for d in r["drafts"]:
            print(" ", d["type"], d["status"])
        print("違規：", [v["rule_id"] for v in r["violations"]])
        assert r["violations"] and r["brand_name"] == "山嵐皮件"
        assert not [w for w in LEAKS if w in fixed], "混進了示範品牌的資料"
        assert all(w in fixed for w in ("山嵐皮件", "美村路 500 號", "04-1234-5678", "1280", "保固一年"))
        again = await p.check_upload([{"name": "index.html", "content": fixed}], None, "")
        print("AI 答對：", r["probe"]["summary"]["correct"], "→", again["probe"]["summary"]["correct"],
              "/", again["probe"]["summary"]["total"])
        assert again["probe"]["summary"]["correct"] == again["probe"]["summary"]["total"]

        try:
            await p.measure("site")
            raise AssertionError("示範官網不該用在其他品牌")
        except ValueError as exc:
            print(exc)
        try:
            await hub.call("GEO Agent", "brand@geo", "save_brand", {"brand": FULL})
            raise AssertionError("應該被拒絕")
        except ToolDenied as exc:
            print(exc)

        # 只填品牌名稱也要能跑
        await p.save_brand({"name": "無名小店", "business_type": "Organization"}, "")
        r, fixed = await check_and_fix(p)
        assert "無名小店" in fixed and "山嵐" not in fixed and not [w for w in LEAKS if w in fixed]
        print("只有名稱的品牌：問題", len(r["issues"]), "草稿", len(r["drafts"]))

        await p.select_brand("cloudleaf")
        assert (await p.measure("site"))["summary"]["total"] == 9
        print("\n全部通過")
    finally:
        await hub.close()


if __name__ == "__main__":
    asyncio.run(main())
