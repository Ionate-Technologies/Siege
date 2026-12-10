"""Validation shared by the JSON workflows."""

from __future__ import annotations


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def fields(data: dict, *required: str) -> None:
    if data.keys() != set(required):
        names = ", ".join(required) or "no fields"
        raise ApiError(400, f"Expected {names}")


def label(data: dict, field: str) -> str:
    value = data[field]
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 120:
        raise ApiError(400, f"{field} must contain 1 to 120 characters")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ApiError(400, f"{field} must be valid Unicode") from None
    return value.strip()


def quantity(data: dict, field: str, *, minimum: int) -> int:
    value = data[field]
    if type(value) is not int or not minimum <= value <= 1_000_000:
        raise ApiError(400, f"{field} must be an integer from {minimum} to 1000000")
    return value
