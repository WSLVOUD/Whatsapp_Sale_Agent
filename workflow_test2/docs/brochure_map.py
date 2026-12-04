"""
彩页 PDF 映射表（成交前 Agent 推荐产品时发）

规则（按用户要求）：
  - 只有「能匹配上彩页」的产品才发彩页，匹配不上就不发
  - LED 首推 TW11；客户没指定型号就推 TW11，发 TW11 对应的彩页
    TW11 的彩页按「室内/室外 × 固定/租赁」区分
  - LCD 首推「有彩页的那几个系列」：Professional Monitor P / Digital Signage DS-P / DS-W
  - 同一客户同一彩页只发一次

PDF 文件放服务器 /opt/nginx/pdf/，公网前缀 BROCHURE_BASE
"""

from config.settings import load_settings

BROCHURE_BASE = load_settings().media.brochure_base

# ==================== LED ====================
# key = 产品库里的 Product_type（小写、去掉空格和横线后匹配）
LED_BROCHURES = {
    # TW11 四个场景（首推系列）
    "tw11-3216": "LED_Indoor_Fixed_TW11_3216_Series_v3.1.pdf",       # 室内固定
    "tw11-ir":   "LED_Indoor_Rental_TW11_IR_Series_v2.5.pdf",        # 室内租赁
    "tw11-od":   "LED_Outdoor_Fixed_TW11_OD_Series_v2.6.pdf",        # 室外固定
    "tw11-or":   "LED_Outdoor_Rental_TW11_OR_Series_v2.2.pdf",       # 室外租赁

    # 其他有彩页的系列
    "tw21-3216": "LED_Indoor_Fixed_TW21_3216_Series_v2.42.pdf",
    "tw21-ir":   "LED_Indoor_Rental_TW21_IR_Series_v2.9.pdf",
    "tw21-od":   "LED_Outdoor_Fixed_TW21_OD_Series_v2.pdf",
    "tw21-or":   "LED_Outdoor_Rental_TW21_OR_Series_v3.6.pdf",
    "tw31-irhd": "LED_Indoor_Rental_TW31_IRH_Series_v2.7.pdf",
    "tw31-hod":  "LED_Outdoor_HOD_TW31_HOD_Series_v2.4.pdf",
    "tw31-cob":  "LED_TW31_COB_Series_brochure_v2.9.pdf",
}

# TW11 默认该发哪份彩页：按 场景(室内/室外) + 安装方式(固定/租赁) 决定
TW11_BY_SCENARIO = {
    ("indoor",  "fixed"):  "tw11-3216",
    ("indoor",  "rental"): "tw11-ir",
    ("outdoor", "fixed"):  "tw11-od",
    ("outdoor", "rental"): "tw11-or",
}

# ==================== LCD / IFP ====================
LCD_BROCHURES = {
    "professional display":              "LCD_Professional_Monitor_P_Series.pdf",
    "professional monitor":              "LCD_Professional_Monitor_P_Series.pdf",
    "digital signage wall mounted ds-p": "LCD_Digital_Signage_DS-P_Series.pdf",
    "digital signage wall mounted ds-w": "LCD_Digital_Signage_DS-W_Series.pdf",
    "ds-p":                              "LCD_Digital_Signage_DS-P_Series.pdf",
    "ds-w":                              "LCD_Digital_Signage_DS-W_Series.pdf",
    # IFP 走另一个 agent，这里只留一个兜底（不影响 IFP Agent）
    "interactive flat panel":            "IFP_Omni_T65-98_K4_K4C_v2.8.pdf",
    "ifp":                               "IFP_Omni_T65-98_K4_K4C_v2.8.pdf",
}

# LCD 首推顺序（有彩页的这几个）
LCD_PREFERRED = [
    "professional display",
    "digital signage wall mounted ds-p",
    "digital signage wall mounted ds-w",
]


def _norm(s: str) -> str:
    """统一成小写 + 单空格，便于匹配"""
    import re
    return re.sub(r"[\s_]+", " ", str(s or "").lower()).strip()


def _compact(s: str) -> str:
    """去掉所有空格和常见分隔符，用来匹配 tw11-3216 这类 key"""
    import re
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def resolve_led_brochure(product_type: str = "", scenario: str = "", install: str = "") -> tuple:
    """
    给 LED 找彩页。
    product_type: 产品库里的 Product_type，例如 "TW11-3216 Series" / "TW21-OD Series Outdoor Fixed"
    scenario: indoor / outdoor（客户没说就留空）
    install: fixed / rental（客户没说就留空）
    返回 (pdf文件名, 公网链接) 或 (None, None)
    """
    pt = _compact(product_type)
    if pt:
        for key, fn in LED_BROCHURES.items():
            if _compact(key) in pt or pt in _compact(key):
                return fn, f"{BROCHURE_BASE.rstrip('/')}/{fn}"

    # 没给具体型号 → 按场景给 TW11 的彩页
    sc = _norm(scenario)
    ins = _norm(install)
    if sc in ("indoor", "outdoor") and ins in ("fixed", "rental"):
        key = TW11_BY_SCENARIO.get((sc, ins))
        if key:
            fn = LED_BROCHURES[key]
            return fn, f"{BROCHURE_BASE.rstrip('/')}/{fn}"

    # 只知道室内/室外 → 默认固定安装那份
    if sc in ("indoor", "outdoor"):
        key = TW11_BY_SCENARIO.get((sc, "fixed"))
        if key:
            fn = LED_BROCHURES[key]
            return fn, f"{BROCHURE_BASE.rstrip('/')}/{fn}"

    return None, None


def resolve_lcd_brochure(product_type: str = "") -> tuple:
    """
    给 LCD / IFP 找彩页。
    product_type: 例如 "Professional Display" / "Digital Signage Wall Mounted" / "DS-P"
    返回 (pdf文件名, 公网链接) 或 (None, None)
    """
    pt = _norm(product_type)
    if not pt:
        return None, None

    # 精确/包含匹配
    for key, fn in LCD_BROCHURES.items():
        k = _norm(key)
        if k == pt or k in pt or pt in k:
            return fn, f"{BROCHURE_BASE.rstrip('/')}/{fn}"

    # 只说了 "digital signage wall mounted" 没说系列 → 默认 DS-P
    if "digital signage" in pt and "wall" in pt:
        fn = LCD_BROCHURES["digital signage wall mounted ds-p"]
        return fn, f"{BROCHURE_BASE.rstrip('/')}/{fn}"

    # 只说了 "professional" / "monitor"
    if "professional" in pt or ("monitor" in pt and "signage" not in pt):
        fn = LCD_BROCHURES["professional display"]
        return fn, f"{BROCHURE_BASE.rstrip('/')}/{fn}"

    return None, None


if __name__ == "__main__":
    print("=== LED ===")
    for args in [
        ("TW11-3216 Series", "", ""),
        ("TW11‑IR Series", "", ""),
        ("TW21-OD Series Outdoor Fixed", "", ""),
        ("TW31-HOD Series High Bright Outdoor", "", ""),
        ("TW31‑COB Series HDR", "", ""),
        ("TW11-6448 Series", "", ""),          # 没彩页
        ("", "indoor", "fixed"),
        ("", "outdoor", "rental"),
    ]:
        fn, url = resolve_led_brochure(*args)
        print(f"  {str(args):58s} -> {fn or '（没有彩页，不发）'}")

    print("\n=== LCD / IFP ===")
    for t in ("Professional Display", "Digital Signage Wall Mounted", "DS-P Series",
              "DS-W Series", "Interactive Flat Panel", "Video Wall h series",
              "Digital Signage Floor-Standing"):
        fn, url = resolve_lcd_brochure(t)
        print(f"  {t:34s} -> {fn or '（没有彩页，不发）'}")
