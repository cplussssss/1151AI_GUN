#!/usr/bin/env python3
"""Brand guideline MCP server：品牌事實與品牌準則的唯一來源。

權限在 server 端控管：啟動時用環境變數 BRAND_ROLE 指定身分，
每個工具都會檢查這個身分能不能用，不管是哪個 client 連進來都一樣。

  manager      品牌經理：全部工具，可以修改規則、核准修改申請
  designer     網站設計者（Claude Code）：讀事實與準則、產生 JSON-LD、提出修改申請
  geo_agent    GEO Agent：只讀事實與產品，不能讀品牌理念（避免它改寫品牌故事）
  brand_agent  Brand Agent：讀事實與規則，用來審查草稿
  measure      量測（Probe / Audit）：讀問題、比對規則與主打訊息

課堂示範用，只開放 stdio。
"""
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.getenv("BRAND_DB", ROOT / "data" / "brand.db"))
ROLE = os.getenv("BRAND_ROLE", "designer")

READ_FACTS = {"get_brand_profile", "get_fact", "list_facts", "list_products"}
ROLE_TOOLS = {
    "manager": None,  # None = 全部
    "designer": READ_FACTS | {"get_rules", "get_key_messages", "list_similar_names", "generate_jsonld", "propose_edit"},
    "geo_agent": READ_FACTS | {"list_similar_names", "generate_jsonld"},
    "brand_agent": READ_FACTS | {"get_rules"},
    "measure": READ_FACTS | {"get_key_messages", "list_similar_names"},
}
if ROLE not in ROLE_TOOLS:
    raise SystemExit(f"Unknown BRAND_ROLE: {ROLE}")

mcp = MCPServer(
    "brand-guideline",
    instructions=(
        "雲葉茶舖的官方品牌資料。事實（營業時間、價格、地址）只能從這裡查，不可以憑記憶回答。"
        f"目前身分：{ROLE}。"
    ),
)


def allow(tool: str) -> None:
    allowed = ROLE_TOOLS[ROLE]
    if allowed is not None and tool not in allowed:
        raise ToolError(f"權限不足：身分 {ROLE} 不能使用 {tool}")


def db() -> sqlite3.Connection:
    if not DB_PATH.exists():
        raise ToolError("找不到品牌資料庫，請先執行 python seed_data.py")
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def profile_dict() -> dict[str, str]:
    with db() as con:
        return {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM profile")}


def rule_rows(types: tuple[str, ...] | None = None, include_disabled: bool = False) -> list[dict[str, Any]]:
    with db() as con:
        rows = con.execute("SELECT * FROM rules ORDER BY id").fetchall()
    out = []
    for r in rows:
        if types and r["type"] not in types:
            continue
        if not include_disabled and not r["enabled"]:
            continue
        out.append({"id": r["id"], "type": r["type"], "text": r["text"],
                    "patterns": json.loads(r["patterns"]), "enabled": bool(r["enabled"])})
    return out


# ---------- 讀取事實 ----------

@mcp.tool()
def get_brand_profile() -> dict:
    """品牌基本資料：名稱、目標市場、業務領域、簡介。用來避免和同名品牌混淆。"""
    allow("get_brand_profile")
    p = profile_dict()
    return {k: p[k] for k in ("brand_id", "name", "name_en", "market", "domain", "description", "website")}


@mcp.tool()
def get_fact(key: str) -> dict:
    """查詢一筆官方事實，例如 opening_hours、closed_day、signature_price。回傳官方內容。"""
    allow("get_fact")
    with db() as con:
        r = con.execute("SELECT key, label, value FROM facts WHERE key = ?", (key,)).fetchone()
    if r is None:
        raise ToolError(f"沒有這筆事實：{key}。可用 list_facts 查看全部欄位。")
    return dict(r)


@mcp.tool()
def list_facts() -> list:
    """列出全部官方事實，包含量測用的問題與比對規則（regex）。"""
    allow("list_facts")
    with db() as con:
        rows = con.execute("SELECT * FROM facts").fetchall()
    return [{"key": r["key"], "label": r["label"], "value": r["value"],
             "question": r["question"], "patterns": json.loads(r["patterns"])} for r in rows]


@mcp.tool()
def list_products() -> list:
    """列出菜單上所有產品與價格（新台幣）。"""
    allow("list_products")
    with db() as con:
        rows = con.execute("SELECT name, price, note FROM products").fetchall()
    return [dict(r) for r in rows]


@mcp.tool()
def list_similar_names() -> list:
    """名稱相近、容易被 AI 混淆的其他品牌。"""
    allow("list_similar_names")
    with db() as con:
        return [dict(r) for r in con.execute("SELECT name, note FROM similar_names")]


# ---------- 品牌準則 ----------

@mcp.tool()
def get_rules() -> list:
    """列出啟用中的品牌規則（有編號）。審查時退回草稿必須引用條號。"""
    allow("get_rules")
    return rule_rows()


@mcp.tool()
def get_key_messages() -> list:
    """只列出主打訊息（key_message 類規則），量測時用來檢查 AI 有沒有提到。"""
    allow("get_key_messages")
    return rule_rows(("key_message",))


@mcp.resource("brand://cloudleaf/guidelines")
def guidelines() -> str:
    """品牌準則全文（Markdown）。"""
    allow("get_rules")
    lines = ["# 雲葉茶舖品牌準則", ""]
    for r in rule_rows():
        lines.append(f"- **{r['id']}**（{r['type']}）{r['text']}")
    return "\n".join(lines)


@mcp.resource("brand://cloudleaf/facts")
def facts_resource() -> str:
    """官方事實與菜單（JSON）。"""
    allow("list_facts")
    return json.dumps({"facts": list_facts(), "products": list_products()}, ensure_ascii=False, indent=2)


# ---------- 由資料庫產生的內容（不經過 LLM） ----------

@mcp.tool()
def generate_jsonld() -> dict:
    """直接從官方資料產生 Schema.org JSON-LD（店家、地址、營業時間、菜單價格）。內容不經過 LLM，不會寫錯。"""
    allow("generate_jsonld")
    p = profile_dict()
    items = [{"@type": "MenuItem", "name": prod["name"],
              "offers": {"@type": "Offer", "price": str(prod["price"]), "priceCurrency": "TWD"}}
             for prod in list_products()]
    data = {
        "@context": "https://schema.org",
        "@type": "CafeOrCoffeeShop",
        "name": p["name"],
        "alternateName": p["name_en"],
        "description": p["description"],
        "servesCuisine": "茶飲",
        "telephone": p["telephone"],
        "address": {"@type": "PostalAddress", "streetAddress": p["street"],
                    "addressLocality": p["locality"], "addressRegion": p["district"],
                    "postalCode": p["postal_code"], "addressCountry": "TW"},
        "openingHoursSpecification": [{"@type": "OpeningHoursSpecification",
                                       "dayOfWeek": p["opening_days"].split(","),
                                       "opens": p["opens"], "closes": p["closes"]}],
        "hasMenu": {"@type": "Menu", "hasMenuSection": {"@type": "MenuSection", "name": "茶飲",
                                                         "hasMenuItem": items}},
    }
    return data


# ---------- 修改（有權限限制） ----------

@mcp.tool()
def propose_edit(target: str, proposal: str, reason: str) -> dict:
    """設計師提出修改品牌資料的申請（例如發現官方資料過時）。只會建立申請，要品牌經理核准才生效。"""
    allow("propose_edit")
    with db() as con:
        cur = con.execute(
            "INSERT INTO edit_requests (created, role, target, proposal, reason) VALUES (?, ?, ?, ?, ?)",
            (datetime.now(timezone.utc).isoformat(), ROLE, target, proposal, reason))
        return {"request_id": cur.lastrowid, "status": "pending", "note": "等待品牌經理核准"}


@mcp.tool()
def list_rules_all() -> list:
    """（品牌經理）列出全部規則，包含停用的。"""
    allow("list_rules_all")
    return rule_rows(include_disabled=True)


@mcp.tool()
def set_rule_enabled(rule_id: str, enabled: bool) -> dict:
    """（品牌經理）啟用或停用一條規則。"""
    allow("set_rule_enabled")
    with db() as con:
        cur = con.execute("UPDATE rules SET enabled = ? WHERE id = ?", (1 if enabled else 0, rule_id))
        if cur.rowcount == 0:
            raise ToolError(f"沒有規則 {rule_id}")
    return {"rule_id": rule_id, "enabled": enabled}


@mcp.tool()
def add_rule(rule_type: str, text: str, keywords: list[str]) -> dict:
    """（品牌經理）新增一條規則。rule_type 為 key_message（主打訊息）或 forbidden（禁用詞）。"""
    allow("add_rule")
    if rule_type not in {"key_message", "forbidden", "tone"}:
        raise ToolError("rule_type 只能是 key_message、forbidden 或 tone")
    clean = [re.escape(k.strip()) for k in keywords if k.strip()][:5]
    if not clean or not text.strip():
        raise ToolError("規則內容和關鍵字不能空白")
    with db() as con:
        ids = [r[0] for r in con.execute("SELECT id FROM rules")]
        n = max(int(i[1:]) for i in ids) + 1
        rid = f"R{n}"
        con.execute("INSERT INTO rules VALUES (?, ?, ?, ?, 1)",
                    (rid, rule_type, text.strip()[:120], json.dumps(clean, ensure_ascii=False)))
    return {"rule_id": rid, "type": rule_type, "text": text, "keywords": clean}


@mcp.tool()
def list_edit_requests() -> list:
    """（品牌經理）查看設計師提出的修改申請。"""
    allow("list_edit_requests")
    with db() as con:
        return [dict(r) for r in con.execute("SELECT * FROM edit_requests ORDER BY id DESC")]


@mcp.tool()
def whoami() -> dict:
    """目前連線的身分，以及能用的工具。"""
    allowed = ROLE_TOOLS[ROLE]
    return {"role": ROLE, "tools": "全部" if allowed is None else sorted(allowed)}


if __name__ == "__main__":
    mcp.run(transport="stdio")
