from offer_api.domain.enums import OfferStatus, TicketStatus

_ALLOWED_TRANSITIONS: dict[OfferStatus, frozenset[OfferStatus]] = {
    OfferStatus.DRAFT: frozenset({OfferStatus.SUBMITTED}),
    OfferStatus.SUBMITTED: frozenset(
        {
            OfferStatus.CHANGES_REQUESTED,
            OfferStatus.REJECTED,
            OfferStatus.APPROVED,
        }
    ),
    OfferStatus.CHANGES_REQUESTED: frozenset({OfferStatus.SUBMITTED}),
    OfferStatus.REJECTED: frozenset(),
    OfferStatus.APPROVED: frozenset(),
}


def can_transition(current: OfferStatus, target: OfferStatus) -> bool:
    return target in _ALLOWED_TRANSITIONS[current]


_ALLOWED_TICKET_TRANSITIONS: dict[TicketStatus, frozenset[TicketStatus]] = {
    TicketStatus.DRAFT: frozenset({TicketStatus.READY, TicketStatus.CANCELLED}),
    TicketStatus.READY: frozenset({TicketStatus.ASSIGNED, TicketStatus.CANCELLED}),
    TicketStatus.ASSIGNED: frozenset({TicketStatus.IN_PROGRESS, TicketStatus.READY, TicketStatus.CANCELLED}),
    TicketStatus.IN_PROGRESS: frozenset(
        {TicketStatus.BLOCKED, TicketStatus.IN_REVIEW, TicketStatus.COMPLETED, TicketStatus.CANCELLED}
    ),
    TicketStatus.BLOCKED: frozenset({TicketStatus.IN_PROGRESS, TicketStatus.CANCELLED}),
    TicketStatus.IN_REVIEW: frozenset(
        {TicketStatus.IN_PROGRESS, TicketStatus.COMPLETED, TicketStatus.CANCELLED}
    ),
    TicketStatus.COMPLETED: frozenset({TicketStatus.CLOSED, TicketStatus.IN_PROGRESS}),
    TicketStatus.CLOSED: frozenset({TicketStatus.IN_PROGRESS}),
    TicketStatus.CANCELLED: frozenset({TicketStatus.READY}),
}


def can_transition_ticket(current: TicketStatus, target: TicketStatus) -> bool:
    return target in _ALLOWED_TICKET_TRANSITIONS[current]
