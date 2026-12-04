"""Phase 25 · 成交后/彩页判断纯辅助函数（从 executor 抽出）。"""


def _brochures_sent_this_turn(phone: str, reply: str) -> bool:
    """这一轮 AI 是否已经调过 send_brochure（本地发件箱里有就说明调过）。"""
    try:
        from agents_tools.sale_tool import LOCAL_BROCHURE_OUTBOX
        return bool(LOCAL_BROCHURE_OUTBOX.get(phone))
    except Exception:
        return False


def _guess_brochure_args(reply: str, input_text: str):
    """从 AI 回复 + 客户输入判断彩页参数。"""
    rl = (reply or "").lower()
    il = (input_text or "").lower()

    if not any(k in rl for k in ("series", "suits your project",
                                 "fits your project", "exact solution")):
        return ("", "", "", "")

    scene = ""
    if "outdoor" in il or "outdoor" in rl:
        scene = "outdoor"
    elif "indoor" in il or "indoor" in rl:
        scene = "indoor"

    install = ""
    if "rental" in il or "rent" in il:
        install = "rental"
    elif "fixed" in il or "fixed" in rl or "detachable" in il:
        install = "fixed"

    for fam in ("TW31", "TW21", "TW11"):
        if fam.lower() in rl or fam.lower() in il:
            for suffix in ("IRH", "HOD", "COB", "IR", "OR", "OD",
                           "3216", "6448", "1516", "SP", "XR"):
                if (f"{fam.lower()}-{suffix.lower()}" in il
                        or f"{fam.lower()}-{suffix.lower()}" in rl):
                    return ("LED", f"{fam}-{suffix}", scene, install)
            return ("LED", fam, scene, install)

    if "professional" in il or "monitor" in il:
        return ("LCD", "P", scene, install)
    if "ds-w" in il:
        return ("LCD", "DS-W", scene, install)
    if "ds-p" in il or ("digital signage" in il and "wall" in il):
        return ("LCD", "DS-P", scene, install)
    if "ifp" in il or "interactive flat" in il:
        return ("LCD", "IFP", scene, install)

    if "led" in il or "led" in rl:
        return ("LED", "", scene, install)

    return ("", "", "", "")


def _post_deal_stage_hint(stage: int, bought: str = "") -> str:
    from services.post_deal_service import stage_hint
    return stage_hint(stage, bought)


def _detect_bought_product(state_follow: int, project_info: str = "",
                           products: str = "") -> str:
    from services.post_deal_service import detect_bought_product
    return detect_bought_product(project_info, products)
