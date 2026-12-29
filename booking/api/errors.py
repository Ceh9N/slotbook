"""Every API error has the same shape: {"code", "detail", "field"?}."""

from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler

from booking.errors import DomainError

CODES = {
    exceptions.NotAuthenticated: 'not_authenticated',
    exceptions.AuthenticationFailed: 'not_authenticated',
    exceptions.PermissionDenied: 'not_allowed',
    exceptions.NotFound: 'not_found',
    exceptions.MethodNotAllowed: 'method_not_allowed',
    exceptions.ParseError: 'invalid_json',
    exceptions.UnsupportedMediaType: 'unsupported_media_type',
    exceptions.Throttled: 'throttled',
}


def first_error(detail, prefix=''):
    """The first (field, message) in a serializer's nested error detail."""
    if isinstance(detail, dict):
        for key, value in detail.items():
            name = key if key != 'non_field_errors' else ''
            return first_error(value, f'{prefix}.{name}' if prefix and name else prefix or name)
    if isinstance(detail, list) and detail:
        return first_error(detail[0], prefix)
    return prefix or None, str(detail)


def handle(exc, context):
    if isinstance(exc, DomainError):
        body = {'code': exc.code, 'detail': exc.detail}
        if exc.field:
            body['field'] = exc.field
        return Response(body, status=exc.status)

    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    response = exception_handler(exc, context)
    if response is None:
        return None

    if isinstance(exc, exceptions.ValidationError):
        field, message = first_error(exc.detail)
        body = {'code': 'invalid_input', 'detail': message}
        if field:
            body['field'] = field
        response.status_code = status.HTTP_400_BAD_REQUEST
    else:
        body = {'code': CODES.get(type(exc), 'error'), 'detail': str(exc.detail)}
    response.data = body
    return response
