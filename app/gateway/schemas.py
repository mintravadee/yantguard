
import os

from pydantic import BaseModel, Field


def _max_prompt() -> int:
    """Longest prompt the gateway accepts. YantChat sends the chat history with each question, so a longer
    limit means the AI remembers more of the conversation (and each request costs more tokens)."""
    try:
        return max(500, min(100_000, int(os.getenv("YANTGUARD_MAX_PROMPT", "12000"))))
    except ValueError:
        return 12000


MAX_PROMPT_CHARS = _max_prompt()


class GatewayRequest(BaseModel):
    # Any provider the company has set up (checked against the registry in the route).
    provider: str = Field(min_length=2, max_length=30, pattern=r"^[a-z][a-z0-9_-]*$")
    prompt: str = Field(
        min_length=1,
        max_length=MAX_PROMPT_CHARS,
    )


class GatewayResponse(BaseModel):
    provider: str
    model: str
    answer: str
    usage: dict
