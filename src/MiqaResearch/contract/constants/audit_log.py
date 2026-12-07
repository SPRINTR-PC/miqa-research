EVENT_TYPE_LOGIN = "login"
EVENT_TYPE_LOGOUT = "logout"
EVENT_TYPE_LOGIN_FAILED = "login_failed"
EVENT_TYPE_SESSION_EXPIRED = "session_expired"
EVENT_TYPE_PID_VIEW = "pid_view"
EVENT_TYPE_ETL_SCRIPT_CREATED = "etl_script_created"
EVENT_TYPE_ETL_SCRIPT_UPDATED = "etl_script_updated"
EVENT_TYPE_ETL_SCRIPT_VERSION_CREATED = "etl_script_version_created"
EVENT_TYPE_ETL_SCRIPT_ARCHIVED = "etl_script_archived"
EVENT_TYPE_ETL_SCRIPT_DELETED = "etl_script_deleted"
EVENT_TYPE_PROJECT_DOCUMENT_VERSION_UPLOADED = "project_document_version_uploaded"
EVENT_TYPE_PROJECT_DOCUMENT_VERSION_DEPRECATED = "project_document_version_deprecated"
EVENT_TYPE_PROJECT_DOCUMENT_VISIBILITY_CHANGED = "project_document_visibility_changed"
EVENT_TYPE_ETL_BINDING_CREATED = "etl_binding_created"
EVENT_TYPE_ETL_BINDING_UPDATED = "etl_binding_updated"
EVENT_TYPE_ETL_SETTINGS_UPDATED = "etl_settings_updated"
EVENT_TYPE_ETL_SOURCE_CLEANUP_STUCK = "etl_source_cleanup_stuck"
EVENT_TYPE_ETL_JOB_MANUAL_RETRY = "etl_job_manual_retry"
EVENT_TYPE_ETL_SOURCE_LOCATION_CREATED = "etl_source_location_created"
EVENT_TYPE_ETL_SOURCE_LOCATION_RENAMED = "etl_source_location_renamed"
EVENT_TYPE_ETL_SOURCE_LOCATION_UPDATED = "etl_source_location_updated"
EVENT_TYPE_ETL_SOURCE_LOCATION_DELETED = "etl_source_location_deleted"
EVENT_TYPE_ETL_LOCATION_GRANT_CREATED = "etl_location_grant_created"
EVENT_TYPE_ETL_LOCATION_GRANT_DELETED = "etl_location_grant_deleted"
EVENT_TYPE_ETL_LOCATION_GRANT_UPDATED = "etl_location_grant_updated"
EVENT_TYPE_ETL_STORAGE_BROWSED = "etl_storage_browsed"
EVENT_TYPE_ANNOTATION_CREATED = "annotation_created"
EVENT_TYPE_ANNOTATION_SUPERSEDED = "annotation_superseded"
EVENT_TYPE_ANNOTATION_RETIRED = "annotation_retired"
EVENT_TYPE_SEGMENTATION_CREATED = "segmentation_created"
EVENT_TYPE_SEGMENTATION_SUPERSEDED = "segmentation_superseded"
EVENT_TYPE_SEGMENTATION_RETIRED = "segmentation_retired"
EVENT_TYPE_API_CLIENT_ISSUED = "api_client_issued"
EVENT_TYPE_API_CLIENT_UPDATED = "api_client_updated"
EVENT_TYPE_API_CLIENT_SECRET_ROTATED = "api_client_secret_rotated"
EVENT_TYPE_API_CLIENT_REVOKED = "api_client_revoked"
EVENT_TYPE_DICOM_RAW_GRANTED = "dicom_raw_granted"
EVENT_TYPE_DICOM_RAW_REVOKED = "dicom_raw_revoked"
EVENT_TYPE_WADO_CLIENT_ACCESS = "wado_client_access"
EVENT_TYPE_BLINDED_ANNOTATION_CHANGED = "blinded_annotation_changed"
EVENT_TYPE_BLINDING_REVEAL = "blinding_reveal"
EVENT_TYPE_VIEWER_SERIES_OPENED = "viewer_series_opened"
EVENT_TYPE_VIEWER_OPEN = "viewer_open"
EVENT_TYPE_DICOM_ORPHAN_SWEEP = "dicom_orphan_sweep"
EVENT_TYPE_PARTICIPANT_KEY_LINKED = "participant_key_linked"
EVENT_TYPE_PARTICIPANT_KEY_REPOINTED = "participant_key_repointed"
EVENT_TYPE_PARTICIPANT_KEY_UNLINKED = "participant_key_unlinked"
EVENT_TYPE_PARTICIPANT_KEY_DEMOGRAPHICS_FILLED = "participant_key_demographics_filled"
EVENT_TYPE_PROJECT_ARCHIVED = "project_archived"
EVENT_TYPE_PROJECT_UNARCHIVED = "project_unarchived"
EVENT_TYPE_ARCHIVE_SETTINGS_CHANGED = "archive_settings_changed"
EVENT_TYPE_PROJECT_DATA_DELETION_REQUESTED = "project_data_deletion_requested"
EVENT_TYPE_PROJECT_DATA_DELETION_COMPLETED = "project_data_deletion_completed"
EVENT_TYPE_PROJECT_DATA_DELETION_FAILED = "project_data_deletion_failed"

EVENT_TYPE_CHOICES = [
    (EVENT_TYPE_LOGIN, "Login"),
    (EVENT_TYPE_LOGOUT, "Logout"),
    (EVENT_TYPE_LOGIN_FAILED, "Login failed"),
    (EVENT_TYPE_SESSION_EXPIRED, "Session expired"),
    (EVENT_TYPE_PID_VIEW, "Participant identifiers viewed"),
    (EVENT_TYPE_ETL_SCRIPT_CREATED, "ETL script created"),
    (EVENT_TYPE_ETL_SCRIPT_UPDATED, "ETL script updated"),
    (EVENT_TYPE_ETL_SCRIPT_VERSION_CREATED, "ETL script version created"),
    (EVENT_TYPE_ETL_SCRIPT_ARCHIVED, "ETL script archived"),
    (EVENT_TYPE_ETL_SCRIPT_DELETED, "ETL script deleted"),
    (EVENT_TYPE_PROJECT_DOCUMENT_VERSION_UPLOADED, "Project document version uploaded"),
    (EVENT_TYPE_PROJECT_DOCUMENT_VERSION_DEPRECATED, "Project document version deprecated"),
    (EVENT_TYPE_PROJECT_DOCUMENT_VISIBILITY_CHANGED, "Project document visibility changed"),
    (EVENT_TYPE_ETL_BINDING_CREATED, "ETL pipeline binding created"),
    (EVENT_TYPE_ETL_BINDING_UPDATED, "ETL pipeline binding updated"),
    (EVENT_TYPE_ETL_SETTINGS_UPDATED, "ETL project settings updated"),
    (EVENT_TYPE_ETL_SOURCE_CLEANUP_STUCK, "ETL raw-bucket source cleanup stuck"),
    (EVENT_TYPE_ETL_JOB_MANUAL_RETRY, "ETL job manually retried"),
    (EVENT_TYPE_ETL_SOURCE_LOCATION_CREATED, "ETL source location created"),
    (EVENT_TYPE_ETL_SOURCE_LOCATION_RENAMED, "ETL source location renamed"),
    (EVENT_TYPE_ETL_SOURCE_LOCATION_UPDATED, "ETL source location updated"),
    (EVENT_TYPE_ETL_SOURCE_LOCATION_DELETED, "ETL source location deleted"),
    (EVENT_TYPE_ETL_LOCATION_GRANT_CREATED, "ETL location grant created"),
    (EVENT_TYPE_ETL_LOCATION_GRANT_DELETED, "ETL location grant deleted"),
    (EVENT_TYPE_ETL_LOCATION_GRANT_UPDATED, "ETL location grant updated"),
    (EVENT_TYPE_ETL_STORAGE_BROWSED, "ETL connected storage browsed"),
    (EVENT_TYPE_ANNOTATION_CREATED, "Annotation created"),
    (EVENT_TYPE_ANNOTATION_SUPERSEDED, "Annotation superseded"),
    (EVENT_TYPE_ANNOTATION_RETIRED, "Annotation retired"),
    (EVENT_TYPE_SEGMENTATION_CREATED, "Segmentation created"),
    (EVENT_TYPE_SEGMENTATION_SUPERSEDED, "Segmentation superseded"),
    (EVENT_TYPE_SEGMENTATION_RETIRED, "Segmentation retired"),
    (EVENT_TYPE_API_CLIENT_ISSUED, "API client issued"),
    (EVENT_TYPE_API_CLIENT_UPDATED, "API client updated"),
    (EVENT_TYPE_API_CLIENT_SECRET_ROTATED, "API client secret rotated"),
    (EVENT_TYPE_API_CLIENT_REVOKED, "API client revoked"),
    (EVENT_TYPE_DICOM_RAW_GRANTED, "Raw DICOM access granted"),
    (EVENT_TYPE_DICOM_RAW_REVOKED, "Raw DICOM access revoked"),
    (EVENT_TYPE_WADO_CLIENT_ACCESS, "Image series fetched by an API client"),
    (EVENT_TYPE_BLINDED_ANNOTATION_CHANGED, "Blinded Annotation turned on or off"),
    (EVENT_TYPE_BLINDING_REVEAL, "Blinding Reveal"),
    (EVENT_TYPE_VIEWER_SERIES_OPENED, "Image series opened in the viewer"),
    (EVENT_TYPE_VIEWER_OPEN, "Viewer opened"),
    (EVENT_TYPE_DICOM_ORPHAN_SWEEP, "Orphan DICOM blob sweep"),
    (EVENT_TYPE_PARTICIPANT_KEY_LINKED, "Participant Key linked"),
    (EVENT_TYPE_PARTICIPANT_KEY_REPOINTED, "Participant Key re-pointed"),
    (EVENT_TYPE_PARTICIPANT_KEY_UNLINKED, "Participant Key unlinked"),
    (EVENT_TYPE_PARTICIPANT_KEY_DEMOGRAPHICS_FILLED, "Participant demographics filled from a Participant Key"),
    (EVENT_TYPE_PROJECT_ARCHIVED, "Project archived"),
    (EVENT_TYPE_PROJECT_UNARCHIVED, "Project unarchived"),
    (EVENT_TYPE_ARCHIVE_SETTINGS_CHANGED, "Archive settings changed"),
    (EVENT_TYPE_PROJECT_DATA_DELETION_REQUESTED, "Project data deletion requested"),
    (EVENT_TYPE_PROJECT_DATA_DELETION_COMPLETED, "Project data deletion completed"),
    (EVENT_TYPE_PROJECT_DATA_DELETION_FAILED, "Project data deletion failed"),
]

# Data-access events (ADR 0024): purged on DATA_ACCESS_AUDIT_RETENTION_DAYS, not AUDIT_LOG_RETENTION_DAYS.
DATA_ACCESS_EVENT_TYPES = frozenset({
    EVENT_TYPE_PROJECT_DOCUMENT_VERSION_UPLOADED,
    EVENT_TYPE_PROJECT_DOCUMENT_VERSION_DEPRECATED,
    EVENT_TYPE_PROJECT_DOCUMENT_VISIBILITY_CHANGED,
    EVENT_TYPE_ANNOTATION_CREATED,
    EVENT_TYPE_ANNOTATION_SUPERSEDED,
    EVENT_TYPE_ANNOTATION_RETIRED,
    EVENT_TYPE_SEGMENTATION_CREATED,
    EVENT_TYPE_SEGMENTATION_SUPERSEDED,
    EVENT_TYPE_SEGMENTATION_RETIRED,
    EVENT_TYPE_DICOM_RAW_GRANTED,
    EVENT_TYPE_DICOM_RAW_REVOKED,
    EVENT_TYPE_WADO_CLIENT_ACCESS,
    EVENT_TYPE_BLINDED_ANNOTATION_CHANGED,
    EVENT_TYPE_BLINDING_REVEAL,
    EVENT_TYPE_VIEWER_SERIES_OPENED,
    EVENT_TYPE_VIEWER_OPEN,
    EVENT_TYPE_PARTICIPANT_KEY_LINKED,
    EVENT_TYPE_PARTICIPANT_KEY_REPOINTED,
    EVENT_TYPE_PARTICIPANT_KEY_UNLINKED,
    EVENT_TYPE_PARTICIPANT_KEY_DEMOGRAPHICS_FILLED,
    EVENT_TYPE_PROJECT_ARCHIVED,
    EVENT_TYPE_PROJECT_UNARCHIVED,
    EVENT_TYPE_ARCHIVE_SETTINGS_CHANGED,
    EVENT_TYPE_PROJECT_DATA_DELETION_REQUESTED,
    EVENT_TYPE_PROJECT_DATA_DELETION_COMPLETED,
    EVENT_TYPE_PROJECT_DATA_DELETION_FAILED,
})

AUTH_METHOD_LOCAL = "local"
AUTH_METHOD_OIDC = "oidc"
AUTH_METHOD_MFA = "mfa"

AUTH_METHOD_CHOICES = [
    (AUTH_METHOD_LOCAL, "Local"),
    (AUTH_METHOD_OIDC, "OIDC"),
    (AUTH_METHOD_MFA, "MFA"),
]
