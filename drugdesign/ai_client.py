"""Optional AI rationale enhancement (OpenAI-compatible / OpenRouter /
Gemini / Anthropic).

The local engine always produces the full scientific rationale first; this
module can only *add* an optional external commentary paragraph. Every
failure path returns the local rationale untouched — AI is an enhancement,
never a gate. No API key is ever required to run the application.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .resources import user_data_dir

SETTINGS_FILE = "ai_settings.json"
DEFAULT_SETTINGS: dict[str, Any] = {
    "enabled": False,
    "provider": "openai",          # openai | openrouter | gemini | anthropic
    "base_url": "",                # override for OpenAI-compatible endpoints
    "api_key": "",
    "model": "",
    "timeout_seconds": 25,
}

PROVIDER_DEFAULTS = {
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
    "openrouter": {"base_url": "https://openrouter.ai/api/v1",
                   "model": "openai/gpt-4o-mini"},
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta",
               "model": "gemini-2.0-flash"},
    "anthropic": {"base_url": "https://api.anthropic.com/v1",
                  "model": "claude-3-5-haiku-latest"},
}


def settings_path() -> Path:
    return Path(user_data_dir()) / SETTINGS_FILE


def load_settings() -> dict[str, Any]:
    path = settings_path()
    merged = dict(DEFAULT_SETTINGS)
    if path.exists():
        try:
            merged.update(json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            pass
    return merged


def save_settings(settings: dict[str, Any]) -> Path:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    clean = dict(DEFAULT_SETTINGS)
    clean.update({k: v for k, v in settings.items() if k in DEFAULT_SETTINGS})
    path.write_text(json.dumps(clean, indent=2), encoding="utf-8")
    return path


def _post_json(url: str, headers: dict[str, str], payload: dict,
               timeout: int) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json",
                                          **headers})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _extract_text(provider: str, body: dict[str, Any]) -> str:
    try:
        if provider in ("openai", "openrouter"):
            return body["choices"][0]["message"]["content"] or ""
        if provider == "gemini":
            return body["candidates"][0]["content"]["parts"][0]["text"] or ""
        if provider == "anthropic":
            return body["content"][0]["text"] or ""
    except (KeyError, IndexError, TypeError):
        return ""
    return ""


def enhance_rationale(local_rationale: dict[str, str],
                      context: dict[str, Any],
                      settings: dict[str, Any] | None = None) -> dict[str, str]:
    """Return rationale with an optional extra 'ai_commentary' section.

    Never raises; on any error the input dict is returned unchanged.
    """
    settings = settings or load_settings()
    if not settings.get("enabled") or not settings.get("api_key"):
        return local_rationale
    provider = str(settings.get("provider", "openai"))
    defaults = PROVIDER_DEFAULTS.get(provider, PROVIDER_DEFAULTS["openai"])
    base = (settings.get("base_url") or defaults["base_url"]).rstrip("/")
    model = settings.get("model") or defaults["model"]
    timeout = int(settings.get("timeout_seconds") or 25)

    system = (
        "You are a medicinal chemistry commentator inside a transparent "
        "drug-design tool. The local engine already produced a fully "
        "computed rationale; you add a concise, careful peer-review style "
        "paragraph (max 130 words) that highlights synthetic and "
        "pharmacological considerations. Never invent data. If the input "
        "looks inconsistent, say so briefly."
    )
    user = json.dumps({"request": context,
                       "local_rationale": local_rationale},
                      ensure_ascii=False)
    try:
        if provider in ("openai", "openrouter"):
            body = _post_json(
                f"{base}/chat/completions",
                {"Authorization": f"Bearer {settings['api_key']}"},
                {"model": model,
                 "messages": [{"role": "system", "content": system},
                              {"role": "user", "content": user}],
                 "max_tokens": 320, "temperature": 0.3},
                timeout,
            )
        elif provider == "gemini":
            body = _post_json(
                f"{base}/models/{model}:generateContent?key="
                f"{settings['api_key']}",
                {},
                {"system_instruction": {"parts": [{"text": system}]},
                 "contents": [{"parts": [{"text": user}]}],
                 "generationConfig": {"maxOutputTokens": 320,
                                      "temperature": 0.3}},
                timeout,
            )
        elif provider == "anthropic":
            body = _post_json(
                f"{base}/messages",
                {"x-api-key": settings["api_key"],
                 "anthropic-version": "2023-06-01"},
                {"model": model, "max_tokens": 320,
                 "system": system,
                 "messages": [{"role": "user", "content": user}]},
                timeout,
            )
        else:
            return local_rationale
        text = _extract_text(provider, body).strip()
        if not text:
            return local_rationale
        enhanced = dict(local_rationale)
        enhanced["ai_commentary"] = text
        return enhanced
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError,
            ValueError, KeyError, TypeError, IndexError, OSError):
        return local_rationale


def test_connection(settings: dict[str, Any]) -> tuple[bool, str]:
    """Tiny ping used by the settings panel. Never raises."""
    probe = enhance_rationale(
        {"ping": "reply with the single word: ok"},
        {"ping": True},
        {**settings, "enabled": True},
    )
    if "ai_commentary" in probe:
        return True, "connection OK"
    if not settings.get("api_key"):
        return False, "no API key configured"
    return False, "request failed (network, credentials or provider error)"
