"""Template context for the Project Settings > Consent linking section (#461). Apart from the views so
`project_settings._section_context` can import it without a cycle."""
from MiqaResearch.readers.participant_information_mapping import list_mappable_versions, list_source_labels


async def consent_linking_context(project, *, consent_error=None) -> dict:
    return {
        "source_label_rows": await list_source_labels(project),
        "mappable_versions": await list_mappable_versions(project),
        "consent_linking_error": consent_error,
        "consent_linking_read_only": project.is_archived,
    }
