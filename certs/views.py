import io
import csv
import zipfile
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, HttpResponseForbidden, Http404
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone

from .models import Organization, Membership, Event, Certificate
from .forms import (
    OrganizationForm,
    MemberAddForm,
    EventForm,
    ManualIssueForm,
    CSVUploadForm,
    VerifyForm,
)
from .utils import (
    get_membership_or_404,
    get_event_or_404,
    check_rows,
    issue_certificates,
    make_certificate_pdf,
    clean_spaces,
    CODE_REGEX,
)


def home_view(request):
    """Landing page: public visitors see features/verify box; logged-in redirected to /orgs/."""
    if request.user.is_authenticated:
        return redirect('org_list')
    return render(request, 'home.html')


def custom_404_view(request, exception=None):
    """Custom 404 error handler returning friendly template."""
    return render(request, '404.html', status=404)


@login_required
def org_list_view(request):
    """Display organizations that the current user belongs to (as Owner or Member)."""
    memberships = (
        Membership.objects.filter(user=request.user)
        .select_related('organization')
        .order_by('-joined_at')
    )
    # Collect summary counts for each organization
    org_data = []
    for m in memberships:
        org = m.organization
        ev_count = org.events.count()
        cert_count = Certificate.objects.filter(event__organization=org, status='ACTIVE').count()
        org_data.append({
            'membership': m,
            'org': org,
            'event_count': ev_count,
            'cert_count': cert_count,
        })

    owned_count = memberships.filter(role='OWNER').count()
    can_create_org = owned_count < settings.MAX_ORGS_PER_USER

    return render(request, 'certs/org_list.html', {
        'org_data': org_data,
        'can_create_org': can_create_org,
        'max_orgs': settings.MAX_ORGS_PER_USER,
    })


@login_required
def org_create_view(request):
    """Create a new organization. Auto-creates creator's OWNER membership."""
    owned_count = Membership.objects.filter(user=request.user, role='OWNER').count()
    if owned_count >= settings.MAX_ORGS_PER_USER:
        messages.error(request, f"You have reached the maximum of {settings.MAX_ORGS_PER_USER} owned organizations.")
        return redirect('org_list')

    if request.method == 'POST':
        form = OrganizationForm(request.POST, user=request.user)
        if form.is_valid():
            with transaction.atomic():
                org = form.save(commit=False)
                org.created_by = request.user
                org.save()
                Membership.objects.create(
                    user=request.user,
                    organization=org,
                    role='OWNER',
                )
            messages.success(request, f"Organization '{org.name}' created successfully.")
            return redirect('org_detail', org_id=org.id)
    else:
        form = OrganizationForm(user=request.user)

    return render(request, 'certs/org_form.html', {'form': form})


@login_required
def org_detail_view(request, org_id):
    """Organization dashboard showing events, members, and certificate counts."""
    org = get_object_or_404(Organization, pk=org_id)
    current_membership = get_membership_or_404(request.user, org)

    events = org.events.all().order_by('-event_date')
    memberships = org.memberships.select_related('user').order_by('role', 'joined_at')

    total_events = events.count()
    active_certs = Certificate.objects.filter(event__organization=org, status='ACTIVE').count()
    revoked_certs = Certificate.objects.filter(event__organization=org, status='REVOKED').count()

    is_owner = current_membership.role == 'OWNER'
    can_add_member = is_owner and memberships.filter(role='MEMBER').count() < settings.MAX_MEMBERS_PER_ORG
    can_create_event = total_events < settings.MAX_EVENTS_PER_ORG

    return render(request, 'certs/org_detail.html', {
        'org': org,
        'current_membership': current_membership,
        'is_owner': is_owner,
        'events': events,
        'memberships': memberships,
        'total_events': total_events,
        'active_certs': active_certs,
        'revoked_certs': revoked_certs,
        'can_add_member': can_add_member,
        'can_create_event': can_create_event,
        'max_members': settings.MAX_MEMBERS_PER_ORG,
        'max_events': settings.MAX_EVENTS_PER_ORG,
    })


@login_required
def org_delete_view(request, org_id):
    """Delete an organization: Owner only, and only if no certificates exist across its events."""
    if request.method != 'POST':
        return redirect('org_detail', org_id=org_id)

    org = get_object_or_404(Organization, pk=org_id)
    membership = get_membership_or_404(request.user, org)

    if membership.role != 'OWNER':
        return HttpResponseForbidden("Only organization owners can delete organizations.")

    if Certificate.objects.filter(event__organization=org).exists():
        messages.error(request, "Cannot delete organization because certificates have been issued.")
        return redirect('org_detail', org_id=org.id)

    org_name = org.name
    with transaction.atomic():
        org.events.all().delete()
        org.delete()
    messages.success(request, f"Organization '{org_name}' has been deleted.")
    return redirect('org_list')


@login_required
def member_add_view(request, org_id):
    """Owner adds an existing active user as a MEMBER to the organization."""
    org = get_object_or_404(Organization, pk=org_id)
    membership = get_membership_or_404(request.user, org)
    if membership.role != 'OWNER':
        return HttpResponseForbidden("Only the organization owner can add members.")

    if request.method == 'POST':
        form = MemberAddForm(request.POST, organization=org)
        if form.is_valid():
            uname = form.cleaned_data['username']
            user_to_add = User.objects.get(username=uname)
            Membership.objects.create(
                user=user_to_add,
                organization=org,
                role='MEMBER',
            )
            messages.success(request, f"User '{uname}' added as a member.")
            return redirect('org_detail', org_id=org.id)
    else:
        form = MemberAddForm(organization=org)

    return render(request, 'certs/member_form.html', {'form': form, 'org': org})


@login_required
def member_remove_view(request, org_id, membership_id):
    """Owner removes a MEMBER from the organization. Owner cannot be removed."""
    if request.method != 'POST':
        return redirect('org_detail', org_id=org_id)

    org = get_object_or_404(Organization, pk=org_id)
    membership = get_membership_or_404(request.user, org)
    if membership.role != 'OWNER':
        return HttpResponseForbidden("Only the organization owner can remove members.")

    target_membership = get_object_or_404(Membership, pk=membership_id, organization=org)
    if target_membership.role == 'OWNER':
        messages.error(request, "The organization Owner cannot be removed.")
        return redirect('org_detail', org_id=org.id)

    target_user_name = target_membership.user.username
    target_membership.delete()
    messages.success(request, f"Member '{target_user_name}' has been removed.")
    return redirect('org_detail', org_id=org.id)


@login_required
def event_create_view(request, org_id):
    """Create a new event under the specified organization."""
    org = get_object_or_404(Organization, pk=org_id)
    get_membership_or_404(request.user, org)

    if org.events.count() >= settings.MAX_EVENTS_PER_ORG:
        messages.error(request, f"Organization has reached the limit of {settings.MAX_EVENTS_PER_ORG} events.")
        return redirect('org_detail', org_id=org.id)

    if request.method == 'POST':
        form = EventForm(request.POST, organization=org)
        if form.is_valid():
            ev = form.save(commit=False)
            ev.organization = org
            ev.created_by = request.user
            ev.save()
            messages.success(request, f"Event '{ev.name}' created successfully.")
            return redirect('event_detail', event_id=ev.id)
    else:
        form = EventForm(organization=org)

    return render(request, 'certs/event_form.html', {'form': form, 'org': org, 'is_edit': False})


@login_required
def event_edit_view(request, event_id):
    """Edit an event if not locked. If certificates exist, event is locked and POST is refused."""
    event = get_event_or_404(request.user, event_id)
    is_locked = event.is_locked

    if is_locked:
        if request.method == 'POST':
            messages.error(request, "Event is locked because certificates have been issued. Edits are not allowed.")
            return redirect('event_detail', event_id=event.id)
        form = EventForm(instance=event)
    else:
        if request.method == 'POST':
            form = EventForm(request.POST, instance=event, organization=event.organization)
            if form.is_valid():
                form.save()
                messages.success(request, "Event details updated successfully.")
                return redirect('event_detail', event_id=event.id)
        else:
            form = EventForm(instance=event, organization=event.organization)

    return render(request, 'certs/event_form.html', {
        'form': form,
        'event': event,
        'org': event.organization,
        'is_edit': True,
        'is_locked': is_locked,
    })


@login_required
def event_duplicate_view(request, event_id):
    """Duplicate an event: copies name + ' (Copy)', date, and signatories. Copies no certs."""
    if request.method != 'POST':
        return redirect('event_detail', event_id=event_id)

    event = get_event_or_404(request.user, event_id)
    org = event.organization
    if org.events.count() >= settings.MAX_EVENTS_PER_ORG:
        messages.error(request, f"Cannot duplicate: organization has reached the limit of {settings.MAX_EVENTS_PER_ORG} events.")
        return redirect('event_detail', event_id=event.id)

    # Respect 100 char limit on name
    new_name = (event.name[:93] + " (Copy)")[:100]
    new_event = Event.objects.create(
        organization=org,
        name=new_name,
        event_date=event.event_date,
        signatory_name=event.signatory_name,
        signatory_title=event.signatory_title,
        created_by=request.user,
    )
    messages.success(request, f"Event duplicated as '{new_name}'. You may now edit details.")
    return redirect('event_edit', event_id=new_event.id)


@login_required
def event_delete_view(request, event_id):
    """Delete an event: Owner only, and only if no certificates exist."""
    # Events with any certificate (active or revoked) cannot be deleted so
    # issued certificate records, audit history, and public verification remain intact.
    if request.method != 'POST':
        return redirect('event_detail', event_id=event_id)

    event = get_event_or_404(request.user, event_id)
    membership = get_membership_or_404(request.user, event.organization)

    if membership.role != 'OWNER':
        return HttpResponseForbidden("Only organization owners can delete events.")

    if event.certificates.exists():
        messages.error(request, "Cannot delete event because certificates have been issued.")
        return redirect('event_detail', event_id=event.id)

    org_id = event.organization.id
    event_name = event.name
    event.delete()
    messages.success(request, f"Event '{event_name}' has been deleted.")
    return redirect('org_detail', org_id=org_id)


@login_required
def event_detail_view(request, event_id):
    """Event detail view with certificate list, search, filter, and pagination."""
    event = get_event_or_404(request.user, event_id)
    membership = get_membership_or_404(request.user, event.organization)
    is_owner = membership.role == 'OWNER'

    # Filter & Search logic
    qs = event.certificates.all()
    q = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', 'all').lower()

    if q:
        qs = qs.filter(
            Q(recipient_name__icontains=q) |
            Q(code__icontains=q) |
            Q(identifier__icontains=q)
        )

    if status_filter == 'active':
        qs = qs.filter(status='ACTIVE')
    elif status_filter == 'revoked':
        qs = qs.filter(status='REVOKED')

    qs = qs.order_by('-issued_at')

    paginator = Paginator(qs, settings.PAGE_SIZE)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    active_count = event.certificates.filter(status='ACTIVE').count()
    total_count = event.certificates.count()

    return render(request, 'certs/event_detail.html', {
        'event': event,
        'page_obj': page_obj,
        'is_owner': is_owner,
        'q': q,
        'status_filter': status_filter,
        'active_count': active_count,
        'total_count': total_count,
        'max_certs': settings.MAX_CERTS_PER_EVENT,
        'is_locked': event.is_locked,
    })


@login_required
def manual_issue_view(request, event_id):
    """Manually issue a single certificate."""
    event = get_event_or_404(request.user, event_id)

    if request.method == 'POST':
        form = ManualIssueForm(request.POST)
        if form.is_valid():
            row = [(
                form.cleaned_data['recipient_name'],
                form.cleaned_data['certificate_type'],
                form.cleaned_data.get('identifier', ''),
            )]
            created, errors = issue_certificates(event, row, request.user)
            if errors:
                for err in errors:
                    messages.error(request, err['error'])
            else:
                messages.success(request, f"Certificate {created[0].code} issued for {created[0].recipient_name}.")
                return redirect('event_detail', event_id=event.id)
    else:
        form = ManualIssueForm()

    return render(request, 'certs/issue_form.html', {'form': form, 'event': event})


@login_required
def csv_upload_view(request, event_id):
    """CSV upload view: accepts .csv <= 100 KB, decodes in memory (utf-8-sig),
    validates headers strictly, stores parsed rows in session['pending_csv'],
    and redirects to preview.
    """
    event = get_event_or_404(request.user, event_id)

    if request.method == 'POST':
        form = CSVUploadForm(request.POST, request.FILES)
        if form.is_valid():
            csv_file = form.cleaned_data['csv_file']
            try:
                # Use utf-8-sig to automatically strip Excel BOM if present
                content = csv_file.read().decode('utf-8-sig')
            except UnicodeDecodeError:
                form.add_error('csv_file', "File could not be decoded as text. Please ensure UTF-8 encoding.")
                return render(request, 'certs/csv_upload.html', {'form': form, 'event': event})

            # Parse in memory with Python's csv module; never write to disk
            csv_reader = csv.reader(io.StringIO(content))
            rows = list(csv_reader)

            if not rows:
                form.add_error('csv_file', "The uploaded CSV file is empty.")
                return render(request, 'certs/csv_upload.html', {'form': form, 'event': event})

            # Check header row (case-insensitive, fixed order)
            headers = [h.strip().lower() for h in rows[0]]
            if headers != ['name', 'type', 'identifier']:
                form.add_error(
                    'csv_file',
                    "Invalid header row. Header must be exactly: name,type,identifier"
                )
                return render(request, 'certs/csv_upload.html', {'form': form, 'event': event})

            data_rows = rows[1:]
            # Filter out completely empty lines
            filtered_rows = [r for r in data_rows if any(cell.strip() for cell in r)]

            if not filtered_rows:
                form.add_error('csv_file', "The uploaded CSV file contains no data rows.")
                return render(request, 'certs/csv_upload.html', {'form': form, 'event': event})

            if len(filtered_rows) > settings.MAX_CSV_ROWS:
                form.add_error(
                    'csv_file',
                    f"CSV file exceeds the limit of {settings.MAX_CSV_ROWS} rows (found {len(filtered_rows)} rows)."
                )
                return render(request, 'certs/csv_upload.html', {'form': form, 'event': event})

            # Format rows as (name, type, identifier)
            parsed_rows = []
            for r in filtered_rows:
                name = r[0] if len(r) > 0 else ""
                ctype = r[1] if len(r) > 1 else ""
                ident = r[2] if len(r) > 2 else ""
                parsed_rows.append([name, ctype, ident])

            # Store in session: one pending CSV per session, replaces any prior upload
            request.session["pending_csv"] = {
                "event_id": event.id,
                "rows": parsed_rows,
            }
            return redirect('event_upload_preview', event_id=event.id)
    else:
        form = CSVUploadForm()

    return render(request, 'certs/csv_upload.html', {'form': form, 'event': event})


@login_required
def csv_preview_view(request, event_id):
    """Preview parsed CSV rows with validation errors from check_rows.
    Nothing is saved. If any error exists, Confirm button is withheld.
    """
    event = get_event_or_404(request.user, event_id)
    pending = request.session.get("pending_csv")

    if not pending or pending.get("event_id") != event.id:
        messages.error(request, "No pending CSV upload found. Please upload a CSV file.")
        return redirect('event_upload', event_id=event.id)

    raw_rows = pending.get("rows", [])
    cleaned_rows, errors_list = check_rows(event, raw_rows)

    # Map errors by row index (1-based, 0 is batch error)
    errors_by_row = {}
    batch_error = None
    for err in errors_list:
        if err['row'] == 0:
            batch_error = err['error']
        else:
            errors_by_row[err['row']] = err['error']

    preview_rows = []
    for idx, r in enumerate(raw_rows, start=1):
        err = errors_by_row.get(idx)
        preview_rows.append({
            'row_num': idx,
            'name': r[0],
            'type': r[1],
            'identifier': r[2],
            'error': err,
            'is_valid': err is None,
        })

    has_errors = bool(errors_list)

    return render(request, 'certs/csv_preview.html', {
        'event': event,
        'preview_rows': preview_rows,
        'has_errors': has_errors,
        'batch_error': batch_error,
        'total_rows': len(raw_rows),
    })


@login_required
def csv_confirm_view(request, event_id):
    """Confirm CSV issue: POP 'pending_csv' from session FIRST to prevent double submission.
    Then call issue_certificates (all-or-nothing).
    """
    if request.method != 'POST':
        return redirect('event_detail', event_id=event_id)

    event = get_event_or_404(request.user, event_id)

    # Pop session first: prevents replay / double submission on refresh
    pending = request.session.pop("pending_csv", None)
    if not pending or pending.get("event_id") != event.id:
        messages.error(request, "Session expired or invalid pending CSV. Please upload again.")
        return redirect('event_detail', event_id=event.id)

    rows = pending.get("rows", [])
    created, errors = issue_certificates(event, rows, request.user)

    if errors:
        for err in errors:
            messages.error(request, f"Row {err['row']}: {err['error']}" if err['row'] > 0 else err['error'])
        return redirect('event_upload', event_id=event.id)

    messages.success(request, f"Successfully issued {len(created)} certificates.")
    return redirect('event_detail', event_id=event.id)


@login_required
def event_zip_view(request, event_id):
    """Download in-memory ZIP of active certificates only, named <code>.pdf."""
    event = get_event_or_404(request.user, event_id)
    active_certs = event.certificates.filter(status='ACTIVE')

    if not active_certs.exists():
        messages.error(request, "No active certificates available to download.")
        return redirect('event_detail', event_id=event.id)

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        for cert in active_certs:
            pdf_bytes = make_certificate_pdf(cert)
            zf.writestr(f"{cert.code}.pdf", pdf_bytes)

    zip_buffer.seek(0)
    response = HttpResponse(zip_buffer.getvalue(), content_type='application/zip')
    safe_name = "".join(c for c in event.name if c.isalnum() or c in (' ', '_', '-')).strip()
    response['Content-Disposition'] = f'attachment; filename="{safe_name}_certificates.zip"'
    return response


@login_required
def certificate_pdf_view(request, code):
    """Download single certificate PDF. Revoked certificates return 404."""
    cert = get_object_or_404(Certificate.objects.select_related('event__organization'), code=code)
    # Ensure user has access to certificate's organization
    get_membership_or_404(request.user, cert.event.organization)

    if cert.status == 'REVOKED':
        raise Http404("Certificate is revoked and its PDF cannot be downloaded.")

    pdf_bytes = make_certificate_pdf(cert)
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{cert.code}.pdf"'
    return response


@login_required
def certificate_revoke_view(request, code):
    """Revoke a certificate: Owner only. Sets status REVOKED and dup_key = NULL (frees slot)."""
    if request.method != 'POST':
        return redirect('org_list')

    cert = get_object_or_404(Certificate.objects.select_related('event__organization'), code=code)
    membership = get_membership_or_404(request.user, cert.event.organization)

    if membership.role != 'OWNER':
        return HttpResponseForbidden("Only organization owners can revoke certificates.")

    if cert.status == 'REVOKED':
        messages.warning(request, f"Certificate {cert.code} is already revoked.")
        return redirect('event_detail', event_id=cert.event.id)

    reason = request.POST.get('reason', '').strip()[:255]
    cert.status = 'REVOKED'
    cert.revoked_by = request.user
    cert.revoked_at = timezone.now()
    cert.revoke_reason = reason
    cert.dup_key = None  # Clear dup_key so NULL allows slot re-use for corrections
    cert.save()

    messages.success(request, f"Certificate {cert.code} for {cert.recipient_name} has been revoked.")
    return redirect('event_detail', event_id=cert.event.id)


def verify_form_view(request):
    """Public certificate verification form. Validates CT- format before redirecting."""
    if request.method == 'POST' or 'code' in request.GET:
        data = request.POST if request.method == 'POST' else request.GET
        form = VerifyForm(data)
        if form.is_valid():
            code = form.cleaned_data['code']
            return redirect('verify_detail', code=code)
    else:
        form = VerifyForm()

    return render(request, 'verify_form.html', {'form': form})


def verify_detail_view(request, code):
    """Public certificate verification result.
    Shows status VALID or REVOKED, event details, and organization identity disclaimer.
    Never shows identifier, revoke reason, database id, or issuer.
    """
    norm_code = clean_spaces(code).upper()
    if not CODE_REGEX.match(norm_code):
        return render(request, '404.html', status=404)

    try:
        cert = Certificate.objects.select_related('event__organization').get(code=norm_code)
    except Certificate.DoesNotExist:
        return render(request, '404.html', status=404)

    return render(request, 'verify.html', {'cert': cert})
