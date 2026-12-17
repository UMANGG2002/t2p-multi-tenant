"""ASGI entry point.

`create_app()` builds a fresh application, so tests can create isolated instances.
Routers are added here as each module lands.
"""

from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(
        title="Mini T2P",
        summary="Turns sales-call transcripts into priced proposals, one firm at a time.",
        version="0.1.0",
    )

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, str]:
        """Liveness probe: the process is up and serving requests."""
        return {"status": "ok"}

    return app


app = create_app()
