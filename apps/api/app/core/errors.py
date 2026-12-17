"""Domain exceptions and FastAPI exception handlers."""


class DomainError(Exception):
    """Base class for expected business errors."""


class InvalidTransition(DomainError):
    """Raised by services.lead_status.transition for a transition not in §6.1."""
