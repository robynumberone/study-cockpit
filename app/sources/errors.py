import httpx


class SourceError(Exception):
    """A source delivered something unexpected. The message is safe to show and to log."""


def describe(exc: Exception) -> str:
    """Short reason without addresses, because httpx messages contain the secret calendar URL."""
    if isinstance(exc, SourceError):
        return str(exc)
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    return type(exc).__name__
