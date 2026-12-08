# Welcome to the MIQA Research User Manual

```{toctree}
:glob:
:hidden:

src/*
```

# Table of Contents

* [The Dashboard](#app-dashboard-overview)
* [ETL Pipelines](#heading-etl-pipelines)
  * [Who can do what](#heading-etl-pipelines-access)
  * [Creating a custom script](#heading-etl-pipelines-scripts)
    * [Native scripts](#heading-etl-pipelines-native)
  * [Creating a Pipeline Binding](#heading-etl-pipelines-bindings)
    * [Editing a binding](#heading-etl-pipelines-binding-edit)
  * [What happens when a file arrives](#heading-etl-pipelines-lifecycle)
  * [Following jobs and reading logs](#heading-etl-pipelines-jobs)
  * [Retrying a failed job](#heading-etl-pipelines-retry)
  * [Defaults (Admins)](#heading-etl-pipelines-defaults)
* [API Clients](#heading-api-clients)
  * [Issuing a client](#heading-api-clients-issue)
  * [Changing, rotating and revoking](#heading-api-clients-manage)
* [Project Settings](#heading-project-settings)
  * [Who can see what](#heading-project-settings-access)
  * [General](#app-settings-general)
  * [Archiving a project](#app-settings-archive)
    * [The Archive Custodian](#heading-project-settings-custodian)
    * [Unarchiving](#heading-project-settings-unarchive)
  * [Deleting an archived project's data](#app-settings-deletion)
  * [Documents](#app-settings-documents)
  * [Consent linking](#app-settings-consent)
* [The DICOM Viewer](#heading-viewer)
  * [Who can do what](#heading-viewer-access)
  * [Opening the viewer](#heading-viewer-open)
  * [The screen](#heading-viewer-layout)
  * [Navigating the images](#heading-viewer-navigate)
    * [Three views (MPR)](#heading-viewer-volume)
  * [Measuring](#heading-viewer-measure)
  * [Fusion](#heading-viewer-fusion)
  * [Segmenting](#heading-viewer-segment)
  * [Saving](#heading-viewer-save)
    * [Unsaved work](#heading-viewer-drafts)
  * [Saved results](#heading-viewer-results)
    * [Blinded Annotation](#heading-viewer-blinding)

(app-dashboard-overview)=
# The Dashboard

The **Dashboard** lists the research projects you are part of. Select a project to open it.
