"""Shared pytest configuration."""

from hypothesis import settings

# No per-example deadline: timings vary with machine load and coverage tracing, and a slow
# example is not a wrong one. Correctness is what these tests check.
settings.register_profile("default", deadline=None)
settings.load_profile("default")
