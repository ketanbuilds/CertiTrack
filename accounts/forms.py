from django.contrib.auth.forms import UserCreationForm


class RegisterForm(UserCreationForm):
    """User registration form without email field."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'

