# customer_analysis —— 客户分析与话术心法 Skill

## 这个 Skill 做什么

给**成交前 Agent（Turing）**用。收到客户消息后：

1. 判断这个客户属于哪一类（20 类之一）
2. 注入那一类的「心法 + 示例」给 AI
3. AI **自己组织语言**，按工作流回复（**禁止照抄示例**）

---

## 目录结构

```
docs/skills/customer_analysis/
├── SKILL.md              ← 你正在看的这个
├── index.json            ← 类型 ↔ 文件映射 + 源文件 md5
├── analyze_prompt.txt    ← 画像判定的提示词
└── playbook/             ← 20 个类型的心法文件
    ├── 01_正在商量的客户.md
    ├── ...
    └── 20_裂变转介绍.md
```

---

## 20 个类型

| key | 中文名 | 字符数 | 成交前启用 |
|---|---|---|---|
| `negotiating` | 正在商量的客户 | 849 | |
| `silent` | 毫无回应的客户 | 1,042 | ✅ |
| `price_dissatisfied` | 对价格不满的客户 | 1,331 | ✅ |
| `considering` | 正在考虑的客户 | 1,448 | |
| `comparing_multiple` | 要对比多个商家的客户 | 1,579 | ✅ |
| `comparing` | 多方比价的客户 | 1,708 | ✅ |
| `high_end` | 高端客户 | 891 | |
| `acquaintance` | 熟人客户 | 1,024 | |
| `urgent_price` | 急于问价格的客户 | 1,792 | ✅ |
| `bargaining` | 一直砍价的客户 | 1,946 | |
| `budget_short` | 预算不足的客户 | 1,074 | ✅ |
| `no_trust` | 建立不起信任的客户 | 1,214 | |
| `late_payment` | 成交后拖款的客户 | 1,979 | |
| `grab_order` | 抢单秘诀 | 3,174 | |
| `burned_before` | 被坑过不敢买的客户 | 944 | |
| `ice_break` | 破冰秘诀 | 916 | |
| `close_push` | 逼单秘诀 | 1,667 | |
| `referred_elsewhere` | 被介绍去别家的客户 | 1,934 | |
| `upsell` | 品类拓展 | 194 | |
| `referral` | 裂变转介绍 | 90 | |

**源文件**：`docs/warmth0.txt`（26,853 字符，md5 `cabdb026645593858323e165b3d4cf79`）

---

## 维护

**话术库改了之后，跑一条命令重建**：

```powershell
cd C:\Sale_agent\workflow_test2
C:\Sale_agent\venv\Scripts\python.exe tools\split_skills.py
```

**会更新** `playbook/*.md` 和 `index.json`（含新的 md5）。

---

## 注入规则（写进提示词时）

```markdown
## How to speak (from our playbook)

The text below is OUR METHOD, not a script to copy. Learn the thinking, the
order of the steps, the psychology. Then write your OWN sentence in the
customer's language.

⚠️ NEVER copy the sample sentences. They are examples only.

<这里插入对应类型的那一节>

⚠️ Reply in the customer's language. If the customer writes English,
   reply in English, never in Chinese.
```

---

## 代码接入点

| 文件 | 作用 |
|---|---|
| `agents_tools/skill_customer.py` | `analyze_customer()` + `get_playbook()` 两个工具 |
| `api/myteam.py` | 自动注入（不依赖 AI 自觉调用）|
| `docs/skills/customer_analysis/index.json` | 类型映射 + 版本校验 |
