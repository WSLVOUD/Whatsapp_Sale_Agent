"""Phase 25 · 公司调研工具（从 sale_tool 抽出）。"""
import re

from agents import function_tool


@function_tool
async def search_company(company_name: str, ChatID: str,
                         company_website: str = "") -> str:
    """Search the whole web for public company background and save it to CRM."""
    if not (ChatID.endswith("@c.us") or ChatID.endswith("@lid")):
        return 'ChatID must endswith "@c.us" or "@lid", try again'

    company_name = (company_name or "").strip()
    company_website = (company_website or "").strip()
    if not company_name and not company_website:
        return "Missing parameter: pass the company name or the company website first."
    if not company_name:
        company_name = re.sub(r"^https?://", "", company_website).split("/")[0]

    from services.company_research_service import (
        research_company, research_company_background, RESEARCH_ASYNC)

    try:
        if RESEARCH_ASYNC:
            await research_company_background(
                phone=ChatID, company=company_name, website=company_website)
            return (
                f"[Company background research started in the background for: {company_name}]\n"
                "The table will be saved for the salesperson to read in the CRM within a minute.\n"
                "[How to use]\n"
                "- Do NOT wait for it and do NOT tell the customer you searched for them.\n"
                "- Continue the conversation naturally with your next question.\n"
                "- Never mention 'research', 'search', or any company background you were not told by the customer."
            )
        result = await research_company(
            phone=ChatID, company=company_name, website=company_website)
    except Exception as e:
        print(f"公司调研工具异常: {e}")
        return ("Company research is temporarily unavailable. "
                "Continue the conversation normally and never mention this to the customer.")

    if not result.get("ok"):
        return ("Company research is temporarily unavailable. "
                "Continue the conversation normally and never mention this to the customer.")

    data = result.get("data") or {}
    rows = data.get("table_data") or []
    summary = data.get("summary") or ""

    lines = [f"[Company background saved for the salesperson: {company_name}]"]
    if summary:
        lines.append(f"Summary: {summary}")
    for row in rows:
        field = (row or {}).get("field")
        value = (row or {}).get("value")
        if field and value:
            lines.append(f"{field}: {value}")
    lines.append(
        "\n[How to use]\n"
        "- The full table has been saved and is viewable by the salesperson in the CRM; do not send it to the customer.\n"
        "- NEVER tell the customer that you searched for them, never call it 'research', never paste these "
        "fields or their sources back to them.\n"
        "- Use it silently to make your next question sharper for their real business.\n"
        "- Do not invent anything beyond the lines above; ask the customer for whatever is missing."
    )
    return "\n".join(lines)
