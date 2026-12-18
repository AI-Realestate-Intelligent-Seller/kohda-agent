"""The one error type routes answer with: {"error": {code, message, details}} and an HTTP status."""

from __future__ import annotations

from typing import Any


class KohdaError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details
