"""Hearing routes. Fixed paths only; the date and committee are checked against the schedule."""

import re

from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from backend.app.hearing_service import HearingService
from backend.app.routes import RESULT_ID
from backend.app.service import ApiError

DOCUMENT_ID = re.compile(r"[0-9]{1,12}\Z")
MAX_KINDS_PER_BILL = 8


class ScheduleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: str = Field(max_length=10)


class CollectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: str = Field(max_length=10)
    block_index: int = Field(strict=True, ge=0, le=500)
    committee: str = Field(min_length=1, max_length=200)


class HearingPacketBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected: dict[str, list[str]] = Field(max_length=25)
    acknowledge_partial: bool = False


def build_hearing_router(service: HearingService) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.post("/hearings/schedule")
    async def schedule(body: ScheduleBody):
        return await service.schedule(body.day)

    @router.post("/hearings/collect")
    async def collect(body: CollectBody):
        return await service.collect(body.day, body.block_index, body.committee)

    @router.post("/hearing-results/{result_id}/packet")
    async def packet(result_id: str, body: HearingPacketBody):
        if not RESULT_ID.fullmatch(result_id):
            raise ApiError(404, "result_not_found", "Unknown result. Collect the hearing again.")
        for doc_id, kinds in body.selected.items():
            if not DOCUMENT_ID.fullmatch(doc_id) or len(kinds) > MAX_KINDS_PER_BILL:
                raise ApiError(
                    422, "invalid_request", "The selection was not in the expected form."
                )
        filename, data, pages, bills = await service.build(
            result_id, body.selected, body.acknowledge_partial
        )
        return Response(
            data,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "X-Packet-Bills": str(bills),
                "X-Packet-Pages": str(pages),
                "X-Packet-Filename": filename,
            },
        )

    return router
