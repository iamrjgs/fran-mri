import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fran.series_select import mr_weighting, rank_series, select_series  # noqa: E402


def mr(desc, n=30, thick=5.0, acq="2D", te=None, tr=None, ti=None, image_type=("ORIGINAL", "PRIMARY", "M", "ND"),
       contrast="", orient="axial"):
    return {"uid": desc + str(n), "number": 0, "description": desc, "protocol": desc, "sequence_name": "",
            "image_type": list(image_type), "mr_acquisition_type": acq, "slice_thickness": thick,
            "pixel_spacing": [0.9, 0.9], "te": te, "tr": tr, "ti": ti, "contrast_agent": contrast,
            "orientation": orient, "n_slices": n}


def ct(desc, n=150, thick=1.0, kernel="", orient="axial", image_type=("ORIGINAL", "PRIMARY", "AXIAL")):
    return {"uid": desc + str(n) + kernel, "number": 0, "description": desc, "protocol": "", "sequence_name": "",
            "image_type": list(image_type), "slice_thickness": thick, "pixel_spacing": [0.45, 0.45],
            "kernel": kernel, "orientation": orient, "n_slices": n, "contrast_agent": ""}


COMPREHENSIVE = [
    mr("localizer", n=3),
    mr("AAHead_Scout_64ch-head-coil", n=128, thick=1.6),
    mr("t1_mprage_sag_p2_iso", n=176, thick=1.0, acq="3D", te=2.3, tr=2300, ti=900, orient="sagittal"),
    mr("t2_tse_tra_p2", n=30, thick=4.0, te=100, tr=6000),
    mr("t2_tse_cor_p2", n=28, thick=3.0, te=100, tr=6000, orient="coronal"),
    mr("t2_tirm_tra_dark-fluid", n=30, thick=4.0, te=90, tr=9000, ti=2500),
    mr("ep2d_diff_tra_b1000", n=30, thick=4.0, te=80, tr=5000),
    mr("ep2d_diff_tra_b1000_ADC", n=30, thick=4.0, image_type=("DERIVED", "PRIMARY", "DIFFUSION", "ADC")),
    mr("ep2d_diff_tra_b1000_TRACEW", n=60, thick=4.0),
    mr("t1_mprage_sag_p2_iso_MPR_Tra", n=160, thick=1.0, acq="3D",
       image_type=("DERIVED", "SECONDARY", "MPR")),
]


def test_prefers_3d_t1():
    assert select_series("MR", [dict(s) for s in COMPREHENSIVE])["description"] == "t1_mprage_sag_p2_iso"


def test_falls_back_to_t2_without_3d_t1():
    no_t1 = [dict(s) for s in COMPREHENSIVE if "mprage" not in s["description"]]
    assert select_series("MR", no_t1)["description"] == "t2_tse_cor_p2"  # thinner of the two T2s


def test_3d_t2_beats_2d_t2():
    series = [mr("t2_tse_tra", te=100, tr=6000, thick=4), mr("T2 SPACE sag", n=176, thick=1, acq="3D", te=400, tr=3200)]
    assert select_series("MR", series)["description"] == "T2 SPACE sag"


def test_post_contrast_3d_t1_still_beats_t2():
    series = [mr("Ax T2 FSE", te=100, tr=5000), mr("Sag 3D T1 BRAVO +C", n=180, thick=1.0, acq="3D", te=3, tr=8)]
    assert select_series("MR", series)["description"] == "Sag 3D T1 BRAVO +C"


def test_nothing_usable():
    assert select_series("MR", [mr("localizer", n=3), mr("DWI", te=80, tr=5000)]) is None


def test_reformat_ranked_below_original():
    ranked = rank_series("MR", [dict(s) for s in COMPREHENSIVE])
    names = [s["description"] for s in ranked]
    assert names.index("t1_mprage_sag_p2_iso") < names.index("t1_mprage_sag_p2_iso_MPR_Tra")


def test_weighting_from_timing():
    assert mr_weighting(mr("series 5", te=110, tr=4000)) == "T2"
    assert mr_weighting(mr("series 6", te=12, tr=500)) == "T1"
    assert mr_weighting(mr("series 7", te=3, tr=2000, ti=900)) == "T1"
    assert mr_weighting(mr("series 8", te=120, tr=9000, ti=2500)) == "FLAIR"


def test_ct_prefers_thin_soft_tissue():
    series = [
        ct("Topogram", n=1),
        ct("Head 5mm", n=30, thick=5.0, kernel="H31s"),
        ct("Head 1mm bone", thick=1.0, kernel="H70h"),
        ct("Head 1mm brain", thick=1.0, kernel="H31s"),
        ct("Head cor MPR", thick=2.0, kernel="H31s", orient="coronal", image_type=("DERIVED", "SECONDARY", "MPR")),
        ct("Dose Report", n=1),
    ]
    assert select_series("CT", series)["description"] == "Head 1mm brain"
