from django import forms
from django.conf import settings
from django.contrib.auth.models import User
from .models import Organization, Event, Certificate, Membership
from .utils import (
    validate_org_name_val,
    validate_event_name_val,
    validate_signatory_val,
    validate_recipient_name_val,
    validate_identifier_val,
    clean_spaces,
    CODE_REGEX,
)


class OrganizationForm(forms.ModelForm):
    class Meta:
        model = Organization
        fields = ['name', 'description']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g., Coding Club'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Optional brief description'}),
        }

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)

    def clean_name(self):
        raw_name = self.cleaned_data.get('name', '')
        try:
            name = validate_org_name_val(raw_name)
        except ValueError as e:
            raise forms.ValidationError(str(e))

        # Check case-insensitive uniqueness
        if Organization.objects.filter(name__iexact=name).exists():
            raise forms.ValidationError(f"An organization with the name '{name}' already exists.")
        return name

    def clean(self):
        cleaned_data = super().clean()
        if self.user:
            owned_count = Membership.objects.filter(user=self.user, role='OWNER').count()
            if owned_count >= settings.MAX_ORGS_PER_USER:
                raise forms.ValidationError(
                    f"You have reached the maximum limit of {settings.MAX_ORGS_PER_USER} owned organizations."
                )
        return cleaned_data


class MemberAddForm(forms.Form):
    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Existing username'}),
    )

    def __init__(self, *args, **kwargs):
        self.organization = kwargs.pop('organization', None)
        super().__init__(*args, **kwargs)

    def clean_username(self):
        uname = self.cleaned_data.get('username', '').strip()
        try:
            user_obj = User.objects.get(username=uname)
        except User.DoesNotExist:
            raise forms.ValidationError(f"User '{uname}' does not exist.")

        if not user_obj.is_active:
            raise forms.ValidationError(f"User '{uname}' is not active.")

        if self.organization and Membership.objects.filter(user=user_obj, organization=self.organization).exists():
            raise forms.ValidationError(f"User '{uname}' is already a member of this organization.")

        return uname

    def clean(self):
        cleaned_data = super().clean()
        if self.organization:
            member_count = self.organization.memberships.filter(role='MEMBER').count()
            if member_count >= settings.MAX_MEMBERS_PER_ORG:
                raise forms.ValidationError(
                    f"This organization already has the maximum of {settings.MAX_MEMBERS_PER_ORG} members besides the Owner."
                )
        return cleaned_data


class EventForm(forms.ModelForm):
    class Meta:
        model = Event
        fields = ['name', 'event_date', 'signatory_name', 'signatory_title']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g., Annual Hackathon 2026'}),
            'event_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'signatory_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g., Dr. Alice Smith'}),
            'signatory_title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g., Faculty Advisor'}),
        }

    def __init__(self, *args, **kwargs):
        self.organization = kwargs.pop('organization', None)
        super().__init__(*args, **kwargs)

    def clean_name(self):
        raw = self.cleaned_data.get('name', '')
        try:
            return validate_event_name_val(raw)
        except ValueError as e:
            raise forms.ValidationError(str(e))

    def clean_signatory_name(self):
        raw = self.cleaned_data.get('signatory_name', '')
        try:
            return validate_signatory_val(raw)
        except ValueError as e:
            raise forms.ValidationError(str(e))

    def clean_signatory_title(self):
        raw = self.cleaned_data.get('signatory_title', '')
        try:
            return validate_signatory_val(raw)
        except ValueError as e:
            raise forms.ValidationError(str(e))

    def clean(self):
        cleaned_data = super().clean()
        # If creating a new event, check 10 events quota
        if not self.instance.pk and self.organization:
            ev_count = self.organization.events.count()
            if ev_count >= settings.MAX_EVENTS_PER_ORG:
                raise forms.ValidationError(
                    f"Organization has reached the maximum of {settings.MAX_EVENTS_PER_ORG} events."
                )
        return cleaned_data


class ManualIssueForm(forms.Form):
    recipient_name = forms.CharField(
        max_length=100,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g., Jane Doe'}),
    )
    certificate_type = forms.ChoiceField(
        choices=Certificate.CERTIFICATE_TYPE_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    identifier = forms.CharField(
        max_length=50,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Optional roll number, email, or badge ID'}),
    )

    def clean_recipient_name(self):
        raw = self.cleaned_data.get('recipient_name', '')
        try:
            return validate_recipient_name_val(raw)
        except ValueError as e:
            raise forms.ValidationError(str(e))

    def clean_identifier(self):
        raw = self.cleaned_data.get('identifier', '')
        try:
            return validate_identifier_val(raw)
        except ValueError as e:
            raise forms.ValidationError(str(e))


class CSVUploadForm(forms.Form):
    csv_file = forms.FileField(
        widget=forms.FileInput(attrs={'class': 'form-control', 'accept': '.csv'}),
    )

    def clean_csv_file(self):
        file = self.cleaned_data.get('csv_file')
        if not file:
            raise forms.ValidationError("No file uploaded.")
        if not file.name.lower().endswith('.csv'):
            raise forms.ValidationError("Uploaded file must have a .csv extension.")
        if file.size > settings.MAX_CSV_BYTES:
            raise forms.ValidationError(
                f"File size exceeds the limit of {settings.MAX_CSV_BYTES // 1024} KB."
            )
        return file


class RevokeForm(forms.Form):
    reason = forms.CharField(
        max_length=255,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Optional reason for revocation'}),
    )


class VerifyForm(forms.Form):
    code = forms.CharField(
        max_length=50,
        widget=forms.TextInput(attrs={'class': 'form-control form-control-lg font-monospace text-uppercase', 'placeholder': 'CT-XXXXXXXXXX'}),
    )

    def clean_code(self):
        raw_code = clean_spaces(self.cleaned_data.get('code', '')).upper()
        if not CODE_REGEX.match(raw_code):
            raise forms.ValidationError("Invalid certificate code format. Code must be in the format CT-XXXXXXXXXX.")
        return raw_code
