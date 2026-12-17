"""Calling a language model, independent of provider.

Everything outside this package sees only ``ModelGateway``, ``StructuredCall`` and
``ModelCallError``. Which provider and model are used is configuration (``LLM_MODEL`` and
friends, see ``t2p.config``), never code.
"""

import os

# Pydantic AI prints a banner and checks for updates over the network on first use. Neither
# belongs in a server: no third-party calls we did not ask for, no noise in the logs.
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")

from t2p.llm.errors import FailureKind, ModelCallError
from t2p.llm.gateway import (
    CallMetadata,
    ModelBackend,
    ModelGateway,
    OutputMode,
    StructuredCall,
    StructuredResult,
)
from t2p.llm.retry import RetryPolicy

__all__ = [
    "CallMetadata",
    "FailureKind",
    "ModelBackend",
    "ModelCallError",
    "ModelGateway",
    "OutputMode",
    "RetryPolicy",
    "StructuredCall",
    "StructuredResult",
]
