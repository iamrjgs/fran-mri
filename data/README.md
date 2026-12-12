# data/

Everything in this folder except this file is ignored by git. It is created on first run.

```
data/
  dicom/
    inbox/        drop zone: any DICOM, any mix of studies; sorted automatically
    CT/<study>/   raw CT DICOM, one folder per study, one subfolder per series
    MR/<study>/   raw MR DICOM
  nrrd/
    CT/<study>/   every convertible series as .nrrd, plus study.json (series list + selection)
    MR/<study>/
  seg/
    CT/<study>/   input.nii.gz, segmentation.nii.gz/.nrrd, resampled.nii.gz,
    MR/<study>/   synthseg_volumes.csv, synthseg_qc.csv, volumes.json, status.json
  jobs/           queue shared by the app and the segmenter container
```

`<study>` is named `YYYY-MM-DD_<8-char hash of StudyInstanceUID>`.
