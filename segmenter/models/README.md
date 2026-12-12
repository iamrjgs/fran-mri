# SynthSeg model weights

The weights aren't in git (they're large, and they're the author's to distribute). Download them once:

1. Open the author's download link (from
   [BBillot/SynthSeg issue #114](https://github.com/BBillot/SynthSeg/issues/114)):
   <https://mitprod-my.sharepoint.com/:u:/g/personal/bbillot_mit_edu/Ebqxo6YgUmBJkOML0m8NSXgBrhaHG7iqClFXRXPinS6FGw?e=DzKf1p>
2. Unzip it and copy the `.h5` files into this folder:

   | file | used for | required |
   |------|----------|----------|
   | `synthseg_2.0.h5` | standard model (`SYNTHSEG_ROBUST=0`) | yes |
   | `synthseg_robust_2.0.h5` | robust model (default) | yes |
   | `synthseg_parc_2.0.h5` | cortical parcellation | yes |
   | `synthseg_qc_2.0.h5` | QC scores | yes |
   | `synthseg_1.0.h5` | SynthSeg 1.0 (not used) | no |

3. Build: `docker compose build segmenter`. The build stops with a clear message if a file is missing.

`*.h5` files here are git-ignored.
