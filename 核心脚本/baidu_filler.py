# -*- coding: utf-8 -*-
"""
百度招聘简历页结构化引擎（按 resume.json 覆盖重建，不提交）

与 Moka 引擎一样，采用「先对齐记录数 → 清空旧值 → 逐条写入 → 回读校验」的幂等流程，
把百度自动从附件简历解析出来的旧内容替换为程序里整理好的结构化简历。
"""

import re

SCAN_JS = r"""() => {
  document.querySelectorAll('[data-__bd_sec],[data-__bd_rec],[data-__bd_idx]').forEach(e => {
    e.removeAttribute('data-__bd_sec');
    e.removeAttribute('data-__bd_rec');
    e.removeAttribute('data-__bd_idx');
  });
  const out = [];
  let idx = 0;
  for (const sec of document.querySelectorAll('.resume-item__d8ts2')) {
    const titleEl = sec.querySelector('.common-title__CPGfm, .resume-label__fEoV-');
    const st = titleEl ? (titleEl.innerText || '').trim().split(String.fromCharCode(10))[0] : '';
    if (!st) continue;
    sec.setAttribute('data-__bd_sec', st);
    const box = sec.querySelector('.education__mwPyl') || sec;
    let rec = -1;
    for (const child of box.children) {
      if (child.classList.contains('add-one__afqKP')) continue;
      if (child.classList.contains('title__WEyUU')) continue;
      if (child.tagName === 'LABEL') continue;
      const inputs = Array.from(child.querySelectorAll('input,textarea,.brick-select-selection'))
        .filter(el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
      if (!inputs.length) continue;
      rec++;
      child.setAttribute('data-__bd_rec', String(rec));
      const del = child.querySelector('.icon__bOGGL');
      if (del) del.setAttribute('data-__bd_del', st + ':' + rec);
      for (const el of inputs) {
        let lab = '';
        const f = el.closest('.brick-field');
        if (f) {
          const l = f.querySelector('.brick-field-label');
          if (l) lab = (l.innerText || '').trim();
        }
        let disp = '';
        const isBrick = el.classList.contains('brick-select-selection');
        if (isBrick) {
          const s = el.querySelector('.brick-select-selection-selected');
          disp = s ? ((s.getAttribute('title') || s.innerText || '').trim()) : '';
        } else {
          const sel = el.closest('.ant-select');
          if (sel) {
            const d = sel.querySelector('.ant-select-selection-item');
            if (d) disp = (d.innerText || '').trim();
          }
        }
        el.setAttribute('data-__bd_idx', String(idx));
        el.setAttribute('data-__bd_lab', lab);
        out.push({
          idx: idx++, sec: st, rec: rec, lab: lab,
          tag: isBrick ? 'brick-select' : el.tagName.toLowerCase(),
          type: (el.type || '').toLowerCase(),
          ph: el.getAttribute('placeholder') || '',
          val: (el.value || '').slice(0, 200), disp: disp.slice(0, 100),
          ro: !!(el.disabled || el.readOnly),
        });
      }
    }
  }
  return out;
}"""


def is_baidu(page):
    try:
        if "talent.baidu.com" not in (page.url or "").lower():
            return False
        return page.locator(".resume-item__d8ts2").count() > 0
    except Exception:
        return False


def _scan(page):
    try:
        return page.evaluate(SCAN_JS)
    except Exception:
        return []


def _rec_count(items, sec):
    return len(set(it["rec"] for it in items if it["sec"] == sec))


def _rec_items(items, sec, rec):
    return [it for it in items if it["sec"] == sec and it["rec"] == rec]


def _loc(page, it):
    return page.locator('[data-__bd_idx="%d"]' % it["idx"])


def _read(page, it):
    """读取控件实际显示值（含 Ant Design 下拉）"""
    try:
        return page.evaluate(
            """(i) => { const e = document.querySelector('[data-__bd_idx="' + i + '"]');
              if (!e) return '';
              if (e.classList.contains('brick-select-selection')) {
                const s = e.querySelector('.brick-select-selection-selected');
                return s ? ((s.getAttribute('title') || s.innerText || '').trim()) : '';
              }
              const s = e.closest('.ant-select');
              const d = s && s.querySelector('.ant-select-selection-item');
              return (e.value || (d ? d.innerText.trim() : '') || '').trim(); }""",
            it["idx"],
        )
    except Exception:
        return it.get("disp") or it.get("val") or ""


def _set_text(page, it, value, stats=None):
    """写入文本并回读校验；遇到成对 textarea 只填带 placeholder 的主框"""
    if not value:
        return False
    try:
        loc = _loc(page, it)
        loc.fill(str(value), timeout=2500)
        loc.blur(timeout=800)
        page.wait_for_timeout(60)
        got = _read(page, it)
        ok = bool(got and str(value)[:12] in got)
        if ok and stats is not None:
            stats["filled"] += 1
        return ok
    except Exception:
        return False


def _set_brick_select(page, it, wanted, stats=None):
    """百度 brick-select：点击展开 → 读选项 → 点选 → 回读"""
    w = str(wanted or "").strip()
    if not w:
        return False
    try:
        loc = _loc(page, it)
        if _read(page, it) == w:
            return True
        page.evaluate("document.querySelectorAll('*').forEach(e=>e.setAttribute('data-__bd_seen','1'))")
        loc.click(timeout=2500)
        page.wait_for_timeout(350)
        opts = page.evaluate(r"""() => Array.from(new Set(Array.from(document.querySelectorAll('*'))
          .filter(e => !e.hasAttribute('data-__bd_seen')
            && e.getBoundingClientRect().width > 0 && e.getBoundingClientRect().height > 0
            && !e.querySelector('input,textarea')
            && (e.innerText || '').trim().length <= 40)
          .map(e => (e.innerText || '').trim()).filter(Boolean)))""")
        target = w if w in opts else None
        if not target:
            for t in opts:
                if w in t or t in w:
                    target = t
                    break
        if target:
            page.evaluate(
                """(t) => { for (const e of document.querySelectorAll('*')) {
                  if (e.hasAttribute('data-__bd_seen')) continue;
                  if (e.getBoundingClientRect().width <= 0) continue;
                  if (e.children.length === 0 && (e.innerText || '').trim() === t) { e.click(); return true; }
                } return false; }""",
                target,
            )
            page.wait_for_timeout(250)
        got = _read(page, it)
        ok = bool(got and (got == w or w in got or got in w))
        if ok and stats is not None:
            stats["filled"] += 1
        return ok
    except Exception:
        return False


def _set_select_like(page, it, wanted, stats=None):
    """Ant Design / 自定义下拉：输入关键词 → 点选候选 → 回读"""
    w = str(wanted or "").strip()
    if not w:
        return False
    if it.get("tag") == "brick-select":
        return _set_brick_select(page, it, w, stats)
    try:
        loc = _loc(page, it)
        cur = _read(page, it)
        if cur == w:
            return True
        page.evaluate("document.querySelectorAll('*').forEach(e=>e.setAttribute('data-__bd_seen','1'))")
        try:
            loc.click(timeout=2000)
        except Exception:
            pass
        if it["type"] == "search":
            loc.fill(w, timeout=2000)
            page.wait_for_timeout(400)
        else:
            page.wait_for_timeout(250)
        opts = page.evaluate(r"""() => Array.from(document.querySelectorAll('*'))
          .filter(e => !e.hasAttribute('data-__bd_seen')
            && e.getBoundingClientRect().width > 0 && e.getBoundingClientRect().height > 0
            && !e.querySelector('input,textarea')
            && (e.innerText || '').trim().length <= 50)
          .map(e => (e.innerText || '').trim()).filter(Boolean)""")
        target = None
        for t in opts:
            if t == w:
                target = t
                break
        if not target:
            for t in opts:
                if w in t or t in w:
                    target = t
                    break
        if target:
            page.evaluate(
                """(t) => { for (const e of document.querySelectorAll('*')) {
                  if (e.hasAttribute('data-__bd_seen')) continue;
                  if (e.getBoundingClientRect().width <= 0) continue;
                  if (e.children.length === 0 && (e.innerText || '').trim() === t) { e.click(); return true; }
                } return false; }""",
                target,
            )
            page.wait_for_timeout(200)
        else:
            loc.press("Enter", timeout=1000)
            page.wait_for_timeout(200)
        got = _read(page, it)
        ok = bool(got and (got == w or w in got or got in w))
        if ok and stats is not None:
            stats["filled"] += 1
        return ok
    except Exception:
        return False


def _clear_record(page, items, sec, rec):
    """清空一条记录的所有可编辑内容，避免旧解析数据串位"""
    for it in _rec_items(items, sec, rec):
        if it.get("ro") or it["type"] in ("radio", "checkbox") or it.get("tag") == "brick-select":
            continue
        try:
            loc = _loc(page, it)
            loc.fill("", timeout=1500)
            loc.blur(timeout=500)
            page.wait_for_timeout(30)
        except Exception:
            pass


def _align(page, sec, target, stats=None):
    """把板块记录数对齐到 target：多则点删除图标，少则点添加按钮"""
    for _ in range(target + 6):
        items = _scan(page)
        n = _rec_count(items, sec)
        if n == target:
            return True
        if n > target:
            rec = max(it["rec"] for it in items if it["sec"] == sec)
            box = page.locator('[data-__bd_sec="%s"] [data-__bd_rec="%d"]' % (sec, rec))
            try:
                box.hover(timeout=2000)
                del_btn = box.locator(".icon__bOGGL")
                if del_btn.count() > 0:
                    del_btn.first.click(timeout=2000)
                    page.wait_for_timeout(250)
                    if stats is not None:
                        stats["removed"] += 1
                    continue
            except Exception:
                pass
            _clear_record(page, items, sec, rec)
            return True
        # 少则点「添加」
        add = page.locator('[data-__bd_sec="%s"] .add-one__afqKP' % sec)
        if add.count() == 0:
            print("  [!] %s：未找到添加按钮" % sec)
            return False
        try:
            add.first.click(timeout=2500)
            page.wait_for_timeout(300)
            if stats is not None:
                stats["added"] += 1
        except Exception:
            print("  [!] %s：点击添加失败" % sec)
            return False
    return False


def parse_ym(text):
    """把 2025.6-2025.9 / 2024-03 至 2024-07 转成 (YYYY-MM, YYYY-MM)"""
    s = str(text or "").replace("年", "-").replace("月", "")
    nums = re.findall(r"(20\d{2})[.\-/](\d{1,2})", s)
    out = []
    for y, m in nums:
        out.append("%s-%02d" % (y, int(m)))
    if len(out) >= 2:
        return out[0], out[1]
    if len(out) == 1:
        return out[0], ""
    return "", ""


def _fill_record(page, sec, rec, mapping, stats=None):
    """按标签把 mapping 写进一条记录；每条前重新扫描，避免重渲染后 idx 失效"""
    items = _scan(page)
    group = _rec_items(items, sec, rec)
    if not group:
        return 0
    done = 0
    for lab, val, how in mapping:
        if not val:
            continue
        found = [it for it in group if it["lab"] == lab and it.get("ph")]
        if not found:
            found = [it for it in group if it["lab"] == lab]
        if not found:
            continue
        # 成对 textarea 只填带 placeholder 的主框
        if len(found) > 1:
            ph = [x for x in found if x.get("ph")]
            found = ph or found
        it = found[0]
        if how == "select":
            ok = _set_select_like(page, it, val, stats)
        else:
            ok = _set_text(page, it, val, stats)
        if ok:
            done += 1
    return done


def _fill_work(page, resume, stats):
    sec = "工作经历"
    data = resume.get("实习经历", []) or []
    if not data:
        return
    # 若「无工作经历」被勾选，取消勾选，否则填写内容不生效
    try:
        cb = page.locator('[data-__bd_sec="%s"] .no-work-experience__LvU9V input' % sec)
        if cb.count() > 0 and cb.first.is_checked():
            cb.first.uncheck(timeout=2000)
            page.wait_for_timeout(200)
    except Exception:
        pass
    if not _align(page, sec, len(data), stats):
        return
    for i, d in enumerate(data):
        start, end = parse_ym(d.get("时间", ""))
        desc = "\n".join(str(x) for x in (d.get("职责与成果") or []) if str(x).strip())
        company = str(d.get("公司", ""))
        industry = ""
        for _iv, _iks in (("互联网/电子商务", ("互联网", "科技", "网络", "信息", "数据", "软件", "智能", "电商")),
                          ("广告/营销", ("广告", "营销", "传媒", "公关", "文化", "传播"))):
            if any(_k in company for _k in _iks):
                industry = _iv
                break
        mapping = [
            ("企业名称", company, "text"),
            ("行业类别", industry, "select"),
            ("起止时间", start, "text"),
            ("起止时间", end, "text"),
            ("所在部门", str(d.get("部门", "")).replace("|", " "), "text"),
            ("职位名称", d.get("职位", ""), "text"),
            ("工作描述", desc, "text"),
        ]
        # 起止时间有两个同标签框，按 placeholder 区分
        items = _scan(page)
        group = _rec_items(items, sec, i)
        dates = [it for it in group if it["lab"] == "起止时间" or "开始时间" in it["ph"] or "结束时间" in it["ph"]]
        for it, val in zip(dates, (start, end)):
            if val:
                _set_text(page, it, val, stats)
        mapping = [m for m in mapping if m[0] != "起止时间"]
        _fill_record(page, sec, i, mapping, stats)
        print("  [ok] %s %d：%s | %s | %s-%s" % (sec, i + 1, d.get("公司"), d.get("职位"), start, end))


def _fill_projects(page, resume, stats):
    sec = "项目经验"
    data = resume.get("项目经历", []) or []
    if not data:
        return
    if not _align(page, sec, len(data), stats):
        return
    for i, d in enumerate(data):
        start, end = parse_ym(d.get("时间", ""))
        items = _scan(page)
        group = _rec_items(items, sec, i)
        dates = [it for it in group if it["lab"] == "起止时间" or "开始时间" in it["ph"] or "结束时间" in it["ph"]]
        for it, val in zip(dates, (start, end)):
            if val:
                _set_text(page, it, val, stats)
        mapping = [
            ("项目名称", d.get("名称", ""), "text"),
            ("项目职务", d.get("角色", ""), "text"),
            ("项目描述", d.get("项目描述", ""), "text"),
            ("项目职责", d.get("项目中职责", ""), "text"),
        ]
        _fill_record(page, sec, i, mapping, stats)
        print("  [ok] %s %d：%s | %s-%s" % (sec, i + 1, d.get("名称"), start, end))


def _fill_edu(page, resume, stats):
    sec = "教育经历"
    data = resume.get("教育背景", []) or []
    if not data:
        return
    d = data[0]
    if not _align(page, sec, 1, stats):
        return
    start, end = parse_ym(d.get("时间", ""))
    items = _scan(page)
    group = _rec_items(items, sec, 0)
    dates = [it for it in group if it["lab"] == "起止时间" or "开始时间" in it["ph"] or "结束时间" in it["ph"]]
    for it, val in zip(dates, (start, end)):
        if val:
            _set_text(page, it, val, stats)
    school = [it for it in group if it["type"] == "search" or "学校" in it["lab"]]
    if school:
        _set_select_like(page, school[0], d.get("学校", ""), stats)
    _fill_record(page, sec, 0, [
        ("学历", d.get("学历", ""), "select"),
        ("专业", d.get("专业", ""), "text"),
    ], stats)
    print("  [ok] %s：%s | %s | %s-%s" % (sec, d.get("学校"), d.get("专业"), start, end))


def _fill_basic(page, profile, resume, stats):
    """基础信息 / 应聘信息：只校正明确不一致的字段"""
    items = _scan(page)
    basic = [it for it in items if it["sec"] == "基础信息"]
    mapping = {
        "姓名": profile.get("姓名", ""),
        "移动电话": profile.get("手机号", ""),
        "预计毕业时间": profile.get("毕业时间", ""),
    }
    for it in basic:
        w = mapping.get(it["lab"])
        if not w:
            continue
        cur = _read(page, it)
        if cur and cur != w:
            _set_text(page, it, w, stats)


def _click_save(page, stats):
    try:
        before_url = page.url or ""
        clicked = page.evaluate(r"""() => {
          for (const b of document.querySelectorAll('button')) {
            const t = (b.innerText || '').trim();
            if ((t === '保存' || t === '保存草稿') && b.getBoundingClientRect().width > 0) {
              b.click(); return t;
            }
          }
          return '';
        }""")
        if clicked:
            page.wait_for_timeout(1500)
            stats["saved"] = True
            print("  [ok] 已点击「%s」保存草稿（不会自动提交/投递）" % clicked)
            # 百度保存后会跳到「我的简历」首页，回到编辑页再截图，方便核对
            if "/resume/edit" in before_url and "/resume/edit" not in (page.url or ""):
                try:
                    page.goto(before_url, wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(3000)
                except Exception:
                    pass
    except Exception:
        pass


def run(page, resume, cfg):
    stats = {"filled": 0, "added": 0, "removed": 0, "saved": False}
    if not is_baidu(page):
        print("[百度引擎] 当前不是百度招聘简历页，跳过")
        return stats
    print("[百度结构化引擎] 按 resume.json 覆盖重建教育与经历……")
    profile = cfg.get("个人信息", {}) or {}
    _fill_basic(page, profile, resume, stats)
    _fill_edu(page, resume, stats)
    _fill_work(page, resume, stats)
    _fill_projects(page, resume, stats)
    _click_save(page, stats)
    return stats
