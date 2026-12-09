"""整個流程：量測 → 分析（GEO Agent 提草稿、Brand Agent 審查、退回修改一次）→ 品牌經理核准 → 上線 → 再測。

退回流程（取代 LLM Mediator）：
  第 1 版被退回 → GEO Agent 依引用的規則改一次 → 第 2 版還是被退回 → 標成「衝突」，交給品牌經理決定。
  中間沒有第三個 LLM，所以不會多一個會亂講話的地方。
"""
import asyncio
from typing import Any

from . import site_patcher
from .agents import AuditAgent, BrandAgent, GeoAgent, ProbeAgent, Validator
from .llm import LLM
from .mcp_hub import Hub

PAGE = "current/index.html"


class Pipeline:
    def __init__(self, hub: Hub, llm: LLM) -> None:
        self.hub, self.llm = hub, llm
        self.probe, self.audit = ProbeAgent(hub, llm), AuditAgent(hub)
        self.geo, self.brand, self.validator = GeoAgent(hub, llm), BrandAgent(hub, llm), Validator(hub)
        self.lock = asyncio.Lock()
        self.baseline: dict[str, Any] | None = None   # 改善前（重置後第一次讀官網的量測）
        self.latest: dict[str, Any] | None = None     # 最近一次讀官網的量測
        self.memory: dict[str, Any] | None = None     # 只靠 AI 記憶的量測
        self.analysis: dict[str, Any] | None = None
        site_patcher.ensure_site()

    # ---------------- 量測 ----------------
    async def measure(self, mode: str = "site") -> dict[str, Any]:
        async with self.lock:
            self.hub.log("系統", "phase", "量測現況：Probe Agent 問 AI，Audit Agent 逐句比對")
            probe = await self.probe.run(mode, PAGE)
            result = await self.audit.run(probe)
            if mode == "memory":
                self.memory = result
            else:
                if self.baseline is None:
                    self.baseline = result
                self.latest = result
            return result

    # ---------------- 分析與審查 ----------------
    async def analyze(self) -> dict[str, Any]:
        async with self.lock:
            self.hub.log("系統", "phase", "分析：GEO Agent 找問題、提草稿；Brand Agent 依編號規則審查")
            wrong = [c["fact_key"] for c in (self.latest or {}).get("claims", []) if c["verdict"] != "correct"]
            result = await self.geo.analyze(PAGE, wrong)
            await self.brand.load_rules()
            await self.validator.load()
            final = []
            for d in result["drafts"]:
                r1 = await self.brand.review(d)
                if r1["verdict"] == "reject":
                    d = await self.geo.revise(d, r1["findings"])
                    r2 = await self.brand.review(d)
                    d["status"] = "conflict" if r2["verdict"] == "reject" else "ready"
                    if d["status"] == "conflict":
                        d["conflict_rules"] = [f["rule"]["id"] for f in r2["findings"]]
                        d["history"].append({"who": "系統", "action": "改了一次仍未通過，交給品牌經理決定"})
                else:
                    d["status"] = "ready"
                if not self.validator.check(d)["ok"]:
                    d["status"] = "blocked"
                await self.hub.call("GEO Agent", "report", "save_draft", {"run_id": result["run_id"], "draft": d})
                final.append(d)
            result["drafts"] = final
            counts = {s: sum(d["status"] == s for d in final) for s in ("ready", "conflict", "blocked")}
            self.hub.log("系統", "step", f"草稿：{counts['ready']} 份可核准、{counts['conflict']} 份衝突、{counts['blocked']} 份被擋下")
            self.analysis = result
            return result

    # ---------------- 核准與上線 ----------------
    async def approve(self, draft_ids: list[str]) -> dict[str, Any]:
        async with self.lock:
            if not self.analysis:
                raise ValueError("請先執行分析")
            chosen = [d for d in self.analysis["drafts"] if d["id"] in draft_ids and d["status"] in ("ready", "conflict")]
            done = site_patcher.apply(chosen)
            for d in chosen:
                d["status"] = "applied"
                d["history"].append({"who": "品牌經理", "action": "核准並上線"})
                await self.hub.call("品牌經理", "report", "save_draft", {"run_id": self.analysis["run_id"], "draft": d})
            self.hub.log("品牌經理", "step", f"核准 {len(done)} 份修改，官網已更新")
            return {"applied": done}

    def reset(self) -> None:
        site_patcher.reset_site()
        self.baseline = self.latest = self.analysis = None
        self.hub.log("系統", "phase", "官網已重置為原始版本")

    def compare(self) -> dict[str, Any] | None:
        if not self.baseline or not self.latest or self.baseline["run_id"] == self.latest["run_id"]:
            return None
        before = {c["fact_key"]: c["verdict"] for c in self.baseline["claims"]}
        after = {c["fact_key"]: c for c in self.latest["claims"]}
        fixed = [after[k]["label"] for k in after if after[k]["verdict"] == "correct" and before.get(k) != "correct"]
        return {"before": self.baseline["summary"], "after": self.latest["summary"], "fixed": fixed}

    # ---------------- 品牌經理設定（manager 身分） ----------------
    async def brand_overview(self) -> dict[str, Any]:
        who = "品牌經理"
        return {
            "profile": await self.hub.call(who, "brand@manager", "get_brand_profile"),
            "facts": await self.hub.call(who, "brand@manager", "list_facts"),
            "products": await self.hub.call(who, "brand@manager", "list_products"),
            "rules": await self.hub.call(who, "brand@manager", "list_rules_all"),
        }

    async def set_rule(self, rule_id: str, enabled: bool) -> Any:
        return await self.hub.call("品牌經理", "brand@manager", "set_rule_enabled", {"rule_id": rule_id, "enabled": enabled})

    async def add_rule(self, rule_type: str, text: str, keywords: list[str]) -> Any:
        return await self.hub.call("品牌經理", "brand@manager", "add_rule",
                                   {"rule_type": rule_type, "text": text, "keywords": keywords})
