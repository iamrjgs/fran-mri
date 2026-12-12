"""Ingest -> convert -> select -> queue segmentation -> collect volumes.

Runs in one background thread inside the app container. The segmentation itself happens in the
`segmenter` container; the two talk through job files in data/jobs/.
"""
from __future__ import annotations

import csv
import json
import logging
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import SimpleITK as sitk

from . import config as C
from .convert import first_volume, read_series, series_filename, write_image
from .dicom_index import Study, scan, series_summary, study_summary
from .series_select import rank_series

log = logging.getLogger(__name__)
LOCK = threading.RLock()
MARKER = ".fran_ingested"
_last_sig: dict[str, tuple] = {}


# ---------------------------------------------------------------- small helpers

def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        return default


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(".tmp_" + path.name)
    tmp.write_text(json.dumps(obj, indent=2, default=str))
    tmp.replace(path)


def set_status(mod: str, key: str, state: str, **extra) -> dict:
    p = C.SEG / mod / key / "status.json"
    st = read_json(p, {}) or {}
    st.update(extra)
    st["state"] = state
    st["updated"] = time.time()
    write_json(p, st)
    return st


def signature(path: Path) -> tuple:
    n, size, mtime = 0, 0, 0.0
    if path.is_file():
        s = path.stat()
        return (1, s.st_size, s.st_mtime)
    for dirpath, dirnames, filenames in os.walk(path):
        for f in filenames:
            if f == MARKER:
                continue
            try:
                s = os.stat(os.path.join(dirpath, f))
            except FileNotFoundError:
                continue
            n += 1
            size += s.st_size
            mtime = max(mtime, s.st_mtime)
    return (n, size, mtime)


def is_settled(path: Path) -> bool:
    """True once a folder has stopped changing (so we don't ingest a half-finished copy)."""
    sig = signature(path)
    prev = _last_sig.get(str(path))
    _last_sig[str(path)] = sig
    return sig[0] > 0 and sig == prev and time.time() - sig[2] >= C.SETTLE_SECONDS


# ---------------------------------------------------------------- ingest

def process_inbox() -> None:
    for entry in sorted(C.INBOX.iterdir()):
        if entry.name.startswith(".") or not is_settled(entry):
            continue
        log.info("sorting inbox item %s", entry.name)
        touched: set[Path] = set()
        for (_, mod), study in scan(entry).items():
            dest_root = C.DICOM / mod / study.key
            for s in study.series.values():
                sub = dest_root / series_filename(series_summary(s))
                sub.mkdir(parents=True, exist_ok=True)
                for f in s.files:
                    target = sub / f"{getattr(f.ds, 'SOPInstanceUID', f.path.name)}.dcm"
                    if target.exists():
                        f.path.unlink(missing_ok=True)
                    else:
                        shutil.move(str(f.path), str(target))
            touched.add(dest_root)
        _cleanup_inbox_entry(entry)
        for d in touched:
            _last_sig.pop(str(d), None)
            ingest_folder(d)


def _cleanup_inbox_entry(entry: Path) -> None:
    if entry.is_dir():
        for dirpath, _, _ in sorted(os.walk(entry), reverse=True):
            try:
                os.rmdir(dirpath)
            except OSError:
                pass
    if entry.exists():  # leftovers that weren't CT/MR image DICOM
        unused = C.INBOX / ".unused"
        unused.mkdir(exist_ok=True)
        shutil.move(str(entry), str(unused / f"{int(time.time())}_{entry.name}"))
        log.info("moved non-CT/MR leftovers of %s to inbox/.unused", entry.name)


def process_modality_folders() -> None:
    """Pick up study folders copied straight into dicom/CT or dicom/MR (or that changed)."""
    for mod in C.MODALITIES:
        for d in sorted((C.DICOM / mod).iterdir()):
            if not d.is_dir() or d.name.startswith("."):
                continue
            marker = read_json(d / MARKER)
            if marker and tuple(marker.get("signature", ())) == signature(d):
                continue
            if is_settled(d):
                ingest_folder(d)


def ingest_folder(folder: Path) -> None:
    with LOCK:
        studies = scan(folder)
        for study in studies.values():
            try:
                ingest_study(study, folder)
            except Exception:
                log.exception("ingest failed for %s in %s", study.key, folder)
                set_status(study.modality, study.key, "failed", error="ingest/conversion failed; see app logs")
        write_json(folder / MARKER, {"signature": list(signature(folder)), "time": time.time(),
                                     "studies": [s.key for s in studies.values()]})


def ingest_study(study: Study, raw_dir: Path) -> None:
    mod, key = study.modality, study.key
    out = C.NRRD / mod / key
    manifest_path = out / "study.json"
    manifest = read_json(manifest_path) or {**study_summary(study), "series": []}
    manifest.setdefault("raw_dirs", [])
    if str(raw_dir) not in manifest["raw_dirs"]:
        manifest["raw_dirs"].append(str(raw_dir))
    known = {s["uid"]: s for s in manifest["series"]}
    set_status(mod, key, "converting")
    for s in study.series.values():
        if s.uid in known and known[s.uid].get("n_files") == len(s.files) and known[s.uid].get("file"):
            continue
        summ = series_summary(s)
        img = read_series(s, C.MIN_SLICES)
        if img is None:
            summ["converted"] = False
        else:
            fname = series_filename(summ) + ".nrrd"
            write_image(img, out / fname)
            summ.update(converted=True, file=fname, size=list(img.GetSize()),
                        spacing=[round(x, 4) for x in img.GetSpacing()],
                        n_volumes=img.GetSize()[3] if img.GetDimension() == 4 else 1)
        known[s.uid] = summ
        log.info("%s/%s series %s %r: %s", mod, key, summ["number"], summ["description"],
                 "converted" if summ["converted"] else "skipped")
    manifest["series"] = sorted(known.values(), key=lambda s: s["number"])
    ranked = rank_series(mod, manifest["series"])
    manifest["auto_selected_uid"] = ranked[0]["uid"] if ranked else None
    write_json(manifest_path, manifest)
    choose_and_queue(mod, key)


def selected_series(manifest: dict) -> dict | None:
    uid = manifest.get("override_uid") or manifest.get("auto_selected_uid")
    return next((s for s in manifest["series"] if s["uid"] == uid and s.get("file")), None)


def choose_and_queue(mod: str, key: str, force: bool = False) -> None:
    manifest = read_json(C.NRRD / mod / key / "study.json")
    sel = selected_series(manifest) if manifest else None
    if sel is None:
        set_status(mod, key, "no_suitable_series",
                   error="No series suitable for segmentation (all excluded or not convertible).")
        return
    status = read_json(C.SEG / mod / key / "status.json", {}) or {}
    if not force and status.get("source_uid") == sel["uid"] and status.get("state") in (
            "queued", "segmenting", "done"):
        return
    enqueue(mod, key, sel)


def enqueue(mod: str, key: str, series: dict) -> None:
    seg = C.SEG / mod / key
    seg.mkdir(parents=True, exist_ok=True)
    for name in ("segmentation.nii.gz", "segmentation.nrrd", "resampled.nii.gz", "synthseg_volumes.csv",
                 "synthseg_qc.csv", "volumes.json", "synthseg.log"):
        (seg / name).unlink(missing_ok=True)
    img = first_volume(sitk.ReadImage(str(C.NRRD / mod / key / series["file"])))
    write_image(img, seg / "input.nii.gz")
    job_name = f"{mod}__{key}.json"
    for sub in ("done", "failed"):
        (C.JOBS / sub / job_name).unlink(missing_ok=True)
    write_json(C.JOBS / "pending" / job_name, {
        "modality": mod, "key": key,
        "input": str(seg / "input.nii.gz"), "outdir": str(seg),
        "source_uid": series["uid"], "queued": time.time(),
    })
    set_status(mod, key, "queued", source_uid=series["uid"], source_file=series["file"],
               source_description=series["description"], source_reason=series.get("reason"), error=None)
    log.info("queued %s/%s using series %s %r", mod, key, series["number"], series["description"])


def set_override(mod: str, key: str, uid: str | None) -> None:
    with LOCK:
        p = C.NRRD / mod / key / "study.json"
        manifest = read_json(p)
        if manifest is None:
            raise KeyError(key)
        if uid and not any(s["uid"] == uid and s.get("file") for s in manifest["series"]):
            raise ValueError("series not found or not convertible")
        manifest["override_uid"] = uid or None
        write_json(p, manifest)
        choose_and_queue(mod, key, force=True)


# ---------------------------------------------------------------- results

def _read_synthseg_csv(path: Path) -> dict[str, float]:
    if not path.exists():
        return {}
    with path.open(newline="") as f:
        rows = list(csv.reader(f))
    if len(rows) < 2:
        return {}
    out = {}
    for name, val in zip(rows[0][1:], rows[1][1:]):
        try:
            out[name.strip()] = float(val)
        except ValueError:
            pass
    return out


def compute_volumes(seg_dir: Path) -> dict[str, Any]:
    seg = sitk.ReadImage(str(seg_dir / "segmentation.nii.gz"))
    arr = sitk.GetArrayViewFromImage(seg).astype(np.int32, copy=False)
    voxel_mm3 = float(np.prod(seg.GetSpacing()))
    counts = np.bincount(arr.ravel())
    labels = {int(i): round(float(c) * voxel_mm3, 1) for i, c in enumerate(counts) if c and i}
    synth = _read_synthseg_csv(seg_dir / "synthseg_volumes.csv")
    qc = _read_synthseg_csv(seg_dir / "synthseg_qc.csv")
    icv = next((v for k, v in synth.items() if "intracranial" in k.lower()), None)
    if icv is None:  # fall back to every labelled voxel
        icv = round(sum(labels.values()), 1)
    return {"labels_mm3": labels, "icv_mm3": icv, "synthseg_volumes_mm3": synth, "qc": qc,
            "qc_min": min(qc.values()) if qc else None, "voxel_mm3": voxel_mm3}


def finalize_jobs() -> None:
    for job_file in sorted((C.JOBS / "done").glob("*.json")):
        job = read_json(job_file, {}) or {}
        mod, key = job.get("modality"), job.get("key")
        seg_dir = C.SEG / str(mod) / str(key)
        try:
            vols = compute_volumes(seg_dir)
            write_json(seg_dir / "volumes.json", vols)
            write_image(sitk.ReadImage(str(seg_dir / "segmentation.nii.gz")), seg_dir / "segmentation.nrrd")
            set_status(mod, key, "done", seconds=job.get("seconds"), finished=time.time(),
                       qc_min=vols["qc_min"], error=None)
            log.info("finished %s/%s (%.0fs)", mod, key, job.get("seconds") or 0)
        except Exception as e:
            log.exception("could not finalize %s/%s", mod, key)
            set_status(mod, key, "failed", error=f"post-processing failed: {e}")
        job_file.unlink(missing_ok=True)
    for job_file in sorted((C.JOBS / "failed").glob("*.json")):
        job = read_json(job_file, {}) or {}
        st = read_json(C.SEG / str(job.get("modality")) / str(job.get("key")) / "status.json", {}) or {}
        if st.get("state") != "failed":
            set_status(job["modality"], job["key"], "failed", error="segmentation failed; see synthseg.log")
        job_file.unlink(missing_ok=True)


# ---------------------------------------------------------------- loop

def run_forever(stop: threading.Event) -> None:
    C.ensure_layout()
    log.info("pipeline watching %s", C.DATA)
    while not stop.is_set():
        try:
            process_inbox()
            process_modality_folders()
            with LOCK:
                finalize_jobs()
        except Exception:
            log.exception("pipeline loop error")
        stop.wait(C.POLL_SECONDS)
