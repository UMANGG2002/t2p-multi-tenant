"""ASGI entry point and composition root.

``create_app()`` wires settings, the database engine and the secret box into a fresh
application, so tests can build one against their own database.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import Engine

from t2p.api.errors import install_error_handlers
from t2p.api.routes import fee_table, firms, proposals
from t2p.config import Settings, get_settings
from t2p.db import make_engine
from t2p.llm import ModelGateway
from t2p.llm.factory import build_gateway
from t2p.security.secret_box import SecretBox


def create_app(
    settings: Settings | None = None,
    *,
    engine: Engine | None = None,
    gateway: ModelGateway | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    app_engine = engine or make_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if engine is None:  # only dispose an engine we created
            app_engine.dispose()

    app = FastAPI(
        title="Mini T2P",
        summary="Turns sales-call transcripts into priced proposals, one firm at a time.",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.engine = app_engine
    app.state.secret_box = SecretBox.from_base64(settings.secret_encryption_key.get_secret_value())
    app.state.gateway = gateway or build_gateway(settings)

    install_error_handlers(app)
    app.include_router(firms.router)
    app.include_router(fee_table.router)
    app.include_router(proposals.router)

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        """Liveness probe: the process is up and serving requests."""
        return {"status": "ok"}

    return app


app = create_app()
