"""Errors from business rules. Each has a stable code that clients can rely on."""


class DomainError(Exception):
    """The request breaks a rule: HTTP 400."""

    status = 400

    def __init__(self, code: str, detail: str, field: str | None = None):
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.field = field


class ConflictError(DomainError):
    """The request is fine but the current state does not allow it: HTTP 409."""

    status = 409


class NotAllowed(DomainError):
    """The user's role does not allow this: HTTP 403."""

    status = 403
