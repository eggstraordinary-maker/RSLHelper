"""Short-lived tickets for the isolated, single-worker recognition demo."""

from dataclasses import dataclass
from hashlib import sha256
import hmac
import secrets
from time import monotonic

TICKET_TTL_SECONDS = 60
MAX_PENDING_TICKETS = 64


@dataclass(frozen=True)
class PendingTicket:
    subject: str
    expires_at: float


class DemoTicketCapacityError(Exception):
    pass


class DemoTickets:
    # Used only by async route handlers in one API worker. No await during mutation.
    def __init__(self) -> None:
        self.pending: dict[bytes, PendingTicket] = {}

    def issue(self, public_id: str, key: str) -> str:
        now = monotonic()
        subject = hmac.new(key.encode(), public_id.encode(), sha256).hexdigest()
        self.pending = {
            digest: ticket for digest, ticket in self.pending.items()
            if ticket.expires_at > now and ticket.subject != subject
        }
        if len(self.pending) >= MAX_PENDING_TICKETS:
            raise DemoTicketCapacityError
        ticket = secrets.token_urlsafe(32)
        self.pending[sha256(ticket.encode()).digest()] = PendingTicket(
            subject, now + TICKET_TTL_SECONDS,
        )
        return ticket

    def redeem(self, value: str) -> str | None:
        ticket = self.pending.pop(sha256(value.encode()).digest(), None)
        if ticket is None or ticket.expires_at <= monotonic():
            return None
        return ticket.subject
