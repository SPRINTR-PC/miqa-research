(heading-project-settings)=
# Project Settings

The **Settings** tab of a research project is where you describe the project, close it out,
keep its approvals and information sheets, and link consents to those sheets. It has a sidebar
on its left with one section per topic: **General**, **Archive**, **Documents**,
**Consent linking**, **Users & Roles** and **Goals**. Users & Roles and Goals are placeholders
for now.

(heading-project-settings-access)=
## Who can see what

| Role | What you get |
|---|---|
| PI, Admin, platform staff, Superuser | The Settings tab with every section. |
| Archive Custodian of an archived project | The Settings tab with the **Archive** section only. |
| Any other project member | No Settings tab. If you may see at least one document, a read-only **Documents** tab. |

(app-settings-general)=
## General

Change the project's **display name** and **description**. This stays possible after the
project is archived. The PI(s) are shown read-only. They come from the project's roles, which
are managed under Users & Roles.

(app-settings-archive)=
## Archiving a project

Archive a project when it is finished. An **Archived Project** is read-only:

- Nobody can add or change its data on the dashboard, through the API, or through ETL
  pipelines. Annotations and blinded annotations can no longer be changed.
- All of its ETL Pipeline Bindings are deactivated and waiting jobs are cancelled. A job that is
  already running fails when it tries to load its data, with the reason `project_archived`. It
  is not retried.
- API clients bound to the project stop working, reads included.
- The project name, description, Archive Custodian, Deletion Eligible Date and monitor flag
  can still be changed. Documents can still be added and deprecated. Role changes and revoking
  an API client still work.
- The participant consent API keeps working, so a consent revocation can still be recorded.

Archived projects are listed under **Archived** on the Dashboard.

### How to archive

PIs, Admins, platform staff and Superusers can archive. Open **Settings**, then **Archive**.

1. Write the **reason** in Markdown. It is required, at most about 5000 characters, and is
   kept with the project.
2. Choose the **Archive Custodian**: an active user with a role on the project. It is
   required and defaults to you.
3. Optionally set a **Deletion Eligible Date**, today or later. Leave it empty if the data
   should not be deleted.
4. Choose whether the project's data is **included in the monitor view** (the default).
5. Select **Archive project** and confirm.

The **Consent Project** can't be archived, because the consent import for every other project
depends on it.

(heading-project-settings-custodian)=
### The Archive Custodian

The Custodian is the person responsible for the archive and for deleting its data when the
retention time ends. While they are the Custodian they see the Settings tab with the Archive
section only. They can delete the project's data (see below), but can't change the Custodian,
the date or the monitor flag. If the Custodian is deactivated, staff and Superusers see a
warning. Assign a new Custodian.

### Changing the retention settings

PIs, Admins, staff and Superusers can change the Custodian, the Deletion Eligible Date and the
monitor flag of an archived project. Every change is recorded in the audit log with the old and
new values.

### Archive history

The section shows the archive record (who, when, why) and earlier archive and unarchive cycles
with their reasons.

(heading-project-settings-unarchive)=
### Unarchiving

PIs, Admins, staff and Superusers can unarchive a project, with a required reason. This is
meant for mistakes. You can't unarchive once the project's data deletion has started.

:::{important}
Unarchiving does **not** switch ETL Pipeline Bindings back on. They stay inactive until you
re-enable each one by hand on the ETL Pipelines tab. Bound API clients work again
immediately.
:::

(app-settings-deletion)=
## Deleting an archived project's data

Retention rules may require the data to be deleted when the project has ended. Only the
**Archive Custodian** or a **Superuser** can do it (other staff can't), and only when:

- the project is archived,
- no deletion is already running, and
- the **Deletion Eligible Date** is set and has been reached.

If the date is empty, nobody can delete, Superusers included. A Superuser can change the date
(recorded in the audit log) but not skip it.

### What is deleted, and what stays

Deleted: participants and their keys, consents, measurements, visits, DICOM images (with
annotations and segmentations), PROM forms and files, ETL jobs, their inputs and the
platform's copies of the raw files, API client bindings and tokens, and the project's
pseudonymisation salt.

Kept: the project record, its roles, Sites, goal definitions, ETL scripts, bindings and
source locations, all Project Documents, the archive records and the audit log. The project
then shows **Data deleted on** a date.

Files in the external source buckets and backups are not touched.

:::{note}
Tabular data is not yet deleted by this action, because it has no link to a project. If the
project loaded tabular data, ask a platform administrator to remove it.
:::

### How to delete

1. In **Archive**, find the deletion card. It shows whether the project is eligible.
2. Select **Delete project data**. The dialog lists how many rows each category holds.
3. Type the project name, tick the box confirming that this can't be undone, and write a
   required note in Markdown.
4. Confirm. The deletion runs in the background, and the card shows its status.

If a run fails, start it again. It continues where it stopped. There is no second approver.

(app-settings-documents)=
## Documents

A **Project Document** keeps something the project must be able to show, such as an **ethics
approval**, a **participant information sheet**, or a **custom** document. Each document
(label, description, kind) has **versions**.

The Documents table shows each document's **version in force** today and who may see it.
Select a row to see that document's versions and actions.

### Versions

PIs, Admins, platform staff and Superusers can create documents and upload versions. A version
is either a **file of any type** or **Markdown text**, with:

- **Valid from**: the date it takes effect. A document can't have two versions with the same
  date.
- An optional **reference number**, for example an ethics diarienummer.
- A change note.

The version in force on a date is the one with the latest valid-from on or before it that
isn't deprecated by then. A newer version replaces the older one automatically. Language or
adult/child variants of a sheet are separate documents.

A version can't be edited. Fix a mistake by uploading a new version. The label, description
and change note can be edited. Each version shows who uploaded it and when.

### Deprecating

**Deprecate** marks a version as withdrawn. It stays on record, with the date and who did it.
This can't be undone.

### Who can see a document

By default every project member sees a document. A PI or Admin can restrict it to chosen
roles. PIs, Admins, staff, Superusers and the Archive Custodian always see everything. Members
who may see at least one document get a read-only **Documents** tab to read Markdown versions
and download files.

Files are always downloaded, never previewed in the browser, and are not scanned for viruses.
The size limit is 50 MB unless the platform administrator has changed it.

Users can't delete documents or versions. Only a Superuser can, in the Django admin. Uploads,
deprecations and visibility changes are recorded in the audit log. Documents can still be
managed on an archived project.

(app-settings-consent)=
## Consent linking

Each participant consent carries the free-text name of the information sheet it was given
under. **Consent linking** connects those names to the versions you keep under Documents.

The section lists the project's distinct participant-information labels, how many consents use
each, and a drop-down of the project's participant information versions. Choose a version and
**Save** to map the label. Every consent with that label then shows the version's label,
number and valid-from. Whoever may see the consent sees the link, but downloading the file
still follows the document's visibility.

- Labels that differ only in case or spacing count as the same label.
- Unmapped labels are flagged. Unmapped consents simply have no link.
- You are warned, not blocked, when a consent was signed before the mapped version's
  valid-from or after it was deprecated.
- Deprecated versions can be mapped, and deprecating a version doesn't remove mappings.
- The link is always derived from the label. It is recomputed whenever data loads and when
  you change a mapping (in the background for very large projects). The original text is
  never changed and there is no per-participant override.

PIs, Admins, staff and Superusers manage mappings. They can't be changed while the project is
archived.
