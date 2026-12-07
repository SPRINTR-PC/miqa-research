"""Validation-only forms for the Project Settings tab (#450). Never call `.save()`; a view hands `cleaned_data` to an
Action in `MiqaResearch.actions.project_settings`."""
from django import forms
from django.utils.translation import gettext_lazy as _


class ProjectGeneralForm(forms.Form):
    name = forms.CharField(label=_("Display name"), max_length=100)
    description = forms.CharField(label=_("Description"), widget=forms.Textarea(attrs={"rows": 5}))
