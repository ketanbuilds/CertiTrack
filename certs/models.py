from django.db import models
from django.contrib.auth.models import User


class Organization(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='orgs_created')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Membership(models.Model):
    ROLE_CHOICES = (
        ('OWNER', 'Owner'),
        ('MEMBER', 'Member'),
    )

    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name='memberships')
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='memberships')
    role = models.CharField(max_length=10, choices=ROLE_CHOICES)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'organization'], name='unique_user_organization')
        ]

    def __str__(self):
        return f"{self.user.username} ({self.role}) in {self.organization.name}"


class Event(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name='events')
    name = models.CharField(max_length=100)
    event_date = models.DateField()
    signatory_name = models.CharField(max_length=100, blank=True)
    signatory_title = models.CharField(max_length=100, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='events_created')
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def is_locked(self):
        """Locked once any certificate (active or revoked) exists."""
        return self.certificates.exists()

    def __str__(self):
        return f"{self.name} ({self.organization.name})"


class Certificate(models.Model):
    CERTIFICATE_TYPE_CHOICES = (
        ('PARTICIPANT', 'Participant'),
        ('WINNER', 'Winner'),
        ('RUNNER_UP', 'Runner-up'),
        ('VOLUNTEER', 'Volunteer'),
        ('SPEAKER', 'Speaker'),
        ('MEMBER', 'Member'),
    )

    STATUS_CHOICES = (
        ('ACTIVE', 'Active'),
        ('REVOKED', 'Revoked'),
    )

    event = models.ForeignKey(Event, on_delete=models.PROTECT, related_name='certificates')
    recipient_name = models.CharField(max_length=100)
    certificate_type = models.CharField(max_length=20, choices=CERTIFICATE_TYPE_CHOICES)
    identifier = models.CharField(max_length=50, blank=True)
    code = models.CharField(max_length=13, unique=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='ACTIVE')
    issued_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='certificates_issued')
    issued_at = models.DateTimeField(auto_now_add=True)
    revoked_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name='certificates_revoked')
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoke_reason = models.CharField(max_length=255, blank=True)
    dup_key = models.CharField(max_length=120, null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['event', 'certificate_type', 'dup_key'], name='unique_event_cert_type_dup_key')
        ]

    def __str__(self):
        return f"{self.code} - {self.recipient_name} ({self.certificate_type})"
