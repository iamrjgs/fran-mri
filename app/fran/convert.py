"""Convert a DICOM series to a SimpleITK image and write NRRD/NIfTI."""
from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import SimpleITK as sitk

from .dicom_index import Series

log = logging.getLogger(__name__)


def safe_name(text: str, maxlen: int = 60) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_")
    return (s or "series")[:maxlen]


def series_filename(summary: dict) -> str:
    return f"{summary['number']:04d}_{safe_name(summary['description'] or summary['protocol'])}"


def _order_key(ds):
    def num(name):
        try:
            return float(getattr(ds, name, 0) or 0)
        except (TypeError, ValueError):
            return 0.0
    return (num("AcquisitionNumber"), num("TemporalPositionIdentifier"), num("DiffusionBValue"),
            num("EchoNumbers"), num("InstanceNumber"))


def _volumes_from_files(series: Series) -> list[list[str]]:
    """Split a single-frame series into lists of file paths, one list per 3D volume."""
    files = [f for f in series.files if getattr(f.ds, "ImagePositionPatient", None) is not None]
    if not files:
        return []
    # Keep the dominant orientation (drops stray 3-plane localizer frames, etc).
    iops = Counter(tuple(round(float(v), 3) for v in f.ds.ImageOrientationPatient) for f in files
                   if getattr(f.ds, "ImageOrientationPatient", None))
    if not iops:
        return []
    iop = np.array(iops.most_common(1)[0][0])
    files = [f for f in files if getattr(f.ds, "ImageOrientationPatient", None)
             and tuple(round(float(v), 3) for v in f.ds.ImageOrientationPatient) == tuple(iop)]
    normal = np.cross(iop[:3], iop[3:])
    by_pos: dict[float, list] = defaultdict(list)
    for f in files:
        d = round(float(np.dot(normal, np.array(f.ds.ImagePositionPatient, float))), 2)
        by_pos[d].append(f)
    positions = sorted(by_pos)
    counts = Counter(len(v) for v in by_pos.values())
    k = counts.most_common(1)[0][0]
    if len(counts) > 1:
        log.warning("series %s: uneven repeats per slice position %s; keeping positions with %d",
                    series.uid, dict(counts), k)
        positions = [p for p in positions if len(by_pos[p]) == k]
    for p in positions:
        by_pos[p].sort(key=lambda f: _order_key(f.ds))
    return [[str(by_pos[p][i].path) for p in positions] for i in range(k)]


def read_series(series: Series, min_slices: int = 10) -> sitk.Image | None:
    """Return a 3D image, or a 4D image for multi-volume series, or None if not convertible."""
    first = series.first
    n_frames = int(getattr(first, "NumberOfFrames", 1) or 1)
    try:
        if n_frames > 1:
            img = sitk.ReadImage(str(series.files[0].path))
            return img if img.GetDimension() >= 3 and img.GetSize()[2] >= min_slices else None
        vols = _volumes_from_files(series)
        if not vols or len(vols[0]) < min_slices:
            return None
        images = []
        for paths in vols:
            reader = sitk.ImageSeriesReader()
            reader.SetFileNames(paths)
            reader.MetaDataDictionaryArrayUpdateOff()
            images.append(reader.Execute())
        if len(images) == 1:
            return images[0]
        images = [im for im in images if im.GetSize() == images[0].GetSize()]
        return sitk.JoinSeries(images)
    except Exception as e:  # noqa: BLE001 - any GDCM/ITK failure means "not convertible"
        log.warning("could not convert series %s: %s", series.uid, e)
        return None


def first_volume(img: sitk.Image) -> sitk.Image:
    if img.GetDimension() == 4:
        size = list(img.GetSize())
        size[3] = 0
        return sitk.Extract(img, size, [0, 0, 0, 0])
    return img


def write_image(img: sitk.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(".tmp_" + path.name)
    sitk.WriteImage(img, str(tmp), useCompression=True)
    tmp.replace(path)
