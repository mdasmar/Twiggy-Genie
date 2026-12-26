"""Async provider gateway. No commerce credentials or tool execution belong here."""

import asyncio
import json
import os
from urllib.parse import urlsplit
from email.utils import parsedate_to_datetime
import time

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

# Use the bundled capability map rather than downloading it during import.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
import litellm

litellm.suppress_debug_info = True
litellm.turn_off_message_logging = True


class GatewayError(Exception):
    """Only fixed, safe error categories cross the provider boundary."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class ModelSettings(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True, allow_inf_nan=False)

    model: str = Field(pattern=r"^[a-zA-Z0-9_-]+/\S+$")
    api_key: SecretStr = Field(min_length=1)
    api_base: str | None = None
    api_version: str | None = None
    timeout_seconds: float = Field(default=30, gt=0, le=180)
    max_retries: int = Field(default=0, ge=0, le=2)
    max_output_tokens: int | None = Field(default=None, gt=0)
    temperature: float | None = Field(default=None, ge=0, le=2)
    reasoning_effort: str | None = None

    @classmethod
    def from_env(cls):
        values = {}
        for field in cls.model_fields:
            value = os.getenv(f"LLM_{field.upper()}", "").strip()
            if value:
                values[field] = value
        provider = values.get("model", "").partition("/")[0].upper()
        for field in ("api_key", "api_base", "api_version"):
            value = os.getenv(f"{provider}_{field.upper()}", "").strip()
            if value:
                values.setdefault(field, value)
        try:
            settings = cls.model_validate(values)
            if provider == "AZURE" and not (settings.api_base and settings.api_version):
                raise GatewayError("configuration")
            if settings.api_base:
                url = urlsplit(settings.api_base)
                if url.scheme != "https" or not url.hostname or url.username or url.query or url.fragment:
                    raise GatewayError("configuration")
            return settings
        except ValueError:
            raise GatewayError("configuration") from None


def request_options(settings: ModelSettings, tools: list[dict] | None) -> dict:
    model = settings.model
    supported = litellm.get_supported_openai_params(model=model) or []
    options = {}
    if settings.api_base:
        options["api_base"] = settings.api_base
    if settings.api_version:
        if model.startswith(("groq/", "openai/")):
            raise GatewayError("unsupported_parameter")
        options["api_version"] = settings.api_version
    if tools:
        options["tools"] = tools
    if settings.max_output_tokens is not None:
        key = "max_completion_tokens" if "max_completion_tokens" in supported else "max_tokens"
        options[key] = settings.max_output_tokens
    if settings.temperature is not None:
        if litellm.supports_reasoning(model=model):
            raise GatewayError("unsupported_parameter")
        options["temperature"] = settings.temperature
    if settings.reasoning_effort:
        if not litellm.supports_reasoning(model=model):
            raise GatewayError("unsupported_parameter")
        options["reasoning_effort"] = settings.reasoning_effort
    for key in options:
        if key not in ("api_base", "api_version") and key not in supported:
            raise GatewayError("unsupported_parameter")
    return options


def provider_error(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    if isinstance(exc, (TimeoutError, litellm.Timeout)) or status in (408, 504):
        return "timeout"
    if isinstance(exc, (litellm.AuthenticationError, litellm.PermissionDeniedError)) or status in (401, 403):
        return "authentication"
    if isinstance(exc, litellm.RateLimitError) or status == 429:
        return "rate_limit"
    if isinstance(exc, litellm.UnsupportedParamsError):
        return "unsupported_parameter"
    if isinstance(exc, (litellm.BadRequestError, litellm.NotFoundError)) or status in (400, 404, 422):
        return "configuration"
    if isinstance(exc, (OSError, litellm.APIConnectionError)):
        return "network"
    return "provider_error"


def validate_response(response: litellm.ModelResponse) -> litellm.ModelResponse:
    try:
        choice = response.choices[0]
        message = choice.message
        calls = message.tool_calls or []
        if choice.finish_reason not in ("stop", "tool_calls") or message.role != "assistant":
            raise GatewayError("invalid_response")
        if not calls and (choice.finish_reason == "tool_calls" or not (message.content or "").strip()):
            raise GatewayError("invalid_response")
        ids = set()
        for call in calls:
            if (call.type != "function" or not call.id or call.id in ids
                    or not call.function.name or not isinstance(call.function.arguments, str)):
                raise GatewayError("invalid_response")
            if not isinstance(json.loads(call.function.arguments), dict):
                raise GatewayError("invalid_response")
            ids.add(call.id)
    except (AttributeError, IndexError, TypeError, KeyError, ValueError, RecursionError):
        raise GatewayError("invalid_response") from None
    return response


async def generate(messages: list[dict], tools: list[dict] | None = None,
                   *, settings: ModelSettings | None = None) -> litellm.ModelResponse:
    """Return a validated completion, retaining native call IDs and usage."""
    if settings is None:
        from app import providers
        if providers.attempt_log.get() is not None or os.getenv("LLM_PRIMARY_PROVIDER"):
            return await providers.complete(messages, tools)
        settings = ModelSettings.from_env()
    try:
        options = request_options(settings, tools)
    except GatewayError:
        raise
    except Exception:
        raise GatewayError("configuration") from None

    for attempt in range(settings.max_retries + 1):
        try:
            async with asyncio.timeout(settings.timeout_seconds):
                response = await litellm.acompletion(
                    model=settings.model, messages=messages,
                    api_key=settings.api_key.get_secret_value(),
                    timeout=settings.timeout_seconds, num_retries=0, max_retries=0,
                    **options,
                )
        except ValidationError:
            raise GatewayError("invalid_response") from None
        except Exception as exc:
            code = provider_error(exc)
            status = getattr(exc, "status_code", None)
            if status in (400, 422) and code != "unsupported_parameter":
                code = "invalid_request"
            if getattr(exc, "code", None) in ("tool_use_failed", "tools_not_supported"):
                code = "tool_unavailable"
            if status == 402 or getattr(exc, "code", None) in {"insufficient_quota", "credits_exhausted"}:
                code = "quota_exhausted"
            if status == 403:
                code = "access_denied"
            if getattr(exc, "code", None) in ("model_not_found", "deployment_not_found"):
                code = "unavailable"
            if (getattr(exc, "code", None) in ("content_filter", "safety", "content_policy_violation")
                    or type(exc).__name__ in ("ContentPolicyViolationError", "BlockedPromptException")):
                code = "safety_refusal"
            if code not in ("network", "timeout") or attempt == settings.max_retries:
                failure = GatewayError(code)
                failure.status = status
                failure.response = getattr(exc, "response", None)
                retry = getattr(failure.response, "headers", {}).get("retry-after")
                if retry:
                    try:
                        failure.retry_after = max(0, float(retry))
                    except ValueError:
                        try:
                            failure.retry_after = max(0, parsedate_to_datetime(retry).timestamp() - time.time())
                        except (ValueError, TypeError, OverflowError):
                            pass
                raise failure from None
            await asyncio.sleep(0.25 * (attempt + 1))
        else:
            return validate_response(response)
