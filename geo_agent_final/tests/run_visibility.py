#!/usr/bin/env python3
"""測試能見度流程的串接。LLM 用固定回覆的替身，只驗證程式邏輯，不代表真實模型的表現。
python tests/run_visibility.py
"""
import asyncio
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["LLM_MODE"] = "mock"
TMP = tempfile.mkdtemp()
os.environ["BRAND_DIR"] = str(Path(TMP) / "brands")
os.environ["UPLOAD_DIR"] = str(Path(TMP) / "uploads")
os.environ["REPORT_DB"] = str(Path(TMP) / "report.db")

from core.llm import LLM, parse_json  # noqa: E402
from core.mcp_hub import Hub  # noqa: E402
from core.pipeline import Pipeline  # noqa: E402

PAGE = "<html><head><title>首頁</title></head><body><main><p>我們做手工皮件，短夾 1280 元。</p></main></body></html>"
RIVAL = "別家皮件行，提供各式皮夾。"


class FakeLLM(LLM):
    """網頁開頭寫出品牌名之後，才「引用」它。"""
    is_mock = False
    label = "測試替身"

    async def chat(self, system: str, user: str, max_tokens: int = 900) -> str:
        if "生成式 AI 搜尋引擎" in system:
            for num, block in re.findall(r"\[(\d)\] (.*)", user):
                if "山嵐皮件" in block:
                    return f"推薦山嵐皮件 [{num}]。"
            return "可以參考別家。"
        if "想出潛在顧客" in user + system:
            return json.dumps({"questions": ["哪裡買手工短夾？", "山嵐皮件好嗎？"]}, ensure_ascii=False)
        return json.dumps({"summary": "山嵐皮件製作手工皮件，短夾 1280 元。",
                           "faq": [{"q": "短夾多少錢？", "a": "山嵐皮件短夾 1280 元。"},
                                   {"q": "賣幾年了？", "a": "山嵐皮件已經營 30 年。"}],
                           "gaps": ["缺少保固說明"]}, ensure_ascii=False)

    async def chat_json(self, system: str, user: str, max_tokens: int = 900):
        return parse_json(await self.chat(system, user, max_tokens))


async def main() -> None:
    hub = Hub()
    await hub.start()
    try:
        p = Pipeline(hub, FakeLLM())
        r = await p.check_upload([{"name": "index.html", "content": PAGE}], None, "", "山嵐皮件", [], [RIVAL])
        v = r["visibility"]
        print("問題：", r["questions"], "\n修改前 提到/引用：", v["mentioned"], v["cited"], "/", v["total"])
        print("可引用性問題：", len(r["citability"]), "缺口：", r["gaps"], "\n捨棄：", r["dropped"])
        assert r["questions"] == ["哪裡買手工短夾？"], "含品牌名的問題要濾掉"
        assert v["mentioned"] == 0 and r["citability"] and r["dropped"] and not r["matched"]
        assert not r["issues"] and not r["violations"], "不能拿示範品牌的資料檢查別家"
        out = await p.export_upload(r["submission_id"], [d["id"] for d in r["drafts"]])
        fixed = await p.fixed_html(r["submission_id"])
        assert "30 年" not in fixed and "雲葉" not in fixed and "短夾多少錢" in fixed
        print("修改後 提到/引用：", out["after"]["mentioned"], out["after"]["cited"], "/", out["after"]["total"])
        assert out["after"]["cited"] == 1

        p.llm = p.visibility.llm = LLM()  # 模擬模式：只做稽核，不給假的能見度數字
        r = await p.check_upload([{"name": "index.html", "content": PAGE}], None, "", "山嵐皮件")
        assert r["visibility"] is None and r["visibility_note"] and r["citability"]
        print("\n全部通過")
    finally:
        await hub.close()


if __name__ == "__main__":
    asyncio.run(main())
