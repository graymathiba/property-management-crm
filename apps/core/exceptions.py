"""Domain-level exceptions and the DRF exception handler that maps them
into the standardized ``{ success, data, error }`` envelope.
"""
from typing import Any, Dict, List, Union

from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


class DomainError(APIException):
    """Base class for expected business-rule violations."""

    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "A business rule was violated."
    default_code = "domain_error"


class ResourceNotFound(DomainError):
    status_code = status.HTTP_404_NOT_FOUND
    default_detail = "The requested resource was not found."
    default_code = "not_found"


class PermissionDeniedError(DomainError):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "You do not have permission to perform this action."
    default_code = "permission_denied"


class ConflictError(DomainError):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "The request conflicts with the current state of the resource."
    default_code = "conflict"


class ValidationError(DomainError):
    default_detail = "Validation failed."
    default_code = "validation_error"


def _normalize(detail: Any) -> Union[str, List[Any], Dict[str, Any]]:
    """Recursively flatten DRF error detail structures into JSON-safe values."""
    if isinstance(detail, dict):
        return {key: _normalize(value) for key, value in detail.items()}
    if isinstance(detail, (list, tuple)):
        return [_normalize(item) for item in detail]
    return str(detail)


def envelope_exception_handler(exc: Exception, context: Dict[str, Any]) -> Response:
    response = drf_exception_handler(exc, context)

    if response is None:
        return Response(
            {"success": False, "data": None, "error": str(exc)},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    return Response(
        {"success": False, "data": None, "error": _normalize(response.data)},
        status=response.status_code,
        headers=getattr(response, "headers", None),
    )
