from secrets import compare_digest
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, Field

from app.config import settings
from app.dependencies import get_current_active_user
from app.schemas import UserResponse
from app.services.recognition import ProviderStatus, UnavailableRecognitionProvider
from app.services.recognition_demo import (
    DemoTicketCapacityError, DemoTickets, TICKET_TTL_SECONDS,
)

router = APIRouter(prefix="/recognition", tags=["recognition"])
provider = UnavailableRecognitionProvider(
    configured=bool(settings.recognition_endpoint_url)
)
demo_tickets = DemoTickets()


class DemoTicketRequest(BaseModel):
    ticket: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


class DemoTicketResponse(DemoTicketRequest):
    expires_in: int
    protocol_version: Literal["demo-1"]


async def require_demo_key() -> str:
    key = settings.recognition_demo_key.get_secret_value()
    if not settings.recognition_demo_enabled or len(key) < 32:
        raise HTTPException(404, "Recognition demo unavailable")
    return key


@router.get("/status", response_model=ProviderStatus)
async def recognition_status():
    return await provider.health()


@router.post("/demo/tickets", response_model=DemoTicketResponse,
             summary="Issue a one-use ticket for the enabled local recognition demo")
async def issue_demo_ticket(
    response: Response,
    key: Annotated[str, Depends(require_demo_key)],
    user: Annotated[UserResponse, Depends(get_current_active_user)],
):
    try:
        ticket = demo_tickets.issue(user.public_id, key)
    except DemoTicketCapacityError:
        raise HTTPException(429, "Recognition demo ticket capacity reached") from None
    response.headers["Cache-Control"] = "no-store"
    return DemoTicketResponse(
        ticket=ticket, expires_in=TICKET_TTL_SECONDS, protocol_version="demo-1",
    )


@router.post("/demo/redeem", include_in_schema=False)
async def redeem_demo_ticket(
    body: DemoTicketRequest,
    response: Response,
    key: Annotated[str, Depends(require_demo_key)],
    x_recognition_demo_key: Annotated[str, Header()] = "",
):
    if not compare_digest(x_recognition_demo_key.encode(), key.encode()):
        raise HTTPException(403, "Recognition demo service authentication required")
    subject = demo_tickets.redeem(body.ticket)
    if not subject:
        raise HTTPException(401, "Invalid or expired recognition demo ticket")
    response.headers["Cache-Control"] = "no-store"
    return {"subject": subject}
