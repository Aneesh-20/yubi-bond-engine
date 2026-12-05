"""Stable deterministic error hierarchy and error serialization."""

from __future__ import annotations

from enum import Enum
from typing import Any


class ErrorCode(str, Enum):
    """Canonical error codes emitted by the bond pricing engine."""

    VALIDATION_ERROR = "VALIDATION_ERROR"
    SCHEDULE_ERROR = "SCHEDULE_ERROR"
    CALENDAR_ERROR = "CALENDAR_ERROR"
    MARKET_DATA_ERROR = "MARKET_DATA_ERROR"
    CONVERGENCE_ERROR = "CONVERGENCE_ERROR"
    ELASTICITY_INPUT_ERROR = "ELASTICITY_INPUT_ERROR"
    PRICING_ERROR = "PRICING_ERROR"


class BondEngineError(Exception):
    """Base exception for all deterministic engine failures."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        field: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        """Serialize error deterministically for JSON responses."""
        payload: dict[str, Any] = {
            "code": self.code.value,
            "message": self.message,
        }
        if self.field is not None:
            payload["field"] = self.field
        if self.details:
            payload["details"] = {k: self.details[k] for k in sorted(self.details)}
        return payload


class ValidationError(BondEngineError):
    def __init__(
        self, message: str, field: str | None = None, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(ErrorCode.VALIDATION_ERROR, message, field=field, details=details)


class ScheduleError(BondEngineError):
    def __init__(
        self, message: str, field: str | None = None, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(ErrorCode.SCHEDULE_ERROR, message, field=field, details=details)


class CalendarError(BondEngineError):
    def __init__(
        self, message: str, field: str | None = None, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(ErrorCode.CALENDAR_ERROR, message, field=field, details=details)


class MarketDataError(BondEngineError):
    def __init__(
        self, message: str, field: str | None = None, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(ErrorCode.MARKET_DATA_ERROR, message, field=field, details=details)


class ConvergenceError(BondEngineError):
    def __init__(
        self, message: str, field: str | None = None, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(ErrorCode.CONVERGENCE_ERROR, message, field=field, details=details)


class ElasticityInputError(BondEngineError):
    def __init__(
        self, message: str, field: str | None = None, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(ErrorCode.ELASTICITY_INPUT_ERROR, message, field=field, details=details)


class PricingError(BondEngineError):
    def __init__(
        self, message: str, field: str | None = None, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(ErrorCode.PRICING_ERROR, message, field=field, details=details)
