import os
from pathlib import Path

DATA = Path(os.environ.get("FRAN_DATA", "/data"))
POLL_SECONDS = float(os.environ.get("FRAN_POLL_SECONDS", "5"))
SETTLE_SECONDS = float(os.environ.get("FRAN_SETTLE_SECONDS", "15"))

MODALITIES = ("CT", "MR")

DICOM = DATA / "dicom"
INBOX = DICOM / "inbox"
NRRD = DATA / "nrrd"
SEG = DATA / "seg"
JOBS = DATA / "jobs"

# A series needs at least this many slices to be converted to a volume.
MIN_SLICES = 10


def ensure_layout() -> None:
    INBOX.mkdir(parents=True, exist_ok=True)
    for mod in MODALITIES:
        (DICOM / mod).mkdir(parents=True, exist_ok=True)
        (NRRD / mod).mkdir(parents=True, exist_ok=True)
        (SEG / mod).mkdir(parents=True, exist_ok=True)
    for sub in ("pending", "running", "done", "failed"):
        (JOBS / sub).mkdir(parents=True, exist_ok=True)
