"""Background job polling and cancellation."""

from asyncio import to_thread
from typing import cast

from fastapi import APIRouter, Request

from quant_engine.api.errors import ApiError, StrictJSONResponse
from quant_engine.api.response_schemas import API_ERROR_RESPONSES, JobResponse

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


@router.get(
    "/{job_id}",
    operation_id="getJob",
    response_model=JobResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_job(job_id: str, request: Request) -> dict[str, object]:
    job = cast(
        dict[str, object] | None,
        await to_thread(request.app.state.context.jobs.get, job_id),
    )
    if job is None:
        raise ApiError(404, "RESOURCE_NOT_FOUND", f"Job not found: {job_id}")
    return job


@router.post(
    "/{job_id}/cancel",
    operation_id="cancelJob",
    response_model=JobResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def cancel_job(job_id: str, request: Request) -> dict[str, object]:
    job = cast(
        dict[str, object] | None,
        await to_thread(request.app.state.context.jobs.cancel, job_id),
    )
    if job is None:
        raise ApiError(404, "RESOURCE_NOT_FOUND", f"Job not found: {job_id}")
    return job
