"""Check the configured model works before running anything else: ``python -m t2p.tools.llm_check``.

Sends one tiny structured request through the same gateway the service uses (same retries,
same output mode), then prints what happened. Exit code 0 means the provider, key, model and
structured output all work.
"""

import sys
from typing import Literal

from pydantic import BaseModel, Field

from t2p.config import Settings
from t2p.llm import FailureKind, ModelCallError, StructuredCall
from t2p.llm.factory import OFFLINE_TEST_MODEL, build_gateway

_WORD = "lighthouse"

_HINTS = {
    FailureKind.AUTHENTICATION: "the provider refused the key: check its API key variable",
    FailureKind.QUOTA_EXHAUSTED: "the account has no quota or credit left",
    FailureKind.MODEL_NOT_FOUND: "the provider does not know this model: check LLM_MODEL",
    FailureKind.UNSUPPORTED: "the model cannot return structured output this way: "
    "try LLM_OUTPUT_MODE=prompted",
    FailureKind.RATE_LIMITED: "rate limited even after retries: try again shortly",
    FailureKind.DEADLINE_EXCEEDED: "too slow: raise LLM_DEADLINE_SECONDS or check the network",
}


class Echo(BaseModel):
    status: Literal["ok"]
    word: str = Field(description="The word the user asked you to repeat, exactly.")


CHECK = StructuredCall(
    instructions="This is a connectivity check. Set status to ok and repeat the user's word.",
    user_content=f"Repeat this word: {_WORD}",
    output_type=Echo,
)


def main() -> int:
    settings = Settings()
    gateway = build_gateway(settings)
    print(f"model:        {settings.llm_model or '(not set)'}")
    print(f"output mode:  {settings.llm_output_mode}")

    try:
        result = gateway.call(CHECK)
    except ModelCallError as error:
        print(f"FAILED        {error.kind} after {error.attempts} attempt(s)")
        print(f"              {error.detail}")
        if hint := _HINTS.get(error.kind):
            print(f"hint:         {hint}")
        return 1

    meta = result.metadata
    print(f"answered by:  {meta.model} using {meta.output_mode} output")
    print(f"attempts:     {meta.attempts}, {meta.latency_ms} ms")
    print(f"tokens:       {meta.input_tokens} in, {meta.output_tokens} out")
    if settings.llm_model == OFFLINE_TEST_MODEL:
        print("OK (offline test model: the answer is placeholder data, not a real model)")
        return 0
    if result.output.word.strip().lower() != _WORD:
        print(
            f"WARNING       structured output works, but the model answered {result.output.word!r}"
        )
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
