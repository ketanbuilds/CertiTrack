# CertiTrack

CertiTrack is a Django web app and REST API for college clubs and small organizations. A club can create events, issue PDF certificates (one by one or from a CSV file), and anyone holding a certificate can scan its QR code to see whether the record is valid or revoked.

**The problem it solves:** certificates from small clubs are usually a PDF made in Canva or Word. Anyone can edit one, and there is nothing to check it against. With CertiTrack, every certificate has a unique code that points to a record kept by the issuing organization.

**Be clear about what it does not do.** The QR code opens a page on CertiTrack that shows the stored record. It is not a digital signature, and it cannot tell if the PDF was edited. CertiTrack also does not check who an organization really is; anyone can register one. The verify page says this too.

## What it can do

- Register, log in, log out and change password.
- A user can own up to 2 organizations. An owner can add up to 2 other users as members.
- Each organization can have up to 10 events. Events can be edited, duplicated (details only, no certificates), and deleted by the owner while no certificate has been issued.
- Issue certificates one at a time, or upload a CSV (up to 100 rows and 100 KB). The upload shows a preview first. If any row is wrong, nothing is issued and you fix the file and upload again.
- Six certificate types: Participant, Winner, Runner-up, Volunteer, Speaker, Member.
- Download a certificate as a PDF with a QR code, or download all active certificates of an event as one ZIP.
- Owners can revoke a certificate. The record stays, and the verify page shows it as revoked.
- Owners can delete an organization only if none of its events has certificates.
- Public verify page and public verify API. They show the name, type, organization, event, dates and status. They do not show the identifier, who issued it, or internal IDs.
- A small token-based REST API for listing certificates, issuing up to 20 at a time, revoking, and verifying.

## Design decisions

- **Events lock after the first certificate.** Editing or deleting an event that has certificates would change what already-issued certificates say. The lock is worked out from the data (do certificates exist?), not saved as a flag, so it can't go out of sync. Revoking does not unlock it.
- **Revoke, never delete.** A revoked certificate stays in the database, so its QR code still opens a page that says "revoked" instead of "not found". If a certificate was a mistake, issue a new one; it gets a new code.
- **No duplicates.** A database constraint stops the same person getting the same certificate type twice in one event. Revoking clears that key, so a corrected certificate can be issued.
- **Outsiders get a 404, not a 403.** If you are not a member of an organization, its pages look like they do not exist, so nobody can find out which organizations or events are there.
- **CSV is all or nothing, and double-click safe.** The file is checked and shown as a preview. The pending data is removed the first time you press Confirm, so a second click cannot issue the same rows again.
- **Certificate codes** look like `CT-` followed by 10 characters from a set that leaves out look-alikes (0, O, 1, I).

## Run it locally

You need Python 3.10 or newer.

```bash
python -m venv venv
```

Activate it. On Windows PowerShell:

```powershell
.\venv\Scripts\Activate.ps1
```

On macOS or Linux:

```bash
source venv/bin/activate
```

Install and set up:

```bash
pip install -r requirements.txt
```

Copy `.env.example` to `.env` (`copy .env.example .env` on Windows, `cp .env.example .env` elsewhere). Generate a secret key and paste it after `SECRET_KEY=` in `.env`:

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

The app will not start without a `SECRET_KEY`. Keep `DEBUG=True` and `DB_ENGINE=sqlite` in `.env` for local use. Then:

```bash
python manage.py migrate
python manage.py runserver
```

Open http://127.0.0.1:8000/. Never commit your `.env`.

To use MySQL instead, create a `utf8mb4` database, set `DB_ENGINE=mysql`, and fill in the `DB_*` values shown in `.env.example`.

## API

Get a token with `POST /api/token/` (username and password), then send `Authorization: Token YOUR_TOKEN`.

| Method | Endpoint | Who | What |
|---|---|---|---|
| POST | `/api/token/` | Anyone | Get a token |
| GET | `/api/events/<event_id>/certificates/` | Member | List certificates (paginated, optional `status` and `q`) |
| POST | `/api/events/<event_id>/certificates/` | Member | Issue up to 20 certificates |
| POST | `/api/certificates/<code>/revoke/` | Owner | Revoke a certificate |
| GET | `/api/verify/<code>/` | Anyone | Verify a certificate |

Rate limits: 20 requests per minute for anonymous clients, 60 per minute for logged-in users.

## Limits

2 organizations per user, 2 extra members per organization, 10 events per organization, 100 certificates per event (revoked ones still count), 100 CSV rows, 100 KB CSV, 20 API items per request.

## Project structure

```text
CertiTrack/
├── accounts/     # register, login, logout, password change
├── api/          # REST API
├── certs/        # models, forms, certificate and PDF logic, web views
├── config/       # settings and main URLs
├── templates/    # HTML templates
├── .env.example
├── manage.py
└── requirements.txt
```

The models are `Organization`, `Membership`, `Event` and `Certificate`, together with Django's built-in `User`.

## Known gaps

- There are no automated tests yet. I tested every flow by hand: accounts, organizations, members, events, CSV upload, PDFs, verify, revoke, deletes and the access rules.
- Organizations are not verified, and there is no email, so there is no email password reset (an admin can reset a password in Django admin).
- API tokens do not expire.
- Recipient names accept English letters only, because of the built-in PDF fonts.
- It has not been load tested.

## Ideas for later

- Automated tests for the business rules.
- Email-based password reset.
- A way to prove an organization is real.
