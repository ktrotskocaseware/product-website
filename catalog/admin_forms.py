from django import forms

from . import product_specs


class SpecField(forms.CharField):
    """A technical value kept in the specs of a product."""

    def __init__(self, *, reader, **kwargs):
        self.reader = reader
        super().__init__(required=False, **kwargs)


class CatalogProductForm(forms.ModelForm):
    capacity_cooling = SpecField(
        label="Охолодження, кВт", help_text="Наприклад: 2,7", reader=product_specs.cooling_power
    )
    capacity_heating = SpecField(label="Обігрів, кВт", help_text="Наприклад: 3,0", reader=product_specs.heating_power)
    power_consumption_cooling = SpecField(
        label="Споживання, кВт", help_text="Наприклад: 0,8", reader=product_specs.power_consumption
    )
    refrigerant = SpecField(label="Холодоагент", help_text="Наприклад: R32", reader=product_specs.refrigerant)
    dimensions_inner = SpecField(
        label="Внутрішній блок, мм",
        help_text="Наприклад: 889×294×212",
        reader=lambda product: product_specs.dimensions(product, "dimensions_inner"),
    )
    dimensions_outer = SpecField(
        label="Зовнішній блок, мм",
        help_text="Наприклад: 732×550×330",
        reader=lambda product: product_specs.dimensions(product, "dimensions_outer"),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "colors" in self.fields:
            self.fields["colors"].help_text = ""
        for name in self.spec_names:
            # Line breaks from the price list do not survive a text input and must not count as an edit.
            self.initial.setdefault(name, " ".join(str(self.instance.specs.get(name) or "").split()))
        self.unreadable_before = self._unreadable_specs()
        self.hidden_specs = []

    @property
    def spec_names(self):
        return [name for name, field in self.fields.items() if isinstance(field, SpecField)]

    def _unreadable_specs(self):
        """Filled specs that the site leaves out, because their format or size looks wrong."""
        if not self.instance.brand_id:
            return []
        return [
            name
            for name in self.spec_names
            if self.instance.specs.get(name) and not self.fields[name].reader(self.instance)
        ]

    def clean_slug(self):
        # An empty address would be generated anew and break the links to the page.
        return self.cleaned_data["slug"] or self.instance.slug

    def clean_model(self):
        return self.cleaned_data["model"] or self.cleaned_data.get("name", "")

    def _post_clean(self):
        super()._post_clean()
        changed = [name for name in self.spec_names if name in self.changed_data and name in self.cleaned_data]
        self.instance.specs = {**self.instance.specs, **{name: self.cleaned_data[name] for name in changed}}
        # Values that the import already left unreadable are not news to the manager.
        self.hidden_specs = [
            self.fields[name].label
            for name in self._unreadable_specs()
            if name in changed or name not in self.unreadable_before
        ]
