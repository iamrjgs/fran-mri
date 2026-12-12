"""Render slices of the segmented volume (with optional label overlay) to PNG."""
from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

import numpy as np
import SimpleITK as sitk
from PIL import Image

from . import labels as L

PLANES = ("axial", "coronal", "sagittal")


@lru_cache(maxsize=12)
def _load(path: str, mtime: float) -> np.ndarray:
    """Load a volume reoriented to LPS so array axes are [S, P, L] (z, y, x)."""
    img = sitk.ReadImage(path)
    if img.GetDimension() == 4:
        size = list(img.GetSize())
        size[3] = 0
        img = sitk.Extract(img, size, [0, 0, 0, 0])
    img = sitk.DICOMOrient(img, "LPS")
    return sitk.GetArrayFromImage(img)


def load(path: Path) -> np.ndarray:
    return _load(str(path), path.stat().st_mtime)


def _take(vol: np.ndarray, plane: str, index: int) -> np.ndarray:
    """2D slice in radiological display convention (patient right on screen left)."""
    if plane == "axial":
        return vol[index]                    # rows: anterior->posterior, cols: right->left
    if plane == "coronal":
        return vol[::-1, index, :]           # rows: superior->inferior, cols: right->left
    return vol[::-1, :, index]               # sagittal: rows: sup->inf, cols: anterior->posterior


def n_slices(vol: np.ndarray, plane: str) -> int:
    return vol.shape[PLANES.index(plane)]


def centroid_index(seg: np.ndarray, plane: str, label_ids: list[int] | None) -> int:
    mask = np.isin(seg, label_ids) if label_ids else seg > 0
    axis = PLANES.index(plane)
    if not mask.any():
        return seg.shape[axis] // 2
    other = tuple(a for a in range(3) if a != axis)
    profile = mask.sum(axis=other)
    return int(round(float(np.average(np.arange(len(profile)), weights=profile))))


def window(img: np.ndarray, modality: str, ref: np.ndarray | None = None) -> np.ndarray:
    if modality == "CT" and (ref if ref is not None else img).max() > 300:
        lo, hi = 0.0, 80.0  # values look like Hounsfield units: brain window (W80 / L40)
    else:
        sample = ref if ref is not None else img
        nz = sample[sample > 0]
        if nz.size == 0:
            nz = sample.ravel()
        lo, hi = np.percentile(nz, [0.5, 99.5])
    out = np.clip((img.astype(np.float32) - lo) / max(hi - lo, 1e-6), 0, 1)
    return (out * 255).astype(np.uint8)


_LUT = None


def _lut() -> np.ndarray:
    global _LUT
    if _LUT is None:
        lut = np.zeros((3000, 3), np.uint8)
        for i in range(1, 3000):
            lut[i] = L.color(i)
        _LUT = lut
    return _LUT


def render(image_path: Path, seg_path: Path | None, modality: str, plane: str, index: int | None,
           highlight: list[int] | None, overlay: bool, opacity: float, size: int | None = None
           ) -> tuple[bytes, int, int]:
    """Return (png_bytes, index_used, n_slices)."""
    vol = load(image_path)
    seg = load(seg_path) if seg_path is not None and seg_path.exists() else None
    if seg is not None and seg.shape != vol.shape:
        seg = None  # should not happen: SynthSeg's --resample output matches the segmentation grid
    n = n_slices(vol, plane)
    if index is None or index < 0:
        index = centroid_index(seg, plane, highlight) if seg is not None else n // 2
    index = int(np.clip(index, 0, n - 1))
    gray = window(_take(vol, plane, index), modality, ref=vol[::4, ::4, ::4])
    rgb = np.repeat(gray[..., None], 3, axis=2).astype(np.float32)
    if overlay and seg is not None:
        lab = _take(seg, plane, index).astype(np.int64)
        lab = np.where((lab >= 0) & (lab < 3000), lab, 0)
        mask = lab > 0
        if highlight:
            mask &= np.isin(lab, highlight)
        colors = _lut()[lab].astype(np.float32)
        a = float(np.clip(opacity, 0, 1))
        rgb[mask] = (1 - a) * rgb[mask] + a * colors[mask]
    im = Image.fromarray(rgb.astype(np.uint8))
    if size:
        scale = size / max(im.size)
        im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.BILINEAR)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue(), index, n
