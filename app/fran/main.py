"""FastAPI app: upload, pipeline status, volumes and slice images for the dashboard."""
from __future__ import annotations

import logging
import re
import shutil
import threading
import time
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config as C
from . import imaging
from . import labels as L
from . import pipeline as P

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
STATIC = Path(__file__).resolve().parent.parent / "static"
_KEY = re.compile(r"^\d{4}-\d{2}-\d{2}_[0-9a-f]{8}$")


@asynccontextmanager
async def lifespan(_app):
    C.ensure_layout()
    stop = threading.Event()
    t = threading.Thread(target=P.run_forever, args=(stop,), daemon=True, name="pipeline")
    t.start()
    yield
    stop.set()


app = FastAPI(title="fran-mri", lifespan=lifespan)


def _check(mod: str, key: str) -> None:
    if mod not in C.MODALITIES or not _KEY.match(key):
        raise HTTPException(404, "unknown study")
    if not (C.NRRD / mod / key / "study.json").exists():
        raise HTTPException(404, "unknown study")


def _study_row(mod: str, key: str) -> dict:
    m = P.read_json(C.NRRD / mod / key / "study.json", {}) or {}
    st = P.read_json(C.SEG / mod / key / "status.json", {}) or {}
    return {
        "key": key, "modality": mod, "date": m.get("date"), "description": m.get("description"),
        "n_series": len(m.get("series", [])), "state": st.get("state", "new"), "error": st.get("error"),
        "source_uid": st.get("source_uid"), "source_description": st.get("source_description"),
        "source_reason": st.get("source_reason"), "qc_min": st.get("qc_min"), "seconds": st.get("seconds"),
        "override": bool(m.get("override_uid")),
    }


def _all_studies() -> list[dict]:
    rows = []
    for mod in C.MODALITIES:
        root = C.NRRD / mod
        if root.exists():
            rows += [_study_row(mod, d.name) for d in root.iterdir() if (d / "study.json").exists()]
    return sorted(rows, key=lambda r: (r["date"] or "", r["modality"]))


@app.get("/api/studies")
def studies():
    return _all_studies()


@app.get("/api/status")
def status():
    q = {sub: len(list((C.JOBS / sub).glob("*.json"))) for sub in ("pending", "running")}
    inbox = [p.name for p in C.INBOX.iterdir() if not p.name.startswith(".")] if C.INBOX.exists() else []
    return {"queue": q, "inbox": inbox, "time": time.time()}


@app.get("/api/studies/{mod}/{key}")
def study(mod: str, key: str):
    _check(mod, key)
    m = P.read_json(C.NRRD / mod / key / "study.json")
    vols = P.read_json(C.SEG / mod / key / "volumes.json")
    return {"row": _study_row(mod, key), "manifest": m,
            "volumes": {"icv_mm3": vols["icv_mm3"], "qc": vols["qc"], "qc_min": vols["qc_min"]} if vols else None}


class SeriesChoice(BaseModel):
    uid: str | None = None


@app.post("/api/studies/{mod}/{key}/series")
def choose_series(mod: str, key: str, choice: SeriesChoice):
    """Override the automatic series choice (uid=null returns to automatic) and re-segment."""
    _check(mod, key)
    try:
        P.set_override(mod, key, choice.uid)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _study_row(mod, key)


@app.post("/api/studies/{mod}/{key}/resegment")
def resegment(mod: str, key: str):
    _check(mod, key)
    with P.LOCK:
        P.choose_and_queue(mod, key, force=True)
    return _study_row(mod, key)


@app.get("/api/structures")
def structures():
    return L.structures()


@app.get("/api/volumes")
def volumes(ids: str = Query(..., description="comma-separated structure ids, e.g. g:Hippocampus (both),l:17"),
            normalize: str = Query("none", pattern="^(none|icv)$")):
    wanted = [i for i in ids.split(",") if i]
    resolved = {i: L.resolve(i) for i in wanted}
    out: dict[str, list] = {m: [] for m in C.MODALITIES}
    for row in _all_studies():
        if row["state"] != "done":
            continue
        v = P.read_json(C.SEG / row["modality"] / row["key"] / "volumes.json")
        if not v:
            continue
        lab = {int(k): val for k, val in v["labels_mm3"].items()}
        icv = v.get("icv_mm3") or None
        values = {}
        for sid, ids_ in resolved.items():
            mm3 = sum(lab.get(i, 0.0) for i in ids_)
            if normalize == "icv":
                values[sid] = round(100.0 * mm3 / icv, 4) if icv else None
            else:
                values[sid] = round(mm3 / 1000.0, 3)  # mL
        out[row["modality"]].append({"key": row["key"], "date": row["date"], "qc_min": v.get("qc_min"),
                                     "icv_ml": round(icv / 1000.0, 1) if icv else None,
                                     "source": row["source_description"], "values": values})
    return {"unit": "% ICV" if normalize == "icv" else "mL", "series": out}


@app.get("/api/slice/{mod}/{key}.png")
def slice_png(mod: str, key: str, plane: str = Query("axial", pattern="^(axial|coronal|sagittal)$"),
              index: int = -1, overlay: bool = True, highlight: str = "", opacity: float = 0.45,
              size: int | None = Query(None, ge=32, le=1024)):
    _check(mod, key)
    seg_dir = C.SEG / mod / key
    image = seg_dir / "resampled.nii.gz"
    if not image.exists():
        image = seg_dir / "input.nii.gz"  # not segmented yet: show the selected input
    if not image.exists():
        raise HTTPException(404, "no image yet")
    hl = sorted({i for sid in highlight.split(",") if sid for i in L.resolve(sid)})
    png, idx, n = imaging.render(image, seg_dir / "segmentation.nii.gz" if image.name == "resampled.nii.gz" else None,
                                 mod, plane, index, hl or None, overlay, opacity, size)
    return Response(png, media_type="image/png",
                    headers={"X-Index": str(idx), "X-Slices": str(n), "Cache-Control": "no-store"})


@app.get("/api/labels")
def label_table():
    return [{"id": i, "name": n, "color": c} for i, (n, c) in sorted(L.LABELS.items())]


_SAFE_PART = re.compile(r"[^A-Za-z0-9._ -]+")


@app.post("/api/upload")
async def upload(files: list[UploadFile] = File(...)):
    """Accept DICOM files (folder upload keeps relative paths) and/or .zip archives."""
    dest = C.INBOX / f".upload_{time.strftime('%Y%m%d-%H%M%S')}_{int(time.time() * 1000) % 1000:03d}"
    dest.mkdir(parents=True)
    n = 0
    for uf in files:
        parts = [_SAFE_PART.sub("_", p) for p in Path(uf.filename or f"file{n}").parts if p not in ("", ".", "..", "/")]
        target = dest.joinpath(*(parts or [f"file{n}"]))
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("wb") as f:
            shutil.copyfileobj(uf.file, f, length=1 << 20)
        if target.suffix.lower() == ".zip":
            with zipfile.ZipFile(target) as z:
                for member in z.infolist():
                    mparts = [_SAFE_PART.sub("_", p) for p in Path(member.filename).parts
                              if p not in ("", ".", "..", "/")]
                    if member.is_dir() or not mparts:
                        continue
                    out = target.with_suffix("").joinpath(*mparts)
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(member) as src, out.open("wb") as dst:
                        shutil.copyfileobj(src, dst, length=1 << 20)
            target.unlink()
        n += 1
    # Hidden while writing; renaming makes it visible to the pipeline in one step.
    final = C.INBOX / dest.name.lstrip(".")
    dest.rename(final)
    return {"received": n, "folder": final.name}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
