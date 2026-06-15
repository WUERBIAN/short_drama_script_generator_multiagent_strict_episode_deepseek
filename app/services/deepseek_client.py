"""DeepSeek API 调用封装。

本项目不提供本地模拟输出：
- 没有 DEEPSEEK_API_KEY 时直接报错；
- 所有生成都通过 DeepSeek API；
- 默认使用 OpenAI SDK 的兼容接口调用。
"""
from __future__ import annotations

import os
import threading
from typing import Optional

from app.config import settings
from app.services.generation_control import GenerationCancelled, raise_if_cancelled


API_KEY_PLACEHOLDERS = (
    "your_deepseek_api_key",
    "your-api-key",
    "api_key_here",
    "apikey_here",
    "你的deepseekkey",
    "你的_api_key",
    "placeholder",
    "example",
)


def validate_deepseek_api_key(api_key: str) -> Optional[str]:
    value = api_key.strip()
    if not value:
        return "请填写真实的 DeepSeek API Key。可在 DeepSeek 开放平台创建后粘贴到界面中。"
    lowered = value.lower().replace(" ", "")
    if any(placeholder in lowered for placeholder in API_KEY_PLACEHOLDERS):
        return "当前填写的是 API Key 示例占位符，不是真实密钥。请替换为 DeepSeek 开放平台创建的 API Key。"
    if not value.startswith("sk-") or len(value) < 20:
        return "DeepSeek API Key 格式不正确。请完整粘贴以“sk-”开头的真实密钥。"
    return None


def friendly_api_error(exc: Exception) -> str:
    status_code = getattr(exc, "status_code", None)
    message = str(exc)
    lowered = message.lower()
    if status_code == 401 or "authentication" in lowered or "invalid api key" in lowered:
        return (
            "DeepSeek API 鉴权失败（401）：当前 API Key 无效、已失效或复制不完整。"
            "请在 DeepSeek 开放平台重新创建或复制密钥，并替换界面中的 API Key。"
        )
    return f"DeepSeek API 调用失败：{message}"


class DeepSeekClient:
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[int] = None,
    ) -> None:
        self.api_key = (api_key or os.getenv("DEEPSEEK_API_KEY", settings.DEEPSEEK_API_KEY)).strip()
        self.model = (model or os.getenv("DEEPSEEK_MODEL", settings.DEEPSEEK_MODEL)).strip()
        self.base_url = (base_url or os.getenv("DEEPSEEK_BASE_URL", settings.DEEPSEEK_BASE_URL)).strip()
        self.timeout = int(timeout or os.getenv("REQUEST_TIMEOUT", settings.REQUEST_TIMEOUT))

    def generate(
        self,
        prompt: str,
        system_prompt: str,
        max_tokens: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> str:
        raise_if_cancelled(cancel_event)
        key_error = validate_deepseek_api_key(self.api_key)
        if key_error:
            raise RuntimeError(key_error)
        if not self.model:
            raise RuntimeError("未配置模型名称，请填写 DEEPSEEK_MODEL。")

        try:
            from openai import OpenAI
        except Exception as exc:
            raise RuntimeError("缺少 openai 依赖，请先执行：python -m pip install -r requirements.txt") from exc

        client = OpenAI(api_key=self.api_key, base_url=self.base_url, timeout=self.timeout)
        try:
            stream = client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ],
                temperature=settings.TEMPERATURE,
                max_tokens=max_tokens or settings.MAX_TOKENS,
                stream=True,
            )
            chunks: list[str] = []
            try:
                for chunk in stream:
                    raise_if_cancelled(cancel_event)
                    if not chunk.choices:
                        continue
                    content = chunk.choices[0].delta.content
                    if content:
                        chunks.append(content)
            finally:
                close = getattr(stream, "close", None)
                if callable(close):
                    close()
            raise_if_cancelled(cancel_event)
            content = "".join(chunks).strip()
            if not content:
                raise RuntimeError("DeepSeek API 返回为空，请检查模型、余额、请求参数或网络状态。")
            return content
        except GenerationCancelled:
            raise
        except Exception as exc:
            raise RuntimeError(friendly_api_error(exc)) from exc
        finally:
            close_client = getattr(client, "close", None)
            if callable(close_client):
                close_client()
