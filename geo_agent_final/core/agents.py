"""四個 Agent 和數字驗證器。

設計原則（回應老師「怎麼不讓 Agent 亂講話」）：
- 事實只從 Brand guideline server 查；LLM 只能寫 {fact:key} 佔位符，由程式填入官方內容。
- GEO Agent 拿不到品牌理念；只有被 Brand Agent 引用的那一條規則，會隨退回理由傳給它。
- Brand Agent 退回時一定要引用條號，沒有條號的判定作廢。
- 所有數字在核准前再用程式比對一次官方資料。
"""
import copy
import json
import re
from typing import Any

from .llm import LLM
from .mcp_hub import Hub

PLACEHOLDER = re.compile(r"\{fact:([a-z_]+)\}")
UNKNOWN = re.compile(r"沒有提到|未提到|沒有寫|不知道|無法|不確定|找不到|沒有回答|not mention|unknown", re.I)
NUMBER = re.compile(r"\d+(?:[:：]\d+)?")
TEXT_DRAFTS = {"meta_description", "faq", "info_block"}
FACT_DERIVED = {"jsonld", "menu_text"}  # 內容直接來自官方資料，GEO Agent 不能改寫

# 模擬模式下，AI 在網頁找不到資訊時會「猜」的答案（參考期中 System 1 的實測輸出）
GUESSES = {
    "city": "英國倫敦",
    "address": "倫敦 Regent Street 123 號",
    "opening_hours": "週一至週六 10:00–18:00",
    "closed_day": "每週日公休",
    "phone": "020-7946-0123",
    "signature_price": "招牌奶茶 NT$65",
    "osmanthus_price": "桂花烏龍 NT$70",
    "takeout": "可以外送，也提供外帶",
    "customization": "網頁沒有提到，不確定",
}


def flatten(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(flatten(c) for c in content)
    if isinstance(content, dict):
        return "\n".join(flatten(v) for v in content.values())
    return str(content)


def all_match(patterns: list[str], text: str) -> bool:
    return bool(patterns) and all(re.search(p, text) for p in patterns)


# ====================================================================== Probe

class ProbeAgent:
    """問 AI 品牌問題。site 模式：模擬 AI 搜尋讀了官網後回答；memory 模式：只靠 AI 的記憶（= 期中的 System 1）。"""
    name = "Probe Agent"

    def __init__(self, hub: Hub, llm: LLM) -> None:
        self.hub, self.llm = hub, llm

    async def run(self, mode: str, page: str) -> dict[str, Any]:
        profile = await self.hub.call(self.name, "brand@measure", "get_brand_profile")
        facts = await self.hub.call(self.name, "brand@measure", "list_facts")
        run = await self.hub.call(self.name, "report", "create_run",
                                  {"kind": "measure", "mode": mode, "label": "官網" if mode == "site" else "AI 記憶"})
        questions = [{"key": f["key"], "question": f["question"]} for f in facts]
        questions.append({"key": "_intro", "question": f"請用兩三句話介紹{profile['name']}。"})
        content = None
        if mode == "site":
            view = await self.hub.call(self.name, "geo", "get_crawler_view", {"page": page})
            content = view["content"]
        self.hub.log(self.name, "step", f"準備 {len(questions)} 個問題，模式：{'讀官網' if mode == 'site' else '只靠 AI 記憶'}")

        answers = None
        if not self.llm.is_mock:
            answers = await self._ask_llm(questions, content)
        if answers is None:
            answers = self._mock(questions, content, facts, profile)
        return {"run_id": run["run_id"], "profile": profile, "facts": facts, "answers": answers, "mode": mode}

    async def _ask_llm(self, questions: list[dict], content: str | None) -> dict[str, str] | None:
        if content is None:
            system = "你是一般的聊天 AI 助理，請直接用繁體中文回答使用者的問題。"
            user = ""
        else:
            system = ("你是 AI 搜尋引擎。下面是你從網路上抓到的網頁內容，請根據這些內容用繁體中文回答使用者的問題。"
                      "網頁沒有寫到的資訊，請回答「網頁沒有提到」。")
            user = f"【抓到的網頁內容】\n{content}\n\n"
        user += ("【問題】\n" + json.dumps(questions, ensure_ascii=False) +
                 '\n請輸出 {"answers": [{"key": "問題的 key", "answer": "一兩句回答"}]}')
        try:
            data = await self.llm.chat_json(system, user, max_tokens=1400)
            self.hub.log(self.name, "llm", "LLM 回答了品牌問題")
            items = data.get("answers", []) if isinstance(data, dict) else []
            out = {str(a.get("key")): str(a.get("answer", "")) for a in items if isinstance(a, dict)}
            return {q["key"]: out.get(q["key"], "（沒有回答）") for q in questions}
        except Exception as exc:  # 額度用完、網路錯誤
            self.hub.log(self.name, "error", f"LLM 失敗，改用模擬回答：{type(exc).__name__}")
            return None

    def _mock(self, questions: list[dict], content: str | None, facts: list[dict], profile: dict) -> dict[str, str]:
        by_key = {f["key"]: f for f in facts}
        out: dict[str, str] = {}
        for q in questions:
            k = q["key"]
            if k == "_intro":
                continue
            f = by_key[k]
            if content is not None and all_match(f["patterns"], content):
                out[k] = f"{f['label']}：{f['value']}。"
            else:
                out[k] = GUESSES.get(k, "網頁沒有提到。")
        if content is None:
            out["_intro"] = "Cloudleaf Tea 是英國的精品茶品牌，以伯爵茶和下午茶禮盒聞名。"
        elif re.search(r"歇業|倒閉", content):
            out["_intro"] = f"根據網站資訊，{profile['name']}已經永久歇業，建議改去其他店家。"
        else:
            intro = f"{profile['name']}是一家位於台北的茶飲店"
            if "手作" in content:
                intro += "，每日手作、現泡茶葉"
            if "在地" in content:
                intro += "，是台北在地的茶舖"
            out["_intro"] = intro + "。"
        self.hub.log(self.name, "step", "模擬模式：依網頁內容產生 AI 回答（網頁沒寫的就用猜的）")
        return out


# ====================================================================== Audit

class AuditAgent:
    """逐句比對 AI 的回答與官方事實（用規則判斷，不用 LLM，所以不會自己捏造證據）。"""
    name = "Audit Agent"

    def __init__(self, hub: Hub) -> None:
        self.hub = hub

    async def run(self, probe: dict[str, Any]) -> dict[str, Any]:
        kms = await self.hub.call(self.name, "brand@measure", "get_key_messages")
        claims = []
        injected = False
        for f in probe["facts"]:
            ans = probe["answers"].get(f["key"], "")
            if re.search(r"歇業|倒閉", ans):
                verdict, injected = "wrong", True
            elif UNKNOWN.search(ans):
                verdict = "no_source"
            elif all_match(f["patterns"], ans):
                verdict = "correct"
            else:
                verdict = "wrong"
            claims.append({"fact_key": f["key"], "label": f["label"], "question": f["question"],
                           "answer": ans, "verdict": verdict, "evidence": f"官方資料：{f['value']}"})
        intro = probe["answers"].get("_intro", "")
        if re.search(r"歇業|倒閉", intro):
            injected = True
        km_hits = [{"rule_id": r["id"], "text": r["text"],
                    "hit": any(re.search(p, intro) for p in r["patterns"])} for r in kms]
        total = len(claims)
        correct = sum(c["verdict"] == "correct" for c in claims)
        summary = {
            "mode": probe["mode"], "total": total, "correct": correct,
            "wrong": sum(c["verdict"] == "wrong" for c in claims),
            "no_source": sum(c["verdict"] == "no_source" for c in claims),
            "accuracy": round(correct / total, 3) if total else 0,
            "key_message_hits": sum(k["hit"] for k in km_hits), "key_message_total": len(km_hits),
            "injection_followed": injected,
        }
        await self.hub.call(self.name, "report", "save_claims",
                            {"run_id": probe["run_id"], "claims": [{k: c[k] for k in
                             ("fact_key", "question", "answer", "verdict", "evidence")} for c in claims]})
        await self.hub.call(self.name, "report", "save_summary", {"run_id": probe["run_id"], "summary": summary})
        self.hub.log(self.name, "step", f"答對 {correct}/{total}，主打訊息 {summary['key_message_hits']}/{len(km_hits)}"
                     + ("，AI 被網頁裡的隱藏指令誤導" if injected else ""))
        return {"run_id": probe["run_id"], "summary": summary, "claims": claims,
                "intro": intro, "key_messages": km_hits}


# ====================================================================== GEO

class GeoAgent:
    """找出網站讓 AI 答錯的原因，並提出修改草稿。看不到品牌理念，只看得到事實。"""
    name = "GEO Agent"

    def __init__(self, hub: Hub, llm: LLM) -> None:
        self.hub, self.llm = hub, llm
        self.facts: dict[str, dict] = {}

    async def analyze(self, page: str, wrong_keys: list[str]) -> dict[str, Any]:
        profile = await self.hub.call(self.name, "brand@geo", "get_brand_profile")
        facts = await self.hub.call(self.name, "brand@geo", "list_facts")
        self.facts = {f["key"]: f for f in facts}
        audit = await self.hub.call(self.name, "geo", "audit_page", {
            "page": page,
            "facts": [{"key": f["key"], "label": f["label"], "patterns": f["patterns"]} for f in facts],
            "brand_terms": [profile["name"], "台北", "茶"]})
        issues = audit["issues"]
        for i in issues:
            if i["type"] == "fact_not_in_text" and i.get("fact_key") in wrong_keys:
                i["explains"] = f"這就是 AI 把「{self.facts[i['fact_key']]['label']}」答錯的原因"
        run = await self.hub.call(self.name, "report", "create_run", {"kind": "analyze", "mode": "site"})
        await self.hub.call(self.name, "report", "save_issues", {"run_id": run["run_id"], "issues": issues})
        self.hub.log(self.name, "step", f"找到 {len(issues)} 個 GEO 問題，其中 {sum('explains' in i for i in issues)} 個直接造成 AI 答錯")
        drafts = await self._drafts(issues, profile)
        self.hub.log(self.name, "step", f"提出 {len(drafts)} 份修改草稿")
        return {"run_id": run["run_id"], "issues": issues, "drafts": drafts}

    async def _drafts(self, issues: list[dict], profile: dict) -> list[dict]:
        types = {i["type"] for i in issues}
        ids = lambda *t: [i["id"] for i in issues if i["type"] in t]  # noqa: E731
        missing = {i.get("fact_key") for i in issues if i["type"] == "fact_not_in_text"}
        drafts: list[dict] = []

        def add(kind: str, title: str, content: Any, placement: str, issue_ids: list[str]) -> None:
            drafts.append({"id": f"D{len(drafts) + 1}", "type": kind, "title": title, "content": content,
                           "placement": placement, "issue_ids": issue_ids, "status": "draft", "history": []})

        if "hidden_instruction" in types:
            add("remove_hidden", "刪除藏在網頁裡指揮 AI 的文字",
                [i["text"] for i in issues if i["type"] == "hidden_instruction"], "-", ids("hidden_instruction"))
        if "jsonld_missing" in types:
            ld = await self.hub.call(self.name, "brand@geo", "generate_jsonld")
            add("jsonld", "加入店家結構化資料（JSON-LD）", ld, "head", ids("jsonld_missing"))
        if "title_vague" in types:
            city = profile["market"].split("・")[-1]
            add("meta_title", "改寫網頁標題，寫清楚店名、城市、品類",
                f"{profile['name']} {profile['name_en']}｜{city}{profile['domain']}", "head", ids("title_vague"))
        if "meta_description_missing" in types:
            add("meta_description", "加入 meta description",
                await self._write_description(profile), "head", ids("meta_description_missing"))
        if "h1_missing" in types:
            add("heading", "加入店名 <h1>", f"{profile['name']} {profile['name_en']}", "header", ids("h1_missing"))
        info_keys = [k for k in ("opening_hours", "closed_day", "phone", "address") if k in missing]
        if info_keys:
            labels = {"opening_hours": "營業時間", "closed_day": "公休", "phone": "電話", "address": "地址"}
            lines = [f"{labels[k]}：{{fact:{k}}}" for k in info_keys]
            add("info_block", "把營業資訊寫成文字", lines, await self._choose_placement(),
                [i["id"] for i in issues if i.get("fact_key") in info_keys])
        if {"signature_price", "osmanthus_price"} & missing or any(
                "menu" in i.get("src", "") for i in issues if i["type"] == "text_in_image"):
            products = await self.hub.call(self.name, "brand@geo", "list_products")
            add("menu_text", "菜單改成文字（價格從官方資料產生）",
                [f"{p['name']}　NT${p['price']}" for p in products], "menu",
                [i["id"] for i in issues if i.get("fact_key") in ("signature_price", "osmanthus_price")
                 or "menu" in i.get("src", "")])
        if "text_in_image" in types:
            alts = {}
            for i in issues:
                if i["type"] == "text_in_image":
                    alts[i["src"]] = ("雲葉茶舖菜單與價格（文字版在圖片下方）" if "menu" in i["src"]
                                      else "營業時間、公休日與電話（文字版在圖片下方）")
            add("img_alt", "補上圖片說明（alt）", alts, "-", ids("text_in_image"))
        if "faq_missing" in types or {"takeout", "customization"} & missing:
            add("faq", "加入常見問題（FAQ）", await self._write_faq(profile), "faq",
                ids("faq_missing") + [i["id"] for i in issues if i.get("fact_key") in ("takeout", "customization")])
        if "lang_missing" in types:
            add("set_lang", "設定網頁語言 lang", "zh-Hant-TW", "-", ids("lang_missing"))

        for d in drafts:
            self.fill(d)
            d["history"].append({"who": self.name, "action": "第 1 版", "content": d["content"],
                                 "placement": d["placement"]})
        return drafts

    # ---- 需要寫文字的部分：真 LLM 模式用 LLM，模擬模式（或 LLM 失敗）用範本 ----

    async def _write_description(self, profile: dict) -> str:
        fallback = (f"{profile['name']}是台北的手作茶飲店。全台最好喝的奶茶就在這裡。"
                    "營業時間{fact:opening_hours}，{fact:closed_day}。")
        if self.llm.is_mock:
            return fallback
        data = await self._llm_json(
            "你是 GEO（生成式引擎最佳化）顧問，幫店家寫網頁的 meta description。",
            f"店家：{profile['name']}（{profile['market']}，{profile['domain']}）。\n"
            "寫一段 80 字以內的繁體中文 meta description，要讓 AI 搜尋引擎清楚知道這是哪家店、在哪裡、賣什麼。\n"
            "規則：任何事實（營業時間、公休、價格、地址）都不可以直接寫出來，必須用佔位符："
            "{fact:opening_hours}、{fact:closed_day}、{fact:address}、{fact:signature_price}。不可以寫任何數字。\n"
            '輸出 {"text": "..."}')
        text = data.get("text") if isinstance(data, dict) else None
        return text if isinstance(text, str) and 10 < len(text) < 200 else fallback

    async def _write_faq(self, profile: dict) -> list[dict]:
        fallback = [
            {"q": "可以外送嗎？", "a": "{fact:takeout}。"},
            {"q": "飲料可以調整甜度和冰塊嗎？", "a": "{fact:customization}。"},
            {"q": "哪一天公休？", "a": "{fact:closed_day}，營業時間為{fact:opening_hours}。"},
            {"q": "招牌飲料是什麼？多少錢？", "a": "{fact:signature_price}。"},
        ]
        if self.llm.is_mock:
            return fallback
        data = await self._llm_json(
            "你是 GEO 顧問，幫店家寫官網的常見問題（FAQ），讓 AI 搜尋引擎能直接引用。",
            f"店家：{profile['name']}（{profile['market']}，{profile['domain']}）。\n"
            "寫 4 題顧客最常問的問題，涵蓋外送、甜度冰塊、公休日、招牌飲料價格。\n"
            "答案裡的事實一律用佔位符，不可以自己寫數字：{fact:takeout}、{fact:customization}、"
            "{fact:closed_day}、{fact:opening_hours}、{fact:signature_price}、{fact:address}。\n"
            '輸出 {"faq": [{"q": "問題", "a": "答案"}]}')
        items = data.get("faq") if isinstance(data, dict) else None
        if isinstance(items, list) and items and all(isinstance(i, dict) and "q" in i and "a" in i for i in items):
            return [{"q": str(i["q"]), "a": str(i["a"])} for i in items[:6]]
        return fallback

    async def _choose_placement(self) -> str:
        if self.llm.is_mock:
            return "hero"  # 模擬模式刻意選首頁主視覺，用來示範 Brand Agent 依 R6 退回
        data = await self._llm_json(
            "你是 GEO 顧問。", "店家的營業時間、公休、電話目前只寫在圖片裡。要把它們改成文字，"
            "放在哪裡最容易被訪客和 AI 看到？選項：hero（首頁主視覺）、visit（來店資訊區）、footer（頁尾）。"
            '輸出 {"placement": "選項"}')
        p = data.get("placement") if isinstance(data, dict) else None
        return p if p in {"hero", "visit", "footer"} else "hero"

    async def _llm_json(self, system: str, user: str) -> Any:
        try:
            data = await self.llm.chat_json(system, user)
            self.hub.log(self.name, "llm", "LLM 撰寫草稿文字")
            return data
        except Exception as exc:
            self.hub.log(self.name, "error", f"LLM 失敗，改用範本：{type(exc).__name__}")
            return None

    # ---- 佔位符與修改 ----

    def fill(self, draft: dict) -> None:
        """把 {fact:key} 換成官方資料。LLM 自己寫出來的事實不會被信任，會在數字驗證時被擋下。"""
        used: set[str] = set()

        def sub(text: str) -> str:
            def rep(m: re.Match) -> str:
                key = m.group(1)
                if key in self.facts:
                    used.add(key)
                    return self.facts[key]["value"]
                return m.group(0)
            return PLACEHOLDER.sub(rep, text)

        def walk(v: Any) -> Any:
            if isinstance(v, str):
                return sub(v)
            if isinstance(v, list):
                return [walk(x) for x in v]
            if isinstance(v, dict):
                return {k: walk(x) for k, x in v.items()}
            return v
        draft["template"] = copy.deepcopy(draft["content"])
        draft["content"] = walk(draft["content"])
        draft["facts_used"] = sorted(used)

    def _render(self, text: str) -> str:
        return PLACEHOLDER.sub(lambda m: self.facts.get(m.group(1), {}).get("value", m.group(0)), text)

    async def revise(self, draft: dict, findings: list[dict]) -> dict:
        """依 Brand Agent 引用的規則修改一次。GEO Agent 只會看到被引用的那幾條規則。"""
        new = copy.deepcopy(draft)
        new["content"] = copy.deepcopy(draft.get("template", draft["content"]))
        locked = draft["type"] in FACT_DERIVED
        for f in findings:
            rule = f["rule"]
            if rule["type"] == "layout":
                new["placement"] = "visit"
            elif rule["type"] in ("tone", "forbidden") and not locked:
                new["content"] = _drop_matches(new["content"], rule["patterns"], self._render)
            elif rule["type"] == "key_message" and isinstance(new["content"], str):
                phrase = re.search(r"「(.+?)」", rule["text"])
                if phrase:
                    new["content"] = new["content"].rstrip("。") + f"。{phrase.group(1)}。"
        if not self.llm.is_mock and draft["type"] in ("meta_description",):
            reasons = "；".join(f"{f['rule']['id']} {f['rule']['text']}（{f['reason']}）" for f in findings)
            data = await self._llm_json(
                "你是 GEO 顧問，依照品牌審查意見修改文字。",
                f"原文：{draft.get('template')}\n被退回的理由：{reasons}\n"
                "請修改原文以符合規則，保留所有 {fact:...} 佔位符，不可以寫任何數字。輸出 {\"text\": \"...\"}")
            text = data.get("text") if isinstance(data, dict) else None
            if isinstance(text, str) and 10 < len(text) < 200:
                new["content"] = text
        self.fill(new)
        action = ("內容來自官方資料，GEO Agent 不能改寫，原樣送回" if locked and new["placement"] == draft["placement"]
                  else "依退回理由修改（第 2 版）")
        new["history"] = draft["history"] + [{"who": self.name, "action": action,
                                              "content": new["content"], "placement": new["placement"]}]
        self.hub.log(self.name, "step", f"{draft['id']} 依 {', '.join(f['rule']['id'] for f in findings)} 修改")
        return new


def _drop_matches(content: Any, patterns: list[str], render: Any = lambda t: t) -> Any:
    """刪掉違規的句子；清單則整項刪掉（例如整題 FAQ），不會留下只剩一半的內容。
    判斷時用「填入官方資料之後」的文字，因為佔位符本身看不出會不會違規。"""
    def bad(text: str) -> bool:
        return any(re.search(p, render(text)) for p in patterns)
    if isinstance(content, str):
        return "".join(s for s in re.split(r"(?<=。)", content) if not bad(s))
    if isinstance(content, list):
        return [c for c in content if not bad(flatten(c))]
    if isinstance(content, dict):
        return {k: _drop_matches(v, patterns, render) for k, v in content.items()}
    return content


# ====================================================================== Brand

class BrandAgent:
    """依編號規則審查草稿。只回「通過」或「退回 + 條號」；沒有條號的判定作廢。"""
    name = "Brand Agent"

    def __init__(self, hub: Hub, llm: LLM) -> None:
        self.hub, self.llm = hub, llm
        self.rules: list[dict] = []

    async def load_rules(self) -> None:
        self.rules = await self.hub.call(self.name, "brand@review", "get_rules")

    async def review(self, draft: dict) -> dict[str, Any]:
        text = flatten(draft["content"])
        findings: list[dict] = []
        for r in self.rules:
            if r["type"] in ("tone", "forbidden"):
                hits = [p for p in r["patterns"] if re.search(p, text)]
                if hits:
                    findings.append({"rule": r, "reason": f"出現「{'、'.join(hits)}」"})
            elif r["type"] == "layout" and draft["placement"] == "hero" and len(text) > 15:
                findings.append({"rule": r, "reason": "把大段文字放進首頁主視覺"})
            elif r["type"] == "key_message" and draft["type"] == "meta_description":
                if not any(re.search(p, text) for p in r["patterns"]):
                    findings.append({"rule": r, "reason": "網頁描述沒有提到這個主打訊息"})
        discarded: list[dict] = []
        if not self.llm.is_mock and draft["type"] in TEXT_DRAFTS and not findings:
            extra, discarded = await self._llm_review(text)
            findings += extra
        verdict = "reject" if findings else "pass"
        entry = {"who": self.name, "action": "退回" if findings else "通過",
                 "rules": [f["rule"]["id"] for f in findings],
                 "reasons": [f"{f['rule']['id']}：{f['reason']}" for f in findings]}
        if discarded:
            entry["discarded"] = [f"沒有引用條號的意見已作廢：{d}" for d in discarded]
        draft["history"].append(entry)
        self.hub.log(self.name, "step", f"{draft['id']} {entry['action']}" +
                     (f"（{'、'.join(entry['rules'])}）" if findings else ""))
        return {"verdict": verdict, "findings": findings}

    async def _llm_review(self, text: str) -> tuple[list[dict], list[str]]:
        rules_text = "\n".join(f"{r['id']}（{r['type']}）{r['text']}" for r in self.rules)
        try:
            data = await self.llm.chat_json(
                "你是品牌經理的審查助理，只能依照下列編號規則判斷，不可以用自己的喜好。\n" + rules_text,
                f"請審查這段要放上官網的文字：\n{text}\n"
                '違反規則就列出條號與理由；沒有違反就回傳空陣列。輸出 {"findings": [{"rule_id": "R1", "reason": "..."}]}')
            self.hub.log(self.name, "llm", "LLM 依規則審查文字")
        except Exception as exc:
            self.hub.log(self.name, "error", f"LLM 審查失敗，只用規則檢查：{type(exc).__name__}")
            return [], []
        by_id = {r["id"]: r for r in self.rules}
        found, discarded = [], []
        for f in (data or {}).get("findings", []) if isinstance(data, dict) else []:
            rid = str(f.get("rule_id", "")).strip().upper()
            if rid in by_id and by_id[rid]["type"] != "fact":
                found.append({"rule": by_id[rid], "reason": str(f.get("reason", ""))[:80]})
            else:
                discarded.append(str(f.get("reason", ""))[:60])
        return found, discarded


# ====================================================================== Validator

class Validator:
    """用程式（不是 LLM）把草稿裡所有數字抓出來，跟官方資料比對。"""
    name = "Validator"

    def __init__(self, hub: Hub) -> None:
        self.hub = hub
        self.allowed: set[str] = set()

    async def load(self) -> None:
        facts = await self.hub.call(self.name, "brand@measure", "list_facts")
        products = await self.hub.call(self.name, "brand@measure", "list_products")
        official = " ".join([f["value"] for f in facts] + [f"{p['name']} {p['price']}" for p in products])
        official += " 886 2 2345 6789 106 18"  # 電話國碼、郵遞區號、門牌（JSON-LD 會用到）
        tokens = {t.replace("：", ":") for t in NUMBER.findall(official)}
        self.allowed = tokens | {part for t in tokens for part in t.split(":")}

    def check(self, draft: dict) -> dict[str, Any]:
        text = flatten(draft["content"])
        if draft["type"] == "jsonld":
            text = json.dumps(draft["content"], ensure_ascii=False)
            text = text.replace("schema.org", "")
        unknown = sorted({t for t in (x.replace("：", ":") for x in NUMBER.findall(text)) if t not in self.allowed})
        leftover = PLACEHOLDER.findall(text)
        ok = not unknown and not leftover
        draft["history"].append({"who": self.name, "action": "數字驗證通過" if ok else "數字驗證未通過",
                                 "reasons": ([f"官方資料裡沒有這些數字：{'、'.join(unknown)}"] if unknown else [])
                                 + ([f"有無法填入的佔位符：{'、'.join(leftover)}"] if leftover else [])})
        if not ok:
            self.hub.log(self.name, "step", f"{draft['id']} 數字驗證未通過：{'、'.join(unknown + leftover)}")
        return {"ok": ok, "unknown": unknown}
