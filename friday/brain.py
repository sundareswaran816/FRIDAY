"""Local LLM client (Ollama / LM Studio / llama.cpp via OpenAI-compatible API).

The brain is strictly optional: when no local server or model is reachable,
F.R.I.D.A.Y. says so gracefully and all instant skills keep working offline.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

import httpx

from friday.config import Config, is_loopback_url


class BrainError(RuntimeError):
    """Friendly, speakable error raised when the local LLM can't answer."""


@dataclass(slots=True)
class BrainStatus:
    available: bool = False
    model: str | None = None
    configured_model: str = ""
    base_url: str = ""
    reason: str | None = None
    models: list[str] = field(default_factory=list)
    remote: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "available": self.available,
            "model": self.model,
            "configured_model": self.configured_model,
            "base_url": self.base_url,
            "reason": self.reason,
            "models": list(self.models),
            "remote": self.remote,
        }


def _norm(name: str) -> str:
    return name.strip().lower()


def _find_model(models: list[str], wanted: str) -> str | None:
    if not wanted:
        return None
    wanted_n = _norm(wanted)
    for m in models:
        if _norm(m) == wanted_n:
            return m
    for m in models:
        m_n = _norm(m)
        if ":" not in wanted_n and m_n == f"{wanted_n}:latest":
            return m
        if wanted_n.endswith(":latest") and m_n == wanted_n[: -len(":latest")]:
            return m
        if ":" not in m_n and f"{m_n}:latest" == wanted_n:
            return m
    return None


def _is_embedding(name: str) -> bool:
    low = name.lower()
    return any(tag in low for tag in ("embed", "bge-", "bge_", "rerank", "nomic-embed"))


def _clean_error_body(body: str) -> str:
    text = (body or "").strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            err = data.get("error") or data.get("detail") or data.get("message")
            if isinstance(err, dict):
                err = err.get("message") or json.dumps(err)
            if err:
                return str(err)[:240]
    except Exception:
        pass
    return text[:240] or "unknown error"


class LocalBrain:
    """Streaming chat client for a local OpenAI-compatible server."""

    CACHE_SECONDS = 8.0

    def __init__(self, config: Config, transport: httpx.AsyncBaseTransport | None = None):
        self.llm = config.llm
        self._status = BrainStatus(
            base_url=self.llm.base_url,
            configured_model=self.llm.model,
            remote=not is_loopback_url(self.llm.base_url),
        )
        self._checked_at = 0.0
        self._lock = asyncio.Lock()
        self._remote_blocked = (not is_loopback_url(self.llm.base_url)) and (not self.llm.allow_remote_llm)
        self._client = httpx.AsyncClient(
            transport=transport,
            trust_env=bool(self.llm.allow_remote_llm),
            headers=self._headers(),
        )

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.llm.api_key:
            headers["Authorization"] = f"Bearer {self.llm.api_key}"
        return headers

    async def close(self) -> None:
        await self._client.aclose()

    # ------------------------------------------------------------------ status
    async def status(self, force: bool = False) -> BrainStatus:
        fresh = (time.monotonic() - self._checked_at) < self.CACHE_SECONDS
        if self._status.available and not force and fresh:
            return self._status
        if not self._status.available and not force and fresh and self._checked_at > 0:
            return self._status
        async with self._lock:
            # Another caller may have refreshed while we waited for the lock.
            if not force and self._checked_at > 0 and (time.monotonic() - self._checked_at) < 1.0:
                return self._status
            self._status = await self._discover()
            self._checked_at = time.monotonic()
            return self._status

    async def _discover(self) -> BrainStatus:
        base = BrainStatus(base_url=self.llm.base_url, configured_model=self.llm.model,
                           remote=not is_loopback_url(self.llm.base_url))
        if self._remote_blocked:
            base.reason = (
                "That brain address isn't on this machine. Set [llm].allow_remote_llm = true "
                "in the config if you really want to send chats off-device."
            )
            return base

        timeout = httpx.Timeout(3.0, connect=1.5)
        url = f"{self.llm.base_url}/models"
        try:
            response = await self._client.get(url, timeout=timeout)
        except httpx.RequestError:
            base.reason = (
                f"No local brain answering at {self.llm.base_url}. "
                "Start Ollama (or your local LLM server) and I'll pick it up automatically."
            )
            return base

        models: list[str] | None = None
        if response.status_code == 200:
            try:
                payload = response.json()
                items = payload.get("data") if isinstance(payload, dict) else payload
                found: list[str] = []
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict):
                            name = item.get("id") or item.get("name") or item.get("model")
                            if name:
                                found.append(str(name))
                models = found
            except Exception:
                base.reason = "The local brain's model list wasn't readable."
                return base
        elif self.llm.base_url.rstrip("/").endswith("/v1"):
            # Fall back to Ollama's native tags endpoint.
            native = self.llm.base_url.rstrip("/")[:-3] + "/api/tags"
            try:
                r2 = await self._client.get(native, timeout=timeout)
                if r2.status_code == 200:
                    data2 = r2.json()
                    models = [
                        str(m.get("name"))
                        for m in data2.get("models", [])
                        if isinstance(m, dict) and m.get("name")
                    ]
            except Exception:
                models = None

        if models is None:
            if response.status_code in (401, 403):
                base.reason = "The local brain refused the API key. Check [llm].api_key in the config."
            else:
                base.reason = (
                    f"The brain at {self.llm.base_url} answered with HTTP {response.status_code}. "
                    "Check the address in [llm].base_url."
                )
            return base

        base.models = models
        if not models:
            base.reason = (
                "The local brain is running but has no models yet. "
                f"Pull one with: ollama pull {self.llm.model}"
            )
            return base

        chosen: str | None = None
        for candidate in [self.llm.model, *self.llm.fallbacks]:
            chosen = _find_model(models, candidate)
            if chosen:
                break
        if chosen is None:
            chat_models = [m for m in models if not _is_embedding(m)]
            if chat_models:
                chosen = chat_models[0]
        if chosen is None:
            base.reason = "Only embedding models are installed; I need a chat model to think with."
            return base

        base.available = True
        base.model = chosen
        return base

    # -------------------------------------------------------------------- chat
    async def stream_chat(self, messages: list[dict[str, str]]) -> AsyncIterator[str]:
        status = await self.status()
        if not status.available:
            status = await self.status(force=True)
        if not status.available or not status.model:
            raise BrainError(status.reason or "My local brain isn't available right now.")

        url = f"{self.llm.base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": status.model,
            "messages": messages,
            "stream": True,
            "temperature": float(self.llm.temperature),
            "max_tokens": int(self.llm.max_tokens),
        }
        timeout = httpx.Timeout(
            connect=3.0, read=float(self.llm.timeout_seconds), write=10.0, pool=5.0
        )
        try:
            async with self._client.stream(
                "POST", url, json=payload, timeout=timeout,
                headers={"Content-Type": "application/json"},
            ) as response:
                if response.status_code != 200:
                    body = (await response.aread()).decode("utf-8", "replace")
                    detail = _clean_error_body(body)
                    if response.status_code == 404:
                        self._checked_at = 0.0  # Model may have been removed; rediscover.
                        raise BrainError(
                            f"The local model '{status.model}' isn't answering. ({detail})"
                        )
                    raise BrainError(f"The local brain returned an error: {detail}")
                async for line in response.aiter_lines():
                    line = line.strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data:
                        continue
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(chunk, dict) and chunk.get("error"):
                        raise BrainError(f"The local brain returned an error: {_clean_error_body(json.dumps(chunk))}")
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    content = delta.get("content")
                    if content:
                        yield str(content)
        except BrainError:
            raise
        except httpx.TimeoutException as exc:
            raise BrainError("The local model took too long to answer, boss.") from exc
        except httpx.RequestError as exc:
            raise BrainError("I lost contact with the local brain, boss. Is the server still running?") from exc

    async def complete(self, messages: list[dict[str, str]]) -> str:
        parts: list[str] = []
        async for piece in self.stream_chat(messages):
            parts.append(piece)
        return "".join(parts)
