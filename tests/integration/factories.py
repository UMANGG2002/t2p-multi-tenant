"""Arrange test data directly in the database, as the schema owner.

The owner bypasses row-level security, so these helpers can create rows for any firm. Tests
then look at that data through the runtime role to check what each firm can see.
"""

import hashlib
import secrets
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import Engine, text


@dataclass(frozen=True)
class SeededFirm:
    id: UUID
    api_key_hash: bytes
    fee_table_version_id: UUID
    proposal_id: UUID
    import_batch_id: UUID
    import_item_id: UUID
    signing_event_id: UUID


def seed_firm(engine: Engine, *, name: str = "Test Firm") -> SeededFirm:
    """A firm with one API key, a current fee table version holding two rows, one proposal
    with a line and a review item, and one import batch with a queued item. Every
    application table gets at least one row, so isolation tests that loop over tables have
    something to hide."""
    firm_id, version_id, proposal_id = uuid4(), uuid4(), uuid4()
    batch_id, item_id = uuid4(), uuid4()
    signing_event_id = uuid4()
    key_hash = hashlib.sha256(secrets.token_bytes(32)).digest()

    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO firms (id, name, contact_email, webhook_secret_ciphertext) "
                "VALUES (:id, :name, 'owner@firm.example', '\\x00'::bytea)"
            ),
            {"id": firm_id, "name": name},
        )
        connection.execute(
            text("INSERT INTO api_keys (firm_id, key_hash, key_prefix) VALUES (:f, :h, 't2p_')"),
            {"f": firm_id, "h": key_hash},
        )
        connection.execute(
            text(
                "INSERT INTO fee_table_versions (id, firm_id, version, content_hash, row_count) "
                "VALUES (:id, :f, 1, repeat('0', 64), 2)"
            ),
            {"id": version_id, "f": firm_id},
        )
        connection.execute(
            text(
                "INSERT INTO fee_table_rows "
                "(firm_id, version_id, position, code, name, unit_price, rule, rule_params) "
                "VALUES (:f, :v, 0, 'A', 'Service A', 100, 'per_unit', '{}'), "
                "       (:f, :v, 1, 'B', 'Service B', 200, 'per_unit_after_free', "
                "        '{\"free_units\": 1}')"
            ),
            {"f": firm_id, "v": version_id},
        )
        connection.execute(
            text("UPDATE firms SET current_fee_table_version_id = :v WHERE id = :f"),
            {"f": firm_id, "v": version_id},
        )

        connection.execute(
            text(
                "INSERT INTO proposals (id, firm_id, fee_table_version_id, status, client_name, "
                "  transcript, transcript_fingerprint, extraction) "
                "VALUES (:p, :f, :v, 'needs_review', 'Pat', 'Prospect: one A please.', "
                "        repeat('0', 64), '{}')"
            ),
            {"p": proposal_id, "f": firm_id, "v": version_id},
        )
        connection.execute(
            text(
                "INSERT INTO proposal_lines (firm_id, proposal_id, fee_table_position, code, "
                "  name, unit_price, rule, rule_params, quantity, line_total, evidence, source) "
                "VALUES (:f, :p, 0, 'A', 'Service A', 100, 'per_unit', '{}', 1, 100, "
                "        'one A please', 'extracted')"
            ),
            {"p": proposal_id, "f": firm_id},
        )
        connection.execute(
            text(
                "INSERT INTO review_items (firm_id, proposal_id, position, kind, reason, evidence) "
                "VALUES (:f, :p, 0, 'raised_by_model', 'Asked for a discount', '')"
            ),
            {"p": proposal_id, "f": firm_id},
        )

        connection.execute(
            text(
                "INSERT INTO import_batches (id, firm_id, label, item_count) "
                "VALUES (:b, :f, 'October calls', 1)"
            ),
            {"b": batch_id, "f": firm_id},
        )
        connection.execute(
            text(
                "INSERT INTO import_items (id, firm_id, batch_id, position, reference, "
                "  transcript, transcript_fingerprint, transcript_simhash, state) "
                "VALUES (:i, :f, :b, 0, 'call-1.txt', 'Prospect: one A please.', "
                "        repeat('a', 64), 42, 'queued')"
            ),
            {"i": item_id, "b": batch_id, "f": firm_id},
        )

        connection.execute(
            text(
                "INSERT INTO signing_events (id, firm_id, proposal_id, event, "
                "  provider_event_id, signed_at) "
                "VALUES (:s, :f, :p, 'signed', 'evt-seed', now())"
            ),
            {"s": signing_event_id, "f": firm_id, "p": proposal_id},
        )

        connection.execute(
            text("INSERT INTO firm_llm_settings (firm_id, model) VALUES (:f, 'test:model')"),
            {"f": firm_id},
        )

        eval_run_id = uuid4()
        connection.execute(
            text(
                "INSERT INTO eval_mappings (firm_id, fee_table_version, chosen) "
                "VALUES (:f, 1, '{\"individual_return\": \"A\"}')"
            ),
            {"f": firm_id},
        )
        connection.execute(
            text(
                "INSERT INTO eval_services (firm_id, key, label, unit) "
                "VALUES (:f, 'custom_b', 'Service B', 'per unit')"
            ),
            {"f": firm_id},
        )
        connection.execute(
            text(
                "INSERT INTO eval_cases (firm_id, name, source, tag, transcript, definition) "
                "VALUES (:f, 'own-1', 'custom', 'edge_case', 'Prospect: one A please.', '{}')"
            ),
            {"f": firm_id},
        )
        connection.execute(
            text(
                "INSERT INTO eval_runs (id, firm_id, kind, status, model, prompt_version, "
                "  code_version, fee_table_version, mapping_fingerprint, case_names, case_count) "
                "VALUES (:r, :f, 'deterministic', 'finished', 'test:model', 'p', 'c', 1, 'm', "
                "        '[\"own-1\"]', 1)"
            ),
            {"r": eval_run_id, "f": firm_id},
        )
        connection.execute(
            text(
                "INSERT INTO eval_case_results (firm_id, run_id, position, case_name, case_tag, "
                "  case_source, case_version, outcome, result, inbox_status) "
                "VALUES (:f, :r, 0, 'own-1', 'edge_case', 'custom', 1, 'fail', '{}', 'open')"
            ),
            {"r": eval_run_id, "f": firm_id},
        )

    return SeededFirm(
        id=firm_id,
        api_key_hash=key_hash,
        fee_table_version_id=version_id,
        proposal_id=proposal_id,
        import_batch_id=batch_id,
        import_item_id=item_id,
        signing_event_id=signing_event_id,
    )
