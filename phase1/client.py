"""Minimal HTTP client for llama-server's OpenAI-compatible chat endpoint.

Phase 1 only talks to the local server; it never touches the desktop.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

import requests

from .config import Config
from .imageops import PreparedImage


@dataclass
class InferenceResult:
    content: str
    wall_ms: float
    http_status: int
    finish_reason: str = ""
    usage: dict = field(default_factory=dict)
    timings: dict = field(default_factory=dict)
    model: str = ""
    error: Optional[str] = None

    def as_dict(self) -> dict:
        return {
            "content": self.content,
            "wall_ms": round(self.wall_ms, 2),
            "http_status": self.http_status,
            "finish_reason": self.finish_reason,
            "usage": self.usage,
            "timings": self.timings,
            "model": self.model,
            "error": self.error,
        }


class LlamaClient:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.base = cfg.server["base_url"].rstrip("/")
        self.model = cfg.server.get("model", "")
        self.timeout = float(cfg.server.get("request_timeout_s", 180))
        self.session = requests.Session()
        # Never route localhost through a desktop proxy.
        self.session.trust_env = False

    def health(self) -> tuple[bool, str]:
        try:
            r = self.session.get(self.base + "/health",
                                 timeout=float(self.cfg.server.get("health_timeout_s", 5)))
            return r.status_code == 200 and '"ok"' in r.text, r.text
        except requests.RequestException as exc:
            return False, str(exc)

    def models(self) -> dict:
        r = self.session.get(self.base + "/v1/models", timeout=10)
        r.raise_for_status()
        return r.json()

    def chat(
        self,
        image: PreparedImage,
        system_prompt: str,
        user_text: str,
        *,
        max_tokens: int,
        temperature: Optional[float] = None,
    ) -> InferenceResult:
        inf = self.cfg.inference
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_text},
                        {"type": "image_url", "image_url": {"url": image.data_uri()}},
                    ],
                },
            ],
            "temperature": float(inf.get("temperature", 0.0) if temperature is None else temperature),
            "top_p": float(inf.get("top_p", 1.0)),
            "max_tokens": int(max_tokens),
            "stream": False,
        }
        # llama-server extension: per-request switch for the cross-request prompt cache.
        if "cache_prompt" in inf:
            payload["cache_prompt"] = bool(inf["cache_prompt"])
        seed = int(inf.get("seed", -1))
        if seed >= 0:
            payload["seed"] = seed
        t0 = time.perf_counter()
        try:
            r = self.session.post(self.base + "/v1/chat/completions", json=payload,
                                  timeout=self.timeout)
            wall_ms = (time.perf_counter() - t0) * 1000.0
        except requests.RequestException as exc:
            return InferenceResult("", (time.perf_counter() - t0) * 1000.0, 0, error=str(exc))
        if r.status_code != 200:
            return InferenceResult("", wall_ms, r.status_code, error=r.text[:2000])
        try:
            data = r.json()
            choice = data["choices"][0]
            content = choice.get("message", {}).get("content") or ""
            return InferenceResult(
                content=content.strip(),
                wall_ms=wall_ms,
                http_status=r.status_code,
                finish_reason=choice.get("finish_reason", ""),
                usage=data.get("usage", {}) or {},
                timings=data.get("timings", {}) or {},
                model=data.get("model", ""),
            )
        except (ValueError, KeyError, IndexError) as exc:
            return InferenceResult("", wall_ms, r.status_code, error=f"bad response: {exc}; body={r.text[:500]}")
