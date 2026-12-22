
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import PlainTextResponse

from app.dashboard.routes import api as dashboard_api
from app.dashboard.routes import router as dashboard_router
from app.gateway import gemini_client
from app.gateway.routes import router as gateway_router
from app.governance.db import init_db
from app.governance.request_log import GATEWAY_PATH, RequestLogMiddleware
from app.userapp.routes import router as user_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()  # create yantguard.db and its tables on server start
    try:
        yield
    finally:
        await gemini_client.close_client()


app = FastAPI(
    title="YantGuard Security Orchestrator",
    description="AI Gateway for Gemini and Groq",
    version="0.3.0",
    lifespan=lifespan,
)

app.add_middleware(RequestLogMiddleware)

LOOPBACK = {"127.0.0.1", "::1", "localhost"}


@app.middleware("http")
async def admin_stays_on_this_computer(request: Request, call_next):
    """When the server is shared with the network (YANTGUARD_SHARE=1), the admin dashboard and
    its API answer only the computer that runs Yant Guard. Other computers get /app and the gateway."""
    if os.getenv("YANTGUARD_SHARE") and request.url.path.startswith("/dashboard"):
        host = request.client.host if request.client else ""
        if host not in LOOPBACK:
            return PlainTextResponse("The admin dashboard can only be opened on the computer that runs "
                                     "Yant Guard.", status_code=403)
    return await call_next(request)


app.include_router(gateway_router)
app.include_router(dashboard_router)
app.include_router(dashboard_api)
app.include_router(user_router)


def custom_openapi():
    """Add an 'Authorize' button to /docs for the X-API-Key header."""
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title, version=app.version,
        description=app.description, routes=app.routes,
    )
    schema.setdefault("components", {}).setdefault("securitySchemes", {})["ApiKeyAuth"] = {
        "type": "apiKey", "in": "header", "name": "X-API-Key",
    }
    post = schema.get("paths", {}).get(GATEWAY_PATH, {}).get("post")
    if post is not None:
        post["security"] = [{"ApiKeyAuth": []}]
    app.openapi_schema = schema
    return schema


app.openapi = custom_openapi


@app.get("/health")
def health_check():
    return {
        "status": "running",
        "service": "YantGuard"
    }
