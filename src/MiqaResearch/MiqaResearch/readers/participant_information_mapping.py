"""Participant Information Mapping reads (#460, spec #449): the label -> Document Version lookup the consent loads
derive from, and the per-label overview for the Consent linking section."""
from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from django.db.models import Count, F, Q

from contract.constants.project_document import PROJECT_DOCUMENT_KIND_PARTICIPANT_INFORMATION
from helpers.participant_information_label import normalise_participant_information_label
from MiqaResearch.data.models import (
    ParticipantConsent,
    ParticipantInformationMapping,
    ProjectDocumentVersion,
    ResearchProject,
)


def get_mapping_lookup_sync(project_id) -> dict[str, UUID]:
    """Normalised source label -> Document Version id for the project."""
    return dict(
        ParticipantInformationMapping.objects.filter(project_id=project_id)
        .values_list("source_label", "document_version_id"))


async def get_mapping(project: ResearchProject, raw_label: str) -> ParticipantInformationMapping | None:
    return await ParticipantInformationMapping.objects.filter(
        project=project, source_label=normalise_participant_information_label(raw_label)).afirst()


def derive_document_version_id(lookup: dict[str, UUID], raw_label: str | None) -> UUID | None:
    return lookup.get(normalise_participant_information_label(raw_label))


@dataclass
class SourceLabelRow:
    label: str  # normalised
    consent_count: int
    mapped_version: ProjectDocumentVersion | None
    date_mismatch_count: int  # signed before the version's valid-from, or after its deprecation

    @property
    def unmapped(self) -> bool:
        return self.mapped_version is None


async def list_source_labels(project: ResearchProject) -> list[SourceLabelRow]:
    """One row per distinct normalised source label of the project's consents (blank labels carry nothing to
    map and are left out), plus mappings no consent uses yet. Unmapped labels are flagged."""
    consents = ParticipantConsent.objects.filter(consent_type__research_project=project)
    counts: dict[str, int] = defaultdict(int)
    async for row in (consents.exclude(participant_information_version__isnull=True).values(
            "participant_information_version").annotate(n=Count("id"))):
        label = normalise_participant_information_label(row["participant_information_version"])
        if label:
            counts[label] += row["n"]

    mismatches: dict[str, int] = defaultdict(int)
    mismatch_filter = Q(consent_signed_date__date__lt=F("participant_information_document_version__valid_from")) | Q(
        participant_information_document_version__deprecated_at__isnull=False,
        consent_signed_date__gt=F("participant_information_document_version__deprecated_at"))
    async for row in (consents.filter(mismatch_filter).values("participant_information_version")
                      .annotate(n=Count("id"))):
        mismatches[normalise_participant_information_label(row["participant_information_version"])] += row["n"]

    mappings = {
        mapping.source_label: mapping.document_version
        async for mapping in ParticipantInformationMapping.objects.filter(project=project)
        .select_related("document_version__document")}
    return [
        SourceLabelRow(
            label=label, consent_count=counts.get(label, 0), mapped_version=mappings.get(label),
            date_mismatch_count=mismatches.get(label, 0))
        for label in sorted(set(counts) | set(mappings))]


async def list_mappable_versions(project: ResearchProject) -> list[ProjectDocumentVersion]:
    """Participant-information Document Versions of the project, the picker choices (document label, newest version
    first). Deprecated ones stay listed: a past consent may still map to one."""
    return [
        version async for version in ProjectDocumentVersion.objects
        .filter(document__project=project, document__kind=PROJECT_DOCUMENT_KIND_PARTICIPANT_INFORMATION)
        .select_related("document").order_by("document__label", "-number")]
