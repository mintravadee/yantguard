
from pydantic import BaseModel, Field


class GatewayRequest(BaseModel):
    # Any provider the company has set up (checked against the registry in the route).
    provider: str = Field(min_length=2, max_length=30, pattern=r"^[a-z][a-z0-9_-]*$")
    prompt: str = Field(
        min_length=1,
        max_length=4000
    )


class GatewayResponse(BaseModel):
    provider: str
    model: str
    answer: str
    usage: dict
