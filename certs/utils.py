import io
import re
import secrets
from django.conf import settings
from django.db import transaction, IntegrityError
from django.http import Http404
from reportlab.lib.pagesizes import landscape, A4
from reportlab.lib import colors
from reportlab.pdfgen import canvas
from reportlab.graphics.shapes import Drawing
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics import renderPDF

from .models import Membership, Event, Certificate

# Regex validators as specified in INPUT RULES
ORG_EVENT_SIG_REGEX = re.compile(r"^[A-Za-z0-9 .,\-'&():/;]+$")
RECIPIENT_NAME_REGEX = re.compile(r"^[A-Za-z][A-Za-z .'-]*$")
IDENTIFIER_REGEX = re.compile(r"^[A-Za-z0-9@._/\- ]+$")
CODE_REGEX = re.compile(r"^CT-[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{10}$")

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

VALID_CERT_TYPES = {
    'PARTICIPANT',
    'WINNER',
    'RUNNER_UP',
    'VOLUNTEER',
    'SPEAKER',
    'MEMBER',
}

TYPE_TITLES = {
    'PARTICIPANT': ("Certificate of Participation", "for participating in"),
    'WINNER': ("Certificate of Achievement (Winner)", "for securing First Place in"),
    'RUNNER_UP': ("Certificate of Achievement (Runner-up)", "for securing Runner-up position in"),
    'VOLUNTEER': ("Certificate of Appreciation", "in recognition of volunteering at"),
    'SPEAKER': ("Certificate of Appreciation", "in recognition of speaking at"),
    'MEMBER': ("Certificate of Membership", "for being a valued member of"),
}


def clean_spaces(val: str) -> str:
    """Trim whitespace and collapse multiple internal whitespaces to a single space."""
    if not val:
        return ""
    return " ".join(val.strip().split())


def validate_org_name_val(val: str) -> str:
    cleaned = clean_spaces(val)
    if not cleaned:
        raise ValueError("Organization name cannot be empty.")
    if len(cleaned) > 100:
        raise ValueError("Organization name cannot exceed 100 characters.")
    if not ORG_EVENT_SIG_REGEX.match(cleaned):
        raise ValueError("Organization name contains invalid characters.")
    return cleaned


def validate_event_name_val(val: str) -> str:
    cleaned = clean_spaces(val)
    if not cleaned:
        raise ValueError("Event name cannot be empty.")
    if len(cleaned) > 100:
        raise ValueError("Event name cannot exceed 100 characters.")
    if not ORG_EVENT_SIG_REGEX.match(cleaned):
        raise ValueError("Event name contains invalid characters.")
    return cleaned


def validate_signatory_val(val: str) -> str:
    cleaned = clean_spaces(val)
    if not cleaned:
        return ""
    if len(cleaned) > 100:
        raise ValueError("Signatory text cannot exceed 100 characters.")
    if not ORG_EVENT_SIG_REGEX.match(cleaned):
        raise ValueError("Signatory text contains invalid characters.")
    return cleaned


def validate_recipient_name_val(val: str) -> str:
    cleaned = clean_spaces(val)
    if not (2 <= len(cleaned) <= 100):
        raise ValueError("Recipient name must be between 2 and 100 characters.")
    if not RECIPIENT_NAME_REGEX.match(cleaned):
        raise ValueError("Recipient name must start with an English letter and contain only English letters, spaces, and . - '")
    return cleaned


def validate_identifier_val(val: str) -> str:
    cleaned = clean_spaces(val)
    if not cleaned:
        return ""
    if not (1 <= len(cleaned) <= 50):
        raise ValueError("Identifier must be between 1 and 50 characters.")
    if not IDENTIFIER_REGEX.match(cleaned):
        raise ValueError("Identifier contains invalid characters.")
    return cleaned


def make_key(name: str, identifier: str) -> str:
    """Duplicate protection key.
    dup_key = 'id:' + identifier (lowercased, trimmed) when an identifier is given,
    else 'name:' + recipient name (lowercased, whitespace collapsed).
    """
    id_clean = clean_spaces(identifier)
    if id_clean:
        return f"id:{id_clean.lower()}"
    name_clean = clean_spaces(name)
    return f"name:{name_clean.lower()}"


def generate_code() -> str:
    """Generate a unique 13-character code: 'CT-' + 10 characters from CODE_ALPHABET."""
    return "CT-" + "".join(secrets.choice(CODE_ALPHABET) for _ in range(10))


def verify_url(code: str) -> str:
    """Return the absolute verification URL for a given certificate code."""
    return f"{settings.SITE_URL}/verify/{code}"


def get_membership_or_404(user, org):
    """Ensure user is a member/owner of the organization, else raise Http404."""
    if not user.is_authenticated:
        raise Http404("Organization not found")
    try:
        return Membership.objects.get(user=user, organization=org)
    except Membership.DoesNotExist:
        raise Http404("Organization not found")


def get_event_or_404(user, event_id):
    """Get event and verify user belongs to event's organization, else raise Http404."""
    if not user.is_authenticated:
        raise Http404("Event not found")
    try:
        event = Event.objects.select_related('organization').get(pk=event_id)
    except (Event.DoesNotExist, ValueError):
        raise Http404("Event not found")
    get_membership_or_404(user, event.organization)
    return event


def check_rows(event, rows):
    """Check a list of (name, type, identifier) tuples for an event.
    Returns (cleaned_rows, errors_list).
    errors_list is a list of {'row': 1-based pos, 'error': text} (row 0 for batch error).
    Checks every INPUT RULE, valid type, duplicates inside the batch,
    duplicates of existing ACTIVE certificates, and that 100-per-event cap is respected.
    Saves nothing.
    """
    errors = []
    cleaned_rows = []

    # Check total certificate capacity (counting active + revoked)
    current_count = event.certificates.count()
    if current_count + len(rows) > settings.MAX_CERTS_PER_EVENT:
        errors.append({
            "row": 0,
            "error": f"Cap exceeded: event currently has {current_count} certificates; adding {len(rows)} would exceed the limit of {settings.MAX_CERTS_PER_EVENT}."
        })

    existing_active = set(
        Certificate.objects.filter(event=event, status='ACTIVE').values_list('certificate_type', 'dup_key')
    )
    batch_seen = set()

    for idx, row in enumerate(rows, start=1):
        try:
            raw_name, raw_type, raw_ident = row[0], row[1], row[2] if len(row) > 2 else ""
        except (IndexError, TypeError):
            errors.append({"row": idx, "error": "Row must contain name, certificate type, and optional identifier."})
            continue

        row_has_error = False

        # Validate name
        try:
            c_name = validate_recipient_name_val(raw_name)
        except ValueError as e:
            errors.append({"row": idx, "error": str(e)})
            row_has_error = True
            c_name = clean_spaces(raw_name)

        # Validate type
        c_type = (raw_type or "").strip().upper()
        if c_type not in VALID_CERT_TYPES:
            errors.append({
                "row": idx,
                "error": f"Invalid certificate type '{raw_type}'. Allowed: {', '.join(sorted(VALID_CERT_TYPES))}."
            })
            row_has_error = True

        # Validate identifier
        try:
            c_ident = validate_identifier_val(raw_ident)
        except ValueError as e:
            errors.append({"row": idx, "error": str(e)})
            row_has_error = True
            c_ident = clean_spaces(raw_ident)

        if row_has_error:
            continue

        # Check duplicates
        key = make_key(c_name, c_ident)
        batch_key = (c_type, key)

        if batch_key in batch_seen:
            errors.append({
                "row": idx,
                "error": f"Duplicate inside batch for recipient '{c_name}' and type '{c_type}'."
            })
            continue
        batch_seen.add(batch_key)

        if batch_key in existing_active:
            errors.append({
                "row": idx,
                "error": f"Duplicate certificate already exists for '{c_name}' and type '{c_type}' in this event."
            })
            continue

        cleaned_rows.append((c_name, c_type, c_ident))

    return cleaned_rows, errors


def issue_certificates(event, rows, user):
    """Issue certificates all-or-nothing inside transaction.atomic.
    Returns (created_list, errors_list).
    Catch IntegrityError outside atomic block and return it as a duplicate error.
    """
    cleaned_rows, errors = check_rows(event, rows)
    if errors:
        return [], errors

    created_certs = []
    try:
        with transaction.atomic():
            for name, ctype, ident in cleaned_rows:
                # Generate unique code checking exists()
                while True:
                    code = generate_code()
                    if not Certificate.objects.filter(code=code).exists():
                        break
                dup_key = make_key(name, ident)
                cert = Certificate.objects.create(
                    event=event,
                    recipient_name=name,
                    certificate_type=ctype,
                    identifier=ident,
                    code=code,
                    status='ACTIVE',
                    issued_by=user,
                    dup_key=dup_key,
                )
                created_certs.append(cert)
    except IntegrityError:
        return [], [{"row": 0, "error": "Database integrity error: duplicate certificate detected."}]

    return created_certs, []


def make_certificate_pdf(certificate) -> bytes:
    """Generate PDF bytes for a certificate.
    A4 landscape, cream background #FFFDF7, navy #1F2A44 thick outer border,
    gold #B8963E thin inner border. ReportLab built-in fonts only.
    """
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=landscape(A4))
    width, height = landscape(A4)
    cx = width / 2.0

    # Background
    c.setFillColor(colors.HexColor('#FFFDF7'))
    c.rect(0, 0, width, height, fill=1, stroke=0)

    # Thick navy outer border
    c.setStrokeColor(colors.HexColor('#1F2A44'))
    c.setLineWidth(6)
    c.rect(20, 20, width - 40, height - 40, fill=0, stroke=1)

    # Thin gold inner border
    c.setStrokeColor(colors.HexColor('#B8963E'))
    c.setLineWidth(1.5)
    c.rect(26, 26, width - 52, height - 52, fill=0, stroke=1)

    # Organization name (uppercase, shrink to fit, min 10 pt)
    org_name = certificate.event.organization.name.upper()
    org_font_size = 22
    c.setFont("Times-Bold", org_font_size)
    while org_font_size > 10 and c.stringWidth(org_name, "Times-Bold", org_font_size) > (width - 140):
        org_font_size -= 1
        c.setFont("Times-Bold", org_font_size)
    c.setFillColor(colors.HexColor('#1F2A44'))
    c.drawCentredString(cx, 515, org_name)

    # Gold divider line
    c.setStrokeColor(colors.HexColor('#B8963E'))
    c.setLineWidth(1)
    c.line(cx - 160, 498, cx + 160, 498)

    # Certificate Title (by type)
    title_text, action_text = TYPE_TITLES.get(
        certificate.certificate_type,
        ("Certificate of Participation", "for participating in")
    )
    c.setFont("Times-Bold", 24)
    c.setFillColor(colors.HexColor('#1F2A44'))
    c.drawCentredString(cx, 460, title_text)

    # Certify line
    c.setFont("Times-Italic", 15)
    c.setFillColor(colors.HexColor('#555555'))
    c.drawCentredString(cx, 422, "This is proudly presented to")

    # Recipient name (large; start at 40 pt, reduce until it fits, min 14 pt)
    rec_name = certificate.recipient_name
    name_size = 40
    c.setFont("Times-Bold", name_size)
    while name_size > 14 and c.stringWidth(rec_name, "Times-Bold", name_size) > (width - 160):
        name_size -= 1
        c.setFont("Times-Bold", name_size)
    c.setFillColor(colors.HexColor('#1F2A44'))
    c.drawCentredString(cx, 370, rec_name)

    # Gold underline beneath recipient name
    name_width = c.stringWidth(rec_name, "Times-Bold", name_size)
    underline_w = min(width - 120, name_width + 40)
    c.setStrokeColor(colors.HexColor('#B8963E'))
    c.setLineWidth(1.5)
    c.line(cx - underline_w / 2.0, 358, cx + underline_w / 2.0, 358)

    # Action line
    c.setFont("Times-Italic", 14)
    c.setFillColor(colors.HexColor('#555555'))
    c.drawCentredString(cx, 328, action_text)

    # Event name (bold, shrink to fit, min 10 pt)
    ev_name = certificate.event.name
    ev_size = 20
    c.setFont("Times-Bold", ev_size)
    while ev_size > 10 and c.stringWidth(ev_name, "Times-Bold", ev_size) > (width - 160):
        ev_size -= 1
        c.setFont("Times-Bold", ev_size)
    c.setFillColor(colors.HexColor('#1F2A44'))
    c.drawCentredString(cx, 296, ev_name)

    # "held on <event date>" format e.g. 12 March 2026
    ev_date_str = certificate.event.event_date.strftime("%d %B %Y").lstrip("0")
    c.setFont("Helvetica", 13)
    c.setFillColor(colors.HexColor('#555555'))
    c.drawCentredString(cx, 268, f"held on {ev_date_str}")

    # Bottom Row: Left = QR code and details
    qr_url = verify_url(certificate.code)
    qr = QrCodeWidget(qr_url)
    b = qr.getBounds()
    qw = b[2] - b[0]
    qh = b[3] - b[1]
    qr_side = 70.0
    d = Drawing(qr_side, qr_side, transform=[qr_side / qw, 0, 0, qr_side / qh, 0, 0])
    d.add(qr)
    renderPDF.draw(d, c, 50, 68)

    # Text beside QR code
    c.setFont("Helvetica-Bold", 8)
    c.setFillColor(colors.HexColor('#1F2A44'))
    c.drawString(130, 126, "Certificate ID")
    c.setFont("Helvetica", 8)
    c.drawString(130, 114, certificate.code)
    issue_date_str = certificate.issued_at.strftime("%d %B %Y").lstrip("0")
    c.drawString(130, 102, f"Issued: {issue_date_str}")
    c.setFont("Helvetica", 7)
    c.setFillColor(colors.HexColor('#777777'))
    c.drawString(130, 90, qr_url)

    # Bottom Row: Right = Signature line (omit if both blank)
    sig_name = certificate.event.signatory_name.strip()
    sig_title = certificate.event.signatory_title.strip()
    if sig_name or sig_title:
        sig_x1 = width - 260
        sig_x2 = width - 60
        sig_cx = (sig_x1 + sig_x2) / 2.0
        sig_y = 96
        c.setStrokeColor(colors.HexColor('#1F2A44'))
        c.setLineWidth(1)
        c.line(sig_x1, sig_y, sig_x2, sig_y)

        if sig_name:
            c.setFont("Times-Bold", 12)
            c.setFillColor(colors.HexColor('#1F2A44'))
            c.drawCentredString(sig_cx, sig_y - 14, sig_name)
        if sig_title:
            c.setFont("Helvetica", 9)
            c.setFillColor(colors.HexColor('#555555'))
            c.drawCentredString(sig_cx, sig_y - 26, sig_title)

    c.showPage()
    c.save()
    buf.seek(0)
    return buf.getvalue()
