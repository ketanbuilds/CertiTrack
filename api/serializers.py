from rest_framework import serializers
from certs.models import Certificate
from certs.utils import verify_url


class CertificateSerializer(serializers.ModelSerializer):
    """Full certificate serializer for authenticated organization members."""
    verify_url = serializers.SerializerMethodField()

    class Meta:
        model = Certificate
        fields = [
            'code',
            'recipient_name',
            'certificate_type',
            'identifier',
            'status',
            'issued_at',
            'verify_url',
        ]

    def get_verify_url(self, obj):
        return verify_url(obj.code)


class CertificateItemInputSerializer(serializers.Serializer):
    """Input serializer for a single certificate in batch creation."""
    name = serializers.CharField(max_length=100)
    type = serializers.CharField(max_length=20)
    identifier = serializers.CharField(max_length=50, required=False, allow_blank=True, default='')


class CertificateBatchInputSerializer(serializers.Serializer):
    """Input serializer for batch certificate creation endpoint."""
    certificates = CertificateItemInputSerializer(many=True)


class VerifyCertificateSerializer(serializers.ModelSerializer):
    """Public certificate verification serializer: hides internal IDs, issuer, identifier, and reason."""
    event = serializers.CharField(source='event.name')
    organization = serializers.CharField(source='event.organization.name')
    event_date = serializers.DateField(source='event.event_date')

    class Meta:
        model = Certificate
        fields = [
            'status',
            'recipient_name',
            'certificate_type',
            'event',
            'organization',
            'event_date',
            'issued_at',
            'revoked_at',
        ]
