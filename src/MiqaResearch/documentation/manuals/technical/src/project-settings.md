(heading-project-settings-tech)=
# Project Settings, archive and documents

How the **Settings** tab on the project dashboard works underneath: the archive freeze, project
data deletion, Project Documents and consent linking. The user-facing description is in the
User Manual (Project Settings).

(heading-project-settings-tech-model)=
## Data model

| Model | Purpose |
|---|---|
| `ProjectArchive` | Append-only. `archived_at/by`, `reason_md`, `custodian`, `deletion_eligible_date`, `unarchived_at/by`, `unarchive_reason_md`. A partial unique constraint allows one open row (`unarchived_at` null) per project. `project.is_archived` is derived from it. |
| `ResearchProject.monitor_inclusion` | Default true. Stored for the future monitor view. |
| `ProjectDataDeletion` | Append-only record of a deletion run: requester, note, status (`pending`, `running`, `completed`, `failed`), per-category counts, error. A partial unique constraint allows one open run per project. |
| `ProjectDocument`, `ProjectDocumentVersion` | A document (kind, label, description, `visible_to_roles`) and its immutable versions. A check constraint makes a version either a file or `body_md`. `valid_from` is unique per document. |
| `ParticipantInformationMapping` | Per project: normalised source label to a Document Version. |
| `ParticipantConsent.participant_information_document_version` | Nullable, always derived from the mapping. |
| `PipelineBinding.active` | Deactivated by archive. `fan_out_etl_polls` skips inactive bindings. |

(heading-project-settings-tech-roles)=
## Permissions

- Archive, unarchive, edit Custodian, date and monitor flag: PI, Admin (project roles), staff,
  Superusers. The Custodian can't edit them.
- Documents and consent linking (manage): PI, Admin, staff, Superusers.
- Deletion: the Archive Custodian or a Superuser, not other staff.
- Document visibility: an empty `visible_to_roles` means every project member. Managers,
  staff, Superusers and the Custodian always see everything.
- Settings tab: managers and the Custodian (Archive section only; other sections 404).

(app-settings-freeze)=
## Archive freeze

ADR 0037. An Archived Project is frozen at the **action layer**, not in the models, because
`bulk_create` and `.update()` bypass model signals and projects are reached through many
foreign keys.

`actions/project_guard.py` provides `require_project_writable(project)` (async) and
`require_project_writable_sync(project)`. Both raise `ProjectArchived` when the project has an
open `ProjectArchive`. Every project-scoped action calls one first. The ETL path has its own
guards in `etl_datatypes/loader.load_jsonl`, `runner.run_job`, `polling.poll_binding` and
`retry.retry_infra_failure`.

Failures surface per layer:

- Dashboard HTMX views: a form error with the message.
- Ninja APIs: HTTP 409 through `http_error`.
- Celery tasks: a log line and a no-op.

### Contract test

`tests/test_project_guard.py` enumerates every public function in `MiqaResearch.actions` and
fails unless it calls the guard or is listed in `EXEMPT` with a reason. Adding a project-scoped
action therefore fails the test until it is guarded or exempted deliberately. Stale `EXEMPT`
entries fail too.

### Exemptions

Not frozen, on purpose:

- **AuditLog writes** (`etl.audit`, `image_access_audit`).
- **Archive, unarchive, Custodian, date and flag** (`project_archive`), and **data deletion**
  (`project_data_deletion`).
- **`revoke_client`**: access must be cuttable on a frozen project.
- **Project role map edits**: the Users & Roles map owns those rules.
- **Project Document actions** and **consent link recomputation** (derived data).
- **Name and description** (`project_settings.update_project_general`).
- **The unbound consent-upsert client** (`consents.participant_consents`): consent
  revocations must stay recordable.
- **ETL loader helpers** reached only through the guarded `load_jsonl`, and ETL housekeeping:
  native script sync, storage sync, in-flight raw-bucket cleanup, script archive deletion by
  Superusers.
- **Operator paths**: Django admin (with an archived banner), management commands and the
  maintenance tasks `backfill_frame_indexes`, `resanitize_dicom_metadata` and
  `sweep_dicom_orphans`. The sweep only deletes blobs without a row, and a test proves it
  never deletes an archived project's data.

### Archive side effects

Archive runs the list `actions/project_deactivators.PROJECT_DEACTIVATORS` inside the archive
transaction. ETL Bindings are the first entry: every binding becomes inactive and pending Jobs
fail with reason `project_archived` and no retry. Running Jobs finish their sandbox and fail at
the loader guard with the same reason. The future Workflows map appends its own deactivator.

API Clients: `ClientCredentialsAuth` rejects a client whose binding's project is archived,
reads included. It is derived at authentication time, so no state is stored and unarchive
works again at once.

:::{warning}
Known gaps:

- **Unarchive has no reactivation hook.** Bindings stay inactive until re-enabled by hand.
- Files arriving by SFTP or DICOM receive pile up in the bucket while the project is archived.
  This is documented, not blocked.
- Admin and commands can still change an archived project. Staff are trusted.
:::

(app-settings-deletion-tech)=
## Project data deletion

ADR 0038. `request_project_data_deletion` checks eligibility
(`readers.project_data_deletion.decide_data_deletion`), writes the `ProjectDataDeletion` row
and the `project_data_deletion_requested` audit event, and queues the run.
`run_project_data_deletion` then deletes category by category, in the FK order of
`readers.project_data_deletion.CATEGORIES`, in batches of 500. Each step deletes whatever is
still in scope, so a failed run is re-triggered as a new row and continues. Unarchive is
blocked once a run exists.

Eligibility: Custodian or Superuser, project archived, no open run, `deletion_eligible_date`
set and not in the future. A NULL date blocks everyone.

Deleted: consents, participant information mappings, consent summaries, annotations and
segmentations (provenance), DICOM files (rows and blobs), series, studies, measurements,
visits, participant keys, participants, parsed PROMs, PROM files, platform-held raw copies in
each binding's raw bucket, ETL jobs, ledger and pending groups, API Client bindings and
tokens, and the pseudonymisation salt.

Kept: the project row, role map, Sites, goal definitions, ETL scripts, bindings and sources,
Project Documents, all `ProjectArchive` and `ProjectDataDeletion` rows and the audit log.
External source buckets and backups are untouched.

:::{warning}
Known gap: **tabular data is not deleted**. It has no link to a project, so no category scopes
it. It needs a project link first.
:::

(heading-project-settings-tech-documents)=
## Project Documents

Modelled on `EtlScript`: the queryset `delete()` raises and there is no user delete.
Superusers hard-delete through an explicit Django admin path (`hard_delete_project_document`,
`hard_delete_document_version`), which removes dependent mappings first. File, body and
`valid_from` are immutable. Deprecation is irreversible.

**In force on date D**: the latest `valid_from` <= D whose `deprecated_at` is null or after D.

**Storage**: `ProjectDocumentStorage` mirrors `EtlScriptStorage`. Stored names are
`PROJECT_DOCUMENTS/<project>/<document>/<version>/<uuid>`.

**Serving**: only through an authenticated view that checks visibility, always with
`Content-Disposition: attachment` and `X-Content-Type-Options: nosniff`. No inline preview and
no virus scanning. Markdown bodies are rendered with raw HTML escaped. Reasons and notes are
stored raw and rendered the same way.

### Settings

| Variable | Default | Description |
|---|---|---|
| `MIRES_PROJECT_DOCUMENT_STORAGE_BACKEND` | `local` | `local` or `s3`. |
| `MIRES_PROJECT_DOCUMENT_S3_BUCKET` | *(none)* | Bucket for document files when the backend is `s3`. |
| `MIRES_PROJECT_DOCUMENT_S3_ENDPOINT_URL` | *(none)* | S3 endpoint. |
| `MIRES_PROJECT_DOCUMENT_S3_REGION_NAME` | `us-east-1` | S3 region. |
| `MIRES_PROJECT_DOCUMENT_S3_ACCESS_KEY_ID` | *(none)* | S3 credential, separate from the ETL one. |
| `MIRES_PROJECT_DOCUMENT_S3_SECRET_ACCESS_KEY` | *(none)* | S3 credential, separate from the ETL one. |
| `MIRES_PROJECT_DOCUMENT_MAX_BYTES` | `52428800` (50 MB) | Largest accepted upload. Larger files are refused. |
| `MIRES_PARTICIPANT_INFORMATION_BULK_RECOMPUTE_THRESHOLD` | `5000` | Above this many consents in a project, a mapping change relinks consents in a background job instead of inline. |

(heading-project-settings-tech-consent)=
## Consent linking

`ParticipantInformationMapping` maps a normalised label (whitespace collapsed, case-folded by
`helpers.participant_information_label`) to a Document Version of kind `participant_information`
in the same project. `recompute_consent_links` sets each consent's derived FK from its current
`participant_information_version` string, null if unmapped. It runs at every ETL or API load
and when a mapping changes. The source string is untouched. Mapping changes are frozen while
archived. The FK is `PROTECT`, so hard-deleting a version removes its mappings first, and
project data deletion removes consents and mappings first.

(heading-project-settings-tech-audit)=
## Audit events

All are in the long retention class (`MIRES_DATA_ACCESS_AUDIT_RETENTION_DAYS`, ADR 0024).

| Event | When |
|---|---|
| `project_archived` | Project archived. |
| `project_unarchived` | Project unarchived. |
| `archive_settings_changed` | Custodian, date or monitor flag changed. `metadata` has `before` and `after`. |
| `project_data_deletion_requested` | Deletion queued, with the planned counts. |
| `project_data_deletion_completed` | Run finished, with counts. |
| `project_data_deletion_failed` | Run failed, with counts and the error. |
| `project_document_version_uploaded` | Version uploaded. |
| `project_document_version_deprecated` | Version deprecated. |
| `project_document_visibility_changed` | Visibility roles changed. |
| `participant_information_mapping_changed` | Mapping created or changed. |
| `participant_information_mapping_removed` | Mapping removed. |

The `ProjectArchive` row is the source of truth. Downloads are not logged.
