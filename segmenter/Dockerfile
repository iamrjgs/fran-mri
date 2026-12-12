# SynthSeg ships inside FreeSurfer (>= 7.3.2) as `mri_synthseg`.
# The image is large (several GB) but is pulled once.
FROM freesurfer/freesurfer:7.4.1

ENV FREESURFER_HOME=/usr/local/freesurfer \
    PYTHONUNBUFFERED=1

COPY worker.py /worker/worker.py

# fspython is FreeSurfer's bundled Python; the worker only needs the standard library.
CMD ["/bin/bash", "-c", "source $FREESURFER_HOME/SetUpFreeSurfer.sh >/dev/null && exec fspython /worker/worker.py"]
