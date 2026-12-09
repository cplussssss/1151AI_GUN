#!/usr/bin/env python3
"""Report log MCP server：記錄每次量測、問題清單、草稿與判定。

Agent 之間不直接對話，而是把固定格式的 JSON 寫進這裡、再從這裡讀出來，
所以每一步都有紀錄，任何 MCP client（例如 Claude Desktop）都能打開來看。
"""
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.getenv("REPORT_DB", ROOT / "data" / "report.db"))

mcp = MCPServer("report-log", instructions="GEO 稽核紀錄：量測結果、GEO 問題、修改草稿與審查判定。")

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT, kind TEXT,
    mode TEXT, label TEXT, summary TEXT);
CREATE TABLE IF NOT EXISTS claims (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, fact_key TEXT,
    question TEXT, answer TEXT, verdict TEXT, evidence TEXT);
CREATE TABLE IF NOT EXISTS issues (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, issue_id TEXT,
    type TEXT, severity TEXT, detail TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS drafts (id TEXT PRIMARY KEY, run_id INTEGER, issue_id TEXT, type TEXT,
    placement TEXT, content TEXT, status TEXT, history TEXT);
"""


def db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@mcp.tool()
def create_run(kind: str, mode: str = "", label: str = "") -> dict:
    """開一筆新紀錄。kind：measure（量測）或 analyze（分析）。"""
    if kind not in {"measure", "analyze"}:
        raise ToolError("kind 只能是 measure 或 analyze")
    with db() as con:
        cur = con.execute("INSERT INTO runs (created, kind, mode, label, summary) VALUES (?, ?, ?, ?, '{}')",
                          (now(), kind, mode, label))
        return {"run_id": cur.lastrowid}


@mcp.tool()
def save_claims(run_id: int, claims: list[dict]) -> dict:
    """存一次量測的每一句判定：fact_key、question、answer、verdict（correct / wrong / no_source）、evidence。"""
    with db() as con:
        con.executemany(
            "INSERT INTO claims (run_id, fact_key, question, answer, verdict, evidence) VALUES (?, ?, ?, ?, ?, ?)",
            [(run_id, c.get("fact_key"), c.get("question"), c.get("answer"), c.get("verdict"), c.get("evidence"))
             for c in claims])
    return {"run_id": run_id, "saved": len(claims)}


@mcp.tool()
def save_summary(run_id: int, summary: dict) -> dict:
    """存一次紀錄的摘要（例如答對率、主打訊息出現率）。"""
    with db() as con:
        con.execute("UPDATE runs SET summary = ? WHERE id = ?", (json.dumps(summary, ensure_ascii=False), run_id))
    return {"run_id": run_id, "ok": True}


@mcp.tool()
def save_issues(run_id: int, issues: list[dict]) -> dict:
    """存 GEO 問題清單。"""
    with db() as con:
        con.executemany(
            "INSERT INTO issues (run_id, issue_id, type, severity, detail, data) VALUES (?, ?, ?, ?, ?, ?)",
            [(run_id, i.get("id"), i.get("type"), i.get("severity"), i.get("detail"),
              json.dumps(i, ensure_ascii=False)) for i in issues])
    return {"run_id": run_id, "saved": len(issues)}


@mcp.tool()
def save_draft(run_id: int, draft: dict) -> dict:
    """新增或更新一份修改草稿（含狀態與審查歷程）。"""
    with db() as con:
        con.execute(
            "INSERT OR REPLACE INTO drafts (id, run_id, issue_id, type, placement, content, status, history) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (draft["id"], run_id, draft.get("issue_id"), draft.get("type"), draft.get("placement"),
             draft.get("content") if isinstance(draft.get("content"), str)
             else json.dumps(draft.get("content"), ensure_ascii=False),
             draft.get("status"), json.dumps(draft.get("history", []), ensure_ascii=False)))
    return {"draft_id": draft["id"], "status": draft.get("status")}


def run_row(con: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    r = con.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if r is None:
        raise ToolError(f"沒有紀錄 {run_id}")
    d = dict(r)
    d["summary"] = json.loads(d["summary"] or "{}")
    return d


@mcp.tool()
def get_report(run_id: int) -> dict:
    """讀取一次紀錄的完整內容。"""
    with db() as con:
        run = run_row(con, run_id)
        run["claims"] = [dict(r) for r in con.execute("SELECT * FROM claims WHERE run_id = ?", (run_id,))]
        run["issues"] = [json.loads(r["data"]) for r in con.execute("SELECT data FROM issues WHERE run_id = ?", (run_id,))]
        drafts = []
        for r in con.execute("SELECT * FROM drafts WHERE run_id = ?", (run_id,)):
            d = dict(r)
            d["history"] = json.loads(d["history"] or "[]")
            drafts.append(d)
        run["drafts"] = drafts
    return run


@mcp.tool()
def list_runs(limit: int = 20) -> list:
    """列出最近的紀錄。"""
    with db() as con:
        rows = con.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (max(1, min(limit, 100)),)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["summary"] = json.loads(d["summary"] or "{}")
        out.append(d)
    return out


@mcp.tool()
def compare_runs(before_run_id: int, after_run_id: int) -> dict:
    """比較兩次量測：答對率、主打訊息出現率，以及哪些問題從錯變對。"""
    with db() as con:
        a, b = run_row(con, before_run_id), run_row(con, after_run_id)
        va = {r["fact_key"]: r["verdict"] for r in con.execute("SELECT fact_key, verdict FROM claims WHERE run_id = ?", (before_run_id,))}
        vb = {r["fact_key"]: r["verdict"] for r in con.execute("SELECT fact_key, verdict FROM claims WHERE run_id = ?", (after_run_id,))}
    fixed = [k for k in vb if vb[k] == "correct" and va.get(k) != "correct"]
    broken = [k for k in vb if vb[k] != "correct" and va.get(k) == "correct"]
    return {"before": a["summary"], "after": b["summary"], "fixed": fixed, "regressed": broken}


@mcp.resource("report://latest")
def latest() -> str:
    """最近 5 筆紀錄的摘要（JSON）。"""
    return json.dumps(list_runs(5), ensure_ascii=False, indent=2)


if __name__ == "__main__":
    mcp.run(transport="stdio")
