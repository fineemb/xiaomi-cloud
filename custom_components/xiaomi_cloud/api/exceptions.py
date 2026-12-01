"""Controlled errors never contain response bodies or credentials."""


class XiaomiCloudError(Exception):
    """Base communication or business error."""

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


class AuthenticationError(XiaomiCloudError):
    """Explicit authentication rejection."""


class NetworkError(XiaomiCloudError):
    """Transport failure or ambiguous timeout."""


class ResponseError(XiaomiCloudError, ValueError):
    """Malformed response or failed business envelope."""


class SharedMemberError(ResponseError):
    """Shared member failure, including explicit withdrawal code 86042."""
