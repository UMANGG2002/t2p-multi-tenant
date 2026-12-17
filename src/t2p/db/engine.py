"""Creating SQLAlchemy engines."""

from sqlalchemy import Engine, create_engine


def make_engine(url: str, *, pool_size: int = 10) -> Engine:
    """A connection pool for ``url``.

    - ``pool_pre_ping`` replaces connections the database closed (for example after a restart)
      instead of failing the next request.
    - Every session runs in UTC, so timestamps and month boundaries in reports do not depend
      on the database server's own timezone.
    """
    return create_engine(
        url,
        pool_size=pool_size,
        pool_pre_ping=True,
        connect_args={"options": "-c timezone=UTC"},
    )
