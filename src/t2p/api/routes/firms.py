"""Sign-up (public) and the calling firm's own profile."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, status
from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, StringConstraints

from t2p.api.dependencies import CallingFirm, EngineDep, SecretBoxDep
from t2p.domain.text import check_display_text
from t2p.repositories.firms import FirmRecord
from t2p.services import firms as firm_service

router = APIRouter(tags=["firms"])

FirmName = Annotated[
    str, StringConstraints(min_length=1, max_length=200), AfterValidator(check_display_text)
]


class SignUpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: FirmName
    contact_email: Annotated[EmailStr, StringConstraints(max_length=320)]


class FirmResponse(BaseModel):
    id: UUID
    name: str
    contact_email: str
    created_at: datetime
    fee_table_version: int | None

    @classmethod
    def of(cls, firm: FirmRecord) -> "FirmResponse":
        return cls(
            id=firm.id,
            name=firm.name,
            contact_email=firm.contact_email,
            created_at=firm.created_at,
            fee_table_version=firm.fee_table_version,
        )


class SignUpResponse(FirmResponse):
    api_key: str
    webhook_secret: str
    notice: str = "Store api_key and webhook_secret now: they are shown only once."


@router.post(
    "/firms",
    status_code=status.HTTP_201_CREATED,
    summary="Sign up a firm",
    description=(
        "Creates a firm and returns its API key and webhook secret. They are shown only in "
        "this response: the key is stored as a hash and the secret encrypted."
    ),
)
def sign_up(body: SignUpRequest, engine: EngineDep, secret_box: SecretBoxDep) -> SignUpResponse:
    created = firm_service.sign_up(
        engine, secret_box, name=body.name, contact_email=body.contact_email
    )
    return SignUpResponse(
        **FirmResponse.of(created.firm).model_dump(),
        api_key=created.api_key,
        webhook_secret=created.webhook_secret,
    )


@router.get("/firm", summary="The calling firm's profile")
def get_own_firm(firm_id: CallingFirm, engine: EngineDep) -> FirmResponse:
    return FirmResponse.of(firm_service.get_own_firm(engine, firm_id))
