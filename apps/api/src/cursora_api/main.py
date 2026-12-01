"""Application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.routing import APIRoute
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from cursora_api.api_router import OPENAPI_TAGS, api_router
from cursora_api.core.config import Settings, get_settings
from cursora_api.core.db import create_engine, create_sessionmaker
from cursora_api.core.logging import configure_logging
from cursora_api.health import router as health_router
from cursora_api.modules.risk.ml_sklearn import NullScorer, load_scorer


def _operation_id(route: APIRoute) -> str:
    # Stable, readable operationIds -> readable names in the generated TS client.
    tag = route.tags[0] if route.tags else "default"
    return f"{tag}_{route.name}"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    engine = create_engine(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Once, at startup: a missing or unusable model leaves the NullScorer in place.
        app.state.ml_scorer = load_scorer(settings.ml_model_path)
        yield
        await engine.dispose()

    app = FastAPI(
        title="Cursora API",
        version="0.1.0",
        openapi_tags=OPENAPI_TAGS,
        generate_unique_id_function=_operation_id,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.ml_scorer = NullScorer()
    app.state.sessionmaker = create_sessionmaker(engine)

    # Here rather than in uvicorn's flags (which run with --no-proxy-headers), so the trusted
    # proxies are a tested setting. With none, the client is the TCP peer and X-Forwarded-For is
    # ignored; behind a trusted proxy it is the rightmost entry that proxy appended, never one
    # the client wrote itself (CAPTHCA-47).
    if settings.trusted_proxy_hosts:
        app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=settings.trusted_proxy_hosts)

    app.include_router(health_router)
    app.include_router(api_router, prefix="/v1")
    return app
