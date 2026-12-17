"""Shared pytest configuration."""

import os

# Before anything imports Pydantic AI: no banner, no update check over the network.
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")
# Tests never inherit a real model or key from the developer's environment or .env file.
os.environ["LLM_MODEL"] = ""

from hypothesis import settings

# No per-example deadline: timings vary with machine load and coverage tracing, and a slow
# example is not a wrong one. Correctness is what these tests check.
settings.register_profile("default", deadline=None)
settings.load_profile("default")
