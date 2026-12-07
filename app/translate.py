"""OpenAI 兼容翻译客户端（默认 DeepSeek），支持 SSE 流式、缓存、重试、取消。"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from urllib.parse import urlsplit
from collections import OrderedDict
from dataclasses import dataclass, replace

import requests

SYSTEM_EN2ZH = (
    "你是实时字幕翻译器。把用户提供的英文翻译成自然、简洁、口语化的中文。"
    "只输出译文，不要解释、不要加引号、不要重复原文。"
    "人名、产品名、代码、命令、URL 原样保留。若输入本身就是中文或代码，原样返回。"
)

SYSTEM_ZH2EN = (
    "把用户的中文翻译成地道、自然、适合直接发给 AI 助手对话的英文。"
    "只输出英文译文，不要解释、不要加引号。保留代码、命令、专有名词原样。"
)

DIRECTIONS = {
    "en2zh": SYSTEM_EN2ZH,
    "en2zh_cards": SYSTEM_EN2ZH + (
        "输入已分段，每段以单独一行的 [[TT:数字]] 标记开始。"
        "按原顺序原样输出每个标记（包括方括号和编号），紧接着输出该段的完整译文。"
        "不要增删标记，不要跨段合并内容，不要加标题或代码围栏包住整份输出。"
    ),
    "zh2en": SYSTEM_ZH2EN,
}


class AuthError(RuntimeError):
    """API Key 无效 / 无权限。"""


class TranslateError(RuntimeError):
    """网络、服务端或协议错误。"""


class PermanentError(TranslateError):
    """Bad request, endpoint, or protocol that a retry will not fix."""


class Cancelled(RuntimeError):
    """调用方主动取消。"""


@dataclass
class ApiSettings:
    base_url: str = "https://api.deepseek.com/v1"
    model: str = "deepseek-chat"
    api_key: str = ""
    timeout: float = 20.0
    temperature: float = 0.3

    @classmethod
    def from_config(cls, cfg: dict) -> "ApiSettings":
        api = (cfg or {}).get("api", {})
        try:
            timeout = float(api.get("timeout_s", 20))
        except (TypeError, ValueError):
            timeout = 20.0
        return cls(
            base_url=str(api.get("base_url") or "https://api.deepseek.com/v1").strip(),
            model=str(api.get("model") or "deepseek-chat").strip(),
            api_key=str(api.get("api_key") or "").strip(),
            timeout=timeout,
            temperature=float(api.get("temperature", 0.3) or 0.3),
        )

    def endpoint(self) -> str:
        base = self.base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return base + "/chat/completions"


class Translator:
    def __init__(self, settings: ApiSettings, cache_size: int = 512) -> None:
        self.settings = replace(settings)
        self._sessions = threading.local()
        self._cache: OrderedDict[str, str] = OrderedDict()
        self._cache_size = cache_size
        self._lock = threading.Lock()
        self.request_count = 0
        self.cache_hits = 0

    # ------------------------------------------------------------------ #
    def update_settings(self, settings: ApiSettings) -> None:
        with self._lock:
            if settings != self.settings:
                self.settings = replace(settings)
                self._cache.clear()

    def has_key(self) -> bool:
        return bool(self.settings.api_key)

    # ------------------------------------------------------------------ #
    def translate(
        self,
        text: str,
        direction: str = "en2zh",
        on_delta=None,
        should_cancel=None,
    ) -> str:
        text = (text or "").strip()
        if not text:
            return ""
        if direction not in DIRECTIONS:
            raise ValueError(f"unknown direction: {direction}")
        if should_cancel and should_cancel():
            raise Cancelled()
        key = hashlib.sha1(f"{direction}\x00{text}".encode("utf-8")).hexdigest()
        with self._lock:
            settings = self.settings
            if not settings.api_key:
                raise AuthError("尚未配置 API Key")
            if key in self._cache:
                self.cache_hits += 1
                cached = self._cache[key]
                self._cache.move_to_end(key)
                return cached

        result = self._translate_with_retry(settings, text, direction, on_delta, should_cancel)
        if not result.strip():
            raise TranslateError("服务返回空译文")
        if should_cancel and should_cancel():
            raise Cancelled()
        with self._lock:
            if settings is not self.settings:
                raise Cancelled()
            self._cache[key] = result
            self._cache.move_to_end(key)
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return result

    # ------------------------------------------------------------------ #
    def _translate_with_retry(self, settings, text, direction, on_delta, should_cancel) -> str:
        delays = (0.0, 1.0, 3.0)
        last_error: Exception | None = None
        for attempt, delay in enumerate(delays):
            until = time.monotonic() + delay
            while True:
                if should_cancel and should_cancel():
                    raise Cancelled()
                remaining = until - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(remaining, 0.10))
            emitted = {"any": False}

            def _delta(chunk: str) -> None:
                emitted["any"] = True
                if on_delta:
                    on_delta(chunk)

            try:
                return self._request_stream(settings, text, direction, _delta, should_cancel)
            except Cancelled:
                raise
            except (AuthError, PermanentError):
                raise
            except TranslateError as exc:
                last_error = exc
                if emitted["any"]:
                    break  # 已经吐字了，重试会重复
                if attempt == len(delays) - 1:
                    break
            except requests.RequestException as exc:  # noqa: PERF203
                last_error = self._net_error(exc)
                if emitted["any"] or attempt == len(delays) - 1:
                    break
        raise last_error or TranslateError("翻译失败")

    # ------------------------------------------------------------------ #
    def _net_error(self, exc: BaseException) -> TranslateError:
        """把 requests 的异常翻译成给人看的话，并带上当前接口地址。"""
        name = exc.__class__.__name__
        hint = {
            "ConnectionError": "接口地址连不上（服务没开 / 地址写错 / 被防火墙拦了）",
            "ConnectTimeout": "连接超时，检查网络或代理",
            "ReadTimeout": "读取超时，模型响应太慢，可把超时调大",
            "SSLError": "TLS 握手失败，常见于代理或证书问题",
            "ProxyError": "代理配置有误",
        }.get(name, "检查网络、代理与接口地址")
        return TranslateError(f"网络错误：{name}（{self.settings.base_url} → {hint}）")

    # ------------------------------------------------------------------ #
    def _request_stream(self, settings, text, direction, on_delta, should_cancel) -> str:
        if should_cancel and should_cancel():
            raise Cancelled()

        try:
            url = urlsplit(settings.endpoint())
            localhost = url.hostname in {"localhost", "127.0.0.1", "::1"}
            if (not url.hostname or url.username or url.password or url.query or url.fragment or
                    (url.scheme != "https" and not (localhost and url.scheme == "http"))):
                raise ValueError
        except ValueError:
            raise PermanentError("翻译地址必须使用 HTTPS；本机服务可用 http://localhost 或环回地址") from None
        payload = {
            "model": settings.model,
            "messages": [
                {"role": "system", "content": DIRECTIONS[direction]},
                {"role": "user", "content": text},
            ],
            "temperature": settings.temperature,
            "stream": True,
        }
        headers = {
            "Authorization": f"Bearer {settings.api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }
        with self._lock:
            self.request_count += 1
        session = getattr(self._sessions, "value", None)
        if session is None:
            session = self._sessions.value = requests.Session()
        try:
            resp = session.post(
                settings.endpoint(),
                json=payload,
                headers=headers,
                timeout=(10, settings.timeout),
                stream=True,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise self._net_error(exc) from exc

        with resp:
            if resp.status_code in (401, 403):
                raise AuthError(f"API Key 无效或无权访问（HTTP {resp.status_code}）")
            if resp.status_code == 429:
                raise TranslateError("请求过于频繁（HTTP 429）")
            if 300 <= resp.status_code < 500:
                raise PermanentError(f"接口拒绝请求（HTTP {resp.status_code}），请检查地址和模型")
            if resp.status_code >= 500:
                raise TranslateError(f"服务端错误 HTTP {resp.status_code}")

            content_type = resp.headers.get("Content-Type", "")
            if "text/event-stream" not in content_type:
                return self._parse_plain(resp, on_delta)

            resp.encoding = "utf-8"
            pieces: list[str] = []
            for raw in resp.iter_lines(chunk_size=64, decode_unicode=True):
                if should_cancel and should_cancel():
                    raise Cancelled()
                if not raw:
                    continue
                line = raw.strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data or data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                choices = obj.get("choices") or [{}]
                delta = (choices[0].get("delta") or {}).get("content") or ""
                if not delta:
                    delta = (choices[0].get("message") or {}).get("content") or ""
                if delta:
                    pieces.append(delta)
                    on_delta(delta)
            return "".join(pieces).strip()

    def _parse_plain(self, resp, on_delta) -> str:
        try:
            obj = resp.json()
        except ValueError as exc:
            raise TranslateError("响应不是合法 JSON") from exc
        try:
            content = obj["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise TranslateError("响应结构异常") from exc
        content = (content or "").strip()
        if content and on_delta:
            on_delta(content)
        return content

    # ------------------------------------------------------------------ #
    def ping(self) -> float:
        """连通性/鉴权自检，返回耗时秒。"""
        start = time.perf_counter()
        out = self.translate("ping", "zh2en")
        if not out:
            raise TranslateError("服务返回空内容")
        return time.perf_counter() - start
