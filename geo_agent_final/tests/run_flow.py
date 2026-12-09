#!/usr/bin/env python3
"""不開網頁，直接跑一次完整流程（預設模擬模式）：python tests/run_flow.py"""
import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LLM_MODE", "mock")

from core.llm import LLM  # noqa: E402
from core.mcp_hub import Hub  # noqa: E402
from core.pipeline import Pipeline  # noqa: E402


async def main() -> None:
    hub, llm = Hub(), LLM()
    await hub.start()
    try:
        p = Pipeline(hub, llm)
        p.reset()
        mem = await p.measure("memory")
        print("只靠 AI 記憶：", mem["summary"])
        before = await p.measure("site")
        print("改善前：", before["summary"])
        a = await p.analyze()
        print("問題數：", len(a["issues"]))
        for d in a["drafts"]:
            steps = " → ".join(h["action"] for h in d["history"])
            print(f"  {d['id']} {d['type']:<16} {d['status']:<9} {steps}")
        ok = [d["id"] for d in a["drafts"] if d["status"] == "ready"]
        print(await p.approve(ok))
        after = await p.measure("site")
        print("改善後：", after["summary"])
        print("比較：", json.dumps(p.compare(), ensure_ascii=False))
        denied = [t for t in hub.trace if t["kind"] == "denied"]
        print("trace 筆數：", len(hub.trace), "被拒絕：", len(denied))
    finally:
        await hub.close()


if __name__ == "__main__":
    asyncio.run(main())
