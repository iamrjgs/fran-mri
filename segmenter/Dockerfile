# Standalone SynthSeg (https://github.com/BBillot/SynthSeg), CPU only. No FreeSurfer needed.
# The upstream code supports Python 3.6 / 3.8 with TensorFlow 2.2; we follow its 3.8 pins.
FROM python:3.8-slim

ARG SYNTHSEG_REF=master

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates libgomp1 \
 && rm -rf /var/lib/apt/lists/*

RUN git clone https://github.com/BBillot/SynthSeg.git /opt/SynthSeg \
 && git -C /opt/SynthSeg checkout "$SYNTHSEG_REF" \
 && rm -rf /opt/SynthSeg/.git

# Upstream pins tensorflow-gpu==2.2.0; the plain tensorflow==2.2.0 wheel is the same code and runs on CPU.
RUN sed -i 's/^tensorflow-gpu==/tensorflow==/' /opt/SynthSeg/requirements_python3.8.txt \
 && pip install --no-cache-dir -r /opt/SynthSeg/requirements_python3.8.txt \
 && python -c "import tensorflow as tf, keras, nibabel; print('tensorflow', tf.__version__)"

# Model weights are not in git. Put the .h5 files from the author's download into segmenter/models/
# (see segmenter/models/README.md) before building.
COPY models/ /tmp/models/
RUN set -e; \
    for f in synthseg_2.0.h5 synthseg_robust_2.0.h5 synthseg_parc_2.0.h5 synthseg_qc_2.0.h5; do \
      if [ ! -f "/tmp/models/$f" ]; then \
        echo "ERROR: segmenter/models/$f is missing. See segmenter/models/README.md." >&2; exit 1; \
      fi; \
    done; \
    cp /tmp/models/*.h5 /opt/SynthSeg/models/; \
    rm -rf /tmp/models

ENV PYTHONUNBUFFERED=1 \
    TF_CPP_MIN_LOG_LEVEL=2 \
    SYNTHSEG_HOME=/opt/SynthSeg

COPY worker.py /worker/worker.py
WORKDIR /opt/SynthSeg
CMD ["python", "/worker/worker.py"]
