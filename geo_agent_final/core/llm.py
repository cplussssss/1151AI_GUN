"""LLM 連線：Cloudflare Workers AI（跟課堂範例一樣用 OpenAI 相容介面），或模擬模式。

模擬模式（LLM_MODE=mock，或沒有設定 Cloudflare 金鑰時）不呼叫任何 API，
每個 Agent 改用固定規則產生結果。用途：沒網路或額度用完時 demo 備援，以及測試流程。
"""
import json
import os
import re
from typing import Any

from openai import AsyncOpenAI

DEFAULT_MODEL = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
DEFAULT_VISION_MODEL = "@cf/meta/llama-4-scout-17b-16e-instruct"


class LLM:
    def __init__(self) -> None:
        account = os.getenv("CLOUDFLARE_ACCOUNT_ID")
        token = os.getenv("CLOUDFLARE_API_TOKEN")
        wanted = os.getenv("LLM_MODE", "auto").lower()
        self.model = os.getenv("CLOUDFLARE_MODEL", DEFAULT_MODEL)
        self.vision_model = os.getenv("CLOUDFLARE_VISION_MODEL", DEFAULT_VISION_MODEL)
        self.client: AsyncOpenAI | None = None
        base_url = os.getenv("LLM_BASE_URL")  # 選用：改接其他 OpenAI 相容服務（測試時也用這個）
        if wanted != "mock" and token and (account or base_url):
            self.client = AsyncOpenAI(
                base_url=base_url or f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1",
                api_key=token, timeout=60.0)
        self.calls = 0
        self.max_calls = int(os.getenv("LLM_MAX_CALLS_PER_SESSION", "200"))

    @property
    def is_mock(self) -> bool:
        return self.client is None

    @property
    def label(self) -> str:
        return "模擬模式（不呼叫 LLM）" if self.is_mock else f"Cloudflare：{self.model.split('/')[-1]}"

    async def chat(self, system: str, user: str, max_tokens: int = 900) -> str:
        if self.client is None:
            raise RuntimeError("模擬模式沒有 LLM")
        if self.calls >= self.max_calls:
            raise RuntimeError("已達本次啟動的 LLM 呼叫上限（保護免費額度）")
        self.calls += 1
        resp = await self.client.chat.completions.create(
            model=self.model, max_tokens=max_tokens, temperature=0.2,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
        return resp.choices[0].message.content or ""

    async def read_image(self, prompt: str, data_url: str) -> str:
        """用看得懂圖片的模型讀截圖。"""
        if self.client is None:
            raise RuntimeError("模擬模式沒有 LLM")
        if self.calls >= self.max_calls:
            raise RuntimeError("已達本次啟動的 LLM 呼叫上限（保護免費額度）")
        self.calls += 1
        resp = await self.client.chat.completions.create(
            model=self.vision_model, max_tokens=1500, temperature=0,
            messages=[{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": data_url}}]}])
        return resp.choices[0].message.content or ""

    async def chat_json(self, system: str, user: str, max_tokens: int = 900) -> Any:
        """要求 LLM 只回 JSON；解析失敗回傳 None，由呼叫端改用規則版本。"""
        text = await self.chat(system + "\n只輸出 JSON，不要任何其他文字。", user, max_tokens)
        return parse_json(text)


def parse_json(text: str) -> Any:
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    for candidate in (text, _first_block(text, "{", "}"), _first_block(text, "[", "]")):
        if not candidate:
            continue
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    return None


def _first_block(text: str, open_ch: str, close_ch: str) -> str:
    start, end = text.find(open_ch), text.rfind(close_ch)
    return text[start:end + 1] if start != -1 and end > start else ""
