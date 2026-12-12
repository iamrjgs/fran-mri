"""Read DICOM headers and group files into studies and series."""
from __future__ import annotations

import hashlib
import logging
import os
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pydicom

log = logging.getLogger(__name__)

_IMAGE_TAGS = [
    "StudyInstanceUID", "SeriesInstanceUID", "SOPInstanceUID", "Modality", "StudyDate", "StudyTime",
    "SeriesDate", "AcquisitionDate", "StudyDescription", "SeriesDescription", "ProtocolName",
    "SequenceName", "SeriesNumber", "InstanceNumber", "ImageType", "MRAcquisitionType",
    "SliceThickness", "PixelSpacing", "EchoTime", "RepetitionTime", "InversionTime",
    "ContrastBolusAgent", "ConvolutionKernel", "ImagePositionPatient", "ImageOrientationPatient",
    "Rows", "Columns", "NumberOfFrames", "MagneticFieldStrength", "Manufacturer",
    "ManufacturerModelName", "AcquisitionNumber", "TemporalPositionIdentifier",
    "DiffusionBValue", "EchoNumbers",
]


@dataclass
class DicomFile:
    path: Path
    ds: Any  # pydicom Dataset (no pixel data)


@dataclass
class Series:
    uid: str
    files: list[DicomFile] = field(default_factory=list)

    @property
    def first(self):
        return self.files[0].ds


@dataclass
class Study:
    uid: str
    modality: str
    series: dict[str, Series] = field(default_factory=dict)

    @property
    def first(self):
        return next(iter(self.series.values())).first

    @property
    def date(self) -> str:
        ds = self.first
        d = str(getattr(ds, "StudyDate", "") or getattr(ds, "SeriesDate", "") or getattr(ds, "AcquisitionDate", "") or "")
        if len(d) == 8 and d.isdigit():
            return f"{d[:4]}-{d[4:6]}-{d[6:]}"
        return "0000-00-00"

    @property
    def key(self) -> str:
        return study_key(self.date, self.uid, self.modality)


def study_key(date: str, study_uid: str, modality: str) -> str:
    h = hashlib.sha1(f"{study_uid}|{modality}".encode()).hexdigest()[:8]
    return f"{date}_{h}"


def read_header(path: Path):
    """Return a header-only Dataset, or None if the file is not an image DICOM we can use."""
    try:
        ds = pydicom.dcmread(str(path), stop_before_pixels=True, force=True, specific_tags=_IMAGE_TAGS)
    except Exception:
        return None
    if not getattr(ds, "SeriesInstanceUID", None) or not getattr(ds, "StudyInstanceUID", None):
        return None
    if not getattr(ds, "Rows", None):
        return None  # no image (structured reports, DICOMDIR, presentation states...)
    return ds


def iter_files(root: Path):
    if root.is_file():
        yield root
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            if name.startswith(".") or name.upper() == "DICOMDIR":
                continue
            yield Path(dirpath) / name


def scan(root: Path) -> dict[tuple[str, str], Study]:
    """Group every usable CT/MR DICOM under root by (StudyInstanceUID, Modality)."""
    studies: dict[tuple[str, str], Study] = {}
    skipped = defaultdict(int)
    for path in iter_files(root):
        ds = read_header(path)
        if ds is None:
            skipped["not image DICOM"] += 1
            continue
        mod = str(getattr(ds, "Modality", "")).upper()
        if mod not in ("CT", "MR"):
            skipped[f"modality {mod or '?'}"] += 1
            continue
        k = (str(ds.StudyInstanceUID), mod)
        st = studies.setdefault(k, Study(uid=k[0], modality=mod))
        st.series.setdefault(str(ds.SeriesInstanceUID), Series(uid=str(ds.SeriesInstanceUID))).files.append(
            DicomFile(path=path, ds=ds)
        )
    if skipped:
        log.info("scan %s skipped: %s", root, dict(skipped))
    return studies


def _f(v) -> float | None:
    try:
        if v is None or v == "":
            return None
        if isinstance(v, (list, tuple, pydicom.multival.MultiValue)):
            v = v[0]
        return float(v)
    except (TypeError, ValueError):
        return None


def orientation(ds) -> str | None:
    iop = getattr(ds, "ImageOrientationPatient", None)
    if not iop or len(iop) != 6:
        return None
    normal = np.cross(np.array(iop[:3], float), np.array(iop[3:], float))
    axis = int(np.argmax(np.abs(normal)))
    if abs(normal[axis]) < 0.8:
        return "oblique"
    return ("sagittal", "coronal", "axial")[axis]


def series_summary(series: Series) -> dict[str, Any]:
    ds = series.first
    ps = getattr(ds, "PixelSpacing", None)
    n_frames = int(getattr(ds, "NumberOfFrames", 1) or 1)
    n_slices = len(series.files) if n_frames == 1 else n_frames
    return {
        "uid": series.uid,
        "number": int(_f(getattr(ds, "SeriesNumber", None)) or 0),
        "description": str(getattr(ds, "SeriesDescription", "") or ""),
        "protocol": str(getattr(ds, "ProtocolName", "") or ""),
        "sequence_name": str(getattr(ds, "SequenceName", "") or ""),
        "image_type": [str(x) for x in (getattr(ds, "ImageType", None) or [])],
        "mr_acquisition_type": str(getattr(ds, "MRAcquisitionType", "") or ""),
        "slice_thickness": _f(getattr(ds, "SliceThickness", None)),
        "pixel_spacing": [_f(ps[0]), _f(ps[1])] if ps and len(ps) == 2 else [None, None],
        "te": _f(getattr(ds, "EchoTime", None)),
        "tr": _f(getattr(ds, "RepetitionTime", None)),
        "ti": _f(getattr(ds, "InversionTime", None)),
        "contrast_agent": str(getattr(ds, "ContrastBolusAgent", "") or ""),
        "kernel": " ".join(str(x) for x in (getattr(ds, "ConvolutionKernel", None) or []))
        if isinstance(getattr(ds, "ConvolutionKernel", None), (list, pydicom.multival.MultiValue))
        else str(getattr(ds, "ConvolutionKernel", "") or ""),
        "orientation": orientation(ds),
        "n_files": len(series.files),
        "n_slices": n_slices,
        "rows": int(getattr(ds, "Rows", 0) or 0),
        "columns": int(getattr(ds, "Columns", 0) or 0),
        "manufacturer": str(getattr(ds, "Manufacturer", "") or ""),
        "field_strength": _f(getattr(ds, "MagneticFieldStrength", None)),
    }


def study_summary(study: Study) -> dict[str, Any]:
    ds = study.first
    return {
        "key": study.key,
        "modality": study.modality,
        "study_uid": study.uid,
        "date": study.date,
        "time": str(getattr(ds, "StudyTime", "") or "")[:6],
        "description": str(getattr(ds, "StudyDescription", "") or ""),
        "manufacturer": str(getattr(ds, "Manufacturer", "") or ""),
        "model": str(getattr(ds, "ManufacturerModelName", "") or ""),
    }
