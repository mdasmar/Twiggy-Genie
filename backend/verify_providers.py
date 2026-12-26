"""Check configured model catalogues. Only explicitly free routes may infer by default."""

import argparse
import asyncio
import json
import logging
import os

import httpx

from app import genie_mcp, llm, providers
from app.capabilities import verify_model
from isolation import fresh_user, isolated_backend


LISTINGS = {
    "amd": "https://api.tokenlab.amd.com/v1/models",
    "openrouter": "https://openrouter.ai/api/v1/models/user",
    "groq": "https://api.groq.com/openai/v1/models",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
    "nvidia": "https://integrate.api.nvidia.com/v1/models",
    "cohere": "https://api.cohere.com/v1/models?endpoint=chat",
    "sarvam": "https://api.sarvam.ai/v2/models",
}


def catalogue(provider, settings):
    url = LISTINGS.get(provider)
    if provider == "cloudflare":
        url = settings.api_base.removesuffix("v1/") + "models/search?per_page=100"
    if not url:
        return {}
    key = settings.api_key.get_secret_value()
    headers = {"x-goog-api-key": key} if provider == "gemini" else {"Authorization": "Bearer " + key}
    try:
        response = httpx.get(url, headers=headers, timeout=settings.timeout_seconds)
    except httpx.TimeoutException:
        raise llm.GatewayError("timeout") from None
    except httpx.HTTPError:
        raise llm.GatewayError("network") from None
    if response.status_code != 200:
        raise llm.GatewayError({401: "authentication", 403: "access_denied",
                                429: "rate_limit"}.get(response.status_code, "listing_unavailable"))
    body = response.json()
    rows = body.get("data", body.get("models", body.get("result", [])))
    return {(item["name"] if provider == "cloudflare" else item.get("id") or item["name"]).removeprefix("models/"): item for item in rows}


def free_models(rows, preferred):
    eligible = []
    for name, row in rows.items():
        price = row.get("pricing", {})
        if (name.endswith(":free") and "tools" in row.get("supported_parameters", [])
                and all(float(price.get(field, 1)) == 0 for field in ("prompt", "completion"))):
            eligible.append(name)
    return sorted(eligible, key=lambda name: (name != preferred, name))


async def probe(client, tools, name, allow_azure=False):
    report = {"provider": name, "configured": False, "authentication": "unverified"}
    try:
        # Bootstrap discovery without requiring an AMD_MODEL override.
        if name == "amd":
            bootstrap = providers.configure(name, "catalogue")
            rows = await asyncio.to_thread(catalogue, name, bootstrap)
            compatible = [key for key, row in rows.items() if "tools" in row.get("supported_parameters", [])]
            if not compatible:
                raise llm.GatewayError("no_eligible_route")
            preferred = os.getenv("AMD_MODEL") or "Qwen3.8-27B"
            choices = sorted(compatible, key=lambda model: (model != preferred, model))
            settings = providers.configure(name, choices[0])
        else:
            settings = providers.configure(name)
            rows = await asyncio.to_thread(catalogue, name, settings)
        report.update(configured=True, model=settings.model)
        report["tools_parameter"] = "tools" in (llm.litellm.get_supported_openai_params(model=settings.model) or [])
        report["metadata_support"] = llm.litellm.supports_function_calling(model=settings.model)
        if rows:
            report.update(authentication="listing_ok", models=len(rows))
        preferred = settings.model.split("/", 1)[1]
        if name == "openrouter":
            choices = free_models(rows, preferred)
        elif name == "amd":
            pass
        elif name in os.getenv("LLM_CONFIRMED_FREE_PROVIDERS", "").split(",") and (name != "azure_openai" or allow_azure):
            choices = [preferred]
            if rows:
                for m in rows:
                    if m == preferred or any(x in m.lower() for x in ("audio", "image", "tts", "embed", "guard", "vision", "preview")):
                        continue
                    try:
                        capable = llm.litellm.supports_function_calling(model=providers.PREFIX[name] + "/" + m)
                    except Exception:
                        capable = False
                    if capable or "tools" in rows[m].get("supported_parameters", []) or m in {
                            "openai/gpt-oss-20b", "gemini-2.5-flash-lite", "nvidia/nemotron-3.5-lightning-30b-a3b",
                            "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "command-r-plus-08-2024", "glm5.3-flash"}:
                        choices.append(m)
        else:
            report["status"] = "verification_pending" if not rows or preferred in rows else "model_unavailable"
            return report
        report["status"] = "no_eligible_route"
        report["probes"] = []
        for model in choices:
            if rows and model not in rows:
                report["status"] = "model_unavailable"
                continue
            candidate = providers.configure(name, model)
            if name == "gemini" and "generateContent" not in rows.get(model, {}).get("supportedGenerationMethods", []):
                continue
            result = await verify_model(candidate, client, tools)
            report["probes"].append(result)
            report.update(result)
            if result["status"] == "verified":
                report.update(authentication="verified", text=True)
                providers.activate(name, candidate, result)
                break
            if (result.get("http_status") == 402 or result.get("retry_after")
                    or result["status"] in ("network", "quota_exhausted", "authentication", "access_denied", "mcp_error")):
                break
    except llm.GatewayError as error:
        report["status"] = error.code
    except Exception:
        report["status"] = "verification_error"
    return report


async def verify(token, allow_azure=False):
    async with genie_mcp.connect(token) as client:
        tools = await genie_mcp.discover(client)
        for name in providers.PREFIX:
            print(json.dumps(await probe(client, tools, name, allow_azure)), flush=True)
    print("Eligible:", [p for p, _ in providers.candidates()])


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend-url", default="http://127.0.0.1:18765")
    parser.add_argument("--allow-azure", action="store_true",
                        help="Requires separate Azure approval and confirmed free eligibility")
    args = parser.parse_args()
    with isolated_backend(args.backend_url) as http:
        with fresh_user(http, {"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 1000}) as (_, token):
            asyncio.run(verify(token, args.allow_azure))
