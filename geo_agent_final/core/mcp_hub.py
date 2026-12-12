"""MCP 連線中心：啟動各個 MCP server，並在 client 端再加一層「每個 Agent 只能用哪些工具」。

同一個 brand_server.py 會用不同身分啟動多次（BRAND_ROLE），
所以權限是 server 端控管；這裡的 AGENT_ACCESS 是 client 端的第二道防線。
每一次工具呼叫都會記進 trace，前端右側的「工具呼叫紀錄」就是讀這裡。
"""
import json
import os
import sys
import time
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

from mcp import Client, StdioServerParameters
from mcp.types import TextContent

ROOT = Path(__file__).resolve().parent.parent

# 連線名稱 → (server 檔案, 身分)
SERVERS = {
    "brand@measure": ("brand_server.py", "measure"),
    "brand@geo": ("brand_server.py", "geo_agent"),
    "brand@review": ("brand_server.py", "brand_agent"),
    "brand@manager": ("brand_server.py", "manager"),
    "geo": ("geo_server.py", None),
    "report": ("report_server.py", None),
    "intake": ("intake_server.py", None),
}

ALL = "*"
# 回傳清單的工具：只有一項時 SDK 只給一個區塊，要包回 list
LIST_TOOLS = {"list_facts", "list_products", "list_similar_names", "get_rules", "get_key_messages",
              "list_rules_all", "list_edit_requests"}
AGENT_ACCESS: dict[str, dict[str, Any]] = {
    "Probe Agent": {"brand@measure": {"get_brand_profile", "list_facts", "get_key_messages"},
                    "geo": {"get_crawler_view", "get_page_text"}, "report": {"create_run"}, "intake": {"get_submission"}},
    "Audit Agent": {"brand@measure": {"list_facts", "get_key_messages"},
                    "report": {"save_claims", "save_summary"}},
    "GEO Agent": {"geo": {"audit_citability", "audit_page", "audit_source", "audit_visible_text", "get_meta", "get_structured_data", "get_headings", "list_images",
                          "find_fact_in_text", "find_hidden_instructions", "get_page_text"},
                  "brand@geo": {"get_brand_profile", "get_fact", "list_facts", "list_products", "generate_jsonld"},
                  "report": {"create_run", "save_issues", "save_draft"},
                  "intake": {"get_submission", "get_screenshot"}},
    "Brand Agent": {"brand@review": {"get_rules", "get_fact", "list_facts"}, "report": {"save_draft"}},
    "Validator": {"brand@measure": {"list_facts", "list_products", "get_brand_profile"}},
    "品牌經理": {"brand@manager": ALL, "report": {"save_draft", "get_report"}},
    "使用者": {"intake": {"submit_code", "submit_screenshot", "get_submission", "save_fixed", "get_fixed"}},
    "系統": {"report": ALL},
}


class ToolDenied(Exception):
    pass


def _parse(result: Any) -> Any:
    parts = [c.text for c in result.content if isinstance(c, TextContent)]
    joined = "\n".join(parts)
    if result.is_error:
        raise RuntimeError(joined or "工具執行失敗")
    try:
        return json.loads(joined)
    except json.JSONDecodeError:
        try:
            return [json.loads(p) for p in parts]  # 回傳 list 時，SDK 會拆成多個區塊
        except json.JSONDecodeError:
            return joined


def _short(value: Any, n: int = 140) -> str:
    s = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + "…"


class Hub:
    def __init__(self) -> None:
        self.stack = AsyncExitStack()
        self.clients: dict[str, Client] = {}
        self.trace: list[dict[str, Any]] = []
        self.seq = 0

    async def start(self) -> None:
        for name, (script, role) in SERVERS.items():
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            if role:
                env["BRAND_ROLE"] = role
            params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "servers" / script)], env=env)
            self.clients[name] = await self.stack.enter_async_context(Client(params, mode="auto"))

    async def close(self) -> None:
        await self.stack.aclose()

    async def tools(self) -> dict[str, list[str]]:
        out = {}
        for name, c in self.clients.items():
            listing = await c.list_tools()
            out[name] = sorted(t.name for t in listing.tools)
        return out

    def log(self, agent: str, kind: str, text: str, **extra: Any) -> None:
        self.seq += 1
        self.trace.append({"seq": self.seq, "time": time.strftime("%H:%M:%S"), "agent": agent,
                           "kind": kind, "text": text, **extra})
        del self.trace[:-500]

    async def call(self, agent: str, server: str, tool: str, args: dict[str, Any] | None = None) -> Any:
        allowed = AGENT_ACCESS.get(agent, {}).get(server)
        if allowed is None or (allowed != ALL and tool not in allowed):
            self.log(agent, "denied", f"{server}.{tool}", server=server, tool=tool)
            raise ToolDenied(f"{agent} 沒有權限使用 {server}.{tool}")
        started = time.perf_counter()
        try:
            result = await self.clients[server].call_tool(tool, args or {})
            data = _parse(result)
            if tool in LIST_TOOLS and isinstance(data, dict):
                data = [data]
            self.log(agent, "tool", f"{server}.{tool}", server=server, tool=tool,
                     ok=True, ms=round((time.perf_counter() - started) * 1000), preview=_short(data))
            return data
        except Exception as exc:
            self.log(agent, "tool", f"{server}.{tool}", server=server, tool=tool, ok=False, preview=str(exc)[:200])
            raise
