# fran-mri

A local web app for one person's longitudinal brain imaging (CT and MRI). You add raw DICOM.
The app sorts it, converts it to NRRD, segments the brain automatically with
[SynthSeg](https://github.com/BBillot/SynthSeg) (standalone, CPU only), and shows a dashboard of
images and structure volumes over time.

> Research/personal tool. Not a medical device. Don't use it for diagnosis.

## How it works

```
data/dicom/inbox ──► sorted to data/dicom/{CT,MR}/<study>/<series>/
                      │
                      ▼
               data/nrrd/{CT,MR}/<study>/*.nrrd   (every convertible series + study.json)
                      │  best series picked automatically
                      ▼
               data/jobs/pending ──► segmenter container (SynthSeg --robust --parc [--ct], CPU)
                      │
                      ▼
               data/seg/{CT,MR}/<study>/  segmentation (.nii.gz + .nrrd), volumes, QC
                      │
                      ▼
               dashboard: http://localhost:8080
```

Two containers share `./data`:

| service     | what it does |
|-------------|--------------|
| `app`       | FastAPI + dashboard. Watches the DICOM folders, converts series, chooses the series to segment, queues jobs, reads the results. |
| `segmenter` | Standalone SynthSeg (Python 3.8, TensorFlow 2.2) on CPU, one job at a time. CT scans get SynthSeg's `--ct` mode. |

### Why SynthSeg (and not TotalSegmentator)

* It's brain-specific, and the same model and labels work on **any MRI contrast and on CT**, so every
  timepoint gets the same structures (hippocampus, ventricles, thalamus, cortical parcels…).
* It needs no GPU: roughly 1–2 minutes per scan on a laptop CPU. The robust mode is slower.
* It outputs at 1 mm isotropic whatever the input resolution, so thick-slice clinical scans and 3D research scans can be compared.
* It produces intracranial volume (for normalization) and per-structure QC scores.

CT segmentations are less precise than MRI ones, so the dashboard plots CT and MRI separately.
TotalSegmentator could be added later as a second segmenter for structures outside the brain.

### Which series gets segmented

A full MRI protocol has many series. Each one is scored (`app/fran/series_select.py`), and the best is used:

**MRI:** 3D T1 → 3D T2 → 3D FLAIR → other 3D → 2D T2 → 2D FLAIR → 2D T1 → 2D PD.
Within a tier, original acquisitions beat reformats (MPR), non-contrast beats post-contrast and
thinner slices win. Localizers, diffusion/ADC/trace, perfusion, SWI, angio, spectroscopy and fMRI are
never used. A post-contrast 3D T1 still beats any T2.

**CT:** soft-tissue/brain kernel, thin (~1 mm) original axial images. Bone/lung kernels, scouts,
dose reports, perfusion maps, MIPs and angio series are penalized or excluded.

The dashboard shows the chosen series and the reason for each scan. In the scan viewer you can pick a
different series and re-run, or go back to the automatic choice.

## Setup

1. **Install Docker Desktop** and give it at least **8 GB of memory** (Settings → Resources).
   SynthSeg's robust model on a large scan can use more than that. If segmentation dies with exit code 137, raise the limit.
2. **Download the SynthSeg model weights** (one time). Follow
   [`segmenter/models/README.md`](segmenter/models/README.md): download the author's zip and copy the
   `.h5` files into `segmenter/models/`. They're git-ignored.
3. Optionally copy `.env.example` to `.env` and set `SYNTHSEG_THREADS` to about your core count minus one.
4. Start it:

   ```bash
   docker compose up --build -d
   ```

   The first build downloads TensorFlow and the SynthSeg code, which takes a few minutes. Then open <http://localhost:8080>.

**Apple Silicon Macs:** SynthSeg needs TensorFlow 2.2, which only exists for x86-64, so the segmenter
runs under emulation. Enable *Use Rosetta for x86/amd64 emulation* in Docker Desktop. Segmentation will
be slower but still unattended. If TensorFlow crashes on import under emulation, tell me and I'll look at
alternatives (e.g. the ONNX conversion of SynthSeg 2.0).

## Adding scans

Any of these work:

* **Upload in the dashboard:** use *Upload DICOM folder*, or *Upload files / .zip*.
* **Copy into `data/dicom/inbox/`:** anything goes, including several studies or mixed CT/MR. Files are
  sorted into `data/dicom/{CT,MR}/<study>/<series>/` by their DICOM headers. Non-CT/MR files go to `inbox/.unused/`.
* **Copy a study folder straight into `data/dicom/CT/` or `data/dicom/MR/`:** it's processed in place.

A folder is picked up once it has stopped changing for 15 s (`FRAN_SETTLE_SECONDS`). Adding files to a
known study later re-processes it. If a better series appears, it's re-segmented.

## Dashboard

* **Structures:** pick structures or combined groups (e.g. *Hippocampus (both)*, *Lateral ventricles (both)*,
  any Desikan-Killiany cortical region). Volumes are shown in mL or as % of intracranial volume.
* **Volumes over time:** one chart for MRI, one for CT. Hollow points mean a SynthSeg QC score below
  0.65 for that scan. Click a point to open the scan.
* **Images over time:** a thumbnail per scan, cut through the centre of the selected structures and coloured by them.
* **Scans:** status of every study, the series used and its QC. *View* opens a slice viewer
  (axial/coronal/sagittal, scroll or slider, overlay on/off, opacity) and the series picker.

## Output files

See [`data/README.md`](data/README.md). For each study, `seg/<MOD>/<study>/` contains:

| file | content |
|------|---------|
| `input.nii.gz` | the series that was segmented |
| `segmentation.nii.gz` / `.nrrd` | SynthSeg labels (standard FreeSurfer label IDs), 1 mm isotropic |
| `resampled.nii.gz` | input resampled to the segmentation grid (used by the viewer) |
| `synthseg_volumes.csv`, `synthseg_qc.csv` | SynthSeg's own volume and QC tables |
| `volumes.json` | per-label volumes from voxel counts, ICV and QC (used by the dashboard) |
| `status.json`, `synthseg.log` | pipeline state and the segmenter log |

The dashboard's volumes come from counting voxels in the label map. SynthSeg's CSV volumes come from soft
probabilities, so they differ slightly. Both are kept.

## Development

```bash
cd app
pip install -r requirements.txt pytest
pytest -q                                          # series-selection tests
FRAN_DATA=../data uvicorn fran.main:app --reload --port 8080
```

## Privacy

Everything runs locally. The dashboard is bound to `127.0.0.1` only, and `data/` and the model weights are
git-ignored, so imaging never ends up in the repo. The page loads Chart.js from the jsDelivr CDN. No
data is sent with that request.
