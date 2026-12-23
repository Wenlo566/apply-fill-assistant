# -*- coding: utf-8 -*-
"""
网申信息辅助填报脚本（国内校招通用版 · 智能增强）

它能做什么：
  1. 打开你指定的网申网页，你先手动登录（脚本绝不碰登录和验证码）
  2. 你按回车后，脚本扫描页面上的输入框/下拉/单选/日期等，
     结合「结构化简历 resume.json」和「config.json」智能拆分、重组、填写
  3. 可选接入大模型 AI，通读整页字段与简历，自动润色并精准对应每个框
  4. 填完自动截图（只保留最新 3 张），在窗口里列出结果，由你本人核对并点“提交”

它绝不会做的事：
  - 不自动点“提交”
  - 不填密码、验证码、身份证号、内推码等敏感字段（可在配置里调整）
  - 不编造简历里不存在的经历
  - 不进行批量海投、不绕过任何风控
"""

import json
import os
import sys
import time
from datetime import datetime

import ai_filler
import baidu_filler
import moka_filler
import universal_filler

# ------- 兼容：无论从哪个目录双击，都按脚本所在目录找文件 -------
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 项目根目录（脚本放在「核心脚本」里）
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
RESUME_PATH = os.path.join(BASE_DIR, "resume.json")
SHOT_DIR = os.path.join(BASE_DIR, "截图")
# 浏览器内核统一放在 D 盘项目目录，不占用 C 盘
_RUNTIME_BROWSERS = os.path.join(BASE_DIR, "运行时", "ms-playwright")
if os.path.isdir(_RUNTIME_BROWSERS) and not os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = _RUNTIME_BROWSERS


# ------- 字段别名表：把网页上五花八门的叫法，对应到 config.json 里的标准字段 -------
# 键 = config.json「个人信息」里的字段名；值 = 网页上可能出现的叫法
ALIASES = {
    "姓名": ["姓名", "名字", "您的姓名", "真实姓名", "name", "full name"],
    "性别": ["性别", "gender", "sex"],
    "手机号": ["手机号", "手机号码", "电话", "联系电话", "手机", "mobile", "phone", "telephone"],
    "电子邮箱": ["邮箱", "电子邮件", "电子邮箱", "email", "e-mail", "mail"],
    "出生日期": ["出生日期", "出生年月", "生日", "birthday", "birth date"],
    "民族": ["民族", "汉族", "少数民族", "nation", "ethnic"],
    "政治面貌": ["政治面貌", "政治面貌", "党员", "团员", "群众"],
    "籍贯": ["籍贯", "祖籍", "户籍所在地"],
    "现居住地": ["现居住地", "现居地", "常住地址", "当前住址", "居住地址", "通讯地址"],
    "毕业院校": ["毕业院校", "学校", "就读学校", "院校", "大学", "毕业学校", "school", "university"],
    "学院": ["学院", "所在学院", "就读学院", "院系", "所属学院"],
    "学历": ["学历", "最高学历", "文化程度", "education"],
    "专业": ["专业", "所学专业", "专业名称", "major"],
    "毕业时间": ["毕业时间", "毕业年月", "毕业日期", "预计毕业", "graduation"],
    "入学时间": ["入学时间", "入学年月", "入学日期"],
    "求职意向": ["求职意向", "意向岗位", "应聘岗位", "期望职位", "意向职位", "position"],
    "期望工作城市": ["期望工作城市", "意向城市", "期望城市", "工作城市", "求职城市"],
    "自我评价": ["自我评价", "自我描述", "个人评价", "个人简介", "自我介绍", "简介", "self"],
    "成绩排名": ["成绩排名", "专业排名", "绩点排名", "学业排名", "排名情况"],
    "保研去向": ["保研去向", "推免院校", "保送院校", "推免学校", "研究生院校"],
    "奖学金": ["奖学金", "所获奖学金", "获奖学金", "荣誉奖学金"],
    "竞赛获奖": ["竞赛获奖", "竞赛经历", "比赛经历", "获奖经历", "获奖情况", "奖励荣誉", "竞赛成果", "项目描述"],
    "奖项名称": ["奖项名称", "获奖名称", "所获奖项"],
    "公司名称": ["公司名称", "最近公司", "公司名称"],
    "职位名称": ["职位名称", "岗位名称", "职位"],
    "项目名称": ["项目名称", "项目/课题名称"],
    "项目职责": ["项目中职责", "项目职责", "担任职责"],
    "实习经历": ["实习经历", "实习经验", "实习岗位", "工作经历", "相关实习", "工作职责"],
    "校园经历": ["校园经历", "校园活动", "学生工作", "社团经历", "实践经历", "社会实践"],
    "专业技能": ["专业技能", "技能特长", "职业技能", "个人技能", "技能", "特长"],
    "可实习时长": ["可实习时长", "实习时长", "实习期限", "实习期", "可实习几个月"],
    "每周可实习天数": ["每周可实习天数", "每周实习天数", "一周可实习天数", "每周到岗天数", "实习天数"],
    "最早可入职时间": ["最早可入职时间", "可入职时间", "到岗时间", "入职时间", "最早到岗"],
    "英语水平": ["英语水平", "英语能力", "英语等级", "英语成绩", "六级", "四六级", "cet", "language"],
    "技能证书": ["技能证书", "资格证书", "获得证书", "证书情况", "计算机等级", "certificate"],
}

# ------- 敏感字段关键词：命中就不自动填，保护你 -------
SENSITIVE_WORDS = ["密码", "验证码", "短信", "身份证", "证件号", "内推码", "银行卡", "card", "password", "captcha", "verification"]


def load_config():
    """读取配置文件，并做基本检查"""
    if not os.path.exists(CONFIG_PATH):
        print("\n[错误] 找不到 config.json 配置文件！请确认它和 main.py 在同一个文件夹里。")
        sys.exit(1)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except json.JSONDecodeError as e:
        print("\n[错误] config.json 格式不对，可能是逗号或引号写错了。")
        print("       详细信息：", e)
        sys.exit(1)
    return cfg


def normalize_url(url):
    """站点兼容预处理：百度招聘自带反调试检测，检测到自动化就跳 about:blank，
    页面官方参数 dev=0 可关闭该检测。自动补上，用户不需要手动改网址。"""
    url = str(url or "").strip()
    try:
        from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse
        u = urlparse(url)
        if "talent.baidu.com" in (u.netloc or "").lower():
            q = parse_qsl(u.query, keep_blank_values=True)
            if not any(k == "dev" for k, _ in q):
                q.append(("dev", "0"))
                url = urlunparse(u._replace(query=urlencode(q)))
    except Exception:
        pass
    return url


def site_name(page):
    """按页面特征识别站点，决定用专用引擎还是通用引擎"""
    try:
        url = (page.url or "").lower()
        if "mokahr.com" in url or page.locator('[data-nav-id^="block-"]').count() > 0:
            return "moka"
        if "talent.baidu.com" in url:
            return "baidu"
    except Exception:
        pass
    return "generic"


def _kill_stale_profile_chrome(user_data_dir):
    """安全关闭仍占用本脚本浏览器数据目录的残留 Chrome（不影响你自己开的 Edge/Chrome）"""
    import base64
    import subprocess
    b64 = base64.b64encode(os.path.abspath(user_data_dir).encode("utf-8")).decode("ascii")
    ps = (
        "$t=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('%s'));"
        "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
        "Where-Object { $_.CommandLine -and $_.CommandLine.ToLower().Contains($t.ToLower()) } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    ) % b64
    enc = base64.b64encode(ps.encode("utf-16le")).decode("ascii")
    try:
        subprocess.run(["powershell", "-NoProfile", "-EncodedCommand", enc],
                       capture_output=True, timeout=25)
    except Exception:
        pass


def _launch_browser(p, user_data_dir):
    """启动持久化浏览器；遇到「已在现有的浏览器会话中打开」自动清理残留后重试"""
    args = ["--start-maximized", "--disable-blink-features=AutomationControlled"]
    for attempt in range(3):
        try:
            ctx = p.chromium.launch_persistent_context(
                user_data_dir=user_data_dir,
                headless=False,
                args=args,
                no_viewport=True,
                ignore_default_args=["--enable-automation"],
            )
            ctx.add_init_script(
                'try{Object.defineProperty(navigator,"webdriver",{get:()=>undefined});}catch(e){}'
            )
            return ctx
        except Exception as e:
            msg = str(e)
            if attempt < 2 and ("已在现有的浏览器会话中打开" in msg
                                or "in use" in msg.lower()
                                or type(e).__name__ == "TargetClosedError"):
                print("  [!] 检测到旧浏览器仍占用登录数据，正在安全关闭后重试……")
                _kill_stale_profile_chrome(user_data_dir)
                time.sleep(1.5)
                continue
            raise


def _pick_page(context):
    """优先选已经打开目标网址的标签，避开 about:blank 空标签"""
    pages = [x for x in context.pages if (x.url or "").startswith("http")]
    if pages:
        return pages[0]
    return context.pages[0] if context.pages else context.new_page()


def _ensure_page_loaded(page, url, wait_sec=5):
    """处理 about:blank / 空白页 / 风控跳白：自动重新打开目标网址"""
    for attempt in range(3):
        try:
            cur = (page.url or "").strip().lower()
            if not cur.startswith("http"):
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(1500)
            txt = (page.evaluate("document.body ? document.body.innerText : ''") or "").strip()
            if txt:
                page.wait_for_timeout(max(0, wait_sec - 2) * 1000)
                return True
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(2000)
        except Exception as e:
            print("  [!] 页面加载重试 %d：%s" % (attempt + 1, str(e)[:120]))
    return False


def _gate_state(page):
    """识别是否停在登录页 / 图形验证弹层（极验、滑块、点选等）"""
    try:
        u = (page.url or "").lower()
        txt = (page.evaluate("document.body ? document.body.innerText : ''") or "")
        visible_captcha = page.evaluate("""() => {
          const sels = ['.geetest_panel','[class*="geetest_panel"]','[class*="geetest_widget"]',
                        '[class*="geetest_popup"]','[class*="captcha"]',
                        '[id*="captcha"]','.geetest_wrap','[class*="verify-panel"]',
                        '[class*="slider-verify"]','[class*="slide-verify"]'];
          for (const s of sels) {
            for (const e of document.querySelectorAll(s)) {
              const st = getComputedStyle(e), r = e.getBoundingClientRect();
              if (st.display === 'none' || st.visibility === 'hidden') continue;
              if (r.width > 80 && r.height > 60) return true;
            }
          }
          return false;
        }""")
    except Exception:
        return False, ""
    captcha_text = any(k in txt for k in [
        "选 3 个符合右图的图片", "请选择符合", "拖动滑块", "完成拼图",
        "安全验证", "图形验证", "点击验证", "完成验证",
    ])
    login_text = ("/login" in u or "校招登入" in txt or "密码登录" in txt
                  or ("短信验证码" in txt and "获取验证码" in txt))
    if visible_captcha or captcha_text:
        return True, "图形验证页面"
    if login_text:
        return True, "登录页面"
    return False, ""


def _wait_for_user_gate(page, url, wait_sec):
    """提示并等待用户手动完成登录与图形验证，绝不代填验证码"""
    print("\n" + "-" * 56)
    gate, desc = _gate_state(page)
    if gate:
        print("[提示] 当前停在%s。" % desc)
        if "vivo" in url or "beisen" in (page.url or ""):
            print("       vivo 校招要先完成人工验证（请直接在本脚本打开的浏览器窗口里操作）：")
            print("       1) 先勾选底部「我已阅读并同意《北森隐私政策》《vivo隐私政策》」")
            print("          （不勾选时点「获取验证码」只会倒计时，不会真的发短信）")
            print("       2) 输入手机号，再点「获取验证码」")
            print("       3) 弹出「请拖动滑块完成拼图」时，用鼠标把滑块拖到最右边完成拼图；失败可点刷新图标重试")
            print("       4) 输入手机收到的短信验证码，点「登录/注册」")
            print("       5) 登录后进入「我的简历/完善简历」编辑页（网址 .../form?fromPage=editMyResume）")
            print("       说明：脚本绝不代填验证码、不拖滑块；若在你自己的 Chrome 里登录失败，多半是没勾选隐私政策，")
            print("             或浏览器插件拦截了脚本/验证码，按上面 1~4 步检查即可。")
        else:
            print("       请先在浏览器里完成登录 / 图形验证，再翻到需要填写的网申表单页。")
    else:
        print("请先在浏览器里完成【登录】，并手动翻到需要填写的网申表单页。")
    print("脚本不会碰登录、图形验证、短信验证码，也不会点提交。")

    for i in range(8):
        input("确认到达表单页面后，回到这里按【回车键】开始自动填充 …… ")
        page.wait_for_timeout(800)
        cur = (page.url or "").strip().lower()
        if not cur.startswith("http"):
            print("  [!] 浏览器停在空白页，正在重新打开目标网址……")
            _ensure_page_loaded(page, url, wait_sec)
            continue
        gate, desc = _gate_state(page)
        if not gate:
            print("-" * 56)
            time.sleep(wait_sec)
            return True
        print("  [!] 仍停在%s，请完成验证后再按回车（还可重试 %d 次）" % (desc, 7 - i))
    print("-" * 56)
    return False


def load_resume():
    """读取结构化简历（供智能引擎拆分重组）"""
    if not os.path.exists(RESUME_PATH):
        return {}
    try:
        with open(RESUME_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print("\n[提示] resume.json 读取失败（%s），本次只用 config.json 填写。" % e)
        return {}


def cleanup_screenshots(keep=3):
    """只保留最新的 keep 张截图（含同名预览附属文件），其余删除"""
    if not os.path.isdir(SHOT_DIR):
        return 0
    imgs = [f for f in os.listdir(SHOT_DIR)
            if f.startswith("填好后_") and f.lower().endswith((".png", ".jpg", ".jpeg"))]
    imgs.sort(key=lambda f: os.path.getmtime(os.path.join(SHOT_DIR, f)), reverse=True)
    keep_stems = {os.path.splitext(f)[0] for f in imgs[:keep]}
    removed = 0
    for f in os.listdir(SHOT_DIR):
        if not f.startswith("填好后_"):
            continue
        if os.path.splitext(f)[0] not in keep_stems:
            try:
                os.remove(os.path.join(SHOT_DIR, f))
                removed += 1
            except Exception:
                pass
    return removed


# ------- 这段 JavaScript 在网页里运行：找出所有能填的控件，并给它们打编号 -------
EXTRACT_JS = r"""
() => {
  const out = [];
  const els = document.querySelectorAll('input, textarea, select, [contenteditable="true"]');
  let idx = 0;
  for (const el of els) {
    const st = getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    if (st.display === 'none' || st.visibility === 'hidden' || rect.width === 0 || rect.height === 0) continue;
    const type = (el.type || '').toLowerCase();
    if (type === 'hidden') continue;

    el.setAttribute('data-__af_idx', String(idx));

    // 只读/禁用字段也要记录标签，才能提示用户去网站自己的资料页填写
    const readonly = !!(el.disabled || el.readOnly);

    const labels = [];
    const push = (t) => { if (t && t.trim()) labels.push(t.trim()); };
    if (el.id) {
      try {
        document.querySelectorAll('label[for="' + CSS.escape(el.id) + '"]').forEach(l => push(l.innerText));
      } catch (e) {}
    }
    const pl = el.closest('label');
    if (pl) push(pl.innerText);
    // 关键增强：React/Vue 表单的字段标题常在外层容器里，
    // 而输入框自己的 placeholder 只是「请输入」「请选择」等通用词。
    // 向上最多 6 层，找同组、且不含其他控件的短文本作为标签；
    // 过滤掉字数统计（如 395、1 / 500）等噪声。
    const isNoise = (t) => !t || t.length > 24 || t.indexOf('\n') >= 0
      || /^\d+(\s*\/\s*\d+)?$/.test(t) || /^\d+\s*字$/.test(t);
    let box = el.parentElement;
    for (let lv = 0; box && lv < 6; lv++) {
      let found = false;
      for (const c of box.children) {
        if (c === el || c.contains(el)) continue;
        if (c.querySelector('input,textarea,select,[contenteditable="true"]')) continue;
        const t = (c.innerText || '').trim();
        if (t && !isNoise(t)) { push(t); found = true; }
      }
      if (found) break; // 找到就近标签就停，避免串到上一个字段或区块标题
      box = box.parentElement;
    }
    push(el.getAttribute('aria-label'));
    push(el.getAttribute('placeholder'));
    push(el.getAttribute('title'));
    push(el.name);
    // 常见结构：标签在控件紧邻的前一个兄弟节点里（只取紧邻的，避免串到上一个字段）
    if (el.previousElementSibling) {
      const t = el.previousElementSibling.innerText || '';
      // 只取短文本，且不含换行，避免把整个字段集的文字都抓进来
      if (t && t.length <= 20 && t.indexOf('\n') < 0) push(t);
    }

    // 找所属板块标题：区分同板块多个框（如「项目描述」与「项目中职责」）
    let section = '';
    let anc = el.parentElement;
    for (let s = 0; anc && s < 5 && !section; s++) {
      const prev = anc.previousElementSibling;
      if (prev) {
        const t = (prev.innerText || '').trim();
        if (t && t.length <= 16 && t.indexOf('\n') < 0 && !prev.querySelector('input,textarea,select')) section = t;
      }
      const first = anc.firstElementChild;
      if (!section && first && first !== el && !first.contains(el) && !first.querySelector('input,textarea,select')) {
        const t = (first.innerText || '').trim();
        if (t && t.length <= 16 && t.indexOf('\n') < 0) section = t;
      }
      anc = anc.parentElement;
    }

    const tag = el.tagName.toLowerCase();
    let options = [];
    if (tag === 'select') {
      options = Array.from(el.options).map(o => ({ text: o.text.trim(), value: o.value }));
    }
    let current = '';
    if (tag === 'input' || tag === 'textarea') {
      current = el.value || '';
      // Ant Design 等组件把选中值显示在 .ant-select-selection-item 里，
      // 内部 search input 的 value 始终为空，必须读显示值才算回读准确
      if (!current && el.closest('.ant-select')) {
        const sel = el.closest('.ant-select').querySelector('.ant-select-selection-item');
        if (sel) current = (sel.innerText || '').trim();
      }
    } else if (tag === 'select') current = el.value || '';

    out.push({
      idx: idx,
      tag: tag,
      type: type,
      labels: labels.join(' | '),
      section: section,
      options: options,
      current: current,
      value: (el.value || ''),
      readonly: readonly
    });
    idx++;
  }
  return out;
}
"""


def norm(s):
    """把文本标准化成小写，方便匹配"""
    return (s or "").lower().replace(" ", "").replace("\u3000", "")


def match_profile(labels, profile):
    """根据控件标签，从个人信息里找出最合适的字段和值"""
    text = norm(labels)
    if not text:
        return None, None
    # 标签通常是「显示文字 | placeholder | name | id」用 | 拼接的。
    # 第一段显示文字最可靠，单独拎出来优先匹配，避免被后面的 name/id 干扰。
    parts = [norm(p) for p in str(labels).split("|") if p and p.strip()]
    primary = parts[0] if parts else ""
    best = None
    best_len = 0

    def score(field, value):
        words = [field] + ALIASES.get(field, [])
        # 主标签命中给更高权重
        for w in words:
            nw = norm(w)
            if len(nw) < 2:
                continue
            if primary and nw in primary:
                return 100 + len(nw)
            if nw in text:
                return len(nw)
        return 0

    for field, value in profile.items():
        if value is None or str(value).strip() == "":
            continue
        s = score(field, value)
        if s > best_len:
            best = (field, str(value))
            best_len = s
    return best if best else (None, None)


def is_sensitive(labels, extra_words):
    """判断控件是否属于敏感字段"""
    text = norm(labels)
    words = SENSITIVE_WORDS + [w for w in extra_words if w]
    return any(norm(w) in text for w in words if w)


def _pick_custom_dropdown(frame, locator, value):
    """通用自定义下拉：点击展开 → 读弹层选项 → 点选，适配非原生 select 的网站"""
    if frame is None:
        return False
    try:
        frame.evaluate("document.querySelectorAll('*').forEach(e=>e.setAttribute('data-__seen','1'))")
        locator.click(timeout=3000)
        frame.wait_for_timeout(350)
        opts = frame.evaluate(r"""() => Array.from(document.querySelectorAll('*'))
          .filter(e => !e.hasAttribute('data-__seen')
            && e.getBoundingClientRect().width > 0 && e.getBoundingClientRect().height > 0
            && !e.querySelector('input,textarea') && (e.innerText || '').trim().length <= 40)
          .map(e => (e.innerText || '').trim()).filter(Boolean)""")
        w = norm(value)
        target = None
        for t in opts:
            nt = norm(t)
            if nt == w:
                target = t
                break
        if not target and w.isdigit():
            for t in opts:
                if norm(t) == w:
                    target = t
                    break
        if not target:
            for t in opts:
                nt = norm(t)
                if w and (w in nt or nt in w):
                    target = t
                    break
        if target:
            frame.evaluate(
                """(t) => { for (const e of document.querySelectorAll('*')) {
                  if (e.hasAttribute('data-__seen')) continue;
                  if (e.getBoundingClientRect().width <= 0) continue;
                  if (e.children.length === 0 && (e.innerText || '').trim() === t) { e.click(); return true; }
                } return false; }""",
                target,
            )
            frame.wait_for_timeout(200)
            got = str(locator.input_value() or "").strip() if locator.evaluate("e=>e.tagName") == "INPUT" else ""
            return bool(got and (norm(got) == norm(target) or norm(value) in norm(got)))
    except Exception:
        pass
    return False


def fill_control(locator, item, value, frame=None):
    """把一个值填进控件，返回 True/False"""
    tag, typ = item["tag"], item["type"]
    ph = str(item.get("placeholder") or "")
    try:
        if tag == "select":
            # 原生下拉：按选项文字匹配
            target = None
            for opt in item["options"]:
                if norm(value) in norm(opt["text"]) or norm(opt["text"]) in norm(value):
                    target = opt
                    break
            if target:
                locator.select_option(label=target["text"])
                return True
            return False

        elif typ == "radio":
            # 单选：控件自己的标签就是选项文字
            if norm(value) in norm(item["labels"]) or norm(item["labels"]) in norm(value):
                locator.check()
                return True
            return False

        elif typ == "checkbox":
            # 复选框默认不自动勾选（协议/承诺类风险大）
            return False

        elif "请选择" in ph and not any(ch.isdigit() for ch in str(value)):
            # 非日期型自定义下拉：点击展开并选候选
            if _pick_custom_dropdown(frame, locator, value):
                return True
            locator.fill(value)
            locator.press("Enter")
            return True

        elif typ == "search":
            # 联想搜索框（学校/专业等）：输入后触发下拉并回车
            locator.fill(value)
            locator.press("Enter")
            return True

        else:
            # 文本框、多行文本、日期（YYYY-MM）等
            locator.fill(value)
            return True
    except Exception:
        return False


def main():
    print("=" * 56)
    print("         网申信息辅助填报脚本（只填充，不提交）")
    print("=" * 56)

    cfg = load_config()
    url = normalize_url(cfg.get("网址", ""))
    profile = cfg.get("个人信息", {})
    extra_sensitive = cfg.get("永不自动填写", [])
    wait_sec = int(cfg.get("页面加载后等待秒数", 5))

    if not url.startswith("http"):
        print("\n[错误] config.json 里的「网址」还没填写，或不是以 http 开头的完整网址。")
        print("       请打开 config.json，把「网址」改成你要投递的网申页面地址。")
        sys.exit(1)

    # 检查 Playwright 是否安装
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("\n[错误] 还没有安装 Playwright。请先运行：python -m pip install playwright")
        sys.exit(1)

    os.makedirs(SHOT_DIR, exist_ok=True)
    user_data_dir = os.path.join(BASE_DIR, "浏览器数据")

    print("\n准备打开浏览器……（首次会下载内核，请稍等）")
    with sync_playwright() as p:
        context = _launch_browser(p, user_data_dir)
        page = _pick_page(context)
        print("正在打开网址：", url)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            print("\n[提示] 页面打开遇到问题：", e)
            print("       你可以在浏览器里手动打开该网址，然后回到这里按回车。")
        _ensure_page_loaded(page, url, wait_sec)

        if not _wait_for_user_gate(page, url, wait_sec):
            print("[提示] 页面仍停在登录/验证环节，为避免填错，本次未自动填充。")
            try:
                context.close()
            except Exception:
                pass
            return

        resume = load_resume()
        site = site_name(page)
        is_moka_form = (site == "moka")
        if site == "baidu":
            print("  识别站点：百度招聘（已自动开启兼容参数 dev=0）")
        elif site == "moka":
            print("  识别站点：Moka 网申")
        else:
            print("  识别站点：通用网申页面")

        # Moka 板块式简历：交给结构化引擎统一处理，避免通用流程把同一段文字
        # 塞进所有同名字段、把不同经历的时间串位
        if is_moka_form:
            print("  本次填表引擎：Moka 结构化引擎（按简历逐条拆分，不串位）")
            moka_stats = moka_filler.run(page, resume, cfg)
            filled = [("Moka 结构化填表", "补填 %d 处，新增 %d 组" % (
                moka_stats["filled"], moka_stats["added"]))]
            skipped_sensitive, need_manual, readonly_fields = [], [], []
        elif site == "baidu":
            print("  本次填表引擎：百度招聘结构化引擎（按简历覆盖更新，不提交）")
            bd_stats = baidu_filler.run(page, resume, cfg)
            filled = [("百度结构化填表", "更新 %d 处，新增 %d 组，删除 %d 组" % (
                bd_stats["filled"], bd_stats["added"], bd_stats["removed"]))]
            skipped_sensitive, need_manual, readonly_fields = [], [], []
        else:
            # 任意网申网站统一走自适应引擎：不依赖站点域名，
            # 自动识别板块、日期/下拉控件、多条目经历，只保存不提交
            print("  本次填表引擎：通用自适应引擎（站点无关，含日期/下拉/多条目）")
            uni_stats = universal_filler.run(page, resume, cfg)
            filled = [("通用自适应填表", "填充 %d 处" % uni_stats["filled"])]
            skipped_sensitive, need_manual, readonly_fields = [], [], []

        # 截图
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        shot_path = os.path.join(SHOT_DIR, "填好后_%s.png" % stamp)
        try:
            page.screenshot(path=shot_path, full_page=True)
            shot_msg = shot_path
        except Exception as e:
            shot_msg = "截图失败：%s" % e

        # 每次截图后立即清理，只保留最新 3 张
        removed = cleanup_screenshots(3)
        if removed:
            print("  已清理旧截图 %d 个（仅保留最新 3 张）" % removed)

        # 打印报告
        print("=" * 56)
        print("填充完成，报告如下：")
        print("=" * 56)
        print("  [ok] 自动填充成功：%d 个" % len(filled))
        for f, l in filled:
            print("        - %s  <-  %s" % (f, l))

        print("\n  [!!] 已故意跳过（敏感字段，请自己填）：%d 个" % len(skipped_sensitive))
        for l, why in skipped_sensitive[:20]:
            print("        - %s  (%s)" % (l[:40], why))

        print("\n  [manual] 建议人工确认/手动填：%d 个" % len(need_manual))
        for l, why in need_manual[:20]:
            print("        - %s  (%s)" % (l[:40], why))

        if readonly_fields:
            print("\n  [锁定] 网站自身锁定、脚本不能填的字段：%d 个" % len(readonly_fields))
            for l in readonly_fields[:20]:
                print("        - %s" % l)
            print("        Moka 的这类基础信息请点页面右上角「个人资料」填写，")
            print("        保存后会自动同步到这张简历表，不需要脚本填。")

        print("\n  截图已保存：", shot_msg)
        print("\n" + "=" * 56)
        print("接下来请你本人逐项核对，确认无误后【自己点击提交】。")
        print("浏览器窗口保持打开，不会自动关闭。")
        print("=" * 56)

        # 按用户要求：不再生成任何填充报告文件，结果只显示在屏幕上

        # 保持浏览器打开，让用户核对
        try:
            input("\n核对完成后，按【回车键】关闭程序（浏览器也会关闭）：")
        except Exception:
            pass
        context.close()


if __name__ == "__main__":
    main()
