"""Adaptadores para provedores de IA (todos opcionais)."""

from dataclasses import dataclass

import httpx
from django.conf import settings


@dataclass
class AIResult:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0


class AIProviderError(Exception):
    pass


def _post(url, json, headers, timeout=90):
    try:
        r = httpx.post(url, json=json, headers=headers, timeout=timeout)
    except httpx.HTTPError as exc:
        raise AIProviderError(f"Falha de comunicação com o provedor: {exc.__class__.__name__}") from exc
    if r.status_code >= 400:
        try:
            detail = r.json()
            msg = (detail.get("error") or {}).get("message") if isinstance(detail.get("error"), dict) else detail.get("error")
        except ValueError:
            msg = r.text[:200]
        raise AIProviderError(f"Provedor retornou erro {r.status_code}: {msg}")
    return r.json()


def generate(config, system: str, prompt: str, max_tokens: int = 1200, checkpoint=None) -> AIResult:
    p = config.provider
    if p == "openai":
        base = (config.base_url or "https://api.openai.com").rstrip("/")
        data = _post(f"{base}/v1/chat/completions", {
            "model": config.model, "max_completion_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        }, {"Authorization": f"Bearer {config.api_key}"})
        usage = data.get("usage", {})
        return AIResult(data["choices"][0]["message"]["content"], usage.get("prompt_tokens", 0),
                        usage.get("completion_tokens", 0))
    if p == "anthropic":
        base = (config.base_url or "https://api.anthropic.com").rstrip("/")
        data = _post(f"{base}/v1/messages", {
            "model": config.model, "max_tokens": max_tokens, "system": system,
            "messages": [{"role": "user", "content": prompt}],
        }, {"x-api-key": config.api_key, "anthropic-version": "2023-06-01"})
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage", {})
        return AIResult(text, usage.get("input_tokens", 0), usage.get("output_tokens", 0))
    if p == "gemini":
        base = (config.base_url or "https://generativelanguage.googleapis.com").rstrip("/")
        data = _post(f"{base}/v1beta/models/{config.model}:generateContent", {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": max_tokens},
        }, {"x-goog-api-key": config.api_key})
        parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
        usage = data.get("usageMetadata", {})
        return AIResult("".join(x.get("text", "") for x in parts), usage.get("promptTokenCount", 0),
                        usage.get("candidatesTokenCount", 0))
    if p == "ollama":
        if not config.base_url:
            raise AIProviderError("Informe a URL do servidor Ollama.")
        if checkpoint:
            return _audit_stream(config, system, prompt, max_tokens, checkpoint)
        data = _post(f"{config.base_url.rstrip('/')}/api/chat", {
            "model": config.model, "stream": False, "keep_alive": "30m",
            "options": {"num_predict": max_tokens, "num_ctx": 4096, "temperature": 0.7},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        }, {}, timeout=settings.OLLAMA_TIMEOUT)
        return AIResult(data.get("message", {}).get("content", ""), data.get("prompt_eval_count", 0),
                        data.get("eval_count", 0))
    raise AIProviderError("Provedor desconhecido.")


def _audit_stream(config, system, prompt, max_tokens, checkpoint):
    """Fecha a conexão com o Ollama assim que a análise é pausada ou cancelada."""
    import json
    import time

    payload = {
        "model": config.model, "stream": True, "keep_alive": "30m", "think": False,
        "options": {"num_predict": max_tokens, "num_ctx": 4096, "temperature": 0.5},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
    }
    parts = []
    last = time.monotonic()
    try:
        with httpx.stream("POST", config.base_url.rstrip("/") + "/api/chat", json=payload,
                          timeout=settings.OLLAMA_TIMEOUT) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if time.monotonic() - last >= 2:
                    checkpoint()
                    last = time.monotonic()
                if not line:
                    continue
                chunk = json.loads(line)
                if chunk.get("error"):
                    raise AIProviderError("Ollama interrompeu a geração.")
                parts.append(chunk.get("message", {}).get("content", ""))
                if chunk.get("done"):
                    if chunk.get("done_reason") == "length":
                        raise AIProviderError("Resposta incompleta do Ollama.")
                    return AIResult("".join(parts), chunk.get("prompt_eval_count", 0), chunk.get("eval_count", 0))
    except (httpx.HTTPError, ValueError) as exc:
        raise AIProviderError("Falha na geração local: " + type(exc).__name__) from exc
    raise AIProviderError("Resposta interrompida do Ollama.")
