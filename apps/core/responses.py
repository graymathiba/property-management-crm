"""Standardized API response envelope.

Every endpoint responds with ``{ success, data, error }`` per the API contract.
"""
from typing import Any, Optional

from rest_framework.response import Response


class ApiResponse(Response):
    def __init__(
        self,
        data: Optional[Any] = None,
        success: bool = True,
        error: Optional[Any] = None,
        status: Optional[int] = None,
        **kwargs: Any,
    ) -> None:
        payload = {
            "success": success,
            "data": data if success else None,
            "error": None if success else error,
        }
        if status is None:
            status = 200 if success else 400
        super().__init__(payload, status=status, **kwargs)


def ok(data: Any = None, status: int = 200) -> ApiResponse:
    return ApiResponse(data=data, status=status)


def created(data: Any = None) -> ApiResponse:
    return ApiResponse(data=data, status=201)


def fail(error: Any, status: int = 400) -> ApiResponse:
    return ApiResponse(success=False, error=error, status=status)
