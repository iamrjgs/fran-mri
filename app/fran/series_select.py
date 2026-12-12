"""Pick the best series in a study to segment.

Works on plain dicts (see dicom_index.series_summary) so it can be unit-tested without DICOM.

MR preference (user-specified): a 3D T1 if available, then T2, then the next best option.
  3D T1 > 3D T2 > 3D FLAIR > other 3D > 2D T2 > 2D FLAIR > 2D T1 > 2D PD > unknown
  Within a tier: original (not reformatted) acquisitions, non-contrast, thinner slices.
CT preference: soft-tissue/brain kernel, thin slices, original axial acquisition.
"""
from __future__ import annotations

import re
from typing import Any

# Series that are never useful for brain volumetry.
_MR_EXCLUDE = re.compile(
    r"localizer|locali[sz]er|\bscout\b|survey|\bloc\b|3[- ]?plane|aahead|"
    r"\bdwi\b|\bdti\b|diff|\badc\b|trace|\bfa\b|\bb ?1000|ep2d_diff|resolve|tensor|colfa|"
    r"perf|\bdsc\b|\basl\b|pcasl|rcbv|rcbf|\bmtt\b|"
    r"\bswi\b|swan|\bswip\b|phase|\bpha\b|min ?ip|\bmip\b|\bmpr_?thick|t2\*|"
    r"\btof\b|angio|\bmra\b|\bmrv\b|venogram|"
    r"spectro|\bcsi\b|\bsvs\b|\bbold\b|fmri|resting|"
    r"\bsub\b|subtract|calibration|\bcal\b|field ?map|b0map|"
    r"screen ?save|secondary|report|\bpaci?s\b",
    re.I,
)
_CT_EXCLUDE = re.compile(
    r"localizer|\bscout\b|topogram|surview|\bscano|dose|report|screen ?save|"
    r"perf|\bcbf\b|\bcbv\b|\bmtt\b|\bttp\b|\btmax\b|\bmip\b|\bvr\b|volume rendering|3d recon",
    re.I,
)

_T1 = re.compile(r"t1|mprage|mp-rage|mp2rage|spgr|bravo|\btfe\b|t1-?tfe|fspgr|\bflash\b|\bvibe\b|ir-?fspgr", re.I)
_T2 = re.compile(r"t2|\btse\b|\bfse\b|\bspace\b|\bcube\b|vista|\bhaste\b|\bssfse\b|\bblade\b|propeller", re.I)
_FLAIR = re.compile(r"flair|dark ?fluid|\btirm\b", re.I)
_PD = re.compile(r"\bpd\b|proton ?density", re.I)
_3D_NAME = re.compile(r"3d|mprage|mp-rage|mp2rage|\bspace\b|\bcube\b|vista|bravo|spgr|\bvibe\b|\btfe\b|isotropic|\biso\b", re.I)
_POST = re.compile(r"\bpost\b|\+ ?c\b|\bgad|\bgd\b|contrast|\bce\b|\+gd|\bc\+", re.I)
_MPR = re.compile(r"\bmpr\b|reformat|\brfmt\b|\bsag\b.*\bmpr|\bcor\b.*\bmpr", re.I)

_CT_SHARP = re.compile(r"bone|lung|sharp|\bh[6-9]\d|\b[bhjq]r?[6-9]\d|\bbr6|\bhr6|edge|detail|boneplus", re.I)
_CT_SOFT = re.compile(r"brain|soft|\bstd\b|standard|\bh[2-4]\d|\b[bhjq]r?[2-4]\d|\bfc2\d|head|\bub\b|neuro", re.I)
_CT_ANGIO = re.compile(r"\bcta\b|angio|arterial|venous phase|\bcow\b|circle of willis", re.I)


def _text(s: dict[str, Any]) -> str:
    return " ".join(str(s.get(k) or "") for k in ("description", "protocol", "sequence_name"))


def mr_weighting(s: dict[str, Any]) -> str:
    """Return 'T1', 'T2', 'FLAIR', 'PD' or 'unknown'."""
    text = _text(s)
    te, tr, ti = s.get("te"), s.get("tr"), s.get("ti")
    if _FLAIR.search(text) or (ti and ti > 1400 and te and te > 60):
        return "FLAIR"
    # Check T2 keywords before T1 so "T2 TSE" doesn't match "TSE"-less T1 rules; but a
    # description containing both (rare) falls back on timing below.
    has_t1, has_t2 = bool(_T1.search(text)), bool(_T2.search(text))
    if has_t1 and not has_t2:
        return "T1"
    if has_t2 and not has_t1:
        return "T2"
    if _PD.search(text):
        return "PD"
    if te is not None and tr is not None:
        if te >= 60:
            return "T2"
        if tr < 800 and te < 30:
            return "T1"
        if ti and 600 <= ti <= 1300 and te < 10:  # MPRAGE-like inversion recovery
            return "T1"
        if tr >= 2000 and te < 30:
            return "PD"
    return "unknown"


def is_3d(s: dict[str, Any]) -> bool:
    if str(s.get("mr_acquisition_type") or "").upper() == "3D":
        return True
    if _3D_NAME.search(_text(s)):
        return True
    thick = s.get("slice_thickness")
    ps = s.get("pixel_spacing") or (None, None)
    if thick and ps[0] and thick <= 1.5 and thick <= 1.6 * ps[0] and (s.get("n_slices") or 0) >= 100:
        return True
    return False


def is_reformat(s: dict[str, Any]) -> bool:
    it = [t.upper() for t in s.get("image_type") or []]
    if "REFORMATTED" in it or "MPR" in it or "PROJECTION IMAGE" in it:
        return True
    return bool(_MPR.search(_text(s))) and "DERIVED" in it


def is_post_contrast(s: dict[str, Any]) -> bool:
    return bool(s.get("contrast_agent")) or bool(_POST.search(_text(s)))


_MR_TIER = {
    (True, "T1"): 100,
    (True, "T2"): 85,
    (True, "FLAIR"): 75,
    (True, "PD"): 65,
    (True, "unknown"): 60,
    (False, "T2"): 55,
    (False, "FLAIR"): 45,
    (False, "T1"): 40,
    (False, "PD"): 30,
    (False, "unknown"): 20,
}


def score_mr(s: dict[str, Any]) -> tuple[float | None, str]:
    """Score an MR series; None means excluded. Returns (score, human-readable reason)."""
    text = _text(s)
    it = [t.upper() for t in s.get("image_type") or []]
    if _MR_EXCLUDE.search(text) or "LOCALIZER" in it or "ADC" in it or "TRACE" in it or "FA" in it:
        return None, "excluded (localizer/diffusion/perfusion/SWI/angio/etc.)"
    if (s.get("n_slices") or 0) < 10:
        return None, "excluded (too few slices)"
    three_d = is_3d(s)
    w = mr_weighting(s)
    score = float(_MR_TIER[(three_d, w)])
    notes = [("3D " if three_d else "2D ") + w]
    if is_reformat(s):
        score -= 15
        notes.append("reformat")
    if is_post_contrast(s):
        score -= 10
        notes.append("post-contrast")
    if re.search(r"_nd\b|\bnd\b", text, re.I):  # Siemens: no distortion correction
        score -= 5
        notes.append("no distortion correction")
    thick = s.get("slice_thickness") or 5.0
    score -= min(thick, 10.0)  # thinner is better, never enough to jump a tier
    return score, ", ".join(notes) + f", {thick:g} mm"


def score_ct(s: dict[str, Any]) -> tuple[float | None, str]:
    text = _text(s) + " " + str(s.get("kernel") or "")
    it = [t.upper() for t in s.get("image_type") or []]
    if _CT_EXCLUDE.search(text) or "LOCALIZER" in it:
        return None, "excluded (scout/dose/perfusion/MIP/etc.)"
    if (s.get("n_slices") or 0) < 10:
        return None, "excluded (too few slices)"
    score = 80.0
    notes = []
    if _CT_SHARP.search(text):
        score -= 30
        notes.append("sharp/bone kernel")
    elif _CT_SOFT.search(text):
        score += 5
        notes.append("soft-tissue kernel")
    if _CT_ANGIO.search(text) or s.get("contrast_agent"):
        score -= 20
        notes.append("contrast/angio")
    if is_reformat(s) or (s.get("orientation") not in (None, "axial")):
        score -= 15
        notes.append("reformat")
    thick = s.get("slice_thickness") or 5.0
    # Best around 1 mm; very thin (0.5 mm) is fine, thick (5 mm) is worse.
    score -= abs(thick - 1.0) * 4
    notes.append(f"{thick:g} mm")
    return score, ", ".join(notes)


def rank_series(modality: str, series: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Annotate each series with 'score' and 'reason'; return eligible ones best-first."""
    scorer = score_mr if modality == "MR" else score_ct
    eligible = []
    for s in series:
        score, reason = scorer(s)
        s["score"] = None if score is None else round(score, 2)
        s["reason"] = reason
        if score is not None and s.get("converted", True):
            eligible.append(s)
    eligible.sort(key=lambda s: (-s["score"], -(s.get("n_slices") or 0)))
    return eligible


def select_series(modality: str, series: list[dict[str, Any]]) -> dict[str, Any] | None:
    ranked = rank_series(modality, series)
    return ranked[0] if ranked else None
