def normalise_participant_information_label(label: str | None) -> str:
    """Source labels differ in case and spacing between exports; mappings and lookups use this form."""
    return " ".join((label or "").split()).casefold()
