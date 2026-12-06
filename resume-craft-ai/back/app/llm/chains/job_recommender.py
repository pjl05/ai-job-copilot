"""Job recommendation chain — analyze user background and recommend suitable jobs.

Receives user's personal info, education, skills, courses, and experiences,
then uses LLM to analyze and recommend 6 suitable job directions.
"""
from __future__ import annotations

import json
import re

from langchain_core.language_models.chat_models import BaseChatModel

from app.core.config import settings
from app.core.logging import get_logger
from app.llm.providers import get_llm, is_llm_configured

log = get_logger("job_recommender")

MOCK_JOBS = [
    {
        "name": "互联网 KA 客户经理",
        "stars": 5,
        "evidence": "你的 [镜头感 + 临场反应 + 普通话一级甲等] 完美匹配 KA 岗的 [客户提案 + 上会宣讲] 场景。技术背景要求不高，但需要 [说得清 + 撑得住场]，这是播音生的天然优势。",
        "tip": "投递 [字节 KA / 阿里 KA / 腾讯云销售]，JD 关键词 [B 端大客户经理]，校招叫 [商业化销售管培生]",
        "shortRole": "对接互联网大客户（B 端），卖云计算、广告、平台服务等大额订单，靠提案和谈判成单。",
        "responsibilities": [
            "对接年预算 100w+ 的广告主 / 品牌方，挖掘客户营销需求",
            "制作定制化提案并上会宣讲（1 次提案常 30-60 分钟）",
            "协调内部产品 / 技术 / 设计资源，落地客户项目",
            "季度对账 + 续约谈判，目标完成 GMV 指标"
        ],
        "pros": [
            "薪资天花板高，应届 15-25K，3 年 40-80K",
            "客户型岗位，关系积累越久越值钱",
            "镜头感 / 表达力 = 核心竞争力，文科生天然优势",
            "晋升路径清晰：KA → 资深 → 总监"
        ],
        "cons": [
            "KPI 重，季度末压力大",
            "常需应酬 / 陪客户，社交能量消耗大",
            "成单周期长（1-3 个月），回报反馈慢",
            "客户半夜电话 / 周末改方案是常态"
        ],
        "forWho": "表达力强 + 不怕被拒绝 + 抗压 OK + 喜欢与人打交道。内向慎入。",
        "workNature": "外勤 + 坐班混合，约 50% 时间在公司、50% 见客户。加班看项目节奏。",
        "entryLevel": "★★☆☆☆（简历 + 表达过关即可，技能可入职后学）",
        "salary": "应届 15-25K · 1-3 年 25-50K · 3-5 年 50-80K",
        "companies": "字节 KA / 阿里云 BD / 腾讯云销售 / 美团商业化 / 百度大客户"
    },
    {
        "name": "新媒体内容运营",
        "stars": 5,
        "evidence": "[声音感染力 + 即兴口语] 让你的视频/直播天然有观众缘。播音 + 短视频博主经历 = [出镜 + 内容] 双能力。",
        "tip": "投递 [小红书运营 / B 站 UP 主运营 / 视频号内容策划]，附上你的视频作品",
        "shortRole": "负责公司自媒体账号的内容策划、拍摄、剪辑、发布与运营，让账号涨粉和传播。",
        "responsibilities": [
            "每周 3-5 篇图文 / 视频选题策划",
            "出镜拍摄 / 直播 / 录制口播内容",
            "剪辑、字幕、封面、发布、数据复盘",
            "对接 KOL 投放、活动策划、用户互动"
        ],
        "pros": [
            "工作内容有趣，能持续输出自己的内容",
            "应届 10-18K，1-3 年涨到 20-35K",
            "镜头感和表达力 = 核心壁垒",
            "做得好可以转个人 IP / 自由职业"
        ],
        "cons": [
            "7×24 待命热点，节假日也常加班",
            "数据压力大，单条不爆要持续输出",
            "创意枯竭是常态",
            "公司账号 vs 个人创作，常有冲突"
        ],
        "forWho": "喜欢分享 + 表达欲强 + 抗数据压力 + 接受不规律作息。社恐慎入。",
        "workNature": "坐班为主，但常外拍（探店、活动、采访）。加班看热点节奏，可能周末出稿。",
        "entryLevel": "★☆☆☆☆（会拍会剪会写即可入门）",
        "salary": "应届 10-18K · 1-3 年 18-35K · 3-5 年 30-60K",
        "companies": "小红书 / 哔哩哔哩 / 字节抖音 / 视频号 / 知乎 / 完美日记"
    },
    {
        "name": "主持人 / 出镜记者",
        "stars": 5,
        "evidence": "[节目主持 + 镜头感] 直接对口。专业科班 + 省级大赛奖项 = 简历杀手锏。",
        "tip": "投递 [央视 / 财新 / 三联 / 单向街]，校招叫 [出镜记者 / 主持人]",
        "shortRole": "在电视台、网络媒体、品牌发布会中担任主持人、出镜记者或主播，输出专业内容。",
        "responsibilities": [
            "新闻 / 访谈 / 综艺节目的出镜主持",
            "现场采访、提问、控场、引导对话",
            "独立撰稿、配音、后期对片",
            "采访对象关系维护"
        ],
        "pros": [
            "专业对口，竞争优势明显",
            "曝光度高，个人品牌积累快",
            "应届 8-15K，1-3 年 15-30K，资深 30-50K",
            "工作内容相对纯粹，做内容不做管理"
        ],
        "cons": [
            "职业路径窄，跳槽选择有限",
            "工作节奏看栏目，档期紧时无休",
            "新人通常从 [读稿] / [小节目] 起步",
            "传统媒体下行压力大，需选对平台"
        ],
        "forWho": "科班出身 + 镜头感强 + 知识面广 + 不怕冷场。社恐慎入。",
        "workNature": "外景 + 演播室混合，作息看栏目排班，重大活动可能连续工作。",
        "entryLevel": "★★★☆☆（专业背景 + 作品集是硬门槛）",
        "salary": "应届 8-15K · 1-3 年 15-30K · 5 年+ 30-60K",
        "companies": "央视 / 财新 / 三联生活周刊 / GQ / 单向街 / 腾讯新闻"
    },
    {
        "name": "PR 公关 / 品牌活动",
        "stars": 4,
        "evidence": "[公共演讲 + 临场反应] 在发布会、媒体沟通、客户活动中是硬通货。",
        "tip": "投递 [蓝标 / 奥美 / 蓝色光标 / 万博宣伟]，JD 关键词 [品牌活动 / 媒体活动]",
        "shortRole": "为品牌方策划发布会、媒体沟通、危机公关、传播活动，建立品牌形象。",
        "responsibilities": [
            "品牌发布会 / 媒体沟通会 / 线下活动的策划与执行",
            "撰写新闻稿、媒体包、活动流程",
            "对接媒体、KOL、供应商",
            "危机舆情监控与应对"
        ],
        "pros": [
            "能接触各种品牌和行业，眼界开阔",
            "应届 8-13K，1-3 年 15-25K，资深 25-50K",
            "公关能力 = 通用软技能，跳槽适用面广",
            "工作有 [作品感]，每次活动可见"
        ],
        "cons": [
            "乙方常被压预算、压周期",
            "活动现场突发多（设备 / 嘉宾 / 媒体），抗压要求高",
            "甲方关系维护是隐形 KPI",
            "行业加班严重"
        ],
        "forWho": "沟通强 + 抗压 + 喜欢做 [从 0 到 1] 的活动 + 接受不规律作息。",
        "workNature": "坐班 + 活动现场混合，活动日基本全天站立 / 跑动。",
        "entryLevel": "★★☆☆☆（沟通 + 细心 + 案例即可）",
        "salary": "应届 8-13K · 1-3 年 15-25K · 3-5 年 25-50K",
        "companies": "蓝色光标 / 奥美 / 万博宣伟 / 爱德曼 / 罗德公关 / 伟达"
    },
    {
        "name": "培训讲师 / 课程设计",
        "stars": 4,
        "evidence": "[表达力 + 公共演讲] 是讲师的核心能力。播音 + 普通话一级 = 加分。",
        "tip": "投递 [得到 / 樊登 / 喜马拉雅 / 培训机构]，JD 关键词 [课程讲师 / 知识付费]",
        "shortRole": "为企业内训 / 在线教育平台设计课程并讲授，内容覆盖专业知识、职场技能、语言等。",
        "responsibilities": [
            "课程大纲设计、PPT / 讲义 / 视频脚本制作",
            "线下培训 / 线上直播 / 录播课讲授",
            "课程反馈收集 + 持续迭代",
            "招生 / 转化 / 学员社群运营"
        ],
        "pros": [
            "工作时间相对规律（按课表）",
            "个人 IP 沉淀，做得久是行业 KOL",
            "应届 8-15K，1-3 年 15-25K，资深 30-60K",
            "表达力 = 核心壁垒，文科生友好"
        ],
        "cons": [
            "起薪相对低，靠课酬和分成拉开差距",
            "前期课程打磨期非常累",
            "学员众口难调，差评压力大",
            "知识付费行业波动大"
        ],
        "forWho": "喜欢分享 + 知识储备扎实 + 不怯场 + 有耐心重复讲同一内容。",
        "workNature": "坐班为主，直播日需连续在线。出差培训需短期外勤。",
        "entryLevel": "★★☆☆☆（专业知识 + 表达过关）",
        "salary": "应届 8-15K · 1-3 年 15-25K · 3-5 年 25-50K",
        "companies": "得到 / 樊登读书 / 喜马拉雅 / 混沌大学 / 凯叔讲故事 / 各大企业大学"
    },
    {
        "name": "海外主播 / 跨境主播",
        "stars": 4,
        "evidence": "[声音感染力 + 镜头感 + 英语六级] = 跨境直播的天然人选。当前跨境直播 100w+ 月薪岗位多。",
        "tip": "投递 [TikTok Shop 商家 / SHEIN 直播 / 阿里速卖通直播]，先做 1 周试播看数据",
        "shortRole": "为跨境品牌在 TikTok / 速卖通 / Shopee 等平台做英文直播带货，时差工作但收入高。",
        "responsibilities": [
            "英文直播 4-6 小时 / 天，介绍产品 + 与观众互动",
            "选品、上架、脚本设计",
            "复盘数据（观看 / 转化 / GMV）",
            "海外社交媒体内容运营（短视频）"
        ],
        "pros": [
            "收入天花板高，top 主播月入 50K-100K+",
            "应届即可 15-30K 起薪（含提成）",
            "英语表达力 = 核心壁垒",
            "工作时间灵活，跨境时差自调"
        ],
        "cons": [
            "需要深夜 / 凌晨直播（对应海外白天）",
            "持续说话 4-6 小时，声带压力大",
            "数据压力大，连续 3 天不爆 = 调整",
            "工作不稳定，依赖平台规则"
        ],
        "forWho": "英语口语流利 + 抗压 + 表达欲强 + 不惧时差。社恐 + 怕累慎入。",
        "workNature": "在家 / 工作室远程为主，跨境时差导致深夜工作。",
        "entryLevel": "★★☆☆☆（英语口语 + 镜头感即可，平台培训 1 周上手）",
        "salary": "应届 15-30K · 1-3 年 30-60K · 头部主播 60-150K+",
        "companies": "TikTok Shop 商家 / SHEIN / 阿里速卖通 / Shopee / 跨境品牌代运营公司"
    }
]

MOCK_REASONING_PATH = [
    {"x": 130, "y": 100, "label": "STEP 01", "text": "专业属性", "sub": "播音与主持"},
    {"x": 400, "y": 350, "label": "STEP 02", "text": "通用能力", "sub": "表达 · 镜头 · 临场"},
    {"x": 670, "y": 100, "label": "STEP 03", "text": "行业方向", "sub": "互联网 / 媒体 / 教育"},
    {"x": 400, "y": 600, "label": "STEP 04", "text": "适配岗位", "sub": "6 个方向 · 含薪资范围", "isAccent": True}
]


class JobRecommendationLLMError(RuntimeError):
    """Raised when the LLM call or its output is unusable.

    The route layer catches this and surfaces it to the user as a 422
    with a meaningful message — instead of silently returning the
    hardcoded MOCK_JOBS (which would then get persisted to the DB and
    localStorage, masking the failure forever).
    """


async def recommend_jobs(
    personal_info: dict,
    education: dict,
    courses: list[str],
    skills: list[str],
    experiences: list[str],
    *,
    llm: BaseChatModel | None = None,
) -> dict:
    """Analyze user background and recommend suitable job directions.

    Returns dict with:
    - jobs: list[dict] — 6 job recommendations
    - reasoning_path: list[dict] — reasoning visualization nodes

    Failure modes:
    - ``settings.mock_mode=True`` (explicit dev mode) → returns MOCK_JOBS.
      This is the *only* path that returns mock data.
    - LLM call raises → ``JobRecommendationLLMError`` propagates to caller.
    - LLM output cannot be parsed as JSON → ``JobRecommendationLLMError``.
      We do NOT fall back to MOCK_JOBS silently — that would persist
      hardcoded data to the DB and the user would see it forever.
    """
    if settings.mock_mode:
        log.info("recommend_jobs_mock_mode_explicit")
        return {
            "jobs": MOCK_JOBS,
            "reasoning_path": MOCK_REASONING_PATH,
        }

    if not is_llm_configured():
        # Config error — surface immediately, do not return mock data.
        raise JobRecommendationLLMError(
            "LLM_API_KEY 未配置，无法进行真实分析。请在后端 .env 中设置 LLM_API_KEY "
            "（或将 MOCK_MODE=true 以使用开发样例数据）。"
        )

    if llm is None:
        llm = get_llm().bind(temperature=0.4)

    prompt = _build_prompt(personal_info, education, courses, skills, experiences)

    log.info("recommend_jobs_calling_llm")
    try:
        response = await llm.ainvoke(prompt)
    except Exception as e:
        log.exception("recommend_jobs_llm_call_failed", error=str(e))
        raise JobRecommendationLLMError(
            f"岗位推荐模型调用失败：{type(e).__name__}: {e}"
        ) from e

    content = response.content if hasattr(response, "content") else str(response)
    parsed = _extract_json(content)
    if parsed is None:
        # Log the raw content so we can diagnose prompt/format issues.
        log.warning(
            "recommend_jobs_json_parse_failed",
            content_head=content[:500],
            content_len=len(content),
        )
        raise JobRecommendationLLMError(
            "模型返回内容无法解析为 JSON，请稍后重试。"
            "（已记录原始返回内容以便排查。）"
        )

    # Ensure result has the expected structure. Missing keys are filled
    # with empty defaults — NOT with MOCK_JOBS — so the user never sees
    # broadcasting/hosting data leak into their results.
    if not isinstance(parsed, dict):
        raise JobRecommendationLLMError(
            f"模型返回 JSON 结构不符合预期（顶层应为对象，实际为 {type(parsed).__name__}）"
        )
    if "jobs" not in parsed or not isinstance(parsed["jobs"], list):
        raise JobRecommendationLLMError("模型返回 JSON 缺少 jobs 字段或类型错误")
    if "reasoning_path" not in parsed or not isinstance(parsed["reasoning_path"], list):
        parsed["reasoning_path"] = []

    return parsed


def _extract_json(content: str) -> dict | None:
    """Pull the first JSON object out of a model response.

    Mirrors ``company_recommender._extract_json`` so both chains behave
    consistently. Handles:
      - ```json ... ``` fenced blocks
      - ``` ... ``` (no language tag)
      - bare JSON (outermost { ... } pair)
    """
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", content, re.DOTALL)
    if fence:
        try:
            return json.loads(fence.group(1))
        except json.JSONDecodeError:
            pass
    # Fallback: find the outermost { ... } pair.
    start = content.find("{")
    end = content.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(content[start : end + 1])
        except json.JSONDecodeError:
            return None
    return None


def _build_prompt(
    personal_info: dict,
    education: dict,
    courses: list[str],
    skills: list[str],
    experiences: list[str],
) -> str:
    """Build the LLM prompt for job recommendation."""
    courses_str = "、".join(courses) if courses else "无"
    skills_str = "、".join(skills) if skills else "无"
    experiences_str = "\n".join(f"- {e}" for e in experiences) if experiences else "无"

    personal_str = json.dumps(personal_info, ensure_ascii=False, indent=2)
    education_str = json.dumps(education, ensure_ascii=False, indent=2)

    return f"""你是一位资深的职业规划顾问，拥有10年以上的HR和职业咨询经验。请基于以下用户背景信息，分析其专业属性、通用能力和行业方向，推荐6个最适配的岗位方向。

## 用户背景信息

### 个人信息
{personal_str}

### 教育背景
{education_str}

### 主修课程
{courses_str}

### 个人技能
{skills_str}

### 关键经历
{experiences_str}

## 输出要求

请严格按照以下JSON格式输出（不要输出其他内容）：

```json
{{
  "reasoning_path": [
    {{"label": "STEP 01", "text": "专业属性", "sub": "用户的专业方向"}},
    {{"label": "STEP 02", "text": "通用能力", "sub": "提炼出的核心能力"}},
    {{"label": "STEP 03", "text": "行业方向", "sub": "适配的行业"}},
    {{"label": "STEP 04", "text": "适配岗位", "sub": "6 个方向 · 含薪资范围", "isAccent": true}}
  ],
  "jobs": [
    {{
      "name": "岗位名称",
      "stars": 5,
      "evidence": "推导依据：说明为什么这个岗位适合用户，引用用户的具体技能和经历",
      "tip": "投递建议：具体的投递方向、JD关键词、校招名称",
      "shortRole": "一句话概述该岗位的核心职责",
      "responsibilities": ["职责1", "职责2", "职责3", "职责4"],
      "pros": ["优点1", "优点2", "优点3", "优点4"],
      "cons": ["缺点1", "缺点2", "缺点3", "缺点4"],
      "forWho": "适合什么样的人",
      "workNature": "工作性质描述",
      "entryLevel": "入行难度（用★表示）",
      "salary": "薪资范围（应届 · 1-3年 · 3-5年）",
      "companies": "代表公司1 / 代表公司2 / 代表公司3"
    }}
  ]
}}
```

## 分析原则

1. **专业属性分析**：从教育背景和课程中提炼用户的专业方向
2. **通用能力提炼**：从技能和经历中提取可迁移的核心能力
3. **行业方向匹配**：基于专业和能力，匹配3-5个适配行业
4. **岗位推荐**：推荐6个岗位，stars评分1-5分，按适配度排序
5. **推导依据**：必须引用用户的具体技能或经历，不能泛泛而谈
6. **薪资参考**：基于2024-2025年一线城市市场行情
7. **投递建议**：给出具体的公司名称和JD关键词

请开始分析："""


async def get_job_recommendation_summary(jobs) -> str:
    """Generate a brief summary of job recommendations.

    Accepts ``JobRecommendation`` Pydantic models (validated upstream in
    ``job_recommendations.analyze_job_recommendations``). Older callers
    used ``list[dict]``; Pydantic models don't expose ``.get`` so we use
    attribute access here.
    """
    if not jobs:
        return "暂无岗位推荐"

    top_jobs = sorted(jobs, key=lambda x: getattr(x, "stars", 0), reverse=True)[:3]
    names = [j.name for j in top_jobs]
    return f"基于你的背景，推荐的Top3岗位方向：{'、'.join(names)}"
