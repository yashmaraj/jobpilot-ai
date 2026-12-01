"""Unified LLM client supporting local Ollama, optional Gemini API, and offline fallback."""

import json
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.security import decrypt_sensitive_value
from app.models.user import AutomationSettings


@dataclass
class LLMConfig:
    provider: str = "ollama"  # ollama | gemini | rule_only
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-pro"


def resolve_llm_config(user_settings: AutomationSettings | None = None) -> LLMConfig:
    """Resolve effective LLM configuration from per-user settings and global .env defaults."""
    app_settings = get_settings()
    if user_settings is None:
        return LLMConfig(
            provider=app_settings.llm_provider,
            ollama_base_url=app_settings.ollama_base_url,
            ollama_model=app_settings.ollama_model,
            gemini_api_key=app_settings.gemini_api_key,
            gemini_model=app_settings.gemini_model,
        )

    user_gemini_key = ""
    if user_settings.gemini_api_key_encrypted:
        try:
            user_gemini_key = decrypt_sensitive_value(user_settings.gemini_api_key_encrypted)
        except ValueError:
            user_gemini_key = ""

    return LLMConfig(
        provider=user_settings.llm_provider or app_settings.llm_provider,
        ollama_base_url=user_settings.ollama_base_url or app_settings.ollama_base_url,
        ollama_model=user_settings.ollama_model or app_settings.ollama_model,
        gemini_api_key=user_gemini_key or app_settings.gemini_api_key,
        gemini_model=user_settings.gemini_model or app_settings.gemini_model,
    )


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    """Parse a JSON object from raw model output, stripping markdown code fences if present."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(cleaned[start : end + 1])
                return parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                return None
        return None


def generate_json_with_llm(
    *,
    system_prompt: str,
    user_prompt: str,
    config: LLMConfig,
    timeout_seconds: float = 25.0,
) -> dict[str, Any] | None:
    """Query configured LLM (Ollama or Gemini) for structured JSON; returns None on fallback."""
    provider = (config.provider or "rule_only").lower()
    if provider == "rule_only":
        return None

    if provider == "gemini":
        if not config.gemini_api_key:
            return None
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{config.gemini_model}:generateContent"
        )
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            },
        }
        try:
            with httpx.Client(timeout=timeout_seconds) as client:
                resp = client.post(
                    url,
                    params={"key": config.gemini_api_key},
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                return None
            parts = candidates[0].get("content", {}).get("parts", [])
            text = "".join(p.get("text", "") for p in parts)
            return _extract_json_object(text)
        except Exception:
            return None

    if provider == "ollama":
        url = f"{config.ollama_base_url.rstrip('/')}/api/chat"
        payload = {
            "model": config.ollama_model,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.1},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        try:
            with httpx.Client(timeout=timeout_seconds) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
            text = data.get("message", {}).get("content", "")
            return _extract_json_object(text)
        except Exception:
            return None

    return None
