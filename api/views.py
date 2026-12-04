from django.conf import settings
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.throttling import AnonRateThrottle
from rest_framework.pagination import PageNumberPagination

from certs.models import Certificate
from certs.utils import (
    get_event_or_404,
    get_membership_or_404,
    issue_certificates,
    clean_spaces,
    CODE_REGEX,
)
from .serializers import (
    CertificateSerializer,
    CertificateBatchInputSerializer,
    VerifyCertificateSerializer,
)

# Token obtain view with anonymous throttle applied
api_token_view = ObtainAuthToken.as_view(throttle_classes=[AnonRateThrottle])


@api_view(['GET', 'POST'])
def event_certificates_api_view(request, event_id):
    """GET: paginated certificates for event with status & q filters.
    POST: batch issue up to 20 certificates (all-or-nothing).
    """
    event = get_event_or_404(request.user, event_id)

    if request.method == 'GET':
        qs = event.certificates.all()
        q = request.GET.get('q', '').strip()
        status_param = request.GET.get('status', '').strip().lower()

        if q:
            qs = qs.filter(
                Q(recipient_name__icontains=q) |
                Q(code__icontains=q) |
                Q(identifier__icontains=q)
            )

        if status_param == 'active':
            qs = qs.filter(status='ACTIVE')
        elif status_param == 'revoked':
            qs = qs.filter(status='REVOKED')

        qs = qs.order_by('-issued_at')

        paginator = PageNumberPagination()
        paginator.page_size = settings.PAGE_SIZE
        page = paginator.paginate_queryset(qs, request)
        serializer = CertificateSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    elif request.method == 'POST':
        serializer = CertificateBatchInputSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"errors": [{"row": 0, "error": "Invalid request payload structure."}]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        items = serializer.validated_data['certificates']
        if len(items) > settings.MAX_API_ITEMS:
            return Response(
                {"errors": [{"row": 0, "error": f"Maximum of {settings.MAX_API_ITEMS} items allowed per API call."}]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(items) == 0:
            return Response(
                {"errors": [{"row": 0, "error": "Certificates list cannot be empty."}]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        rows = [(it['name'], it['type'], it.get('identifier', '')) for it in items]
        created, errors = issue_certificates(event, rows, request.user)

        if errors:
            return Response({"errors": errors}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {"created": CertificateSerializer(created, many=True).data},
            status=status.HTTP_201_CREATED,
        )


@api_view(['POST'])
def revoke_certificate_api_view(request, code):
    """Revoke a certificate by code. Owner only (Member -> 403). Already revoked -> 400."""
    norm_code = clean_spaces(code).upper()
    try:
        cert = Certificate.objects.select_related('event__organization').get(code=norm_code)
    except Certificate.DoesNotExist:
        raise Http404("Certificate not found.")

    membership = get_membership_or_404(request.user, cert.event.organization)
    if membership.role != 'OWNER':
        return Response(
            {"detail": "Only organization owners can revoke certificates."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if cert.status == 'REVOKED':
        return Response(
            {"detail": "Certificate is already revoked."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    reason = ""
    if isinstance(request.data, dict):
        reason = request.data.get('reason', '') or ""
    reason = clean_spaces(str(reason))[:255]

    cert.status = 'REVOKED'
    cert.revoked_by = request.user
    cert.revoked_at = timezone.now()
    cert.revoke_reason = reason
    cert.dup_key = None  # Free slot for corrected certificate
    cert.save()

    return Response({"detail": f"Certificate {cert.code} has been revoked successfully."})


@api_view(['GET'])
@permission_classes([AllowAny])
def verify_certificate_api_view(request, code):
    """Public certificate verification endpoint. No token required.
    Unknown or malformed code -> 404.
    """
    norm_code = clean_spaces(code).upper()
    if not CODE_REGEX.match(norm_code):
        return Response({"detail": "Certificate not found."}, status=status.HTTP_404_NOT_FOUND)

    try:
        cert = Certificate.objects.select_related('event__organization').get(code=norm_code)
    except Certificate.DoesNotExist:
        return Response({"detail": "Certificate not found."}, status=status.HTTP_404_NOT_FOUND)

    serializer = VerifyCertificateSerializer(cert)
    return Response(serializer.data)
