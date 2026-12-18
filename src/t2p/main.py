"""ASGI entry point and composition root.

``create_app()`` wires settings, the database engine and the secret box into a fresh
application, so tests can build one against their own database.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import Engine

from t2p.api.errors import install_error_handlers
from t2p.api.routes import client_eval, fee_table, firms, imports, proposals, reports, webhooks
from t2p.config import Settings, get_settings
from t2p.db import make_engine
from t2p.llm import ModelGateway
from t2p.llm.factory import build_gateway
from t2p.security.secret_box import SecretBox
from t2p.workers.imports import start_workers


def create_app(
    settings: Settings | None = None,
    *,
    engine: Engine | None = None,
    gateway: ModelGateway | None = None,
    run_workers: bool | None = None,
) -> FastAPI:
    """``run_workers`` overrides the setting: tests drive the queue themselves instead of
    racing a background thread."""
    settings = settings or get_settings()
    app_engine = engine or make_engine(settings.database_url)
    app_gateway = gateway or build_gateway(settings)
    worker_count = settings.import_workers if run_workers is not False else 0

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        pool = (
            start_workers(
                app_engine,
                app_gateway,
                count=worker_count,
                lease_seconds=settings.import_lease_seconds,
            )
            if worker_count
            else None
        )
        yield
        if pool is not None:
            pool.shutdown()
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
    app.state.gateway = app_gateway

    install_error_handlers(app)
    app.include_router(firms.router)
    app.include_router(fee_table.router)
    app.include_router(proposals.router)
    app.include_router(client_eval.router)
    app.include_router(imports.router)
    app.include_router(reports.router)
    app.include_router(webhooks.router)

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        """Liveness probe: the process is up and serving requests."""
        return {"status": "ok"}

    return app


app = create_app()
