"""Provider configuration and sequential, model-request-only failover."""

import contextvars
import hmac
import json
from pathlib import Path
import os
import re
import time
from copy import deepcopy
from urllib.parse import urlsplit

from app import llm

PREFIX = {
    "groq": "groq", "openrouter": "openrouter", "gemini": "gemini",
    "nvidia": "nvidia_nim", "cohere": "cohere_chat", "sarvam": "openai",
    "cloudflare": "openai", "amd": "openai", "azure_openai": "openai",
}
DEFAULTS = {
    "groq": "openai/gpt-oss-120b",
    "gemini": "gemini-2.5-flash",
    "nvidia": "nvidia/nemotron-3-ultra-550b-a55b",
    "cohere": "command-a-03-2025",
    "sarvam": "sarvam-105b",
    "cloudflare": "@cf/ibm-granite/granite-4.0-h-micro",
    "openrouter": "nvidia/nemotron-3.5-lightning:free",
}
READINESS = Path(__file__).resolve().parents[1] / ".provider-readiness.json"


def signature(provider, cfg):
    # A new credential, model or endpoint requires a new successful probe.
    data = json.dumps([provider, cfg.model_dump(exclude={"api_key"})], sort_keys=True)
    return hmac.digest(cfg.api_key.get_secret_value().encode(), data.encode(), "sha256").hex()


def approvals():
    try:
        hosted = os.getenv("LLM_READINESS_JSON")
        result = json.loads(hosted if hosted is not None else READINESS.read_text())
        return result if isinstance(result, dict) else {}
    except (OSError, ValueError):
        return {}


def activate(provider, cfg, report):
    if (report.get("status") != "verified" or report.get("model") != cfg.model
            or not report.get("native") or not report.get("continuation")):
        raise llm.GatewayError("verification_pending")
    records = approvals()
    records[provider] = {"model": cfg.model, "proof": signature(provider, cfg),
                         "requested": os.getenv(provider.upper() + "_MODEL") or None}
    if provider == "groq":
        records[provider]["default"] = os.getenv("LLM_MODEL")
    pending = READINESS.with_suffix(".tmp")
    pending.write_text(json.dumps(records))
    pending.replace(READINESS)



cooldowns = {}
attempt_log = contextvars.ContextVar("provider_attempts", default=None)


def endpoint(value, *, azure=False):
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or url.query or url.fragment or url.port not in (None, 443)):
        raise llm.GatewayError("configuration")
    if azure:
        if not url.hostname.endswith((".openai.azure.com", ".services.ai.azure.com",
                                      ".cognitiveservices.azure.com")):
            raise llm.GatewayError("configuration")
        if url.path.rstrip("/") not in ("", "/openai/v1"):
            raise llm.GatewayError("configuration")
        return f"https://{url.hostname}/openai/v1/"
    return value.rstrip("/") + "/"


def configure(provider, model=None):
    if provider not in PREFIX:
        raise llm.GatewayError("configuration")
    name = provider.upper()
    key = os.getenv(name + "_API_KEY")
    base = None
    default = DEFAULTS.get(provider)
    if provider == "groq" and os.getenv("LLM_MODEL", "").startswith("groq/"):
        default = os.environ["LLM_MODEL"][5:]
    if provider == "gemini":
        key = key or os.getenv("GOOGLE_API_KEY")
    if provider == "azure_openai":
        if not os.getenv("AZURE_OPENAI_ENDPOINT"):
            raise llm.GatewayError("missing_configuration")
        model = os.getenv("AZURE_OPENAI_DEPLOYMENT")
        base = endpoint(os.getenv("AZURE_OPENAI_ENDPOINT", ""), azure=True)
    elif provider == "cloudflare":
        key = key or os.getenv("CLOUDFARE_API_KEY")
        account = os.getenv("CLOUDFLARE_ACCOUNT_ID", "")
        if not re.fullmatch("[a-fA-F0-9]{32}", account):
            raise llm.GatewayError("missing_configuration")
        base = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/"
    elif provider == "nvidia":
        base = endpoint(os.getenv("NVIDIA_API_BASE") or "https://integrate.api.nvidia.com/v1")
        if base != "https://integrate.api.nvidia.com/v1/":
            raise llm.GatewayError("configuration")
    elif provider == "amd":
        base = endpoint(os.getenv("AMD_API_BASE") or "https://api.tokenlab.amd.com/v1")
        if base != "https://api.tokenlab.amd.com/v1/":
            raise llm.GatewayError("configuration")
    elif provider == "sarvam":
        base = "https://api.sarvam.ai/v2/"
    model = model or os.getenv(name + "_MODEL") or default
    if not key or not model:
        raise llm.GatewayError("missing_configuration")
    prefix = PREFIX[provider] + "/"
    if provider != "azure_openai":
        model = model.removeprefix(prefix)
    if not re.fullmatch(r"[@a-zA-Z0-9_./:-]+", model):
        raise llm.GatewayError("configuration")
    options = {}
    for field in ("temperature", "reasoning_effort", "max_output_tokens", "timeout_seconds"):
        value = os.getenv(name + "_" + field.upper()) or os.getenv("LLM_" + field.upper())
        if value:
            options[field] = value
    try:
        return llm.ModelSettings(model=prefix + model, api_key=key, api_base=base, **options)
    except ValueError:
        raise llm.GatewayError("configuration") from None


def priority():
    primary = os.getenv("LLM_PRIMARY_PROVIDER", "groq")
    names = [primary]
    if os.getenv("LLM_FALLBACK_ENABLED", "true").lower() in ("true", "1", "yes"):
        names.extend(os.getenv("LLM_FALLBACK_ORDER", ",".join(PREFIX)).split(","))
    return list(dict.fromkeys(n.strip().lower() for n in names if n.strip()))


def candidates():
    records = approvals()
    for provider in priority():
        try:
            record = records.get(provider, {})
            if not isinstance(record, dict) or not record.get("proof"):
                continue
            requested = os.getenv(provider.upper() + "_MODEL") or None
            if record.get("requested") != requested:
                continue
            if provider == "groq" and record.get("default") != os.getenv("LLM_MODEL"):
                continue
            selected = record.get("model") if provider != "azure_openai" else requested
            cfg = configure(provider, selected)
        except (llm.GatewayError, ValueError):
            continue
        if record.get("proof") == signature(provider, cfg):
            yield provider, cfg


def usage(response):
    data = getattr(response, "usage", None)
    fields = getattr(data, "model_fields_set", ())
    values = {key: getattr(data, key, None) if key in fields else None
              for key in ("prompt_tokens", "completion_tokens", "total_tokens")}
    cost = (getattr(response, "_hidden_params", None) or {}).get("response_cost")
    values["estimated_cost_usd"] = cost if isinstance(cost, (int, float)) and 0 <= cost < float("inf") else None
    return values


async def complete(messages, tools):
    log = attempt_log.get()
    last = "no_verified_provider"
    attempted = False
    for provider, cfg in candidates():
        key = (provider, cfg.model)
        if cooldowns.get(key, 0) > time.monotonic():
            last = "cooldown"
            continue
        start = time.monotonic()
        attempt = {"provider": provider, "model": cfg.model, "fallback": attempted}
        attempted = True
        try:
            result = await llm.generate(deepcopy(messages), deepcopy(tools), settings=cfg)
            attempt.update(usage(result), outcome="success")
            return result
        except llm.GatewayError as exc:
            last = exc.code
            attempt.update(usage(getattr(exc, "response", None)), outcome=last)
            if last == "provider_error" and (getattr(exc, "status", 0) or 0) >= 500:
                last = attempt["outcome"] = "unavailable"
            if getattr(exc, "status", None):
                attempt["http_status"] = exc.status
            if last not in {"tool_unavailable", "quota_exhausted", "network", "timeout", "rate_limit", "configuration",
                            "authentication", "access_denied", "unavailable", "unsupported_parameter"}:
                raise
            delay = getattr(exc, "retry_after", 0)
            if last == "quota_exhausted" and not delay:
                delay = float("inf")
            if last in {"rate_limit", "authentication", "access_denied", "configuration"}:
                delay = delay or 60
            if delay:
                cooldowns[key] = time.monotonic() + delay
        finally:
            attempt.setdefault("outcome", "interrupted")
            attempt["latency_ms"] = round(1000 * (time.monotonic() - start))
            if log is not None:
                log.append(attempt)
    raise llm.GatewayError(last)
