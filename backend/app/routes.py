"""HTTP routes. Only fixed paths exist; no endpoint accepts an arbitrary URL or file path."""

import re

from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.app.service import ApiError, PacketService
from backend.app.services.fetcher import PacketRetrieval

RESULT_ID = re.compile(r"[A-Za-z0-9_-]{20,64}\Z")


class InspectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str | None = Field(default=None, max_length=2048)
    bill: str | None = Field(default=None, max_length=32)


class PacketBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected: list[str] = Field(max_length=8)
    acknowledge_partial: bool = False


def error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def build_router(service: PacketService) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.post("/inspect")
    async def inspect(body: InspectBody):
        if (body.url is None) == (body.bill is None):
            raise ApiError(422, "invalid_request", "Send either a bill number or a bill-page URL.")
        if body.bill is not None:
            return await service.inspect_bill_number(body.bill)
        return await service.inspect(body.url)

    @router.post("/results/{result_id}/packet")
    async def packet(result_id: str, body: PacketBody):
        if not RESULT_ID.fullmatch(result_id):
            raise ApiError(404, "result_not_found", "Unknown result. Check the bill again.")
        stored = service.store.get(result_id)
        if stored is not None and not isinstance(stored.retrieval, PacketRetrieval):
            raise ApiError(404, "result_not_found", "Unknown result. Check the bill again.")
        filename, data, kinds, pages = await service.build(
            result_id, body.selected, body.acknowledge_partial
        )
        return Response(
            data,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "X-Packet-Contents": ",".join(kinds),
                "X-Packet-Pages": str(pages),
                "X-Packet-Filename": filename,
            },
        )

    @router.delete("/results/{result_id}")
    async def discard(result_id: str):
        if RESULT_ID.fullmatch(result_id):
            service.store.discard(result_id)
        return Response(status_code=204)

    return router


def register_error_handlers(app) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError):
        return error_response(exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        return error_response(422, "invalid_request", "The request was not in the expected form.")

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        return error_response(exc.status_code, "http_error", "Request could not be handled.")
