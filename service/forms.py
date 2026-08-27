from django import forms

from ks_klimat_kh.validators import validate_phone

from .models import AirConditioningService


class OrderForm(forms.Form):
    name = forms.CharField(min_length=2, max_length=100)
    phone = forms.CharField(min_length=7, max_length=20)
    option = forms.CharField(min_length=2, max_length=100)

    def clean_phone(self):
        phone = (self.cleaned_data.get("phone") or "").strip()
        return validate_phone(phone)


class ServiceOrderForm(forms.Form):
    name = forms.CharField(min_length=2, max_length=100)
    phone = forms.CharField(min_length=7, max_length=20)
    address = forms.CharField(min_length=5, max_length=100)
    services = forms.ModelMultipleChoiceField(
        queryset=AirConditioningService.objects.none(),
        required=True,
    )

    def __init__(self, *args, services_queryset=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["services"].queryset = services_queryset or AirConditioningService.objects.none()

    def clean_phone(self):
        phone = (self.cleaned_data.get("phone") or "").strip()
        return validate_phone(phone)
