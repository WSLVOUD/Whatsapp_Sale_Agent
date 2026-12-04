"""Phase 25 · 彩页匹配（从 sale_tool 抽出）。"""
import re


def _compact(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def resolve_brochure(screen_type: str = "", product_type: str = "",
                     scenario: str = "", install: str = "") -> str:
    """返回 PDF 文件名，匹配不到返回空串。"""
    from agents_tools import sale_tool as _st

    st = (screen_type or "").strip().upper()
    pt = (product_type or "").strip()
    sc = (scenario or "").strip().lower()
    ins = (install or "").strip().lower()

    if pt:
        ptn = _compact(pt)
        low = pt.lower()
        if "ds-w" in low or "dsw" in ptn:
            return _st.BROCHURE_FILES["DS-W"]
        if "ds-p" in low or "dsp" in ptn:
            return _st.BROCHURE_FILES["DS-P"]
        if "ifp" in low or "interactive flat" in low:
            return _st.BROCHURE_FILES["IFP"]
        if "professional" in low or ("monitor" in low and "signage" not in low):
            return _st.BROCHURE_FILES["P"]
        if (("video wall" in low) or ("videowall" in low) or ("video-wall" in low)
                or ptn.startswith("h4930") or ptn.startswith("hg55") or ptn.startswith("hg65")):
            return _st.BROCHURE_FILES["VIDEO-WALL"]
        if "digital signage" in low and "wall" in low:
            return _st.BROCHURE_FILES["DS-P"]

        keys = sorted(_st.BROCHURE_FILES.keys(),
                      key=lambda k: len(_compact(k)), reverse=True)
        for key in keys:
            ck = _compact(key)
            if len(ck) >= 4 and ck in ptn:
                return _st.BROCHURE_FILES[key]
        if ptn in ("p", "pro"):
            return _st.BROCHURE_FILES["P"]

    if st == "LED" or not st:
        if sc in ("indoor", "outdoor") and ins in ("fixed", "rental"):
            return _st.BROCHURE_FILES[_st._TW11_BY_SCENE[(sc, ins)]]
        if sc in ("indoor", "outdoor"):
            return _st.BROCHURE_FILES[_st._TW11_BY_SCENE[(sc, "fixed")]]
        _NO_BROCHURE = ("tw116448", "tw216448", "tw211516", "tw21sp", "tw31xr")
        _p0 = _compact(pt)
        if any(k in _p0 for k in _NO_BROCHURE):
            return ""
        _ptn = _compact(pt)
        fam = _ptn[:4].upper() if len(_ptn) >= 4 else ""
        if fam in ("TW11", "TW21"):
            return _st.BROCHURE_FILES[f"{fam}-3216"]
        if fam == "TW31":
            return _st.BROCHURE_FILES["TW31-COB"]
        if st == "LED" and not pt:
            return _st.BROCHURE_FILES["TW11-3216"]

    if st == "LCD" and not pt:
        return ""
    return ""
