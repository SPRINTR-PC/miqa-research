from importlib.util import find_spec

from .consent.participant_consent import fetch_participant_consent
from .dicom_handling.metadata_backfill import resanitize_dicom_metadata
from .dicom_handling.orphan_sweep import sweep_dicom_orphans
from .etl_orchestrator.tasks import (
    fan_out_etl_polls,
    poll_pipeline_binding,
    prune_etl_job_logs,
    recover_stuck_etl_jobs,
    run_etl_job,
)
from .project_data_deletion import run_project_data_deletion_task

# The OCR task needs the `ocr` dependency group (pymupdf, opencv, pytesseract), which only the OCR
# image and dev environments install. Import it only where those are present; elsewhere, enqueue by
# name: app.send_task("MiqaResearch.tasks.ocr.run_ocr_on_prom_data", queue=QUEUE_OCR). `any`, not
# `all`: a half-installed group should fail loudly on import, not be skipped.
if any(find_spec(module) for module in ("pymupdf", "cv2", "pytesseract")):
    from .ocr import run_ocr_on_prom_data
