"""SynthSeg worker.

Polls data/jobs/pending for job files written by the app, runs mri_synthseg on CPU,
and moves each job to jobs/done or jobs/failed. Standard library only, so it runs under
FreeSurfer's bundled Python. Keep it compatible with Python 3.8.
"""
import json
import os
import shutil
import subprocess
import sys
import time
import traceback

DATA = os.environ.get("FRAN_DATA", "/data")
JOBS = os.path.join(DATA, "jobs")
POLL = float(os.environ.get("FRAN_POLL_SECONDS", "5"))
THREADS = int(os.environ.get("SYNTHSEG_THREADS", "4"))
ROBUST = os.environ.get("SYNTHSEG_ROBUST", "1") == "1"
PARC = os.environ.get("SYNTHSEG_PARC", "1") == "1"


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


def ensure_dirs():
    for sub in ("pending", "running", "done", "failed"):
        os.makedirs(os.path.join(JOBS, sub), exist_ok=True)


def recover_stale():
    """Jobs left in running/ by a previous crash go back to pending/."""
    running = os.path.join(JOBS, "running")
    for name in os.listdir(running):
        os.replace(os.path.join(running, name), os.path.join(JOBS, "pending", name))
        log("re-queued stale job " + name)


def write_status(outdir, state, **extra):
    status_path = os.path.join(outdir, "status.json")
    status = {}
    if os.path.exists(status_path):
        try:
            with open(status_path) as f:
                status = json.load(f)
        except ValueError:
            status = {}
    status.update(extra)
    status["state"] = state
    status["updated"] = time.time()
    tmp = status_path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(status, f, indent=2)
    os.replace(tmp, status_path)


def run_job(job):
    outdir = job["outdir"]
    cmd = [
        "mri_synthseg",
        "--i", job["input"],
        "--o", os.path.join(outdir, "segmentation.nii.gz"),
        "--vol", os.path.join(outdir, "synthseg_volumes.csv"),
        "--qc", os.path.join(outdir, "synthseg_qc.csv"),
        "--resample", os.path.join(outdir, "resampled.nii.gz"),
        "--threads", str(job.get("threads", THREADS)),
        "--cpu",
    ]
    if job.get("robust", ROBUST):
        cmd.append("--robust")
    if job.get("parc", PARC):
        cmd.append("--parc")
    log("running: " + " ".join(cmd))
    with open(os.path.join(outdir, "synthseg.log"), "w") as logf:
        started = time.time()
        rc = subprocess.call(cmd, stdout=logf, stderr=subprocess.STDOUT)
    return rc, time.time() - started


def main():
    if not shutil.which("mri_synthseg"):
        log("mri_synthseg not found on PATH; is FreeSurfer set up?")
        sys.exit(1)
    if not os.path.exists(os.environ.get("FS_LICENSE", "")):
        log("WARNING: FreeSurfer license not found at $FS_LICENSE; mri_synthseg may refuse to run.")
    ensure_dirs()
    recover_stale()
    log("worker ready (threads=%d robust=%s parc=%s)" % (THREADS, ROBUST, PARC))
    while True:
        pending = sorted(os.listdir(os.path.join(JOBS, "pending")))
        if not pending:
            time.sleep(POLL)
            continue
        name = pending[0]
        src = os.path.join(JOBS, "pending", name)
        run_path = os.path.join(JOBS, "running", name)
        try:
            os.replace(src, run_path)
        except OSError:
            continue  # app rewrote or removed it; try again next loop
        try:
            with open(run_path) as f:
                job = json.load(f)
            write_status(job["outdir"], "segmenting", started=time.time())
            rc, seconds = run_job(job)
            ok = rc == 0 and os.path.exists(os.path.join(job["outdir"], "segmentation.nii.gz"))
            job["seconds"] = round(seconds, 1)
            job["returncode"] = rc
            dest = "done" if ok else "failed"
            with open(run_path, "w") as f:
                json.dump(job, f, indent=2)
            os.replace(run_path, os.path.join(JOBS, dest, name))
            if not ok:
                write_status(job["outdir"], "failed", error="mri_synthseg exited with code %d; see synthseg.log" % rc)
            log("%s %s in %.0fs" % (name, dest, seconds))
        except Exception:
            log("job %s crashed:\n%s" % (name, traceback.format_exc()))
            try:
                os.replace(run_path, os.path.join(JOBS, "failed", name))
            except OSError:
                pass


if __name__ == "__main__":
    main()
