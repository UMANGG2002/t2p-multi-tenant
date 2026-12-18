"""Storing a firm's evaluation: its mapping, own services, cases, runs and case results.

Every function takes a ``TenantTx``, so row-level security limits it to the calling firm's rows
whatever the query says.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Row, delete, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from t2p.db import TenantTx
from t2p.db.tables import eval_case_results, eval_cases, eval_mappings, eval_runs, eval_services

# A running run's thread bumps heartbeat_at at least this often; a run whose heartbeat is older
# than STALE_AFTER lost its process (a restart, a crash) and is shown as interrupted.
HEARTBEAT_SECONDS = 20
STALE_AFTER_SECONDS = 180


# ------------------------------------------------------------------------------------ mapping


@dataclass(frozen=True)
class StoredMapping:
    fee_table_version: int
    suggested: dict[str, str]
    chosen: dict[str, str | None] | None
    suggestion_error: str | None
    carried_from: int | None
    approved_at: datetime | None


def _mapping(row: Row[Any]) -> StoredMapping:
    return StoredMapping(
        fee_table_version=row.fee_table_version,
        suggested=dict(row.suggested or {}),
        chosen=dict(row.chosen) if row.chosen is not None else None,
        suggestion_error=row.suggestion_error,
        carried_from=row.carried_from,
        approved_at=row.approved_at,
    )


def get_mapping(tx: TenantTx, version: int) -> StoredMapping | None:
    row = tx.connection.execute(
        select(eval_mappings).where(eval_mappings.c.fee_table_version == version)
    ).first()
    return _mapping(row) if row else None


def latest_approved_mapping(tx: TenantTx) -> StoredMapping | None:
    row = tx.connection.execute(
        select(eval_mappings)
        .where(eval_mappings.c.chosen.is_not(None))
        .order_by(eval_mappings.c.fee_table_version.desc())
        .limit(1)
    ).first()
    return _mapping(row) if row else None


def insert_mapping_if_absent(
    tx: TenantTx,
    version: int,
    *,
    suggested: dict[str, str],
    chosen: dict[str, str | None] | None,
    suggestion_error: str | None = None,
    carried_from: int | None = None,
) -> StoredMapping:
    """First writer wins, so two tabs opening the page at once agree on one mapping."""
    tx.connection.execute(
        pg_insert(eval_mappings)
        .values(
            firm_id=tx.firm_id,
            fee_table_version=version,
            suggested=suggested,
            chosen=chosen,
            suggestion_error=suggestion_error,
            carried_from=carried_from,
            approved_at=func.now() if chosen is not None else None,
        )
        .on_conflict_do_nothing()
    )
    stored = get_mapping(tx, version)
    assert stored is not None
    return stored


def save_mapping(
    tx: TenantTx,
    version: int,
    *,
    chosen: dict[str, str | None],
    suggested: dict[str, str] | None = None,
) -> StoredMapping:
    """Record a person's approval (or edit) of the mapping for ``version``."""
    changes: dict[str, Any] = {"chosen": chosen, "approved_at": func.now(), "updated_at": func.now()}
    if suggested is not None:
        changes["suggested"] = suggested
    tx.connection.execute(
        pg_insert(eval_mappings)
        .values(
            firm_id=tx.firm_id,
            fee_table_version=version,
            suggested=suggested or {},
            chosen=chosen,
            approved_at=func.now(),
        )
        .on_conflict_do_update(index_elements=["firm_id", "fee_table_version"], set_=changes)
    )
    stored = get_mapping(tx, version)
    assert stored is not None
    return stored


# ------------------------------------------------------------------------------ own services


@dataclass(frozen=True)
class StoredService:
    key: str
    label: str
    unit: str


def list_services(tx: TenantTx) -> list[StoredService]:
    rows = tx.connection.execute(select(eval_services).order_by(eval_services.c.created_at))
    return [StoredService(row.key, row.label, row.unit) for row in rows]


def add_service(tx: TenantTx, service: StoredService) -> None:
    tx.connection.execute(
        pg_insert(eval_services)
        .values(firm_id=tx.firm_id, key=service.key, label=service.label, unit=service.unit)
        .on_conflict_do_update(
            index_elements=["firm_id", "key"], set_={"label": service.label, "unit": service.unit}
        )
    )


def remove_service(tx: TenantTx, key: str) -> bool:
    result = tx.connection.execute(delete(eval_services).where(eval_services.c.key == key))
    return result.rowcount > 0


# -------------------------------------------------------------------------------------- cases


@dataclass(frozen=True)
class StoredCase:
    name: str
    source: str
    tag: str
    description: str | None
    transcript: str | None
    definition: dict[str, Any]
    version: int
    generated_by: str | None
    created_at: datetime
    updated_at: datetime


def _case(row: Row[Any]) -> StoredCase:
    return StoredCase(
        name=row.name,
        source=row.source,
        tag=row.tag,
        description=row.description,
        transcript=row.transcript,
        definition=dict(row.definition),
        version=row.version,
        generated_by=row.generated_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def list_cases(tx: TenantTx) -> list[StoredCase]:
    rows = tx.connection.execute(select(eval_cases).order_by(eval_cases.c.created_at))
    return [_case(row) for row in rows]


def get_case(tx: TenantTx, name: str) -> StoredCase | None:
    row = tx.connection.execute(select(eval_cases).where(eval_cases.c.name == name)).first()
    return _case(row) if row else None


def save_case(
    tx: TenantTx,
    *,
    name: str,
    source: str,
    tag: str,
    description: str | None,
    transcript: str | None,
    definition: dict[str, Any],
    generated_by: str | None = None,
) -> StoredCase:
    """Insert, or bump the version of, the firm's case called ``name``."""
    tx.connection.execute(
        pg_insert(eval_cases)
        .values(
            firm_id=tx.firm_id,
            name=name,
            source=source,
            tag=tag,
            description=description,
            transcript=transcript,
            definition=definition,
            generated_by=generated_by,
        )
        .on_conflict_do_update(
            index_elements=["firm_id", "name"],
            set_={
                "tag": tag,
                "description": description,
                "transcript": transcript,
                "definition": definition,
                "version": eval_cases.c.version + 1,
                "updated_at": func.now(),
            },
        )
    )
    stored = get_case(tx, name)
    assert stored is not None
    return stored


def delete_case(tx: TenantTx, name: str) -> bool:
    result = tx.connection.execute(delete(eval_cases).where(eval_cases.c.name == name))
    return result.rowcount > 0


# --------------------------------------------------------------------------------------- runs


@dataclass(frozen=True)
class StoredRun:
    id: UUID
    kind: str
    status: str
    model: str
    prompt_version: str
    judge_version: str | None
    code_version: str
    fee_table_version: int
    mapping_fingerprint: str
    label: str | None
    case_names: list[str]
    case_count: int
    passed_count: int
    failed_count: int
    errored_count: int
    metrics: dict[str, Any] | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None


def _run(row: Row[Any]) -> StoredRun:
    return StoredRun(
        id=row.id,
        kind=row.kind,
        status=row.status,
        model=row.model,
        prompt_version=row.prompt_version,
        judge_version=row.judge_version,
        code_version=row.code_version,
        fee_table_version=row.fee_table_version,
        mapping_fingerprint=row.mapping_fingerprint,
        label=row.label,
        case_names=list(row.case_names),
        case_count=row.case_count,
        passed_count=row.passed_count,
        failed_count=row.failed_count,
        errored_count=row.errored_count,
        metrics=row.metrics,
        error=row.error,
        created_at=row.created_at,
        finished_at=row.finished_at,
    )


def insert_run(tx: TenantTx, run_id: UUID, **values: Any) -> StoredRun:
    tx.connection.execute(
        insert(eval_runs).values(
            id=run_id,
            firm_id=tx.firm_id,
            status="running",
            case_count=len(values["case_names"]),
            **values,
        )
    )
    stored = get_run(tx, run_id)
    assert stored is not None
    return stored


def mark_stale_runs_interrupted(tx: TenantTx) -> None:
    tx.connection.execute(
        update(eval_runs)
        .where(
            eval_runs.c.status == "running",
            eval_runs.c.heartbeat_at < func.now() - text(f"interval '{STALE_AFTER_SECONDS} seconds'"),
        )
        .values(
            status="interrupted",
            finished_at=eval_runs.c.heartbeat_at,
            error="The server stopped while this run was in progress. Resume it to finish the "
            "remaining cases.",
        )
    )


def list_runs(tx: TenantTx, *, kind: str | None = None, limit: int = 100) -> list[StoredRun]:
    query = select(eval_runs).order_by(eval_runs.c.created_at.desc()).limit(limit)
    if kind:
        query = query.where(eval_runs.c.kind == kind)
    return [_run(row) for row in tx.connection.execute(query)]


def get_run(tx: TenantTx, run_id: UUID) -> StoredRun | None:
    row = tx.connection.execute(select(eval_runs).where(eval_runs.c.id == run_id)).first()
    return _run(row) if row else None


def heartbeat(tx: TenantTx, run_id: UUID) -> None:
    tx.connection.execute(
        update(eval_runs).where(eval_runs.c.id == run_id).values(heartbeat_at=func.now())
    )


def set_running(tx: TenantTx, run_id: UUID) -> bool:
    result = tx.connection.execute(
        update(eval_runs)
        .where(eval_runs.c.id == run_id, eval_runs.c.status.in_(("interrupted", "failed")))
        .values(status="running", heartbeat_at=func.now(), finished_at=None, error=None)
    )
    return result.rowcount > 0


def finish_run(
    tx: TenantTx, run_id: UUID, *, status: str, metrics: dict[str, Any], error: str | None
) -> None:
    counts = tx.connection.execute(
        select(eval_case_results.c.outcome, func.count())
        .where(eval_case_results.c.run_id == run_id)
        .group_by(eval_case_results.c.outcome)
    ).all()
    by_outcome = {outcome: count for outcome, count in counts}
    tx.connection.execute(
        update(eval_runs)
        .where(eval_runs.c.id == run_id)
        .values(
            status=status,
            metrics=metrics,
            error=error,
            finished_at=func.now(),
            heartbeat_at=func.now(),
            passed_count=by_outcome.get("pass", 0),
            failed_count=by_outcome.get("fail", 0),
            errored_count=by_outcome.get("error", 0),
        )
    )


def delete_run(tx: TenantTx, run_id: UUID) -> bool:
    result = tx.connection.execute(delete(eval_runs).where(eval_runs.c.id == run_id))
    return result.rowcount > 0


# ------------------------------------------------------------------------------- case results


@dataclass(frozen=True)
class StoredResult:
    id: UUID
    run_id: UUID
    position: int
    case_name: str
    case_tag: str
    case_source: str
    case_version: int
    outcome: str
    result: dict[str, Any]
    duration_ms: int
    classification: str | None
    inbox_status: str
    note: str | None
    triaged_at: datetime | None
    created_at: datetime


def _result(row: Row[Any]) -> StoredResult:
    return StoredResult(
        id=row.id,
        run_id=row.run_id,
        position=row.position,
        case_name=row.case_name,
        case_tag=row.case_tag,
        case_source=row.case_source,
        case_version=row.case_version,
        outcome=row.outcome,
        result=row.result,
        duration_ms=row.duration_ms,
        classification=row.classification,
        inbox_status=row.inbox_status,
        note=row.note,
        triaged_at=row.triaged_at,
        created_at=row.created_at,
    )


def insert_result(tx: TenantTx, run_id: UUID, position: int, **values: Any) -> None:
    """A case result, and the run's live counters and heartbeat, in one transaction."""
    tx.connection.execute(
        pg_insert(eval_case_results)
        .values(
            firm_id=tx.firm_id,
            run_id=run_id,
            position=position,
            inbox_status="open" if values["outcome"] != "pass" else "none",
            **values,
        )
        .on_conflict_do_nothing()
    )
    column = {
        "pass": eval_runs.c.passed_count,
        "fail": eval_runs.c.failed_count,
        "error": eval_runs.c.errored_count,
    }[values["outcome"]]
    tx.connection.execute(
        update(eval_runs)
        .where(eval_runs.c.id == run_id)
        .values({column: column + 1, "heartbeat_at": func.now()})
    )


def list_results(tx: TenantTx, run_id: UUID) -> list[StoredResult]:
    rows = tx.connection.execute(
        select(eval_case_results)
        .where(eval_case_results.c.run_id == run_id)
        .order_by(eval_case_results.c.position)
    )
    return [_result(row) for row in rows]


def get_result(tx: TenantTx, run_id: UUID, position: int) -> StoredResult | None:
    row = tx.connection.execute(
        select(eval_case_results).where(
            eval_case_results.c.run_id == run_id, eval_case_results.c.position == position
        )
    ).first()
    return _result(row) if row else None


def triage(tx: TenantTx, run_id: UUID, position: int, values: dict[str, Any]) -> None:
    tx.connection.execute(
        update(eval_case_results)
        .where(eval_case_results.c.run_id == run_id, eval_case_results.c.position == position)
        .values(**values, triaged_at=func.now())
    )


@dataclass(frozen=True)
class InboxEntry:
    result: StoredResult
    run_kind: str
    run_model: str
    run_label: str | None
    run_created_at: datetime


def inbox(tx: TenantTx, *, status: str, limit: int = 200) -> list[InboxEntry]:
    query = (
        select(
            eval_case_results,
            eval_runs.c.kind.label("run_kind"),
            eval_runs.c.model.label("run_model"),
            eval_runs.c.label.label("run_label"),
            eval_runs.c.created_at.label("run_created_at"),
        )
        .join(eval_runs, eval_runs.c.id == eval_case_results.c.run_id)
        .order_by(eval_case_results.c.created_at.desc())
        .limit(limit)
    )
    if status == "all":
        query = query.where(eval_case_results.c.inbox_status != "none")
    else:
        query = query.where(eval_case_results.c.inbox_status == status)
    return [
        InboxEntry(_result(row), row.run_kind, row.run_model, row.run_label, row.run_created_at)
        for row in tx.connection.execute(query)
    ]


def inbox_open_count(tx: TenantTx) -> int:
    return tx.connection.execute(
        select(func.count())
        .select_from(eval_case_results)
        .where(eval_case_results.c.inbox_status == "open")
    ).scalar_one()
