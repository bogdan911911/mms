from typing import Optional


class AnyMessageError(Exception):
    """Base error for AnyMessage client."""


class InvalidTokenError(AnyMessageError):
    pass


class SiteError(AnyMessageError):
    pass


class DomainError(AnyMessageError):
    pass


class NoEmailsAvailableError(AnyMessageError):
    pass


class NoBalanceError(AnyMessageError):
    pass


class EmailBannedError(AnyMessageError):
    pass


class NoActivationError(AnyMessageError):
    pass


class ActivationCanceledError(AnyMessageError):
    pass


class ActivationAlreadyCanceledError(AnyMessageError):
    pass


class HTTPStatusError(AnyMessageError):
    def __init__(self, status_code: int, message: Optional[str] = None):
        self.status_code = status_code
        super().__init__(message or f"HTTP error: {status_code}")


class MessageWaitTimeoutError(AnyMessageError):
    pass


class UnexpectedAPIResponseError(AnyMessageError):
    pass
