import asyncio
import logging
import os

import httpx
from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException
from google.genai.errors import APIError as GeminiAPIError
from groq import APIConnectionError, APIStatusError, APITimeoutError

from app.gateway import gemini_client, groq_client, openai_compat, retry
from app.gateway.schemas import GatewayRequest, GatewayResponse
from app.governance import providers
from app.paths import is_packaged_macos

# The packaged Mac launcher already checked its settings. A search here can reach the source repo.
if not is_packaged_macos():
    load_dotenv()

logger = logging.getLogger(__name__)

GROQ_TIMEOUT_SECONDS = retry.GATEWAY_DEADLINE_SECONDS

router = APIRouter(
    prefix="/api/gateway",
    tags=["AI Gateway"],
)


NO_CREDIT_CODES = {"insufficient_quota", "billing_not_active", "insufficient_balance", "credit_exhausted"}


def _slow_error(label: str) -> HTTPException:
    return HTTPException(status_code=504, detail=f"{label} took too long to answer. Try again.")


def _unreachable_error(label: str, local: bool) -> HTTPException:
    fix = ("Check that it is running and the base URL is correct." if local else
           "Check your internet, VPN, proxy or firewall.")
    return HTTPException(status_code=502, detail=f"Could not reach {label}. {fix}")


def provider_http_error(provider: str, status_code: int, reason: str | None = None,
                        label: str | None = None) -> HTTPException:
    """Explain provider failures without returning their raw messages or keys."""
    name = provider.capitalize()
    if status_code == 429 and reason in NO_CREDIT_CODES:
        status_code = 402   # a 429 that really means "no credit left", not "too many requests"
    if status_code in (401, 403):
        return HTTPException(
            status_code=503,
            detail=f"{name} rejected the API key or denied access. "
            "Check the key, API restrictions, and project permissions.",
        )

    if status_code == 404:
        fix = (f"Set {provider.upper()}_MODEL to a supported model and restart the server."
               if provider in providers.BUILTIN else
               "Check the model name and base URL under Providers in the dashboard.")
        return HTTPException(
            status_code=503,
            detail=f"{name} model was not found or is unavailable for this API key. {fix}",
        )
    if status_code == 402:
        return HTTPException(
            status_code=503,
            detail=f"{name} says payment is required: the account has no credit left. "
            "Add balance or check billing on the provider's website.",
        )

    if status_code == 429:
        return HTTPException(
            status_code=429,
            detail=f"{name} rate limit or quota exceeded. "
            "Check the project's quota and billing, or retry later.",
        )

    if status_code == 400:
        return HTTPException(
            status_code=502,
            detail=f"{name} rejected the request. "
            "Check the API key, model, and project configuration.",
        )

    if status_code in (408, 504):
        return _slow_error(label or name)

    if status_code == 503:
        return HTTPException(
            status_code=503,
            detail=f"{name} is temporarily unavailable. Try again later.",
            headers={"Retry-After": "30"} if provider == "gemini" else None,
        )

    return HTTPException(status_code=502, detail="AI provider request failed")


@router.get("/request")
async def gateway_request_help():
    return {
        "message": "Send a POST request with a JSON body to generate an AI response.",
        "method": "POST",
        "example": {"provider": "groq", "prompt": "Hello"},
        "docs": "/docs",
    }


@router.post("/request", response_model=GatewayResponse)
async def gateway_request(request: GatewayRequest) -> GatewayResponse:
    loop = asyncio.get_running_loop()
    started_at = loop.time()

    if not request.prompt.strip():
        raise HTTPException(status_code=422, detail="Prompt cannot be empty")

    builtin = providers.BUILTIN.get(request.provider)
    custom = None
    if builtin is not None:
        providers.apply_to_environment()
        key_name = builtin["key_env"]
        api_key = os.getenv(key_name, "").strip()
        if api_key.startswith(f"{key_name}="):
            raise HTTPException(
                status_code=503,
                detail=f"Invalid {key_name} configuration: remove the repeated variable name",
            )
    else:
        custom = providers.get_custom(request.provider)
        if custom is None:
            raise HTTPException(status_code=422, detail="Unknown provider")
        api_key = custom["api_key"]

    if not api_key and not (custom and custom["local"]):
        raise HTTPException(status_code=503, detail="Provider not configured")

    label = (custom and custom["label"]) or request.provider.capitalize()
    local = bool(custom and custom["local"])

    if request.provider == "gemini":
        try:
            gemini_client.get_timeout_seconds()
        except ValueError:
            raise HTTPException(
                status_code=503,
                detail="Invalid GEMINI_TIMEOUT_SECONDS. "
                "Use a number greater than 0 and at most "
                f"{retry.GATEWAY_DEADLINE_SECONDS - retry.CLEANUP_MARGIN_SECONDS:g}.",
            ) from None

    try:
        if request.provider == "gemini":
            deadline = started_at + gemini_client.get_gateway_timeout_seconds()
            remaining_seconds = deadline - loop.time()
            if remaining_seconds <= 0:
                raise asyncio.TimeoutError("Gemini gateway deadline exhausted")

            result = await asyncio.wait_for(
                gemini_client.generate(request.prompt, deadline=deadline),
                timeout=remaining_seconds,
            )
        else:
            deadline = started_at + (retry.GATEWAY_DEADLINE_SECONDS if custom else GROQ_TIMEOUT_SECONDS)

            def call():
                if custom is not None:
                    return openai_compat.generate(custom, request.prompt)
                return groq_client.generate(request.prompt)

            result = await retry.run(call, deadline)

        return GatewayResponse(**result)

    except (asyncio.TimeoutError, httpx.TimeoutException, APITimeoutError) as exc:
        # Groq raises APITimeoutError for both cases; its cause says which one it was.
        cause = exc.__cause__ if isinstance(exc, APITimeoutError) else exc
        if isinstance(cause, httpx.ConnectTimeout):
            logger.warning("Could not connect to AI provider %s", request.provider)
            raise _unreachable_error(label, local) from None
        logger.warning("AI provider %s timed out", request.provider)
        raise _slow_error(label) from None

    except openai_compat.ProviderStatusError as exc:
        logger.warning("AI provider %s returned HTTP %s %s", request.provider, exc.status_code, exc.reason or "")
        raise provider_http_error(request.provider, exc.status_code, exc.reason, label) from None

    except (GeminiAPIError, APIStatusError) as exc:
        status_code = exc.code if isinstance(exc, GeminiAPIError) else exc.status_code
        logger.warning("AI provider %s returned HTTP %s", request.provider, status_code)
        raise provider_http_error(request.provider, status_code) from None

    except (httpx.RequestError, APIConnectionError):
        logger.warning("Could not connect to AI provider %s", request.provider)
        raise _unreachable_error(label, local) from None

    except Exception as exc:
        logger.warning(
            "AI provider %s request failed (%s)",
            request.provider,
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=502,
            detail="AI provider request failed",
        ) from None
