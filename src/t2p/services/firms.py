"""Signing up a firm and recognising it from its API key."""

from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import Engine

from t2p.db import api_key_lookup_tx, tenant_tx
from t2p.repositories import firms as firm_repository
from t2p.repositories.firms import FirmRecord
from t2p.security.api_keys import (
    display_prefix,
    generate_api_key,
    hash_api_key,
    looks_like_api_key,
)
from t2p.security.secret_box import SecretBox, generate_webhook_secret


@dataclass(frozen=True)
class SignedUpFirm:
    """A new firm plus its credentials. The credentials exist only in this object: the API key
    is stored as a hash and the webhook secret encrypted, so neither can be shown again."""

    firm: FirmRecord
    api_key: str
    webhook_secret: str


def sign_up(
    engine: Engine, secret_box: SecretBox, *, name: str, contact_email: str
) -> SignedUpFirm:
    firm_id = uuid4()
    api_key = generate_api_key()
    webhook_secret = generate_webhook_secret()

    with tenant_tx(engine, firm_id) as tx:
        firm_repository.insert_firm(
            tx,
            name=name,
            contact_email=contact_email,
            webhook_secret_ciphertext=secret_box.encrypt(webhook_secret, firm_id=firm_id),
        )
        firm_repository.insert_api_key(
            tx, key_hash=hash_api_key(api_key), key_prefix=display_prefix(api_key)
        )
        firm = firm_repository.get_firm(tx)

    return SignedUpFirm(firm=firm, api_key=api_key, webhook_secret=webhook_secret)


def authenticate(engine: Engine, presented_key: str) -> UUID | None:
    """The firm an API key belongs to, or None for anything else (unknown, revoked, malformed)."""
    if not looks_like_api_key(presented_key):
        return None
    key_hash = hash_api_key(presented_key)
    with api_key_lookup_tx(engine, key_hash) as connection:
        return firm_repository.firm_id_for_api_key(connection, key_hash)


def get_own_firm(engine: Engine, firm_id: UUID) -> FirmRecord:
    with tenant_tx(engine, firm_id) as tx:
        return firm_repository.get_firm(tx)


def webhook_secret_for(engine: Engine, secret_box: SecretBox, firm_id: UUID) -> str | None:
    """A firm's webhook secret, decrypted, or None if there is no such firm.

    Used by the webhook route, which has no API key: the firm id comes from the URL and
    becomes the transaction scope, so only that firm's row is visible. Decryption binds the
    firm id as associated data, so a secret can only be read for the firm it belongs to.
    """
    with tenant_tx(engine, firm_id) as tx:
        ciphertext = firm_repository.webhook_secret_ciphertext(tx)
    if ciphertext is None:
        return None
    return secret_box.decrypt(ciphertext, firm_id=firm_id)
