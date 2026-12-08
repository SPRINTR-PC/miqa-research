"""Validation-only forms for the Project Settings tab (#450). Never call `.save()`; a view hands `cleaned_data` to an
Action in `MiqaResearch.actions.project_settings`."""
from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

REASON_MAX_LENGTH = 5000


class ProjectGeneralForm(forms.Form):
    name = forms.CharField(label=_("Display name"), max_length=100)
    description = forms.CharField(label=_("Description"), widget=forms.Textarea(attrs={"rows": 5}))


class ProjectArchiveForm(forms.Form):
    reason_md = forms.CharField(
        label=_("Reason (Markdown)"), max_length=REASON_MAX_LENGTH, widget=forms.Textarea(attrs={"rows": 4}))
    custodian = forms.ChoiceField(label=_("Archive Custodian"), choices=())
    deletion_eligible_date = forms.DateField(
        label=_("Deletion Eligible Date"), required=False, widget=forms.DateInput(attrs={"type": "date"}),
        help_text=_("Empty means no deletion is desired."))
    monitor_inclusion = forms.BooleanField(
        label=_("Include this project's data in the general monitor view"), required=False, initial=True)

    def __init__(self, *args, custodians, **kwargs):
        """`custodians`: the active users holding a role on the project (`get_custodian_candidates`), loaded by the
        view so the form never queries in an async context."""
        super().__init__(*args, **kwargs)
        self._custodians = {str(user.pk): user for user in custodians}
        self.fields["custodian"].choices = [(str(user.pk), user.username) for user in custodians]

    def clean_custodian(self):
        return self._custodians[self.cleaned_data["custodian"]]

    def clean_deletion_eligible_date(self):
        date = self.cleaned_data["deletion_eligible_date"]
        if date is not None and date < timezone.localdate():
            raise forms.ValidationError(_("The date must be today or later."))
        return date


class ProjectArchiveSettingsForm(forms.Form):
    """Post-archive edit of Custodian, Deletion Eligible Date and monitor flag (#455). An unchanged date is kept even
    if it is now in the past."""
    custodian = forms.ChoiceField(label=_("Archive Custodian"), choices=())
    deletion_eligible_date = forms.DateField(
        label=_("Deletion Eligible Date"), required=False, widget=forms.DateInput(attrs={"type": "date"}),
        help_text=_("Empty means no deletion is desired."))
    monitor_inclusion = forms.BooleanField(
        label=_("Include this project's data in the general monitor view"), required=False)

    def __init__(self, *args, custodians, current_date=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._custodians = {str(user.pk): user for user in custodians}
        self._current_date = current_date
        self.fields["custodian"].choices = [(str(user.pk), user.username) for user in custodians]

    def clean_custodian(self):
        return self._custodians[self.cleaned_data["custodian"]]

    def clean_deletion_eligible_date(self):
        date = self.cleaned_data["deletion_eligible_date"]
        if date is not None and date != self._current_date and date < timezone.localdate():
            raise forms.ValidationError(_("The date must be today or later."))
        return date


class ProjectUnarchiveForm(forms.Form):
    reason_md = forms.CharField(
        label=_("Reason (Markdown)"), max_length=REASON_MAX_LENGTH, widget=forms.Textarea(attrs={"rows": 3}))


class ParticipantInformationMappingForm(forms.Form):
    """One source label -> Document Version. An empty version removes the mapping."""
    label = forms.CharField(max_length=100)
    version = forms.ChoiceField(required=False)

    def __init__(self, *args, version_choices=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["version"].choices = [("", _("Unmapped"))] + list(version_choices)


class ProjectDataDeletionForm(forms.Form):
    """Confirmation of an irreversible data deletion (#456, ADR 0038): the project's name typed out, the
    irreversibility box ticked and a required note."""
    confirm_name = forms.CharField(label=_("Type the project name to confirm"), max_length=100)
    irreversible = forms.BooleanField(
        label=_("I understand this cannot be undone"), error_messages={"required": _("Tick the box to confirm.")})
    note_md = forms.CharField(
        label=_("Note (Markdown)"), max_length=REASON_MAX_LENGTH, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, project_name, **kwargs):
        super().__init__(*args, **kwargs)
        self._project_name = project_name

    def clean_confirm_name(self):
        name = self.cleaned_data["confirm_name"]
        if name != self._project_name:
            raise forms.ValidationError(_("The name does not match the project."))
        return name
