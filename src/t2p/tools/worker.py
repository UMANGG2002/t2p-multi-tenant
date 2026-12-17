"""Run import workers on their own: ``uv run python -m t2p.tools.worker``.

Use this when imports should not share the API process's CPU or model quota. It reads the
same settings as the API; stop it with Ctrl-C.
"""

import logging
import signal
import sys
import threading

from t2p.config import Settings
from t2p.db import make_engine
from t2p.llm.factory import build_gateway
from t2p.workers.imports import start_workers


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    )
    settings = Settings()
    if not settings.llm_model:  # unset or empty
        print(
            "LLM_MODEL is not set, so no transcript can be read. "
            "Set it to provider:model and that provider's API key variable.",
            file=sys.stderr,
        )
        return 2

    engine = make_engine(settings.database_url)
    pool = start_workers(
        engine,
        build_gateway(settings),
        count=settings.import_workers,
        lease_seconds=settings.import_lease_seconds,
    )
    print(f"{settings.import_workers} import worker(s) running; press Ctrl-C to stop.")

    stopped = threading.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda _signal, _frame: stopped.set())
    stopped.wait()

    print("stopping...")
    pool.shutdown()
    engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
