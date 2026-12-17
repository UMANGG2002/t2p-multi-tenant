"""The signing provider's webhook: POST /webhooks/esign/{firm_id}.

This route has no API key. The provider authenticates by signing the request with the firm's
webhook secret (HMAC-SHA256 over the raw body, in ``X-Signature``), and the firm id is in the
path. So the checks are, in order:

1. the firm exists (its secret can be read);
2. the signature verifies against that firm's secret over the exact bytes received;
3. the body is a valid event.

Only then is the event applied, inside the firm's own transaction scope. A bad or missing
signature, an unknown firm, and a well-formed-but-unverified body all return the same 401, so
the endpoint reveals nothing to an attacker probing it. A correctly signed event that names
another firm's proposal changes nothing: that proposal is not visible in this firm's scope.
"""

import logging
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Header, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from t2p.api.dependencies import EngineDep, SecretBoxDep
from t2p.api.errors import ApiError
from t2p.security import webhook_signature
from t2p.services import firms as firm_service
from t2p.services import signing

router = APIRouter(tags=["webhooks"])
logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 64 * 1024  # a signing event is tiny; anything larger is not one


class EsignEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal_id: UUID
    event: Literal["signed", "declined"]
    timestamp: datetime = Field(description="When the client signed or declined (ISO 8601).")
    # Optional: the provider's own id for this delivery. When absent, the route derives a
    # stable one from the signed body, so a byte-identical replay is still ignored.
    event_id: str | None = Field(default=None, max_length=200)


class WebhookAck(BaseModel):
    status: str = Field(description="The proposal's status after applying the event.")
    applied: bool = Field(description="False when this event was already processed (a replay).")


# One rejection for every authentication failure, so probing learns nothing.
def _unauthorized() -> ApiError:
    return ApiError(401, "invalid_signature", "The request signature could not be verified.")


@router.post(
    "/webhooks/esign/{firm_id}",
    summary="Receive a signing provider's event",
    description=(
        "Body: {proposal_id, event: signed|declined, timestamp}. The X-Signature header must "
        "hold an HMAC-SHA256 of the raw body under the firm's webhook secret. A bad signature "
        "is rejected; the same event twice is ignored; an event for another firm's proposal "
        "changes nothing."
    ),
    responses={401: {"description": "Missing or invalid signature, or unknown firm."}},
)
async def esign_webhook(
    firm_id: UUID,
    request: Request,
    engine: EngineDep,
    secret_box: SecretBoxDep,
    x_signature: str | None = Header(default=None),
) -> WebhookAck:
    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        raise _unauthorized()

    # Read the firm's secret. Verifying only after this, and returning the same 401 whether the
    # firm is unknown or the signature is wrong, means the endpoint does not reveal which firms
    # exist.
    secret = firm_service.webhook_secret_for(engine, secret_box, firm_id)
    if secret is None or not webhook_signature.verify(body, x_signature, secret):
        raise _unauthorized()

    try:
        event = EsignEvent.model_validate_json(body)
    except ValidationError as error:
        # The signature was valid, so this is the firm's provider sending a malformed body:
        # a real 422, with detail, unlike the uniform 401 above.
        raise ApiError(
            422,
            "invalid_event",
            "The event body is not valid.",
            errors=[
                {
                    "path": ".".join(str(p) for p in item["loc"]),
                    "message": item["msg"],
                    "code": item["type"],
                }
                for item in error.errors()
            ],
        ) from error

    provider_event_id = event.event_id or webhook_signature.sign(body, secret)
    try:
        result = signing.apply_webhook(
            engine,
            firm_id,
            proposal_id=event.proposal_id,
            event=event.event,
            provider_event_id=provider_event_id,
            signed_at=event.timestamp,
        )
    except signing.ProposalNotFoundError as error:
        # Either no such proposal, or it belongs to another firm (invisible in this scope).
        # Nothing changes; tell the provider plainly without leaking which case it is.
        raise ApiError(
            404, "proposal_not_found", "No such proposal for this firm."
        ) from error
    except signing.ProposalNotSentError as error:
        raise ApiError(
            409, "proposal_not_sent", f"{str(error).capitalize()}.", extra={"status": error.status.value}
        ) from error

    logger.info(
        "esign %s applied=%s firm=%s proposal=%s", event.event, result.applied, firm_id, event.proposal_id
    )
    return WebhookAck(status=result.proposal.status.value, applied=result.applied)
