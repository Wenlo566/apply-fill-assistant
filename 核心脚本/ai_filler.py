# -*- coding: utf-8 -*-
"""
智能填表模块：本地语义重组 + 可选大模型 AI

设计原则：
  1. 零第三方依赖，只用 Python 标准库
  2. 默认「本地语义引擎」工作，不需要任何 API Key、不联网、不花钱
  3. 在 config.json 的「AI设置」中填入 API 密钥并把「启用AI」设为 true 后，
     会调用 OpenAI 兼容接口，让 AI 通读整页字段和结构化简历，
     完成拆分、重组、润色、按字数裁剪
  4. 只接收非只读、非敏感、当前为空的控件；绝不生成虚假经历
"""

import json
import re
import urllib.error
import urllib.request

DEFAULT_AI_SETTINGS = {
    "启用AI": False,
    "接口地址": "https://api.deepseek.com/v1/chat/completions",
    "模型名": "deepseek-chat",
    "API密钥": "",
}


def get_ai_settings(config):
    s = dict(DEFAULT_AI_SETTINGS)
    s.update(config.get("AI设置", {}) or {})
    return s


def _first(seq, default=""):
    return seq[0] if seq else default


def local_decide(fields, resume):
    """
    本地语义引擎：针对同一板块内多个容易混淆的框，按板块+标签精确取材。
    只返回高置信度命中的控件 {idx: value}，其余交回主脚本的通用匹配。
    """
    plan = {}
    info = resume.get("基本信息", {})
    avail = resume.get("实习可用性", {})
    internships = resume.get("实习经历", [])
    projects = resume.get("项目经历", [])
    awards = resume.get("竞赛获奖", [])
    honors = resume.get("奖学金与荣誉", [])
    skills = resume.get("专业技能", {})

    for f in fields:
        idx = f["idx"]
        section = f.get("section", "") or ""
        labels = f.get("labels", "") or ""
        text = (section + " " + labels).lower()
        val = None

        # --- 工作经历 / 实习经历板块 ---
        if any(k in text for k in ("工作职责", "工作内容", "实习职责", "工作职责描述")):
            if internships:
                val = "；".join(internships[0].get("职责与成果", []))
        elif any(k in text for k in ("公司名称", "最近公司", "实习公司")):
            val = _first(internships).get("公司")
        elif any(k in text for k in ("职位名称", "岗位名称", "担任职位")):
            val = _first(internships).get("职位")

        # --- 项目经验板块（区分「项目描述」与「项目中职责」）---
        elif any(k in text for k in ("项目中职责", "项目职责", "承担职责")):
            val = _first(projects).get("项目中职责")
        elif any(k in text for k in ("项目描述", "项目简介", "项目内容")):
            val = _first(projects).get("项目描述")
        elif any(k in text for k in ("项目名称", "项目/课题名称")):
            val = _first(projects).get("名称")

        # --- 获奖 / 荣誉 ---
        elif any(k in text for k in ("奖项名称", "获奖名称", "所获奖项")):
            if awards:
                a = awards[0]
                val = a["名称"] + ("（" + a["级别"] + "）" if a.get("级别") else "")
        elif any(k in text for k in ("获奖情况", "获奖经历", "竞赛获奖", "奖励荣誉", "荣誉奖项")):
            val = "；".join(
                "%s：%s" % (a["名称"], a.get("级别", ""))
                for a in awards if a.get("名称")
            )
        elif "奖学金" in text:
            val = "、".join(honors)

        # --- 技能 / 自我评价 / 实习可用性 ---
        elif any(k in text for k in ("专业技能", "技能特长", "职业技能")):
            val = "；".join("%s：%s" % (k, v) for k, v in skills.items())
        elif any(k in text for k in ("自我描述", "自我评价", "个人简介", "简介")):
            val = resume.get("自我评价") or info.get("自我评价")
        elif any(k in text for k in ("可实习时长", "实习时长", "实习期")):
            val = avail.get("可实习时长")
        elif any(k in text for k in ("每周可实习天数", "每周实习天数")):
            val = avail.get("每周可实习天数")
        elif any(k in text for k in ("最早可入职时间", "到岗时间", "入职时间")):
            val = avail.get("最早可入职时间")
        elif any(k in text for k in ("英语水平", "英语能力", "英语等级", "英语成绩", "六级", "cet")):
            langs = resume.get("语言能力", [])
            val = info.get("英语水平") or (
                (langs[0].get("水平", "") + " " + langs[0].get("分数", "")) if langs else ""
            )
        elif any(k in text for k in ("技能证书", "资格证书", "证书", "计算机等级")):
            certs = resume.get("技能证书", [])
            if certs:
                val = "、".join(certs)

        if val and str(val).strip():
            plan[idx] = str(val).strip()
    return plan


def _build_prompt(fields, resume, local_plan):
    """把字段清单和简历打包成给 AI 的提示词"""
    clean_fields = []
    for f in fields:
        item = {
            "idx": f["idx"],
            "板块": f.get("section", ""),
            "字段文字": f.get("labels", ""),
            "控件类型": f.get("tag", ""),
        }
        if f.get("options"):
            item["可选项"] = [o["text"] for o in f["options"]][:30]
        if f["idx"] in local_plan:
            item["本地初填"] = local_plan[f["idx"]][:300]
        clean_fields.append(item)

    return (
        "你是网申表单填写助手。请根据【本人简历】为【网页字段】逐一确定应填内容。\n\n"
        "硬性规则：\n"
        "1. 只能使用简历中真实存在的事实，严禁编造、夸大或补充不存在的经历、成绩、技能。\n"
        "2. 仔细结合「板块」和「字段文字」区分同板块的多个框，例如：\n"
        "   - 「公司名称」只填公司名，「职位名称」只填职位名，「工作职责」才填具体职责成果；\n"
        "   - 「项目名称」只填项目名称，「项目描述」填项目整体做了什么，「项目中职责」填本人承担的角色与工作。\n"
        "3. 简历中没有对应信息的字段，直接跳过，不要输出该 idx。\n"
        "4. 单行输入框（input）给精简答案，多行文本框（textarea）可完整拆分重组并润色，但不要超过 500 字。\n"
        "5. 若字段有「可选项」，必须从中选最接近的一项；没有合适的就跳过。\n"
        "6. 可参考「本地初填」并按字段语义修正、补全或润色。\n"
        "7. 只输出一个 JSON 对象，不要任何解释文字，格式：\n"
        '   {"fills": [{"idx": 0, "value": "填写内容"}, ...]}\n\n'
        "【本人简历】\n" + json.dumps(resume, ensure_ascii=False) + "\n\n"
        "【网页字段】\n" + json.dumps(clean_fields, ensure_ascii=False)
    )


def _extract_json(text):
    """从模型回复里健壮地取出 JSON 对象"""
    text = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", text)
    if m:
        text = m.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            text = text[start:end + 1]
    return json.loads(text)


def ask_ai(fields, resume, local_plan, settings):
    """
    调用 OpenAI 兼容大模型接口，返回 {idx: value}。
    失败时返回 None，由调用方回退到本地引擎。
    """
    key = str(settings.get("API密钥", "") or "").strip()
    url = str(settings.get("接口地址", "") or "").strip()
    model = str(settings.get("模型名", "") or "").strip()
    if not key or not url or not model:
        print("  [AI] 未填完整 AI 设置（接口地址/模型名/API密钥），自动改用本地引擎。")
        return None

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "你只输出合法 JSON，不输出多余文字。"},
            {"role": "user", "content": _build_prompt(fields, resume, local_plan)},
        ],
        "temperature": 0.2,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
        },
        method="POST",
    )
    try:
        print("  [AI] 正在请求 %s 分析整页字段与简历……" % model)
        with urllib.request.urlopen(req, timeout=90) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
        data = _extract_json(content)
        fills = data.get("fills", [])
        valid_idx = {f["idx"] for f in fields}
        out = {}
        for item in fills:
            i = item.get("idx")
            v = str(item.get("value", "") or "").strip()
            if i in valid_idx and v:
                out[i] = v
        print("  [AI] 返回 %d 个字段的填充方案" % len(out))
        return out
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8")[:200]
        except Exception:
            pass
        print("  [AI] 接口报错 HTTP %s：%s" % (e.code, detail))
        print("  [AI] 自动回退到本地引擎，不影响本次填表。")
        return None
    except Exception as e:
        print("  [AI] 调用失败（%s: %s），自动回退到本地引擎。" % (type(e).__name__, str(e)[:120]))
        return None


def polish_long_texts(resume, config):
    """
    对 Moka 长文本框做一次统一润色核对（可选）。
    只润色简历里已存在的原文，不新增事实、不改变条目归属；失败返回空字典，使用原文。
    """
    settings = get_ai_settings(config)
    if not settings.get("启用AI"):
        return {}
    interns = resume.get("实习经历", [])
    projects = resume.get("项目经历", [])
    texts = {}
    for i, e in enumerate(interns):
        v = "；".join(e.get("职责与成果", []))
        if v.strip():
            texts["工作职责#%d" % i] = v
    for i, p in enumerate(projects):
        texts["项目描述#%d" % i] = p.get("项目描述", "")
        texts["项目中职责#%d" % i] = p.get("项目中职责", "")
    texts = {k: v for k, v in texts.items() if v and str(v).strip()}
    if not texts:
        return {}

    key = str(settings.get("API密钥", "") or "").strip()
    url = str(settings.get("接口地址", "") or "").strip()
    model = str(settings.get("模型名", "") or "").strip()
    if not key or not url or not model:
        return {}

    prompt = (
        "你是简历文字润色助手。请对下面已存在的文字做轻度润色（语病、标点、表达流畅度），\n"
        "硬性规则：\n"
        "1. 严禁新增任何事实、数字、荣誉、技能或经历；不得改变原意。\n"
        "2. 保留全部原有数据与专有名词，长度不得明显增加。\n"
        "3. 只输出合法 JSON 对象，键与输入一致，不要任何解释文字。\n\n"
        + json.dumps(texts, ensure_ascii=False)
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "你只输出合法 JSON，不输出多余文字。"},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        data = _extract_json(body["choices"][0]["message"]["content"])
        out = {}
        for k, v in texts.items():
            nv = str(data.get(k, "") or "").strip()
            if nv and len(nv) <= len(v) * 1.25 + 30:
                out[k] = nv
        return out
    except Exception:
        return {}


def decide(fields, resume, config):
    """
    主入口：返回 {idx: value} 的最终填充方案。
    - 先跑本地语义引擎（永远可用）
    - 若启用 AI，则用 AI 结果覆盖/补充
    """
    local_plan = local_decide(fields, resume)
    settings = get_ai_settings(config)
    if settings.get("启用AI"):
        ai_plan = ask_ai(fields, resume, local_plan, settings)
        if ai_plan is not None:
            merged = dict(local_plan)
            merged.update(ai_plan)
            return merged, "AI + 本地"
    return local_plan, "本地语义引擎"


def plan_fields(fields, resume, config):
    """
    开头字段判定（供 universal_filler 的分模块 / 整页引擎使用）：
    对脚本规则没能识别的字段，让 AI 决定每个字段是：
      - fill / select / date：直接填 / 下拉选择 / 日期，并给出值（下拉必须从「可选项」里选原文）
      - skip：简历里没有依据，交回人工确认
    入参 fields: [{"idx":0,"板块":"基础信息","字段":"招聘信息获取来源","控件":"下拉选择","可选项":[...]}]
    返回 {idx: {"action":"fill|select|date|skip","value":"...","reason":"..."}}；失败返回 {}。
    """
    settings = get_ai_settings(config)
    if not settings.get("启用AI"):
        return {}
    key = str(settings.get("API密钥", "") or "").strip()
    url = str(settings.get("接口地址", "") or "").strip()
    model = str(settings.get("模型名", "") or "").strip()
    if not key or not url or not model:
        print("  [AI] AI 设置不完整（接口地址/模型名/API密钥），本次不做字段判定。")
        return {}

    prompt = (
        "你是校招网申表单填写助手。下面给你【网页字段】和【本人简历】，请逐字段判断应该怎么填。\n\n"
        "硬性规则：\n"
        "1. 只能使用简历中真实存在的事实，严禁编造经历、日期、成绩、排名、证书、奖项、部门、职务等。\n"
        "2. 每个字段输出一个 action：\n"
        "   - fill：文本类字段直接填入 value，value 只写要填进输入框的简洁内容（如「一等奖」「国家级」），"
        "不要加括号解释，解释写进 reason；\n"
        "   - select：下拉类字段，value 必须是「可选项」里的原文之一（一字不差）；\n"
        "   - date：日期类字段，value 用 YYYY-MM-DD（精确到日）或 YYYY-MM（只有年月）格式；\n"
        "   - skip：简历没有对应真实信息，或字段敏感/无法确定，交给人工。\n"
        "3. 与招聘渠道/意向相关的字段：如果可选项里有当前位置对应的官方渠道/默认选项，可选最贴近的一项；"
        "例如在 OPPO 校招官网上的「招聘信息获取来源」，可选「OPPO校招官网」。\n"
        "4. 字段里带「所属记录」时，value 必须来自该条记录本身，不能把别的经历/奖项的信息套过来；"
        "该条记录没有对应信息就 skip。\n"
        "5. 单选/多选理由要简短（不超过 12 个字），写在 reason 里。\n"
        "6. 不要输出 value 给 skip；不要输出多余解释。\n"
        "7. 只输出一个 JSON 对象，格式：\n"
        '   {"plans": [{"idx": 0, "action": "select", "value": "OPPO校招官网", "reason": "当前为官网"}]}\n\n'
        "【本人简历】\n" + json.dumps(resume, ensure_ascii=False) + "\n\n"
        "【网页字段】\n" + json.dumps(fields, ensure_ascii=False)
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "你只输出合法 JSON，不输出多余文字。"},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
        method="POST",
    )
    try:
        print("  [AI] 正在判定 %d 个脚本没识别出的字段（是否下拉/直接填/跳过）……" % len(fields))
        with urllib.request.urlopen(req, timeout=90) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
        data = _extract_json(content)
        plans = data.get("plans") or data.get("fills") or []
        valid = set()
        for f in fields:
            valid.add(f["idx"])
        out = {}
        for p in plans:
            if not isinstance(p, dict):
                continue
            i = p.get("idx")
            try:
                i = int(i)
            except Exception:
                continue
            if i not in valid:
                continue
            action = str(p.get("action", "skip") or "skip").strip().lower()
            value = str(p.get("value", "") or "").strip()
            reason = str(p.get("reason", "") or "").strip()
            if action in ("fill", "select", "date", "choose") and value:
                out[i] = {"action": action, "value": value, "reason": reason}
            else:
                out[i] = {"action": "skip", "value": "", "reason": reason}
        print("  [AI] 字段判定完成：%d 个建议填写，%d 个建议跳过" % (
            sum(1 for v in out.values() if v["action"] != "skip"),
            sum(1 for v in out.values() if v["action"] == "skip")))
        return out
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8")[:200]
        except Exception:
            pass
        print("  [AI] 字段判定接口报错 HTTP %s：%s（本次沿用脚本规则）" % (e.code, detail))
        return {}
    except Exception as e:
        print("  [AI] 字段判定失败（%s: %s），本次沿用脚本规则。" % (type(e).__name__, str(e)[:120]))
        return {}
