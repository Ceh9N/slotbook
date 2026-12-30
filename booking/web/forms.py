from django import forms
from django.conf import settings

from booking.models import code_validator


class SignInForm(forms.Form):
    access_key = forms.CharField(label='Access key', max_length=64, strip=True,
                                 widget=forms.PasswordInput(attrs={'autocomplete': 'off', 'spellcheck': 'false'}),
                                 error_messages={'required': 'Enter your access key.'})


class CodeField(forms.CharField):
    def to_python(self, value):
        return super().to_python(value).strip().upper()


class BookForm(forms.Form):
    reference = CodeField(label='Delivery reference', max_length=20, validators=[code_validator],
                          help_text='The order or delivery number, for example PO-1001.',
                          error_messages={'required': 'Enter the delivery reference.'},
                          widget=forms.TextInput(attrs={'autocomplete': 'off', 'spellcheck': 'false',
                                                        'autocapitalize': 'characters'}))
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Built here so the limit follows settings, also when they change in tests.
        most = settings.SLOTBOOK['MAX_PALLETS']
        self.fields['pallets'] = forms.IntegerField(
            label='Pallets', min_value=1, max_value=most, help_text=f'1 to {most}.',
            error_messages={'required': 'Enter the number of pallets.', 'invalid': 'Enter a whole number.',
                            'min_value': 'Bring at least 1 pallet.',
                            'max_value': f'One booking brings at most {most} pallets.'},
            widget=forms.TextInput(attrs={'inputmode': 'numeric', 'autocomplete': 'off', 'maxlength': 4}))
