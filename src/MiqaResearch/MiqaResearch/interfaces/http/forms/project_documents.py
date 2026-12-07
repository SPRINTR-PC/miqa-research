"""Validation-only form for creating a Project Document / uploading a Version (#458). Choices are plain id lists
supplied by the view (it is async, so no queryset-backed fields); the view resolves ids to objects and hands them to
`MiqaResearch.actions.project_documents`."""
from django import forms
from django.conf import settings
from django.utils.translation import gettext_lazy as _

from contract.constants.project_document import PROJECT_DOCUMENT_KIND_CHOICES


class ProjectDocumentVersionForm(forms.Form):
    document = forms.ChoiceField(label=_("Document"), required=False)
    kind = forms.ChoiceField(label=_("Kind"), choices=PROJECT_DOCUMENT_KIND_CHOICES, required=False)
    label = forms.CharField(label=_("Label"), max_length=200, required=False)
    description = forms.CharField(label=_("Description"), required=False, widget=forms.Textarea(attrs={"rows": 2}))
    valid_from = forms.DateField(label=_("Valid from"), widget=forms.DateInput(attrs={"type": "date"}))
    reference = forms.CharField(label=_("Reference number"), max_length=200, required=False)
    file = forms.FileField(label=_("File (any type)"), required=False)
    body_md = forms.CharField(label=_("Markdown text"), required=False, widget=forms.Textarea(attrs={"rows": 6}))
    change_note = forms.CharField(label=_("Change note"), required=False, widget=forms.Textarea(attrs={"rows": 2}))
    visible_to_roles = forms.MultipleChoiceField(
        label=_("Visible to roles (none = all project members)"), required=False, widget=forms.CheckboxSelectMultiple)

    def __init__(self, *args, document_choices=(), role_choices=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["document"].choices = [("", _("New document"))] + list(document_choices)
        self.fields["visible_to_roles"].choices = list(role_choices)

    def clean(self):
        cleaned = super().clean()
        # Checked here too so a new Document is never created for a Version the action would then reject.
        file, has_text = cleaned.get("file"), bool((cleaned.get("body_md") or "").strip())
        if (file is None) == (not has_text):
            self.add_error(None, _("Provide either a file or Markdown text, not both and not neither."))
        elif file is not None and file.size > settings.PROJECT_DOCUMENT_MAX_BYTES:
            limit = settings.PROJECT_DOCUMENT_MAX_BYTES
            self.add_error("file", _("The file must be at most %(max)d bytes.") % {"max": limit})
        if not cleaned.get("document"):
            for name in ("kind", "label"):
                if not cleaned.get(name):
                    self.add_error(name, _("Required for a new document."))
        return cleaned
