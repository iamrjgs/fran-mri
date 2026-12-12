"""SynthSeg label table (FreeSurfer label IDs) and derived structure groups."""
from __future__ import annotations

import colorsys
import hashlib

# id: (name, rgb) — colours follow FreeSurferColorLUT.txt.
ASEG = {
    2: ("Left cerebral white matter", (245, 245, 245)),
    3: ("Left cerebral cortex", (205, 62, 78)),
    4: ("Left lateral ventricle", (120, 18, 134)),
    5: ("Left inferior lateral ventricle", (196, 58, 250)),
    7: ("Left cerebellum white matter", (220, 248, 164)),
    8: ("Left cerebellum cortex", (230, 148, 34)),
    10: ("Left thalamus", (0, 118, 14)),
    11: ("Left caudate", (122, 186, 220)),
    12: ("Left putamen", (236, 13, 176)),
    13: ("Left pallidum", (12, 48, 255)),
    14: ("3rd ventricle", (204, 182, 142)),
    15: ("4th ventricle", (42, 204, 164)),
    16: ("Brainstem", (119, 159, 176)),
    17: ("Left hippocampus", (220, 216, 20)),
    18: ("Left amygdala", (103, 255, 255)),
    24: ("CSF", (60, 60, 60)),
    26: ("Left accumbens", (255, 165, 0)),
    28: ("Left ventral DC", (165, 42, 42)),
    41: ("Right cerebral white matter", (245, 245, 245)),
    42: ("Right cerebral cortex", (205, 62, 78)),
    43: ("Right lateral ventricle", (120, 18, 134)),
    44: ("Right inferior lateral ventricle", (196, 58, 250)),
    46: ("Right cerebellum white matter", (220, 248, 164)),
    47: ("Right cerebellum cortex", (230, 148, 34)),
    49: ("Right thalamus", (0, 118, 14)),
    50: ("Right caudate", (122, 186, 220)),
    51: ("Right putamen", (236, 13, 176)),
    52: ("Right pallidum", (13, 48, 255)),
    53: ("Right hippocampus", (220, 216, 20)),
    54: ("Right amygdala", (103, 255, 255)),
    58: ("Right accumbens", (255, 165, 0)),
    60: ("Right ventral DC", (165, 42, 42)),
}

# Desikan-Killiany cortical parcels produced by `--parc` (lh = 1000+i, rh = 2000+i).
DK = {
    1: "bankssts", 2: "caudal anterior cingulate", 3: "caudal middle frontal", 5: "cuneus",
    6: "entorhinal", 7: "fusiform", 8: "inferior parietal", 9: "inferior temporal",
    10: "isthmus cingulate", 11: "lateral occipital", 12: "lateral orbitofrontal", 13: "lingual",
    14: "medial orbitofrontal", 15: "middle temporal", 16: "parahippocampal", 17: "paracentral",
    18: "pars opercularis", 19: "pars orbitalis", 20: "pars triangularis", 21: "pericalcarine",
    22: "postcentral", 23: "posterior cingulate", 24: "precentral", 25: "precuneus",
    26: "rostral anterior cingulate", 27: "rostral middle frontal", 28: "superior frontal",
    29: "superior parietal", 30: "superior temporal", 31: "supramarginal", 32: "frontal pole",
    33: "temporal pole", 34: "transverse temporal", 35: "insula",
}


def _hash_color(i: int) -> tuple[int, int, int]:
    h = int(hashlib.md5(str(i).encode()).hexdigest()[:4], 16) / 0xFFFF
    r, g, b = colorsys.hsv_to_rgb(h, 0.65, 0.95)
    return int(r * 255), int(g * 255), int(b * 255)


LABELS: dict[int, tuple[str, tuple[int, int, int]]] = dict(ASEG)
for i, name in DK.items():
    LABELS[1000 + i] = (f"Left {name} (cortex)", _hash_color(1000 + i))
    LABELS[2000 + i] = (f"Right {name} (cortex)", _hash_color(1000 + i))

CORTEX_IDS = [3, 42] + [1000 + i for i in DK] + [2000 + i for i in DK]
VENTRICLE_IDS = [4, 5, 14, 15, 43, 44]

# Combined structures shown first in the dashboard. Each is a list of label ids.
GROUPS: dict[str, list[int]] = {
    "Total brain (excl. ventricles & CSF)": [i for i in LABELS if i not in VENTRICLE_IDS + [24]],
    "Hippocampus (both)": [17, 53],
    "Amygdala (both)": [18, 54],
    "Thalamus (both)": [10, 49],
    "Lateral ventricles (both)": [4, 5, 43, 44],
    "All ventricles": VENTRICLE_IDS,
    "Cerebral cortex (both)": CORTEX_IDS,
    "Cerebral white matter (both)": [2, 41],
    "Cerebellum (both)": [7, 8, 46, 47],
    "Caudate (both)": [11, 50],
    "Putamen (both)": [12, 51],
    "Brainstem": [16],
}
for i, name in DK.items():
    GROUPS[f"Cortex: {name} (both)"] = [1000 + i, 2000 + i]


def name(label_id: int) -> str:
    return LABELS.get(label_id, (f"Label {label_id}", None))[0]


def color(label_id: int) -> tuple[int, int, int]:
    return LABELS.get(label_id, (None, _hash_color(label_id)))[1]


def structures() -> list[dict]:
    """Every selectable structure: groups first, then single labels."""
    out = [{"id": f"g:{k}", "name": k, "labels": v, "kind": "group"} for k, v in GROUPS.items()]
    out += [{"id": f"l:{i}", "name": n, "labels": [i], "kind": "label"} for i, (n, _) in sorted(LABELS.items())]
    return out


def resolve(structure_id: str) -> list[int]:
    if structure_id.startswith("g:"):
        return GROUPS.get(structure_id[2:], [])
    if structure_id.startswith("l:"):
        try:
            return [int(structure_id[2:])]
        except ValueError:
            return []
    return []
