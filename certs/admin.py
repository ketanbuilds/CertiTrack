from django.contrib import admin
from .models import Organization, Membership, Event, Certificate


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ('name', 'created_by', 'created_at')
    search_fields = ('name', 'created_by__username')
    readonly_fields = ('created_at',)


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ('user', 'organization', 'role', 'joined_at')
    list_filter = ('role', 'joined_at')
    search_fields = ('user__username', 'organization__name')
    readonly_fields = ('joined_at',)


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ('name', 'organization', 'event_date', 'signatory_name', 'created_at')
    list_filter = ('event_date', 'organization')
    search_fields = ('name', 'organization__name', 'signatory_name')
    readonly_fields = ('created_at',)


@admin.register(Certificate)
class CertificateAdmin(admin.ModelAdmin):
    list_display = ('code', 'recipient_name', 'certificate_type', 'event', 'status', 'issued_at')
    list_filter = ('status', 'certificate_type', 'issued_at')
    search_fields = ('code', 'recipient_name', 'identifier', 'event__name')
    readonly_fields = ('code', 'issued_at', 'revoked_at')
