"""Phase 25 · 反馈/用量文件写入（从 executor 抽出的纯基础设施代码）。"""
import json
import os
from datetime import datetime

USAGE_STATS_FILE = "./ai_usage_stats.json"


async def write_feedback_to_md(generated_text: str, advice: str, state: int):
    """将生成内容和人工反馈建议写入 md 文件，按 state 分类。"""
    try:
        docs_dir = "./docs"
        if not os.path.exists(docs_dir):
            os.makedirs(docs_dir)

        if state == 0:
            md_file_name = "feedback0.md"
        elif state == 1:
            md_file_name = "feedback1.md"
        elif state == 2:
            md_file_name = "feedback2.md"
        else:
            print(f"警告: 未知的state值 {state}，使用默认文件 feedback.md")
            md_file_name = "feedback.md"

        md_file_path = os.path.join(docs_dir, md_file_name)
        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        feedback_content = f"""
## 反馈记录 - {current_time}

### 生成的模板内容
{generated_text}

### 业务员反馈建议
{advice}

---
"""
        with open(md_file_path, "a", encoding="utf-8") as f:
            f.write(feedback_content)
        print(f"成功写入反馈到 {md_file_name}")
        return True
    except Exception as e:
        print(f"写入md文件失败: {str(e)}")
        return False


async def write_usage_to_json(sale_name: str, time_str: str, state: int,
                              phone_number: str):
    """将 AI 生成话术的使用情况写入 JSON 文件。"""
    try:
        if not os.path.exists(USAGE_STATS_FILE):
            usage_data = []
        else:
            with open(USAGE_STATS_FILE, "r", encoding="utf-8") as f:
                try:
                    usage_data = json.load(f)
                    if not isinstance(usage_data, list):
                        usage_data = []
                except json.JSONDecodeError:
                    usage_data = []

        usage_data.append({
            "sale_name": sale_name,
            "usage_time": time_str,
            "state": state,
            "customer_phone": phone_number,
        })
        with open(USAGE_STATS_FILE, "w", encoding="utf-8") as f:
            json.dump(usage_data, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        print(f"写入JSON文件失败: {str(e)}")
        return False
