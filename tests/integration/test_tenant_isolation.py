"""Row-level security and tenant transactions, checked through the runtime role.

Every test that loops over tables discovers them from the database, so a table added by a
later migration is covered without editing this file.
"""

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

from t2p.db import api_key_lookup_tx, make_engine, tenant_tx
from tests.integration.conftest import DatabaseUrls, application_tables
from tests.integration.factories import SeededFirm, seed_firm

pytestmark = pytest.mark.integration


@pytest.fixture
def firm_a(owner_engine: Engine) -> SeededFirm:
    return seed_firm(owner_engine, name="Firm A")


@pytest.fixture
def firm_b(owner_engine: Engine) -> SeededFirm:
    return seed_firm(owner_engine, name="Firm B")


def _count(connection: object, table: str) -> int:
    return connection.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one()  # type: ignore[attr-defined]


# ------------------------------------------------------------------ nothing without a firm


def test_without_a_firm_in_scope_every_table_is_empty(
    app_engine: Engine, owner_engine: Engine, firm_a: SeededFirm, firm_b: SeededFirm
) -> None:
    tables = application_tables(owner_engine)
    with app_engine.begin() as connection:
        visible = {table: _count(connection, table) for table in tables}

    assert visible == dict.fromkeys(tables, 0)


# ------------------------------------------------------------------ only your own rows


def test_a_firm_sees_only_its_own_rows_in_every_table(
    app_engine: Engine, owner_engine: Engine, firm_a: SeededFirm, firm_b: SeededFirm
) -> None:
    tables = application_tables(owner_engine)
    with owner_engine.begin() as connection:
        total = {table: _count(connection, table) for table in tables}

    with tenant_tx(app_engine, firm_a.id) as tx:
        visible = {table: _count(tx.connection, table) for table in tables}
        firm_ids = {
            table: set(
                tx.connection.execute(
                    text(
                        f'SELECT DISTINCT {"id" if table == "firms" else "firm_id"} FROM "{table}"'
                    )
                ).scalars()
            )
            for table in tables
        }

    # Two identical firms were seeded, so each firm sees exactly half of every table.
    assert visible == {table: count // 2 for table, count in total.items()}
    assert firm_ids == {table: {firm_a.id} for table in tables}


def test_reading_another_firms_row_by_id_finds_nothing(
    app_engine: Engine, firm_a: SeededFirm, firm_b: SeededFirm
) -> None:
    with tenant_tx(app_engine, firm_a.id) as tx:
        found = tx.connection.execute(
            text("SELECT id FROM fee_table_versions WHERE id = :id"),
            {"id": firm_b.fee_table_version_id},
        ).all()

    assert found == []


def test_updating_another_firms_row_changes_nothing(
    app_engine: Engine, owner_engine: Engine, firm_a: SeededFirm, firm_b: SeededFirm
) -> None:
    with tenant_tx(app_engine, firm_a.id) as tx:
        result = tx.connection.execute(
            text("UPDATE firms SET current_fee_table_version_id = NULL WHERE id = :id"),
            {"id": firm_b.id},
        )
        assert result.rowcount == 0

    with owner_engine.connect() as connection:
        current = connection.execute(
            text("SELECT current_fee_table_version_id FROM firms WHERE id = :id"),
            {"id": firm_b.id},
        ).scalar_one()
    assert current == firm_b.fee_table_version_id


# ------------------------------------------------------------------ writing for another firm


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param(
            "INSERT INTO firms (id, name, contact_email, webhook_secret_ciphertext) "
            "VALUES (gen_random_uuid(), 'Intruder', 'x@y.example', '\\x00'::bytea)",
            id="firms",
        ),
        pytest.param(
            "INSERT INTO api_keys (firm_id, key_hash, key_prefix) "
            "VALUES (:other, decode(repeat('ab', 32), 'hex'), 't2p_')",
            id="api_keys",
        ),
        pytest.param(
            "INSERT INTO fee_table_versions (firm_id, version, content_hash, row_count) "
            "VALUES (:other, 2, repeat('0', 64), 0)",
            id="fee_table_versions",
        ),
        pytest.param(
            "INSERT INTO fee_table_rows "
            "(firm_id, version_id, position, code, name, unit_price, rule) "
            "VALUES (:other, :other_version, 9, 'Z', 'Z', 1, 'per_unit')",
            id="fee_table_rows",
        ),
        pytest.param(
            "INSERT INTO proposals (firm_id, fee_table_version_id, status, transcript, "
            "  transcript_fingerprint, extraction) "
            "VALUES (:other, :other_version, 'draft', 'x', repeat('1', 64), '{}')",
            id="proposals",
        ),
        pytest.param(
            "INSERT INTO proposal_lines (firm_id, proposal_id, fee_table_position, code, name, "
            "  unit_price, rule, quantity, line_total, source) "
            "VALUES (:other, :other_proposal, 1, 'B', 'B', 1, 'per_unit', 1, 1, 'added')",
            id="proposal_lines",
        ),
        pytest.param(
            "INSERT INTO review_items (firm_id, proposal_id, position, kind, reason, evidence) "
            "VALUES (:other, :other_proposal, 1, 'raised_by_model', 'x', '')",
            id="review_items",
        ),
        pytest.param(
            "INSERT INTO import_batches (firm_id, label, item_count) VALUES (:other, 'x', 1)",
            id="import_batches",
        ),
        pytest.param(
            "INSERT INTO import_items (firm_id, batch_id, position, transcript, "
            "  transcript_fingerprint, transcript_simhash, state) "
            "VALUES (:other, :other_batch, 1, 'x', repeat('b', 64), 1, 'queued')",
            id="import_items",
        ),
        pytest.param(
            "INSERT INTO signing_events (firm_id, proposal_id, event, provider_event_id, "
            "  signed_at) VALUES (:other, :other_proposal, 'signed', 'evt-x', now())",
            id="signing_events",
        ),
    ],
)
def test_writing_a_row_for_another_firm_is_refused(
    app_engine: Engine, firm_a: SeededFirm, firm_b: SeededFirm, statement: str
) -> None:
    with (
        pytest.raises(ProgrammingError, match="row-level security"),
        tenant_tx(app_engine, firm_a.id) as tx,
    ):
        tx.connection.execute(
            text(statement),
            {
                "other": firm_b.id,
                "other_version": firm_b.fee_table_version_id,
                "other_proposal": firm_b.proposal_id,
                "other_batch": firm_b.import_batch_id,
            },
        )


# ------------------------------------------------------------------ structural guarantees


def test_a_child_row_cannot_point_at_another_firms_parent(
    owner_engine: Engine, firm_a: SeededFirm, firm_b: SeededFirm
) -> None:
    """Holds even for the owner, who bypasses row-level security: the schema itself refuses."""
    with pytest.raises(IntegrityError), owner_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO fee_table_rows "
                "(firm_id, version_id, position, code, name, unit_price, rule) "
                "VALUES (:firm, :other_version, 5, 'X', 'X', 1, 'per_unit')"
            ),
            {"firm": firm_a.id, "other_version": firm_b.fee_table_version_id},
        )


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param(
            "INSERT INTO proposals (firm_id, fee_table_version_id, status, transcript, "
            "  transcript_fingerprint, extraction) "
            "VALUES (:firm, :other_version, 'draft', 'x', repeat('2', 64), '{}')",
            id="proposal-priced-from-another-firms-fee-table",
        ),
        pytest.param(
            "INSERT INTO proposal_lines (firm_id, proposal_id, fee_table_position, code, name, "
            "  unit_price, rule, quantity, line_total, source) "
            "VALUES (:firm, :other_proposal, 3, 'C', 'C', 1, 'per_unit', 1, 1, 'added')",
            id="line-on-another-firms-proposal",
        ),
        pytest.param(
            "INSERT INTO review_items (firm_id, proposal_id, position, kind, reason, evidence) "
            "VALUES (:firm, :other_proposal, 3, 'raised_by_model', 'x', '')",
            id="review-item-on-another-firms-proposal",
        ),
        pytest.param(
            "INSERT INTO signing_events (firm_id, proposal_id, event, provider_event_id, "
            "  signed_at) VALUES (:firm, :other_proposal, 'signed', 'evt-y', now())",
            id="signing-event-on-another-firms-proposal",
        ),
        pytest.param(
            "INSERT INTO import_items (firm_id, batch_id, position, transcript, "
            "  transcript_fingerprint, transcript_simhash, state) "
            "VALUES (:firm, :other_batch, 4, 'x', repeat('c', 64), 1, 'queued')",
            id="item-in-another-firms-import",
        ),
        pytest.param(
            "UPDATE import_items SET proposal_id = :other_proposal WHERE firm_id = :firm",
            id="item-pointing-at-another-firms-proposal",
        ),
    ],
)
def test_a_proposal_row_cannot_point_at_another_firms_data(
    owner_engine: Engine, firm_a: SeededFirm, firm_b: SeededFirm, statement: str
) -> None:
    with pytest.raises(IntegrityError), owner_engine.begin() as connection:
        connection.execute(
            text(statement),
            {
                "firm": firm_a.id,
                "other_version": firm_b.fee_table_version_id,
                "other_proposal": firm_b.proposal_id,
                "other_batch": firm_b.import_batch_id,
            },
        )


def test_a_firms_current_version_must_be_its_own(
    owner_engine: Engine, firm_a: SeededFirm, firm_b: SeededFirm
) -> None:
    with pytest.raises(IntegrityError), owner_engine.begin() as connection:
        connection.execute(
            text("UPDATE firms SET current_fee_table_version_id = :v WHERE id = :f"),
            {"f": firm_a.id, "v": firm_b.fee_table_version_id},
        )


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param("UPDATE fee_table_rows SET unit_price = 1", id="change-a-price"),
        pytest.param("DELETE FROM fee_table_rows", id="delete-rows"),
        pytest.param("UPDATE fee_table_versions SET version = 9", id="change-a-version"),
        pytest.param("DELETE FROM fee_table_versions", id="delete-versions"),
        pytest.param("DELETE FROM firms", id="delete-firm"),
        pytest.param("UPDATE firms SET name = 'Renamed'", id="rename-firm"),
        pytest.param("DELETE FROM api_keys", id="delete-key"),
        pytest.param("UPDATE api_keys SET key_hash = key_hash", id="change-key-hash"),
        pytest.param("UPDATE proposal_lines SET unit_price = 1", id="change-a-line-price"),
        pytest.param("UPDATE proposal_lines SET rule = 'per_unit'", id="change-a-line-rule"),
        pytest.param("UPDATE proposal_lines SET rule_params = '{}'", id="change-line-params"),
        pytest.param("UPDATE proposal_lines SET code = 'Z'", id="change-a-line-code"),
        pytest.param("UPDATE proposals SET transcript = 'x'", id="change-a-transcript"),
        pytest.param(
            "UPDATE proposals SET fee_table_version_id = fee_table_version_id",
            id="repin-a-proposal",
        ),
        pytest.param("DELETE FROM proposals", id="delete-proposal"),
        pytest.param("DELETE FROM review_items", id="delete-review-item"),
        pytest.param("UPDATE review_items SET reason = 'x'", id="change-a-review-reason"),
        pytest.param("UPDATE import_items SET transcript = 'x'", id="change-an-import-transcript"),
        pytest.param("DELETE FROM import_items", id="delete-an-import-item"),
        pytest.param("DELETE FROM import_batches", id="delete-an-import-batch"),
        pytest.param("UPDATE import_batches SET label = 'x'", id="relabel-an-import"),
        pytest.param("DELETE FROM signing_events", id="delete-a-signing-event"),
        pytest.param("UPDATE signing_events SET event = 'declined'", id="change-a-signing-event"),
    ],
)
def test_history_and_identity_cannot_be_changed_by_the_application(
    app_engine: Engine, firm_a: SeededFirm, statement: str
) -> None:
    """Fee table history is append-only and a proposal line's price copy is fixed, so a
    proposal's prices can never be rewritten after it was made."""
    with (
        pytest.raises(ProgrammingError, match="permission denied"),
        tenant_tx(app_engine, firm_a.id) as tx,
    ):
        tx.connection.execute(text(statement))


# ------------------------------------------------------------------ API key lookup


def test_key_lookup_sees_only_the_presented_key_and_no_firm_data(
    app_engine: Engine, firm_a: SeededFirm, firm_b: SeededFirm
) -> None:
    with api_key_lookup_tx(app_engine, firm_a.api_key_hash) as connection:
        keys = connection.execute(text("SELECT firm_id FROM api_keys")).scalars().all()
        firms_visible = _count(connection, "firms")

    assert keys == [firm_a.id]
    assert firms_visible == 0


def test_key_lookup_with_an_unknown_key_sees_nothing(
    app_engine: Engine, firm_a: SeededFirm
) -> None:
    with api_key_lookup_tx(app_engine, b"\x00" * 32) as connection:
        keys = connection.execute(text("SELECT firm_id FROM api_keys")).all()

    assert keys == []


# ------------------------------------------------------------------ transaction behaviour


def test_firm_setting_does_not_leak_into_the_next_transaction(
    test_database: DatabaseUrls, firm_a: SeededFirm
) -> None:
    """One pooled connection serves both transactions, as it would across two requests."""
    engine = make_engine(test_database.runtime_url, pool_size=1)
    try:
        with tenant_tx(engine, firm_a.id) as tx:
            first_backend = tx.connection.execute(text("SELECT pg_backend_pid()")).scalar_one()

        with engine.begin() as connection:
            second_backend = connection.execute(text("SELECT pg_backend_pid()")).scalar_one()
            # After SET LOCAL ends the setting reads as '' on this connection. current_firm_id()
            # must turn that into NULL rather than fail casting '' to uuid.
            raw_setting = connection.execute(
                text("SELECT current_setting('app.firm_id', true)")
            ).scalar_one()
            firm_in_scope = connection.execute(text("SELECT current_firm_id()")).scalar_one()
            firms_visible = _count(connection, "firms")
    finally:
        engine.dispose()

    assert second_backend == first_backend
    assert raw_setting == ""
    assert firm_in_scope is None
    assert firms_visible == 0


def test_tenant_tx_commits_on_success(
    app_engine: Engine, owner_engine: Engine, firm_a: SeededFirm
) -> None:
    with tenant_tx(app_engine, firm_a.id) as tx:
        tx.connection.execute(
            text("UPDATE firms SET current_fee_table_version_id = NULL WHERE id = :id"),
            {"id": firm_a.id},
        )

    with owner_engine.connect() as connection:
        current = connection.execute(
            text("SELECT current_fee_table_version_id FROM firms WHERE id = :id"),
            {"id": firm_a.id},
        ).scalar_one()
    assert current is None


def test_tenant_tx_rolls_back_on_error(
    app_engine: Engine, owner_engine: Engine, firm_a: SeededFirm
) -> None:
    def update_then_fail() -> None:
        with tenant_tx(app_engine, firm_a.id) as tx:
            tx.connection.execute(
                text("UPDATE firms SET current_fee_table_version_id = NULL WHERE id = :id"),
                {"id": firm_a.id},
            )
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        update_then_fail()

    with owner_engine.connect() as connection:
        current = connection.execute(
            text("SELECT current_fee_table_version_id FROM firms WHERE id = :id"),
            {"id": firm_a.id},
        ).scalar_one()
    assert current == firm_a.fee_table_version_id


def test_tenant_tx_requires_a_uuid(app_engine: Engine) -> None:
    with pytest.raises(TypeError, match="firm_id must be a UUID"), tenant_tx(app_engine, "abc"):  # type: ignore[arg-type]
        pass


def test_a_garbage_firm_setting_is_an_error_not_a_match(app_engine: Engine) -> None:
    """Defence in depth: only tenant_tx sets app.firm_id, and only with a real UUID."""
    with app_engine.begin() as connection:
        connection.execute(text("SELECT set_config('app.firm_id', 'not-a-uuid', true)"))
        with pytest.raises(DBAPIError, match="invalid input syntax for type uuid"):
            connection.execute(text("SELECT count(*) FROM firms"))


def test_sessions_run_in_utc(app_engine: Engine) -> None:
    with app_engine.connect() as connection:
        assert connection.execute(text("SHOW timezone")).scalar_one() == "UTC"
