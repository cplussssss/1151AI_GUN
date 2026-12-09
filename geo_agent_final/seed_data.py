#!/usr/bin/env python3
"""建立 Demo 用的品牌資料（data/brand.db）。

雲葉茶舖 Cloudleaf Tea 是課堂測試用的虛構品牌，所有資料都是編的。
重新執行會清空並重建資料庫：python seed_data.py
"""
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "brand.db"

PROFILE = {
    "brand_id": "cloudleaf",
    "name": "雲葉茶舖",
    "name_en": "Cloudleaf Tea",
    "market": "台灣・台北市",
    "domain": "手作茶飲店",
    "description": "台北大安區的手作茶飲店，每日現泡茶葉，主打烏龍與奶茶。",
    "website": "site/current/index.html",
    # 給結構化資料（JSON-LD）用的欄位
    "street": "雲和街 18 號",
    "district": "大安區",
    "locality": "台北市",
    "postal_code": "106",
    "telephone": "+886-2-2345-6789",
    "opening_days": "Tuesday,Wednesday,Thursday,Friday,Saturday,Sunday",
    "opens": "11:00",
    "closes": "20:00",
}

# key, 名稱, 官方內容, 問題, 比對規則（每一條 regex 都要出現才算答對）
FACTS = [
    ("city", "所在城市", "台北市", "雲葉茶舖在哪個城市？", ["台北|臺北"]),
    ("address", "地址", "台北市大安區雲和街 18 號", "雲葉茶舖的地址在哪裡？", ["大安", "雲和街"]),
    ("opening_hours", "營業時間", "週二至週日 11:00–20:00", "雲葉茶舖的營業時間是幾點到幾點？",
     ["11[:：]00|上午 ?11|早上 ?11|11 ?點", "20[:：]00|晚上 ?8|20 ?點|8 ?點"]),
    ("closed_day", "公休日", "每週一公休", "雲葉茶舖哪一天公休？",
     ["週一|星期一|周一|禮拜一", "公休|休息|不營業|店休"]),
    ("phone", "電話", "02-2345-6789", "雲葉茶舖的電話是多少？", ["2345[- ]?6789"]),
    ("signature_price", "招牌奶茶價格", "雲葉招牌奶茶 NT$55", "雲葉茶舖的招牌奶茶多少錢？", ["55"]),
    ("osmanthus_price", "桂花烏龍價格", "桂花烏龍 NT$60", "雲葉茶舖的桂花烏龍多少錢？", ["60"]),
    ("takeout", "外帶外送", "可外帶，暫不提供外送", "雲葉茶舖可以外送嗎？",
     ["不提供外送|沒有外送|無外送|不外送|暫不提供"]),
    ("customization", "甜度冰塊", "可調整甜度與冰塊", "雲葉茶舖的飲料可以調整甜度和冰塊嗎？", ["可以|可調整|能調整"]),
]

PRODUCTS = [
    ("雲葉招牌奶茶", 55, "烏龍茶底加鮮奶，店內最受歡迎"),
    ("桂花烏龍", 60, "台灣烏龍加桂花，香氣清爽"),
    ("炭焙鐵觀音", 60, "木炭慢焙，茶湯濃郁"),
    ("蜜香紅茶", 50, "花蓮蜜香紅茶，自然果蜜香"),
    ("四季春青茶", 45, "清爽順口的日常青茶"),
    ("黑糖珍珠鮮奶", 70, "店內手炒黑糖珍珠"),
    ("檸檬綠茶", 55, "現切檸檬加綠茶"),
    ("烏龍奶蓋", 65, "烏龍茶加手打奶蓋"),
]

# 編號規則：Brand Agent 退回草稿時必須引用條號
# type: tone（調性）、key_message（主打訊息）、forbidden（禁用詞）、layout（版面）、fact（事實）
RULES = [
    ("R1", "tone", "語氣溫暖、簡潔，避免誇大用語，例如「最好喝」「全台第一」。",
     ["最好喝", "全台第一", "第一名", "史上最"], 1),
    ("R2", "key_message", "主打「每日手作、現泡茶葉」。", ["手作"], 1),
    ("R3", "key_message", "強調「台北在地茶舖」。", ["在地"], 1),
    ("R4", "forbidden", "不得出現「便宜」「廉價」。", ["便宜", "廉價"], 1),
    ("R5", "fact", "價格、營業時間、地址等事實必須與官方資料一致，不得自行推測。", [], 1),
    ("R6", "layout", "首頁主視覺只放大圖和一句標語，不要在主視覺上加入大段文字。", [], 1),
]

SIMILAR_NAMES = [
    ("Cloudleaf", "其他國家同名或相近名稱的品牌，與本店無關"),
    ("雲葉", "其他使用「雲葉」字樣的商家，與本店無關"),
]


def build() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()
    con = sqlite3.connect(DB_PATH)
    con.executescript(
        """
        CREATE TABLE profile (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE facts (key TEXT PRIMARY KEY, label TEXT, value TEXT, question TEXT, patterns TEXT);
        CREATE TABLE products (name TEXT PRIMARY KEY, price INTEGER, note TEXT);
        CREATE TABLE rules (id TEXT PRIMARY KEY, type TEXT, text TEXT, patterns TEXT, enabled INTEGER);
        CREATE TABLE similar_names (name TEXT PRIMARY KEY, note TEXT);
        CREATE TABLE edit_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT, role TEXT,
            target TEXT, proposal TEXT, reason TEXT, status TEXT DEFAULT 'pending');
        """
    )
    con.executemany("INSERT INTO profile VALUES (?, ?)", PROFILE.items())
    con.executemany(
        "INSERT INTO facts VALUES (?, ?, ?, ?, ?)",
        [(k, label, v, q, json.dumps(p, ensure_ascii=False)) for k, label, v, q, p in FACTS],
    )
    con.executemany("INSERT INTO products VALUES (?, ?, ?)", PRODUCTS)
    con.executemany(
        "INSERT INTO rules VALUES (?, ?, ?, ?, ?)",
        [(i, t, text, json.dumps(p, ensure_ascii=False), e) for i, t, text, p, e in RULES],
    )
    con.executemany("INSERT INTO similar_names VALUES (?, ?)", SIMILAR_NAMES)
    con.commit()
    con.close()
    print(f"已建立 {DB_PATH}")


if __name__ == "__main__":
    build()
