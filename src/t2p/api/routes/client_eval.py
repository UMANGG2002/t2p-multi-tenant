"""A firm's own evaluation: the golden set and its own cases, scored against its own catalogue.

Two kinds of run, named the same way everywhere:

- **Deterministic Evaluation** (``kind=deterministic``) — lines, quantities and the total
  compared exactly; review items matched by the model, because a review is free text.
- **LLM-as-a-Judge Evaluation** (``kind=llm_judge``) — the same, plus a judge call per line and
  per review item on whether its quoted evidence really supports it. Advisory only.

Every run, every case result and every triage decision is stored for the firm (see
``t2p.services.evaluation``), so history survives closing the page and restarting the server.
No proposal is stored, no report moves, and the shared golden files are never written.
"""

import random
import time
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field

from t2p.api.dependencies import CallingFirm, EngineDep, GatewayDep
from t2p.llm import ModelCallError
from t2p.repositories import fee_tables as fee_table_repository
from t2p.db import tenant_tx
from t2p.services import evaluation as service
from t2p.services.case_generation import generate_cases
from t2p.services.evaluation import (
    CaseDefinition,
    EvalProblem,
    InboxItem,
    MappingView,
    ResolvedCase,
    RunDetail,
    RunSummary,
)
from t2p.services.evaluation_scoring import METRIC_DEFINITIONS, MetricDefinition, RunKind

router = APIRouter(tags=["evals"])

Tag = Literal["golden", "adversarial", "ambiguous", "edge_case", "negative"]


# ------------------------------------------------------------------------------------ bodies


class MappingChoice(BaseModel):
    service: str
    code: str | None = Field(description="null means this firm does not offer that service.")


class MappingApproval(BaseModel):
    entries: list[MappingChoice]


class OwnServiceRow(BaseModel):
    code: str = Field(description="A row of your fee table that no shared service matches.")
    label: str | None = Field(default=None, max_length=200)
    unit: str | None = Field(default=None, max_length=200)
    key: str | None = Field(default=None, max_length=48)


class OwnServices(BaseModel):
    rows: list[OwnServiceRow] = Field(min_length=1, max_length=100)


class ServiceKey(BaseModel):
    key: str


class CaseEdit(BaseModel):
    name: str
    definition: CaseDefinition
    tag: Tag | None = None
    description: str | None = Field(default=None, max_length=2000)
    transcript: str | None = Field(default=None, max_length=100_000)


class NewCase(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    tag: Tag
    description: str | None = Field(default=None, max_length=2000)
    transcript: str = Field(min_length=1, max_length=100_000)
    definition: CaseDefinition


class CaseName(BaseModel):
    name: str


class GenerateRequest(BaseModel):
    count: int = Field(default=3, ge=1, le=6)
    tags: list[Tag] = Field(default_factory=list, description="Kinds to write; all by default.")
    guidance: str | None = Field(default=None, max_length=1000)


class StartRunRequest(BaseModel):
    kind: RunKind = "deterministic"
    cases: list[str] | None = Field(default=None, description="Case names; all of them by default.")
    tags: list[Tag] | None = Field(default=None, description="Only cases with these tags.")
    label: str | None = Field(default=None, max_length=200, description="e.g. 'prompt v3, temp 0'")


class TriageRequest(BaseModel):
    classification: Literal["accepted", "needs_case_fix", "needs_code_fix"] | None = None
    inbox_status: Literal["open", "resolved"] | None = None
    note: str | None = Field(default=None, max_length=2000)


class SampleFeeTableResponse(BaseModel):
    version: int
    rows: list[dict[str, Any]]
    mapping_approved: bool


class Overview(BaseModel):
    inbox_open: int
    running_runs: list[str]


# -------------------------------------------------------------------------------- sample table


@router.post(
    "/evals/sample-fee-table",
    tags=["data: generate firm"],
    summary="Fill an empty fee table with a generated one, to try things out",
    description=(
        "Random codes, names, prices and rule settings over a random subset of the evaluation's "
        "services. Refused if you already have services, so it can never overwrite real prices. "
        "The generator knows its own services, so the mapping is recorded as approved."
    ),
)
def sample_fee_table(
    firm_id: CallingFirm, engine: EngineDep, seed: int | None = None
) -> SampleFeeTableResponse:
    from eval.harness.firms import generate_firm

    from t2p.domain.fee_table import parse_fee_table
    from t2p.services import fee_tables as fee_table_service

    with tenant_tx(engine, firm_id) as tx:
        pinned = fee_table_repository.get_current(tx)
    if pinned is not None and not pinned.table.is_empty:
        raise EvalProblem(
            status_code=409, detail="You already have a fee table. This only fills an empty one."
        )
    rng = random.Random(seed if seed is not None else int(time.time()))
    generated = generate_firm(rng, index=rng.randint(1, 999))
    saved = fee_table_service.replace_fee_table(
        engine, firm_id, parse_fee_table(generated.fee_table)
    ).stored
    service.record_known_mapping(engine, firm_id, saved.version, dict(generated.code_of_service))
    return SampleFeeTableResponse(version=saved.version, rows=generated.fee_table, mapping_approved=True)


# ------------------------------------------------------------------------------------ mapping


@router.get(
    "/evals/mapping",
    summary="How your fee table lines up with the evaluation's services",
    description="Approved once: a new fee table version inherits the last approved mapping.",
)
def get_mapping(firm_id: CallingFirm, engine: EngineDep, gateway: GatewayDep) -> MappingView:
    return service.mapping_view(engine, gateway, firm_id)


@router.put("/evals/mapping", summary="Approve or edit the mapping")
def put_mapping(firm_id: CallingFirm, engine: EngineDep, body: MappingApproval) -> MappingView:
    return service.approve_mapping(engine, firm_id, [(e.service, e.code) for e in body.entries])


@router.post("/evals/mapping/suggest", summary="Ask the model for fresh suggestions")
def suggest_mapping(firm_id: CallingFirm, engine: EngineDep, gateway: GatewayDep) -> MappingView:
    return service.refresh_suggestions(engine, gateway, firm_id)


@router.post(
    "/evals/services",
    summary="Add fee table rows as services of your own",
    description="For rows none of the shared services describe. Each becomes a service your "
    "cases can expect, mapped to that row.",
)
def add_services(
    firm_id: CallingFirm, engine: EngineDep, gateway: GatewayDep, body: OwnServices
) -> MappingView:
    return service.add_own_services(
        engine,
        gateway,
        firm_id,
        [service.NewService(code=r.code, label=r.label, unit=r.unit, key=r.key) for r in body.rows],
    )


@router.post("/evals/services/remove", summary="Remove one of your own services")
def remove_service(
    firm_id: CallingFirm, engine: EngineDep, gateway: GatewayDep, body: ServiceKey
) -> MappingView:
    return service.remove_own_service(engine, gateway, firm_id, body.key)


# -------------------------------------------------------------------------------------- cases


@router.get("/evals/cases", summary="Every case, resolved to your codes and prices")
def list_cases(firm_id: CallingFirm, engine: EngineDep, gateway: GatewayDep) -> list[ResolvedCase]:
    return service.resolved_cases(engine, gateway, firm_id)


@router.put(
    "/evals/cases",
    summary="Edit a case, for your firm only",
    description="Saves a new version for this firm; the shared golden files are never written. "
    "The case name is in the body: golden cases are shared reference data, not your rows.",
)
def put_case(
    firm_id: CallingFirm, engine: EngineDep, gateway: GatewayDep, body: CaseEdit
) -> ResolvedCase:
    return service.save_case(
        engine,
        gateway,
        firm_id,
        name=body.name,
        definition=body.definition,
        tag=body.tag,
        description=body.description,
        transcript=body.transcript,
    )


@router.post("/evals/cases", status_code=201, summary="Write a case of your own")
def create_case(
    firm_id: CallingFirm, engine: EngineDep, gateway: GatewayDep, body: NewCase
) -> ResolvedCase:
    return service.save_case(
        engine,
        gateway,
        firm_id,
        name=body.name,
        definition=body.definition,
        tag=body.tag,
        description=body.description,
        transcript=body.transcript,
        create=True,
    )


@router.post(
    "/evals/cases/revert",
    summary="Undo your edit of a golden case, or delete a case of your own",
    description="Returns the shared case for a golden one, or null when your own case is gone.",
)
def revert_case(
    firm_id: CallingFirm, engine: EngineDep, gateway: GatewayDep, body: CaseName
) -> ResolvedCase | None:
    return service.remove_case(engine, gateway, firm_id, body.name)


@router.post(
    "/evals/cases/generate",
    tags=["data: generate transcripts"],
    status_code=201,
    summary="Have the model write new cases",
    description="Tagged cases with realistic transcripts and their expected answer, stored as "
    "'generated' so you can review them before relying on them.",
)
def generate(
    firm_id: CallingFirm, engine: EngineDep, gateway: GatewayDep, body: GenerateRequest
) -> list[ResolvedCase]:
    view = service.mapping_view(engine, gateway, firm_id)
    if view.status != "approved":
        raise EvalProblem(status_code=409, detail="Approve the service mapping first.")
    services = service.services_of(engine, firm_id)
    existing = service.all_cases(engine, firm_id)
    try:
        cases = generate_cases(
            gateway,
            services,
            {e.service for e in view.entries if e.offered},
            count=body.count,
            tags=list(body.tags),
            guidance=body.guidance,
            avoid_titles=[c.description or c.name for c in existing][:40],
        )
    except ModelCallError as error:
        raise EvalProblem(status_code=502, detail=f"The model could not write cases: {error}") from error
    if not cases:
        raise EvalProblem(status_code=502, detail="The model's cases did not pass validation; try again.")
    return service.store_generated(engine, gateway, firm_id, cases)


# ------------------------------------------------------------------------------- definitions


@router.get("/evals/metrics", summary="What every metric means and how it is calculated")
def metrics(firm_id: CallingFirm) -> list[MetricDefinition]:
    return METRIC_DEFINITIONS


@router.get("/evals/overview", summary="Open inbox items and runs in progress")
def overview(firm_id: CallingFirm, engine: EngineDep) -> Overview:
    return Overview(**service.overview(engine, firm_id))


# --------------------------------------------------------------------------------------- runs


@router.post("/evals/runs", status_code=202, summary="Start a run; it is stored as it goes")
def start_run(
    firm_id: CallingFirm, engine: EngineDep, gateway: GatewayDep, body: StartRunRequest
) -> RunSummary:
    return service.start_run(
        engine,
        gateway,
        firm_id,
        kind=body.kind,
        case_names=body.cases,
        tags=list(body.tags) if body.tags else None,
        label=body.label,
    )


@router.get("/evals/runs", summary="Every run you have made, newest first")
def list_runs(
    firm_id: CallingFirm,
    engine: EngineDep,
    kind: RunKind | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> list[RunSummary]:
    return service.list_runs(engine, firm_id, kind=kind, limit=limit)


@router.get("/evals/runs/{run_id}", summary="One run, with every case result")
def get_run(firm_id: CallingFirm, engine: EngineDep, run_id: UUID) -> RunDetail:
    return service.run_detail(engine, firm_id, run_id)


@router.delete("/evals/runs/{run_id}", status_code=204, summary="Delete a finished run")
def delete_run(firm_id: CallingFirm, engine: EngineDep, run_id: UUID) -> Response:
    service.delete_run(engine, firm_id, run_id)
    return Response(status_code=204)


@router.post("/evals/runs/{run_id}/resume", summary="Finish an interrupted run's remaining cases")
def resume_run(
    firm_id: CallingFirm, engine: EngineDep, gateway: GatewayDep, run_id: UUID
) -> RunSummary:
    return service.resume_run(engine, gateway, firm_id, run_id)


@router.post(
    "/evals/runs/{run_id}/cases/{index}/rerun",
    status_code=202,
    summary="Run one case again, as a new run",
)
def rerun_case(
    firm_id: CallingFirm, engine: EngineDep, gateway: GatewayDep, run_id: UUID, index: int
) -> RunSummary:
    return service.rerun_case(engine, gateway, firm_id, run_id, index)


@router.post("/evals/runs/{run_id}/cases/{index}/classify", summary="Triage one case result")
def classify_case(
    firm_id: CallingFirm, engine: EngineDep, run_id: UUID, index: int, body: TriageRequest
) -> RunDetail:
    changes = {name: getattr(body, name) for name in body.model_fields_set}
    return service.triage_result(engine, firm_id, run_id, index, changes)


@router.get("/evals/inbox", summary="The Failed Cases Inbox: every failing case result")
def get_inbox(
    firm_id: CallingFirm,
    engine: EngineDep,
    status: Literal["open", "resolved", "all"] = "open",
) -> list[InboxItem]:
    return service.inbox(engine, firm_id, status=status)
