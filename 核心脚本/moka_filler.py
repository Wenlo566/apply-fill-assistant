# -*- coding: utf-8 -*-
"""
Moka 网申表单增强引擎 v5（基于真实 DOM 诊断 + 真实截图逐项校准）

v5 关键修复（针对重复与联想框）：
  - 幂等重建：先对目标数据去重，再把板块行数对齐（多删/少加），
    逐条「清空旧值 -> 写入新值 -> 回读校验」，杜绝获奖重复、同一段实习填两次
  - 学校/专业联想框：改用逐字按键触发搜索 + 候选点选 + 键盘回车 + 回读，
    解决直接 fill 被 React 清空的问题
  - 补填最上方「基础信息」的姓名/手机号/邮箱，工作经验下拉增加语义别名

真实结构（来自 诊断结果.txt）：
  - 自定义下拉 = input[placeholder="请选择"]（点击后才弹出选项）
  - 联想型下拉 = input[placeholder="请输入就读学校"/"请输入专业名称"]（输入后弹出候选）
  - 日期 = div.month-range-select 里的 input[placeholder="年"/"月"]（点击弹出数字选项）
  - 起止时间一组有 4 个框：年 月 年 月；获奖时间一组有 2 个框：年 月
  - 每个板块右上角有「添加」button，点一次新增一组空白表单

本引擎负责 Moka 页面全部字段，通用流程不再抢先填，避免把同一段文字
塞进所有同名字段、把不同经历的时间串位。

关键规则：
  1. 简历里的多段实习默认全部填进「实习经历」（由 AI 或规则识别板块）；
     只有页面完全没有实习板块时才填「工作经历」，并清除工作经历里残留的实习内容
  2. 项目经历按 resume.json 的条目逐条填写，与奖项互不重复
  3. 项目经历已填这两项时，获奖经历不再重复填它们，只填奖学金 + 其余竞赛；
     若页面没有项目经历，则所有奖项合并填进获奖经历
  4. 获奖时间按 resume.json 奖项清单里的时间逐一对应
  5. 只点「保存」存草稿，绝不点「提交/投递」
"""

import json
import re
import urllib.request

import main

# 板块名 -> resume.json 里的条目列表键（仅作参考，实际按页面板块动态调度）
SECTION_DATA = {
    "实习经历": "实习经历",
    "工作经历": "实习经历",   # 仅在页面没有「实习经历」时启用
    "项目经验": "项目经历",
    "教育背景": "教育背景",
}

MAX_PER_SECTION = 10

SECTION_NAMES = [
    "个人信息", "求职意向", "工作经历", "教育背景", "实习经历",
    "项目经验", "语言能力", "自我描述", "获奖经历",
]

# 每个板块每条记录有几个「年」框（起止时间=2，获奖时间=1）
YEARS_PER_RECORD = {
    "获奖经历": 1,
}

# 扫描：按文档纵向位置给每个控件归属板块（比 DOM 顺序更抗 React 结构变化）
SCAN_JS = r"""
() => {
  const SECS = %s;
  const scrollY = window.scrollY || document.documentElement.scrollTop || 0;
  const heads = [];
  const all = Array.from(document.querySelectorAll('*'));
  for (const el of all) {
    const t = (el.innerText || '').trim();
    if (SECS.indexOf(t) < 0) continue;
    if (el.querySelector('input,textarea,select')) continue;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0 || r.height > 60) continue;
    let p = el, fixed = false;
    while (p && p !== document.body) {
      const ps = getComputedStyle(p);
      if (ps.position === 'fixed' || ps.position === 'sticky') { fixed = true; break; }
      p = p.parentElement;
    }
    if (fixed) continue;
    heads.push({ sec: t, x: r.left, y: r.top + scrollY });
  }
  const bySec = {};
  for (const h of heads) {
    // 同一板块名可能在右侧锚点栏重复出现，取最左侧（主表单列）的那个
    if (!bySec[h.sec] || h.x < bySec[h.sec].x) bySec[h.sec] = h;
  }
  const markers = Object.values(bySec).sort((a, b) => a.y - b.y);

  // Moka 每条经历/奖项/教育恰好对应一个 .apply-fields-* 容器，
  // 选中日期后 placeholder 会从「年/月」变空，因此按容器顺序给每条记录编号最可靠。
  document.querySelectorAll('[data-__moka_rec]').forEach(e => e.removeAttribute('data-__moka_rec'));
  const recBoxes = Array.from(document.querySelectorAll('[class*="apply-fields-"]'))
    .filter(box => !box.parentElement.closest('[class*="apply-fields-"]'));
  recBoxes.forEach((box, i) => {
    box.querySelectorAll('input,textarea,button,select').forEach(el => {
      el.setAttribute('data-__moka_rec', String(i));
    });
  });

  const out = [];
  let idx = 0;
  for (const el of all) {
    if (['INPUT', 'TEXTAREA', 'BUTTON', 'SELECT'].indexOf(el.tagName) < 0) continue;
    if (el.hasAttribute('data-__moka_hidden')) continue;
    const st = getComputedStyle(el), r = el.getBoundingClientRect();
    if (st.display === 'none' || st.visibility === 'hidden' || r.width === 0 || r.height === 0) continue;
    if (el.querySelector('input,textarea')) continue;
    const y = r.top + scrollY;
    let sec = '';
    for (const m of markers) {
      if (m.y <= y + 18) sec = m.sec;
      else break;
    }
    el.setAttribute('data-__moka_idx', String(idx));
    const txt = (el.innerText || '').trim();
    const cls = (el.className || '').toString().slice(0, 120);
    const aria = (el.getAttribute('aria-label') || '') + ' ' + (el.getAttribute('title') || '');
    const lab = el.closest('label');
    const dv = lab && lab.querySelector('[class*="display-value"]');
    const disp = dv ? (dv.innerText || '').trim() : '';
    const rng = el.closest('.month-range-select');
    const recAttr = el.getAttribute('data-__moka_rec');
    const isDrop = !!disp || cls.indexOf('sd-Select-container') >= 0
                   || (el.getAttribute('placeholder') || '') === '请选择';
    out.push({
      idx: idx++,
      tag: el.tagName.toLowerCase(),
      type: (el.type || '').toLowerCase(),
      ph: el.getAttribute('placeholder') || '',
      disp: disp.slice(0, 100),
      cur: (el.value || disp || '').slice(0, 100),
      ro: !!(el.disabled || el.readOnly),
      sec: sec,
      y: y,
      txt: txt.slice(0, 40),
      cls: cls,
      aria: aria.slice(0, 60),
      rec: recAttr !== null ? Number(recAttr) : -1,
      dateBox: !!rng && el.tagName === 'INPUT' && (el.type || '').toLowerCase() !== 'checkbox',
      isDrop: isDrop,
      add: (txt.replace(/\s/g, '') === '添加' || txt.replace(/\s/g, '') === '+添加')
           && el.children.length <= 3,
      del: /删除|移除|delete|remove|icondelete|icontrash|icongarbage/i.test(cls + ' ' + aria + ' ' + txt)
           && el.children.length <= 3,
    });
  }
  return out;
}
""" % json.dumps(SECTION_NAMES, ensure_ascii=False)

MARK_SEEN_JS = r"""
() => {
  document.querySelectorAll('*').forEach(e => {
    try {
      const r = e.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) e.setAttribute('data-__seen', '1');
    } catch (err) {}
  });
}
"""

RESTORE_FLOATS_JS = r"""
() => {
  document.querySelectorAll('[data-__moka_hidden]').forEach(e => {
    e.style.display = '';
    e.removeAttribute('data-__moka_hidden');
  });
}
"""

OPTIONS_JS = r"""
() => {
  const out = [];
  document.querySelectorAll('*').forEach(e => {
    if (e.hasAttribute('data-__seen')) return;
    if (e.hasAttribute('data-__moka_hidden')) return;
    try {
      const r = e.getBoundingClientRect(), st = getComputedStyle(e);
      if (r.width <= 0 || r.height <= 0 || st.display === 'none' || st.visibility === 'hidden') return;
      const t = (e.innerText || '').trim();
      if (!t || t.length > 24 || t.indexOf('\n') >= 0) return;
      if (e.querySelector('input,textarea')) return;
      out.push({ t: t, tag: e.tagName.toLowerCase() });
    } catch (err) {}
  });
  return out;
}
"""

CLICK_OPTION_JS = r"""
(t) => {
  const cands = Array.from(document.querySelectorAll('*')).filter(e => {
    if (e.hasAttribute('data-__moka_hidden')) return false;
    const r = e.getBoundingClientRect(), st = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && st.display !== 'none' && st.visibility !== 'hidden'
      && (e.innerText || '').trim() === t && !e.querySelector('input,textarea');
  });
  cands.sort((a, b) => a.children.length - b.children.length);
  if (cands.length) { cands[0].click(); return cands[0].tagName.toLowerCase(); }
  return '';
}
"""


def is_moka(page):
    """判断当前是否是 Moka 板块式简历表单"""
    try:
        items = page.evaluate(SCAN_JS)
        secs = set(it.get("sec") for it in items if it.get("sec"))
        return bool(secs & {"工作经历", "实习经历", "项目经验", "获奖经历", "教育背景"})
    except Exception:
        return False


def _restore_floats(page):
    """打开新下拉前，恢复之前为了关闭浮层而暂时隐藏的节点"""
    try:
        page.evaluate(RESTORE_FLOATS_JS)
    except Exception:
        pass


def _close_floats(page):
    """关闭残留的下拉浮层（避免遮挡「添加/保存」按钮），并打标记以便下次恢复"""
    try:
        page.keyboard.press("Escape")
    except Exception:
        pass
    try:
        page.evaluate(r"""
        () => {
          document.querySelectorAll('[class*="Dropdown"],[class*="dropdown"],[class*="Popover"],[class*="popover"]')
            .forEach(e => {
              if (e.hasAttribute('data-__moka_hidden')) return;
              const st = getComputedStyle(e);
              if ((st.position === 'absolute' || st.position === 'fixed') &&
                  (e.innerText || '').trim().length < 300) {
                e.setAttribute('data-__moka_hidden', '1');
                e.style.display = 'none';
              }
            });
        }
        """)
    except Exception:
        pass


def _norm(s):
    return (s or "").lower().replace(" ", "").replace("\u3000", "")


def parse_time(s):
    """把时间文本拆成 [起年, 起月, 止年, 止月]，月份统一不带前导零"""
    s = str(s or "")
    def m(v):
        v = str(v or "")
        return str(int(v)) if v.isdigit() else v
    pat = r"(\d{4})[.\-/年](\d{1,2})?\s*(?:[-~至到]|——)\s*(\d{4})[.\-/年](\d{1,2})?"
    mt = re.search(pat, s)
    if mt:
        return [mt.group(1), m(mt.group(2)), mt.group(3), m(mt.group(4))]
    pat2 = r"(\d{4})[.\-/年](\d{1,2})?"
    mt = re.search(pat2, s)
    if mt:
        return [mt.group(1), m(mt.group(2)), "", ""]
    return []


# 下拉选项的语义等价写法（Moka 的选项文案常与 config.json 不完全一致）
DROP_ALIASES = {
    "应届生": ["应届生", "应届毕业生", "在校生", "在校/应届", "学生", "无工作经验", "暂无工作经验"],
    "本科": ["本科", "大学本科", "本科学历"],
    "女": ["女", "女性"],
    "男": ["男", "男性"],
}

SEARCH_OPTIONS_JS = r"""
(inp) => {
  const r = inp.getBoundingClientRect();
  const out = [];
  const seen = new Set();
  document.querySelectorAll('*').forEach(e => {
    if (e.hasAttribute('data-__moka_hidden')) return;
    try {
      const b = e.getBoundingClientRect(), st = getComputedStyle(e);
      if (b.width <= 0 || b.height <= 0 || st.display === 'none' || st.visibility === 'hidden') return;
      if (b.bottom < r.bottom - 10 || b.top > r.bottom + 700) return;
      const cls = (e.className || '').toString();
      const role = e.getAttribute('role') || '';
      const optLike = /option|item|suggest|menu|list|dropdown|select|picker/i.test(cls + ' ' + role)
                      || e.tagName === 'LI';
      if (!optLike) return;
      const raw = (e.innerText || '').trim();
      if (!raw || raw.length > 60) return;
      const t = raw.replace(/\s+/g, ' ');
      if (seen.has(t)) return;
      seen.add(t);
      out.push({ t: t, raw: raw, tag: e.tagName.toLowerCase(), cls: cls.slice(0, 80), y: b.top });
    } catch (err) {}
  });
  out.sort((a, b) => a.y - b.y);
  return out;
}
"""

CLICK_SEARCH_OPTION_JS = r"""
(args) => {
  const inp = args.inp, want = args.t;
  const r = inp.getBoundingClientRect();
  const cands = Array.from(document.querySelectorAll('*')).filter(e => {
    if (e.hasAttribute('data-__moka_hidden')) return false;
    const b = e.getBoundingClientRect(), st = getComputedStyle(e);
    if (b.width <= 0 || b.height <= 0 || st.display === 'none' || st.visibility === 'hidden') return false;
    if (b.bottom < r.bottom - 10 || b.top > r.bottom + 700) return false;
    const t = (e.innerText || '').trim().replace(/\s+/g, ' ');
    return t === want && !e.querySelector('input,textarea');
  });
  cands.sort((a, b) => a.children.length - b.children.length);
  if (cands.length) { cands[0].click(); return cands[0].tagName.toLowerCase(); }
  return '';
}
"""


def _best_option(options, wanted):
    w = str(wanted or "").strip()
    if not w:
        return None
    texts = [str(o.get("t") or "").strip() for o in options if o.get("t")]
    texts = [t for t in texts if t]
    if not texts:
        return None
    words = [w] + DROP_ALIASES.get(w, [])
    for word in words:
        for t in texts:
            if t == word:
                return t
    if w.isdigit():
        for t in texts:
            if t.isdigit() and int(t) == int(w):
                return t
    for word in words:
        # 数字/短词禁止子串匹配，否则「1」会命中「12」导致月份填错
        if len(word) <= 2:
            continue
        for t in texts:
            if word in t or (len(t) >= 3 and t in word):
                return t
    return None


def pick_dropdown(page, loc, wanted, stats=None, label=""):
    """点击自定义下拉 -> 抓浮层选项 -> 匹配 -> 点击 -> 回读确认"""
    w = str(wanted or "").strip()
    if not w:
        return False
    try:
        _restore_floats(page)
        page.evaluate(MARK_SEEN_JS)
        loc.click(timeout=3000)
        page.wait_for_timeout(350)
        opts = page.evaluate(OPTIONS_JS)
        target = _best_option(opts, w)
        if target:
            page.evaluate(CLICK_OPTION_JS, target)
            page.wait_for_timeout(200)
            got = _read_cur(loc)
            if w.isdigit():
                ok = got.isdigit() and int(got) == int(w)
            else:
                ok = bool(got and (got == w or (len(w) >= 3 and (w in got or got in w))))
            _close_floats(page)
            if ok:
                if stats is not None:
                    stats["filled"] += 1
                return True
        # 兜底：部分下拉支持键盘输入后回车
        try:
            loc.fill(w, timeout=1000)
            loc.press("Enter", timeout=1000)
            page.wait_for_timeout(150)
            got = _read_cur(loc)
            if got and (got == w or w in got):
                _close_floats(page)
                if stats is not None:
                    stats["filled"] += 1
                return True
        except Exception:
            pass
        _close_floats(page)
        if label:
            print("  [!] %s 下拉未选中「%s」，可选：%s" % (label, w, "、".join(texts[:12]) or "无"))
    except Exception:
        pass
    return False


def _searchable_ok(loc, w):
    """回读联想框的值（含自定义下拉显示层），确认写进去了"""
    got = _read_cur(loc)
    if got and (got == w or w in got or got in w):
        return True, got
    return False, got


def pick_searchable(page, loc, wanted, stats=None, label=""):
    """
    联想型下拉（学校/专业）：Moka 这类控件用 fill() 直接写值会被 React 清空，
    必须模拟真实按键触发搜索，再点选联想候选或按回车选中。
    """
    w = str(wanted or "").strip()
    if not w:
        return False
    all_cands = []
    try:
        _restore_floats(page)
        loc.click(timeout=3000)
        # 用逐字输入触发 Moka 的联想搜索（fill 有时不会触发 onChange 的搜索逻辑）
        try:
            loc.press_sequentially(w, delay=45, timeout=6000)
        except Exception:
            loc.fill(w, timeout=3000)
        page.wait_for_timeout(700)

        for attempt in range(3):
            opts = page.evaluate(SEARCH_OPTIONS_JS, loc.element_handle())
            all_cands = [o["t"] for o in opts][:12]
            target = _best_option(opts, w)
            if target:
                try:
                    page.evaluate(CLICK_SEARCH_OPTION_JS, {"inp": loc.element_handle(), "t": target})
                except Exception:
                    page.evaluate(CLICK_OPTION_JS, target)
                page.wait_for_timeout(300)
                ok, got = _searchable_ok(loc, w)
                if ok:
                    _close_floats(page)
                    if stats is not None:
                        stats["filled"] += 1
                    return True
            # 键盘选中：ArrowDown + Enter
            try:
                loc.press("ArrowDown", timeout=1000)
                loc.press("Enter", timeout=1000)
                page.wait_for_timeout(250)
                ok, got = _searchable_ok(loc, w)
                if ok:
                    _close_floats(page)
                    if stats is not None:
                        stats["filled"] += 1
                    return True
            except Exception:
                pass
            # 重试：重新逐字输入一次，等待联想接口返回
            if attempt < 2:
                try:
                    loc.fill("", timeout=1000)
                    loc.press_sequentially(w, delay=60, timeout=6000)
                    page.wait_for_timeout(900)
                except Exception:
                    pass

        # 兜底：若该框允许自由输入，直接写入并失焦保存
        try:
            loc.fill(w, timeout=2000)
            loc.blur(timeout=1000)
            page.wait_for_timeout(250)
            ok, got = _searchable_ok(loc, w)
            if ok:
                _close_floats(page)
                if stats is not None:
                    stats["filled"] += 1
                return True
        except Exception:
            pass
        _close_floats(page)
    except Exception:
        pass
    print("  [!] %s 未选中「%s」；页面候选：%s" % (label or "联想框", w, "、".join(all_cands) or "无"))
    return False


def set_text(page, loc, value, stats=None):
    v = str(value or "").strip()
    if not v:
        return False
    try:
        loc.fill(v, timeout=3000)
        try:
            loc.blur(timeout=1000)
        except Exception:
            loc.evaluate("el => el.blur && el.blur()")
        page.wait_for_timeout(80)
        if stats is not None:
            stats["filled"] += 1
        return True
    except Exception:
        return False


def clear_text(page, loc):
    """清空一个控件（仅用于清除此前脚本残留在错误板块里的内容）"""
    try:
        loc.fill("", timeout=2000)
        try:
            loc.blur(timeout=800)
        except Exception:
            pass
        page.wait_for_timeout(60)
        return not (loc.input_value() or "").strip()
    except Exception:
        return False


def _split_groups(items, section=""):
    """
    优先按 Moka 真实的 .month-range-select 容器编号(rec)切组：
    每条记录有且只有一个该容器，选中日期后 placeholder 会变空，
    所以绝对不能靠「年」字来切组。无该标记时回退到年框切分。
    """
    if any(it.get("rec", -1) >= 0 for it in items):
        buckets = {}
        for it in items:
            r = it.get("rec", -1)
            if r >= 0:
                buckets.setdefault(r, []).append(it)
        return [buckets[k] for k in sorted(buckets)]

    per = YEARS_PER_RECORD.get(section, 2)
    # 丢弃第一条记录之前的引导控件（如板块右上角的「添加」按钮），
    # 否则按钮会被当成一条空记录，导致所有简历数据错位一格
    first_year = next((i for i, it in enumerate(items)
                       if not it.get("ro") and it.get("ph") == "年"), None)
    if first_year is not None and first_year > 0:
        items = items[first_year:]
    groups, cur, ycount = [], [], 0
    for it in items:
        if not it.get("ro") and it.get("ph") == "年":
            if ycount % per == 0 and cur:
                groups.append(cur)
                cur = []
            ycount += 1
        cur.append(it)
    if cur:
        groups.append(cur)
    return [g for g in groups if g]


def _join(v):
    if isinstance(v, list):
        return "；".join(str(x) for x in v if str(x).strip())
    return str(v or "").strip()


def dedup_records(data_list, section):
    """
    按条目身份去重，保证同一条经历/奖项绝不会被重复写入两次。
    """
    out, seen = [], set()
    for d in (data_list or []):
        if not isinstance(d, dict):
            continue
        if section in ("实习经历", "工作经历"):
            key = (_norm(d.get("公司")), _norm(d.get("职位")), _norm(d.get("时间")))
        elif section == "项目经验":
            key = (_norm(d.get("名称")), _norm(d.get("时间")))
        elif section == "获奖经历":
            key = (_norm(d.get("全称") or d.get("名称")), _norm(d.get("时间")))
        elif section == "教育背景":
            key = (_norm(d.get("学校")), _norm(d.get("专业")))
        else:
            key = _norm(json.dumps(d, ensure_ascii=False, sort_keys=True))
        if key in seen:
            print("  [去重] %s：忽略重复条目「%s」" % (
                section, d.get("公司") or d.get("名称") or d.get("全称") or ""))
            continue
        seen.add(key)
        out.append(d)
    return out


def _clear_group(page, group, section=""):
    """清空一组表单的普通文本值；自定义下拉/日期直接覆盖，不做无效清空"""
    for it in group:
        if it.get("ro") or it.get("type") in ("radio", "checkbox"):
            continue
        if it.get("dateBox") or it.get("isDrop") or it.get("ph") in ("年", "月", "请选择"):
            continue
        if not (it.get("cur") or "").strip():
            continue
        loc = _loc(page, it, section)
        try:
            loc.fill("", timeout=1500)
            loc.blur(timeout=600)
            page.wait_for_timeout(40)
        except Exception:
            pass


def _remove_extra_groups(page, section, keep):
    """
    板块行数多于目标时，优先点击每条记录自带的「删除」按钮真正删掉多余行；
    找不到删除按钮则清空多余行内容，保证页面不会出现重复条目。
    """
    removed = False
    for _ in range(10):
        try:
            items = page.evaluate(SCAN_JS)
        except Exception:
            break
        sec_items = [it for it in items if it.get("sec") == section]
        groups = _split_groups(sec_items, section)
        if len(groups) <= keep:
            break
        extra = groups[keep]
        dels = [it for it in extra if it.get("del")]
        if not dels:
            # Moka 的删除图标往往只在鼠标悬停到该条记录时才出现
            try:
                anchor = next((it for it in extra if it.get("tag") in ("input", "textarea")), None)
                if anchor:
                    page.locator('[data-__moka_idx="%d"]' % anchor["idx"]).hover(timeout=1500)
                    page.wait_for_timeout(250)
                    hover_items = page.evaluate(SCAN_JS)
                    hover_sec = [it for it in hover_items if it.get("sec") == section]
                    hover_groups = _split_groups(hover_sec, section)
                    if keep < len(hover_groups):
                        extra = hover_groups[keep]
                        dels = [it for it in extra if it.get("del")]
            except Exception:
                pass
        if dels:
            _close_floats(page)
            loc = page.locator('[data-__moka_idx="%d"]' % dels[0]["idx"])
            ok = _click_add(page, loc)
            if ok:
                removed = True
                continue
        _clear_group(page, extra, section)
        print("  [清理] %s：已清空第 %d 条多余旧记录（页面未暴露删除按钮）" % (section, keep + 1))
        break
    return removed


def _group_key(group):
    """取一组表单的识别文本（公司名称/项目名称/奖项名称/学校），用于回读校验"""
    for it in group:
        label = (it.get("ph") or "") + " " + it.get("disp", "")
        if any(k in label for k in ("公司名称", "项目名称", "奖项名称", "请输入就读学校")):
            return (it.get("cur") or "").strip()
    return ""


def _loc(page, it, section=""):
    """
    按编号定位控件；若 React 重渲染替换了节点导致旧编号失效，
    重新扫描并按（板块 + placeholder + 纵向位置）找回对应控件。
    """
    loc = page.locator('[data-__moka_idx="%d"]' % it["idx"])
    try:
        if loc.count() > 0:
            return loc
    except Exception:
        pass
    try:
        items = page.evaluate(SCAN_JS)
        cands = [x for x in items if x.get("sec") == section and x.get("ph") == it.get("ph")
                 and x.get("tag") == it.get("tag")]
        if cands:
            best = min(cands, key=lambda x: abs(x.get("y", 0) - it.get("y", 0)))
            return page.locator('[data-__moka_idx="%d"]' % best["idx"])
    except Exception:
        pass
    return loc


def _read_cur(loc):
    """读取控件当前值：Moka 自定义下拉的真实值在 span 显示层，input.value 为空"""
    try:
        got = (loc.input_value() or "").strip()
    except Exception:
        got = ""
    if got:
        return got
    try:
        disp = loc.evaluate(
            "el => { const l = el.closest('label'); "
            "const d = l && l.querySelector('[class*=\"display-value\"]'); "
            "return d ? (d.innerText || '').trim() : ''; }")
        return (disp or "").strip()
    except Exception:
        return ""


def _fill_group(page, group, data, section, stats, resume=None, polished=None, rec_idx=0):
    """把一条简历数据填进一组表单控件"""
    resume = resume or {}
    polished = polished or {}
    times = parse_time(data.get("时间", "") or data.get("获奖时间", ""))

    # 年月输入框按出现顺序：起年 起月 止年 止月（获奖时间为 获奖年 获奖月）
    def _is_date(it):
        return bool(it.get("dateBox")) or it.get("ph") in ("年", "月")

    month_boxes = [it for it in group if _is_date(it) and not it.get("ro")]
    if times and month_boxes:
        for it, val in zip(month_boxes, times):
            if not val:
                continue
            for attempt in range(3):
                loc = _loc(page, it, section)
                pick_dropdown(page, loc, val, stats, section + "时间")
                got = _read_cur(_loc(page, it, section))
                if got == val or (val.isdigit() and got.isdigit() and int(got) == int(val)):
                    break

    # 文本 / 下拉控件按角色逐个填
    for it in group:
        if it.get("ro") or it.get("type") in ("radio", "checkbox"):
            continue
        ph = it.get("ph", "")
        tag = it["tag"]
        is_drop = bool(it.get("isDrop")) or ph == "请选择" or "sd-Select-container" in it.get("cls", "")
        is_search = ("请输入就读学校" in ph or "请输入专业名称" in ph
                     or "请输入就读学校" in it.get("disp", "") or "请输入专业名称" in it.get("disp", ""))
        if _is_date(it):
            continue
        val = ""

        if section in ("工作经历", "实习经历"):
            if ph == "公司名称":
                val = data.get("公司", "")
            elif ph == "职位名称":
                val = data.get("职位", "")
            elif tag == "textarea":
                val = polished.get("工作职责#%d" % rec_idx) or _join(data.get("职责与成果", ""))

        elif section == "项目经验":
            if ph == "项目名称":
                val = data.get("名称", "")
            elif ph == "职责":
                val = data.get("角色", "")
            elif ph == "项目中职责":
                val = polished.get("项目中职责#%d" % rec_idx) or data.get("项目中职责", "")
            elif tag == "textarea":
                val = polished.get("项目描述#%d" % rec_idx) or data.get("项目描述", "")

        elif section == "教育背景":
            label_txt = (ph or "") + " " + it.get("disp", "")
            if "学校" in label_txt:
                val = data.get("学校", "")
            elif "专业" in label_txt:
                val = data.get("专业", "")
            elif is_drop:
                val = data.get("学历", "")

        elif section == "获奖经历":
            if ph == "奖项名称":
                val = data.get("名称", "") or data.get("全称", "")

        elif section == "语言能力":
            if ph == "语言类型":
                val = data.get("语言", "")
            elif is_drop:
                val = data.get("水平", "") or "熟练"

        elif section == "个人信息":
            if ph == "期望城市":
                val = data.get("期望工作城市", "")

        elif section == "自我描述":
            if tag == "textarea" or ph == "简介":
                val = resume.get("自我评价", "")

        if not val:
            continue
        loc = _loc(page, it, section)
        if is_search:
            ok = pick_searchable(page, loc, val, stats, section + "/" + ph)
            if ok:
                print("  [ok] %s：%s <- %s" % (section, ph, val))
        elif is_drop:
            pick_dropdown(page, loc, val, stats, section + "/" + ph)
        else:
            if (it.get("cur") or "").strip() == str(val).strip():
                continue
            set_text(page, loc, val, stats)


def _fill_basic_info(page, items, profile, stats):
    """最上方「基础信息」区：姓名 / 手机号码 / 邮箱（板块标记之前，sec 为空）"""
    mapping = {
        "姓名": profile.get("姓名", ""),
        "手机号码": profile.get("手机号", ""),
        "邮箱": profile.get("电子邮箱", ""),
    }
    for it in items:
        if it.get("sec") or it.get("ro") or it.get("tag") != "input":
            continue
        ph = it.get("ph", "")
        if ph not in mapping:
            continue
        val = str(mapping[ph] or "").strip()
        if not val or (it.get("cur") or "").strip():
            continue
        loc = page.locator('[data-__moka_idx="%d"]' % it["idx"])
        if set_text(page, loc, val, stats):
            print("  [ok] 基础信息：%s <- %s" % (ph, val))


def _fill_profile_dropdowns(page, items, profile, stats):
    """基础信息区三个下拉：性别 / 工作经验 / 最高学历（按出现顺序）"""
    prof_sec = [it for it in items if it.get("sec") == "个人信息" and not it.get("ro")]
    drops = [it for it in prof_sec
             if it.get("ph") == "请选择" or "sd-Select-container" in it.get("cls", "")]
    pairs = [
        ("性别", profile.get("性别", "")),
        ("工作经验", profile.get("工作经验", "")),
        ("最高学历", profile.get("最高学历", "") or profile.get("学历", "")),
    ]
    for it, (name, val) in zip(drops[:3], pairs):
        if not val or (it.get("cur") or "").strip():
            continue
        loc = page.locator('[data-__moka_idx="%d"]' % it["idx"])
        pick_dropdown(page, loc, val, stats, "个人信息/" + name)


def _fill_birthday(page, profile, stats):
    """
    Moka 的「出生日期 (年龄)」是只读输入框 + 日期选择插件。
    这里先尝试解除只读后直接填入（React 会接收 change 事件），
    再尝试点击日期插件选择；仍失败则提示去「个人资料」填写。
    """
    birth = str(profile.get("出生日期") or "").strip()
    if not birth:
        return False
    try:
        items = page.evaluate(SCAN_JS)
    except Exception:
        return False
    cand = [it for it in items if "出生日期" in (it.get("ph") or "")
            or "出生日期" in (it.get("txt") or "")]
    if not cand:
        return False
    it = cand[0]
    if (it.get("cur") or "").strip():
        return True
    loc = page.locator('[data-__moka_idx="%d"]' % it["idx"])

    m = re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", birth)
    formats = [birth]
    if m:
        y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
        formats += ["%s/%s/%s" % (y, mo, d), "%s年%s月%s日" % (y, mo, d),
                    "%s-%02d-%02d" % (y, mo, d)]

    for v in formats:
        try:
            loc.evaluate("el => el.removeAttribute('readonly')")
            loc.fill(v, timeout=2000)
            loc.press("Tab", timeout=1000)
            page.wait_for_timeout(200)
            got = (loc.input_value() or "").strip()
            if got and got == v:
                stats["filled"] += 1
                print("  [ok] 出生日期：%s" % got)
                return True
        except Exception:
            continue

    # 兜底：点击日期选择插件，尝试在浮层里点选年月日
    try:
        _restore_floats(page)
        page.evaluate(MARK_SEEN_JS)
        addon = loc.locator("xpath=following-sibling::*[1]")
        addon.click(timeout=2000)
        page.wait_for_timeout(350)
        parts = m.groups() if m else ()
        if parts:
            for val in (str(int(parts[0])), str(int(parts[1])), str(int(parts[2]))):
                opts = page.evaluate(OPTIONS_JS)
                t = _best_option(opts, val)
                if t:
                    page.evaluate(CLICK_OPTION_JS, t)
                    page.wait_for_timeout(180)
            got = (loc.input_value() or "").strip()
            if got:
                stats["filled"] += 1
                print("  [ok] 出生日期（日期选择器）：%s" % got)
                _close_floats(page)
                return True
        _close_floats(page)
    except Exception:
        pass

    print("  [!] 出生日期自动填写未成功：请点右上角「个人资料」，把出生日期填为 %s" % birth)
    return False


def _cleanup_stale_work(page, resume, stats):
    """
    当页面同时存在「实习经历」和「工作经历」时，清除此前脚本残留在
    「工作经历」里的实习内容（不触碰其他真实工作经历）。
    """
    try:
        items = page.evaluate(SCAN_JS)
    except Exception:
        return 0
    secs = set(it.get("sec") for it in items if it.get("sec"))
    if "实习经历" not in secs or "工作经历" not in secs:
        return 0
    interns = resume.get("实习经历") or []
    companies = {e.get("公司", "") for e in interns if e.get("公司")}
    phrases = []
    for e in interns:
        d = e.get("职责与成果") or []
        if d and str(d[0]).strip():
            phrases.append(str(d[0]).strip()[:24])
    if not companies and not phrases:
        return 0

    work_items = [it for it in items if it.get("sec") == "工作经历"]
    groups = _split_groups(work_items, "工作经历")
    cleared = 0
    for g in groups:
        texts = [it for it in g if it.get("tag") in ("input", "textarea")
                 and not it.get("ro") and it.get("ph") not in ("年", "月")
                 and (it.get("cur") or "").strip()]
        joined = " ".join((it.get("cur") or "") for it in texts)
        if not any(c in joined for c in companies) and not any(p in joined for p in phrases):
            continue
        for it in texts:
            if it.get("ph") in ("公司名称", "职位名称") or it.get("tag") == "textarea":
                if clear_text(page, page.locator('[data-__moka_idx="%d"]' % it["idx"])):
                    cleared += 1
        for b in [it for it in g if it.get("ph") in ("年", "月") and not it.get("ro")]:
            clear_text(page, page.locator('[data-__moka_idx="%d"]' % b["idx"]))
    if cleared:
        print("  [清理] 已清除「工作经历」中残留的 %d 处实习内容（两段实习只保留在「实习经历」）" % cleared)
    return cleared


def ai_work_section(sections, resume, config):
    """
    用 AI 在页面真实板块名里识别「实习经历 / 工作经历」归属；
    启用了 AI 且有密钥时先问模型，结果必须落在真实板块列表里且遵守
    「有实习优先实习」的硬规则，否则回退规则。返回 (板块名, 来源)。
    """
    fallback = ("实习经历" if "实习经历" in sections else
                ("工作经历" if "工作经历" in sections else ""))
    if not fallback:
        return "", "无"
    s = config.get("AI设置") or {}
    if not s.get("启用AI") or not s.get("API密钥"):
        return fallback, "规则"

    companies = "、".join(e.get("公司", "") for e in (resume.get("实习经历") or []) if e.get("公司"))
    prompt = (
        "你是网申表单板块识别助手。当前网页出现的板块有：%s。\n"
        "现在要把两段实习经历（%s）填入正确的板块。\n"
        "硬规则：只要板块里存在名称含「实习」的板块，就必须选它；"
        "只有完全没有含「实习」的板块时，才选「工作经历」。\n"
        "只输出板块原名，不要解释、不要引号。" % ("、".join(sections), companies)
    )
    try:
        payload = {
            "model": s.get("模型名") or "deepseek-flash",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
        }
        req = urllib.request.Request(
            s.get("接口地址"),
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + s["API密钥"]},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.loads(r.read().decode("utf-8"))
        ans = (d["choices"][0]["message"]["content"] or "").strip().strip('"').strip("'")
        if ans in sections:
            if "实习经历" in sections and "实习" not in ans:
                return fallback, "规则（已纠正 AI 误判）"
            return ans, "AI"
    except Exception:
        pass
    return fallback, "规则"


def _fill_single_section(page, section, data, stats, resume):
    """无年月、单组板块（个人信息文本、自我描述、语言能力）"""
    try:
        items = page.evaluate(SCAN_JS)
    except Exception:
        return
    sec_items = [it for it in items if it.get("sec") == section]
    if sec_items:
        _fill_group(page, sec_items, data, section, stats, resume)


def _build_award_list(resume, projects_filled):
    """
    项目经历已经填过对应的奖项项目时，获奖处不再重复这两项；
    没有项目经历时，所有奖项（含这两项）合并进获奖经历。
    """
    awards = resume.get("奖项清单") or []
    if not awards:
        return []
    if projects_filled:
        return [a for a in awards if a.get("来源") != "项目"]
    return list(awards)


def _click_add(page, loc):
    """可靠点击板块右上角「添加」按钮"""
    try:
        loc.scroll_into_view_if_needed(timeout=3000)
    except Exception:
        pass
    for force in (False, True):
        try:
            loc.click(timeout=4000, force=force)
            page.wait_for_timeout(600)
            return True
        except Exception:
            continue
    try:
        loc.evaluate("el => el.click()")
        page.wait_for_timeout(600)
        return True
    except Exception:
        return False


def _scan_groups(page, section):
    try:
        items = page.evaluate(SCAN_JS)
    except Exception:
        return []
    sec_items = [it for it in items if it.get("sec") == section]
    if not sec_items:
        return []
    return _split_groups(sec_items, section) or [sec_items]


def _fill_section_records(page, section, data_list, stats, resume, polished=None):
    """
    幂等写入：先去重 -> 对齐行数(多删少加) -> 每组清空旧值再写入 -> 回读校验。
    无论之前页面残留了多少条旧数据，运行多少次结果都一致，不会产生重复条目。
    """
    data_list = dedup_records(data_list, section)
    if not data_list:
        return 0
    target = min(len(data_list), MAX_PER_SECTION)

    # 1) 对齐行数
    for attempt in range(target + 10):
        groups = _scan_groups(page, section)
        if not groups:
            return 0
        if len(groups) > target:
            removed = _remove_extra_groups(page, section, target)
            if not removed:
                break
            continue
        if len(groups) < target:
            sec_items = [it for it in (page.evaluate(SCAN_JS) or [])
                         if it.get("sec") == section]
            add = [it for it in sec_items if it.get("add") and it["tag"] == "button"]
            if not add:
                add = [it for it in sec_items if it.get("add")]
            if not add:
                print("  [!] %s：未找到「添加」按钮" % section)
                break
            _close_floats(page)
            before = len(groups)
            ok = _click_add(page, page.locator('[data-__moka_idx="%d"]' % add[0]["idx"]))
            if not ok:
                print("  [!] %s：点击「添加」失败" % section)
                break
            stats["added"] += 1
            after = len(_scan_groups(page, section))
            if after <= before:
                print("  [!] %s：点「添加」后组数未变，停止新增" % section)
                break
            continue
        break

    # 2) 逐组「清空旧值 -> 写入新值」，每组前重新扫描，防止 React 重渲染导致 idx 漂移
    done = 0
    for i in range(target):
        for retry in range(2):
            groups = _scan_groups(page, section)
            if i >= len(groups):
                break
            _clear_group(page, groups[i], section)
            # 清空后重新扫描（React 可能替换节点）
            groups = _scan_groups(page, section)
            if i >= len(groups):
                break
            _fill_group(page, groups[i], data_list[i], section, stats, resume, polished, i)
            # 回读关键字段确认没有串行/被覆盖
            expect = str(data_list[i].get("公司") or data_list[i].get("名称")
                         or data_list[i].get("全称") or "").strip()
            if expect:
                final_groups = _scan_groups(page, section)
                got = _group_key(final_groups[i]) if i < len(final_groups) else ""
                if got == expect:
                    done += 1
                    break
                if retry == 1:
                    print("  [!] %s 第 %d 条回读不一致（期望「%s」，实际「%s」）" % (
                        section, i + 1, expect, got))
            else:
                done += 1
                break

    # 3) 最终核对：打印实际写入的条目，方便一眼看出有无重复
    keys = [_group_key(g) for g in _scan_groups(page, section)[:target]]
    print("  [ok] %s：已处理 %d 条 -> %s" % (section, done, " | ".join(k for k in keys if k)))
    return done


def _verify_times(page, section, stats):
    """回读起止时间，若开始晚于结束则给出提示"""
    try:
        items = page.evaluate(SCAN_JS)
        sec_items = [it for it in items if it.get("sec") == section]
        for g in _split_groups(sec_items, section):
            boxes = [it for it in g if it.get("ph") in ("年", "月") and not it.get("ro")]
            if len(boxes) == 4:
                y1, m1, y2, m2 = [(b.get("cur") or "").strip() for b in boxes]
                if y1.isdigit() and y2.isdigit() and (int(y1), int(m1 or 1)) > (int(y2), int(m2 or 1)):
                    print("  [!] %s 有起止时间倒置：%s.%s - %s.%s，请手动核对" % (section, y1, m1, y2, m2))
    except Exception:
        pass


def run(page, resume, config):
    """主入口：按板块逐条填充并保存草稿。返回 handled/filled/added/saved。"""
    stats = {"handled": False, "filled": 0, "added": 0, "saved": False}
    if not resume:
        return stats

    try:
        items = page.evaluate(SCAN_JS)
    except Exception:
        return stats
    if not items:
        return stats

    secs = set(it.get("sec") for it in items if it.get("sec"))
    if not (secs & {"工作经历", "实习经历", "项目经验", "获奖经历", "教育背景"}):
        return stats  # 不是 Moka 板块表单，交回通用流程

    stats["handled"] = True
    print("\n[Moka 结构化引擎] 检测到板块表单，按简历逐条填充……")
    profile = config.get("个人信息", {})
    info = resume.get("基本信息", {})

    # 可选：启用 AI 时对长文本做一次统一润色（只润色，不改结构、不编造）
    polished = {}
    try:
        import ai_filler
        if ai_filler.get_ai_settings(config).get("启用AI"):
            polished = ai_filler.polish_long_texts(resume, config) or {}
            if polished:
                print("  [AI] 已对长文本做润色核对")
    except Exception:
        polished = {}

    # 1. 基础信息 + 个人信息区下拉 + 期望城市 + 出生日期
    _fill_basic_info(page, items, profile, stats)
    _fill_profile_dropdowns(page, items, profile, stats)
    if "个人信息" in secs:
        _fill_single_section(page, "个人信息", info, stats, resume)
    _fill_birthday(page, profile, stats)

    # 2. 实习经历：AI/规则识别实习板块，优先「实习经历」；并清理「工作经历」残留
    work_section, source = ai_work_section(secs, resume, config)
    print("  [%s] 实习经历归属板块：%s（有实习优先实习，无实习才用工作经历）" % (source, work_section or "无"))
    if "实习经历" in secs and "工作经历" in secs:
        _cleanup_stale_work(page, resume, stats)
    if work_section:
        _fill_section_records(page, work_section, resume.get("实习经历", []), stats, resume, polished)
        _verify_times(page, work_section, stats)

    # 3. 项目经历：按 resume.json 逐条填写（与奖项不重复）
    projects_filled = 0
    if "项目经验" in secs:
        projects_filled = _fill_section_records(page, "项目经验", resume.get("项目经历", []), stats, resume, polished)
        _verify_times(page, "项目经验", stats)

    # 4. 获奖经历：含奖学金 + 时间；项目里已填的两项不再重复
    if "获奖经历" in secs:
        awards = _build_award_list(resume, projects_filled > 0)
        _fill_section_records(page, "获奖经历", awards, stats, resume)
        if projects_filled:
            print("  [i] 获奖经历已排除项目经历中的 2 项，共处理 %d 项" % len(awards))
        else:
            print("  [i] 页面无已填项目经历，全部 %d 项奖项合并填入" % len(awards))

    # 5. 教育背景、语言能力、自我描述
    if "教育背景" in secs:
        _fill_section_records(page, "教育背景", resume.get("教育背景", []), stats, resume)
    if "语言能力" in secs:
        _fill_single_section(page, "语言能力", (resume.get("语言能力") or [{}])[0], stats, resume)
    if "自我描述" in secs:
        _fill_single_section(page, "自我描述", {}, stats, resume)

    # 6. 点「保存」存草稿（绝不点提交/投递）
    try:
        items = page.evaluate(SCAN_JS)
        save = [it for it in items if it["tag"] == "button" and it.get("txt", "").strip() == "保存"
                and not it.get("add")]
        if not save:
            save = [it for it in items if it.get("txt", "").strip() == "保存" and not it.get("add")]
        if save:
            _close_floats(page)
            loc = page.locator('[data-__moka_idx="%d"]' % save[0]["idx"])
            try:
                loc.scroll_into_view_if_needed(timeout=3000)
            except Exception:
                pass
            try:
                loc.click(timeout=5000, force=True)
            except Exception:
                loc.evaluate("el => el.click()")
            page.wait_for_timeout(1500)
            stats["saved"] = True
            print("  [ok] 已点击「保存」存草稿（不会自动提交/投递）")
        else:
            print("  [!] 未找到「保存」按钮，请填完自己点页面底部保存")
    except Exception as e:
        print("  [!] 点击保存失败：%s，请手动保存" % str(e)[:100])

    return stats
