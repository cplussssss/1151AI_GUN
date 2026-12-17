"""把品牌經理填的表單轉成一個品牌資料庫（事實、問題、比對規則、品牌規則）。

每個品牌一個 SQLite 檔，結構跟示範品牌（seed_data.py）相同。
比對規則由填寫的內容自動產生，不需要自己寫 regex。
"""
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE profile (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE facts (key TEXT PRIMARY KEY, label TEXT, value TEXT, question TEXT, patterns TEXT);
CREATE TABLE products (name TEXT PRIMARY KEY, price INTEGER, note TEXT);
CREATE TABLE rules (id TEXT PRIMARY KEY, type TEXT, text TEXT, patterns TEXT, enabled INTEGER);
CREATE TABLE similar_names (name TEXT PRIMARY KEY, note TEXT);
CREATE TABLE edit_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT, role TEXT,
    target TEXT, proposal TEXT, reason TEXT, status TEXT DEFAULT 'pending');
"""

BUSINESS_TYPES = ("LocalBusiness", "CafeOrCoffeeShop", "Restaurant", "Bakery", "Store", "Organization")
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
ZH = "一二三四五六日"
EXAGGERATION = ["最好喝", "最好吃", "全台第一", "第一名", "史上最"]


def text_of(data: dict, key: str, limit: int = 120) -> str:
    return str(data.get(key) or "").strip()[:limit]


def loose(value: str) -> str:
    """比對用：忽略空白差異，台／臺視為相同。"""
    parts = [re.sub("[台臺]", "[台臺]", re.escape(p)) for p in value.split()]
    return r"\s*".join(parts)


def number(value: str) -> str:
    return rf"(?<!\d){re.escape(value)}(?!\d)"


def normalize(data: dict) -> dict[str, Any]:
    """檢查並整理表單內容；不合理的值直接報錯。"""
    out: dict[str, Any] = {k: text_of(data, k) for k in (
        "name", "name_en", "domain", "description", "city", "district", "street",
        "postal_code", "telephone", "opens", "closes")}
    if not out["name"]:
        raise ValueError("品牌名稱不能空白")
    out["business_type"] = text_of(data, "business_type") or "LocalBusiness"
    if out["business_type"] not in BUSINESS_TYPES:
        raise ValueError(f"business_type 只能是 {'、'.join(BUSINESS_TYPES)}")
    for k in ("opens", "closes"):
        if out[k] and not re.fullmatch(r"\d{1,2}:\d{2}", out[k]):
            raise ValueError("營業時間請用 09:00 這種格式")
    if bool(out["opens"]) != bool(out["closes"]):
        raise ValueError("開始和結束營業時間要一起填")
    days = data.get("closed_days") or []
    out["closed_days"] = [d for d in DAYS if d in days]

    products = []
    for p in (data.get("products") or [])[:30]:
        name, price = str(p.get("name", "")).strip()[:60], str(p.get("price", "")).strip().replace(",", "")
        if not name:
            continue
        if not price.isdigit():
            raise ValueError(f"「{name}」的價格要是整數")
        if name not in [x["name"] for x in products]:
            products.append({"name": name, "price": int(price)})
    out["products"] = products

    out["custom_facts"] = [
        {"label": str(f.get("label", "")).strip()[:30], "value": str(f.get("value", "")).strip()[:200],
         "keywords": [str(k).strip() for k in (f.get("keywords") or []) if str(k).strip()][:5]}
        for f in (data.get("custom_facts") or [])[:12]
        if str(f.get("label", "")).strip() and str(f.get("value", "")).strip()]
    for k in ("key_messages", "forbidden"):
        out[k] = [str(x).strip()[:40] for x in (data.get(k) or []) if str(x).strip()][:8]
    return out


def facts_of(b: dict) -> list[tuple[str, str, str, str, list[str]]]:
    """(key, 名稱, 官方內容, 問題, 比對規則)。只建立有填的項目。"""
    name, facts = b["name"], []
    if b["city"]:
        facts.append(("city", "所在城市", b["city"], f"{name}在哪個城市？", [loose(b["city"].rstrip("市縣"))]))
    if b["street"]:
        address = f"{b['city']}{b['district']}{b['street']}"
        pats = [loose(x) for x in (b["district"], b["street"]) if x]
        facts.append(("address", "地址", address, f"{name}的地址在哪裡？", pats))
    if b["opens"]:
        open_days = [ZH[i] for i, d in enumerate(DAYS) if d not in b["closed_days"]]
        label = "每日" if len(open_days) == 7 else "週" + "、".join(open_days)
        pats = [re.escape(t).replace(":", "[:：]") for t in (b["opens"], b["closes"])]
        facts.append(("opening_hours", "營業時間", f"{label} {b['opens']}–{b['closes']}",
                      f"{name}的營業時間是幾點到幾點？", pats))
    if b["closed_days"]:
        chars = [ZH[DAYS.index(d)] for d in b["closed_days"]]
        # 「週二、三公休」這種寫法，第二天前面不會再寫「週」
        pats = [f"(週|星期|周|禮拜)([一二三四五六日][、，和及與 ]*(週|星期|周|禮拜)?)*{c}" for c in chars][:4]
        pats.append("公休|休息|不營業|店休")
        facts.append(("closed_day", "公休日", "每週" + "、".join(chars) + "公休", f"{name}哪一天公休？", pats))
    digits = re.sub(r"\D", "", b["telephone"])
    if digits:
        facts.append(("phone", "電話", b["telephone"], f"{name}的電話是多少？", [r"[- ]?".join(digits[-7:])]))
    for n, p in enumerate(b["products"][:4], 1):
        facts.append((f"product_{chr(96 + n)}", f"{p['name']}價格", f"{p['name']} NT${p['price']}",
                      f"{name}的{p['name']}多少錢？", [number(str(p["price"]))]))
    for n, f in enumerate(b["custom_facts"]):
        key = "info_" + chr(97 + n)
        pats = [loose(k) for k in f["keywords"]] or [loose(f["value"].rstrip("。"))]
        facts.append((key, f["label"], f["value"].rstrip("。"), f"{name}的{f['label']}是什麼？", pats))
    return facts


def profile_of(brand_id: str, b: dict) -> dict[str, str]:
    open_days = [d for d in DAYS if d not in b["closed_days"]]
    description = b["description"] or "，".join(x for x in (b["name"], f"{b['city']}{b['district']}", b["domain"]) if x)
    return {
        "brand_id": brand_id, "name": b["name"], "name_en": b["name_en"],
        "market": f"台灣・{b['city']}" if b["city"] else "台灣", "city": b["city"],
        "domain": b["domain"], "description": description, "website": "",
        "business_type": b["business_type"], "street": b["street"], "district": b["district"],
        "locality": b["city"], "postal_code": b["postal_code"], "telephone": b["telephone"],
        "opening_days": ",".join(open_days), "opens": b["opens"], "closes": b["closes"],
        "form": json.dumps(b, ensure_ascii=False),
    }


def rules_of(b: dict) -> list[tuple[str, str, str, list[str]]]:
    rules = [("tone", "語氣清楚、簡潔，避免誇大用語，例如「最好」「全台第一」。", EXAGGERATION)]
    rules += [("key_message", f"主打「{m}」。", [loose(m)]) for m in b["key_messages"]]
    if b["forbidden"]:
        quoted = "".join(f"「{w}」" for w in b["forbidden"])
        rules.append(("forbidden", f"不得出現{quoted}。", [re.escape(w) for w in b["forbidden"]]))
    rules.append(("fact", "價格、營業時間、地址等事實必須與官方資料一致，不得自行推測。", []))
    rules.append(("layout", "首頁主視覺只放大圖和一句標語，不要在主視覺上加入大段文字。", []))
    return [(f"R{i}", t, text, p) for i, (t, text, p) in enumerate(rules, 1)]


def build(path: Path, brand_id: str, data: dict) -> dict[str, Any]:
    """新增或更新品牌資料庫。更新時保留現有的品牌規則（規則在介面的清單上管理）。"""
    b = normalize(data)
    old_rules = []
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.exists()
    # Windows 上，別的 MCP 連線開著資料庫時不能刪檔，所以更新時留著檔案、只換內容
    con = sqlite3.connect(path, timeout=15)
    if existing:
        old_rules = con.execute("SELECT id, type, text, patterns, enabled FROM rules").fetchall()
        for table in ("profile", "facts", "products", "rules"):
            con.execute(f"DELETE FROM {table}")
    else:
        con.executescript(SCHEMA)
    rules = old_rules or [(i, t, text, json.dumps(p, ensure_ascii=False), 1) for i, t, text, p in rules_of(b)]
    facts = facts_of(b)
    con.executemany("INSERT INTO profile VALUES (?, ?)", profile_of(brand_id, b).items())
    con.executemany("INSERT INTO facts VALUES (?, ?, ?, ?, ?)",
                    [(k, label, v, q, json.dumps(p, ensure_ascii=False)) for k, label, v, q, p in facts])
    con.executemany("INSERT INTO products VALUES (?, ?, '')", [(p["name"], p["price"]) for p in b["products"]])
    con.executemany("INSERT INTO rules VALUES (?, ?, ?, ?, ?)", rules)
    con.commit()
    con.close()
    return {"brand_id": brand_id, "name": b["name"], "facts": len(facts), "rules": len(rules)}
