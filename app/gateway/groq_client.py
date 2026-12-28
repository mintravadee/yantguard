
import os

import httpx
from groq import AsyncGroq

from app.gateway import retry
from app.gateway.usage import normalize_usage


async def generate(prompt: str) -> dict:
    api_key = os.getenv("GROQ_API_KEY")
    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")

    if not api_key:
        raise RuntimeError("Groq API key is missing")

    async with AsyncGroq(
        api_key=api_key,
        max_retries=0,
        timeout=httpx.Timeout(retry.DEFAULT_ATTEMPT_TIMEOUT_SECONDS, connect=retry.CONNECT_TIMEOUT_SECONDS),
    ) as client:
        response = await client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "user",
                    "content": prompt,
                }
            ],
        )

    answer = response.choices[0].message.content

    if not isinstance(answer, str) or not answer:
        raise ValueError("Groq returned no text")

    usage = getattr(response, "usage", None)

    return {
        "provider": "groq",
        "model": model,
        "answer": answer,
        "usage": normalize_usage(
            getattr(usage, "prompt_tokens", None),
            getattr(usage, "completion_tokens", None),
            getattr(usage, "total_tokens", None),
        ),
    }
