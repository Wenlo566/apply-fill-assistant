# -*- coding: utf-8 -*-
"""
网申自适应填表引擎（站点无关）

设计目标：换一个网申网站，不需要再改代码。
统一处理各类常见表单实现：
  - 原生 input / textarea / select / radio / date
  - Ant Design / Element UI / Moka / Phoenix(哈啰) / 自研 等自定义下拉、联想搜索框
  - 日历弹层（可直接输入的日期框、年+月面板、年+月+日面板、拆分年月日下拉）
  - 多条目经历（教育/工作/实习/项目/获奖/语言/校园），自动增删对齐、逐条写入不串位
  - 「保存 / 保存草稿」，绝不点「提交 / 投递」
"""

import re
import sys

import ai_filler

# ---------------------------------------------------------------- 通用工具

def norm(s):
    return re.sub(r"[\s\u3000]+", "", str(s or "")).lower()


def _digits(s, n=2):
    s = str(s or "").strip()
    return s.zfill(n) if s.isdigit() else s


def parse_time(text):
    """把 '2025.6-2025.9' / '2023-09 至 2027-06' / '2005-05-13' / '2025.12'
    解析成 [(年,月,日), ...]，月/日补零。"""
    s = str(text or "").strip()
    if not s:
        return []
    out = []
    for m in re.finditer(r"(\d{4})\s*[.\-/年]\s*(\d{1,2})(?:\s*[.\-/月]\s*(\d{1,2})(?!\d))?", s):
        out.append((m.group(1), _digits(m.group(2)), _digits(m.group(3) or "")))
    return out


def first_time(text, idx=0):
    ts = parse_time(text)
    return ts[idx] if len(ts) > idx else ("", "", "")


def time_str(t, with_day=False):
    if not t or not t[0]:
        return ""
    s = "%s-%s" % (t[0], t[1] or "01")
    if with_day and t[2]:
        s += "-%s" % t[2]
    return s


def join_text(v):
    if isinstance(v, (list, tuple)):
        return "\n".join(str(x) for x in v if str(x).strip())
    return str(v or "").strip()


# ---------------------------------------------------------------- 页面扫描 JS

SCAN_JS = r"""() => {
  document.querySelectorAll('[data-__u_idx]').forEach(e => e.removeAttribute('data-__u_idx'));
  document.querySelectorAll('[data-__u_add]').forEach(e => e.removeAttribute('data-__u_add'));
  document.querySelectorAll('[data-__u_del]').forEach(e => e.removeAttribute('data-__u_del'));

  const isFixed = (e) => {
    let p = e;
    for (let i=0;i<5 && p;i++) {
      try {
        const pos = getComputedStyle(p).position;
        if (pos === 'fixed' || pos === 'sticky') return true;
      } catch(_){}
      p = p.parentElement;
    }
    return false;
  };
  const inNav = (e) => !!e.closest('[role="tablist"],.van-tabs__nav,[class*="tabs-nav"],[class*="tab-nav"],[class*="tabbar"],header,nav,.ant-anchor-wrapper,.ant-anchor,.ant-menu');
  const cleanHead = (t) => {
    t = (t || '').replace(/\s+/g, ' ').replace(/[／]/g, '/').replace(/[*＊]/g, '').trim();
    t = t.replace(/\s*(必填|选填)\s*$/g, '').replace(/\s*(必填|选填)\s*/g, ' ').trim();
    if (t.length > 18) t = t.slice(0, 18);
    return t;
  };
  const HEAD_RE = /^(个人信息|个人基本信息|基本信息|基础信息|个人资料|求职意向|教育经历|教育背景|实习经历|工作经历|工作\/实习经历|实习\/工作经历|项目经历|项目经验|获奖经历|获奖情况|竞赛\/获奖经历|荣誉奖项|荣誉与奖励|校园经历|校内活动|学生干部经历|社会实践|语言能力|英语能力|其他外语能力|语言\/证书|语言与证书|其他技能\/证书|技能证书|专业技能|其他证书|自我评价|自我描述|自我简介|简历附件|作品|论文|发明专利|紧急联系人|奖励情况|附加信息|是否有.*亲属.*)$/;

  let minFieldX = 1e9;
  document.querySelectorAll('input,textarea,select').forEach(e => {
    const r = e.getBoundingClientRect();
    if (r.width > 0 && r.height > 0 && r.left < minFieldX) minFieldX = r.left;
  });

  const rawHeadings = [];
  const pushHead = (e, txt) => {
    const r = e.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0 || isFixed(e) || inNav(e)) return;
    if (r.left > minFieldX + 600 && minFieldX < 1e9) return;
    const y = r.top + scrollY;
    if (rawHeadings.some(h => Math.abs(h.y - y) < 14 && h.txt === txt)) return;
    rawHeadings.push({txt, y, x: r.left});
  };

  // 北森 / hotjob 等老式表单：每个分区是 .form-cell，标题固定在 .tit-wrap .tit p
  let formCellHeads = [];
  document.querySelectorAll('.form-cell .tit-wrap .tit p,.form-cell .tit-wrap .tit,.form-cell .tit p').forEach(e => {
    const t = cleanHead((e.innerText || e.getAttribute('title') || '').trim());
    if (!t || t.length > 20) return;
    const r = e.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0 || isFixed(e)) return;
    const y = r.top + scrollY;
    if (formCellHeads.some(h => Math.abs(h.y - y) < 14 && h.txt === t)) return;
    formCellHeads.push({txt: t, y, x: r.left});
  });
  const cellSecOf = (el) => {
    let cell = null;
    try { cell = el.closest('.form-cell'); } catch (_) {}
    if (!cell) return '';
    const t = cell.querySelector('.tit-wrap .tit p,.tit-wrap .tit,.tit p');
    return t ? cleanHead((t.innerText || t.getAttribute('title') || '').trim()) : '';
  };

  document.querySelectorAll('.module-title__label,.module-title,[class*="module-title"],[class*="section-title"],[class*="sectionTitle"],[class*="block-title"],[class*="blockTitle"],[class*="card-title"],.ant-card-head-title').forEach(e => {
    const t = cleanHead((e.innerText || '').trim());
    if (!t) return;
    if (HEAD_RE.test(t) || t.length <= 12) pushHead(e, t);
  });
  document.querySelectorAll('h1,h2,h3,h4,h5,span,div,p').forEach(e => {
    if (e.children.length > 1) return;
    const t = cleanHead((e.innerText || '').trim());
    if (!t || !HEAD_RE.test(t)) return;
    pushHead(e, t);
  });
  const xGroups = {};
  for (const h of rawHeadings) {
    const k = Math.round(h.x / 60) * 60;
    (xGroups[k] = xGroups[k] || []).push(h);
  }
  let bestKey = null, bestCount = 0;
  for (const k of Object.keys(xGroups)) {
    if (xGroups[k].length > bestCount) { bestCount = xGroups[k].length; bestKey = k; }
  }
  let headings;
  if (formCellHeads.length) {
    headings = formCellHeads.slice();
  } else {
    headings = bestKey ? xGroups[bestKey].slice() : rawHeadings.slice();
  }
  headings.sort((a,b) => a.y - b.y);
  if (!headings.length) headings = rawHeadings.slice().sort((a,b) => a.y - b.y);

  const secOf = (y) => {
    let s = '';
    for (const h of headings) { if (h.y <= y + 30) s = h.txt; else break; }
    return s;
  };

  const modTitleOf = (el) => {
    let p = el.parentElement, depth = 0;
    while (p && depth < 14) {
      const mods = p.querySelectorAll('.module-title');
      if (mods.length > 1) break;
      const labs = p.querySelectorAll('.module-title__label');
      if (labs.length === 1) {
        const t = cleanHead(labs[0].innerText || '');
        if (t) return t;
      }
      p = p.parentElement; depth++;
    }
    return '';
  };

  const adds = [];
  document.querySelectorAll('button,a,span,div').forEach(e => {
    if (e.children.length > 3) return;
    const t = (e.innerText || '').trim().replace(/\s+/g,'');
    if (!/^[+＋]?\s*(添加|新增|增加)/.test(t) || t.length > 22) return;
    let r = e.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0 || isFixed(e)) return;
    // 尽量取最内层带同样文字的按钮（外层容器点中心可能点不到按钮，例如飞书招聘的「添加」）
    let target = e;
    for (const c of e.querySelectorAll('button,a,span,div')) {
      if (c.children.length > 2) continue;
      const cr = c.getBoundingClientRect();
      if (cr.width <= 0 || cr.height <= 0) continue;
      const ct = (c.innerText || '').trim().replace(/\s+/g,'');
      if (ct === t) target = c;
    }
    r = target.getBoundingClientRect();
    const y = r.top + scrollY;
    if (adds.some(a => a.txt === t && Math.abs(a.y - y) < 25)) return;
    target.setAttribute('data-__u_add', '1');
    adds.push({txt: t, y, sec: secOf(y)});
  });
  const dels = [];
  document.querySelectorAll('button,a,span,i,div').forEach(e => {
    if (e.children.length > 2) return;
    const cls = (e.className || '').toString();
    const t = (e.innerText || '').trim();
    if (!/删除|移除|delete|remove|trash|icondelete|icontrash/i.test(cls + ' ' + t)) return;
    const r = e.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0 || isFixed(e)) return;
    e.setAttribute('data-__u_del', '1');
    dels.push({y: r.top + scrollY, sec: secOf(r.top + scrollY)});
  });

  const cleanLab = (t) => {
    t = (t || '').replace(/\s+/g, ' ').replace(/[*＊]/g, '').trim();
    t = t.replace(/\s*(必填|选填)\s*$/g, '').trim();
    if (!t || t.length > 42) return '';
    if (/^\d+(\s*\/\s*\d+)?$/.test(t) || /^\d+\s*字$/.test(t)) return '';
    if (/^\d{4}[-./年]\d{1,2}/.test(t)) return '';
    if (t.includes('请输入') || t.includes('请选择') || t === '中国大陆') return '';
    return t;
  };
  const labText = (l) => {
    if (!l) return '';
    let s = '';
    for (const node of l.childNodes) {
      if (node.nodeType === 3) s += node.textContent || '';
      else if (node.nodeType === 1) {
        const cls = (node.className || '').toString();
        if (/warning|tips|tip|help|required|optional|asterisk|tooltip|icon/i.test(cls)) continue;
        s += node.textContent || '';
      }
    }
    s = s.replace(/\s+/g, ' ').replace(/[*＊]/g, '').trim();
    if (!s) s = (l.innerText || '').replace(/\s+/g, ' ').trim();
    return cleanLab(s) || cleanLab(l.innerText || '');
  };
  const LABEL_SEL = '.el-form-item__label,.ant-form-item-label,.form-item__title,.form-item__label,.form-item__text,.brick-field-label,[class*="field-label"],[class*="field-title"],[class*="item-label"],[class*="item-title"]';
  const fiOf = (el) => {
    let fi = el.closest('.el-form-item,.ant-form-item,.form-item');
    if (!fi) fi = el.closest('[class*="form-item"],[class*="formItem"]');
    return fi;
  };

  const labelOf = (el) => {
    const fi = fiOf(el);
    if (fi) {
      const l = fi.querySelector(LABEL_SEL) || fi.querySelector('label');
      const t = labText(l);
      if (t) return t;
    }
    let box = el.parentElement;
    for (let k=0; k<8 && box; k++) {
      const sel = box.querySelector(LABEL_SEL);
      const t = labText(sel);
      if (t) return t;
      for (const c of box.children) {
        if (c === el || c.contains(el) || c.querySelector('input,textarea,select,[contenteditable="true"]')) continue;
        const t2 = labText(c);
        if (t2) return t2;
      }
      if (box.querySelectorAll('input,textarea,select').length > 1) break;
      box = box.parentElement;
    }
    if (el.id) {
      try {
        const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
        const t = labText(l);
        if (t) return t;
      } catch(_){}
    }
    return cleanLab(el.getAttribute('aria-label') || el.getAttribute('title') || el.getAttribute('placeholder'));
  };

  const dispOf = (el) => {
    let s = '';
    const sels = ['.ant-select-selection-item','.el-select__selected-item','.el-select__placeholder',
                  '[class*="selection-item"]','[class*="display-value"]','[class*="placeHolder"]',
                  '[class*="select-value"]','[class*="selected-text"]'];
    const box = el.closest('.el-select,.ant-select,[class*="select"],[class*="field"],[class*="control"]') || el.parentElement;
    for (const sel of sels) {
      const d = box && box.querySelector(sel);
      const txt = d ? (d.innerText || '').trim() : '';
      if (txt && txt !== '请选择' && txt !== '请输入' && txt.length <= 60) { s = txt; break; }
    }
    return s;
  };

  const PICK_SEL = '.el-select,.el-cascader,.cascade-select,.el-date-editor,.el-time-picker,.ant-select,.ant-picker,.ant-calendar-picker,.ant-cascader-picker,.mul-school,[class*="select-wrapper"],[class*="picker-container"]';
  const els = Array.from(document.querySelectorAll('input,textarea,select'));
  const out = [];
  let idx = 0;
  const scanned = new WeakSet();
  const fiSeen = new WeakMap();

  const addItem = (el, radioLabel) => {
    if (scanned.has(el)) return;
    const isLabel = !!radioLabel;
    const type = isLabel ? 'radio' : ((el.type || '').toLowerCase());
    if (!isLabel) {
      const st = getComputedStyle(el), r0 = el.getBoundingClientRect();
      if (st.display === 'none' || st.visibility === 'hidden' || r0.width <= 0 || r0.height <= 0) return;
      if (type === 'hidden' || type === 'file') return;
      if (el.closest('.common-unmodeled-layer,.ant-picker-dropdown,.el-picker-panel,.el-popper,.el-select-dropdown,.el-cascader__dropdown,[role="listbox"]')) return;
    }
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return;
    scanned.add(el);
    const tag = isLabel ? 'labelradio' : el.tagName.toLowerCase();
    const y = r.top + scrollY;
    const fi = isLabel ? el.closest('.el-form-item,.ant-form-item,.form-item') : fiOf(el);
    let sub = 0;
    if (fi) { sub = fiSeen.get(fi) || 0; fiSeen.set(fi, sub + 1); }

    const ph = isLabel ? '' : (el.getAttribute('placeholder') || '');
    const cls = (el.className || '').toString();
    const wrap = el.closest('[class*="form-item"],[class*="field"],[class*="control"]') || el.parentElement;
    const wrapCls = (wrap && wrap.className || '').toString();
    const pickerEl = isLabel ? null : el.closest(PICK_SEL);
    let pick = '';
    if (!isLabel) {
      const lab0 = labelOf(el);
      if (el.closest('.mul-school')) pick = 'mul-school';
      else if (el.closest('.cascade-select')) pick = 'cascade';
      else if (el.closest('.el-cascader')) pick = 'el-cascader';
      else if (el.closest('.el-select')) pick = 'el-select';
      else if (el.closest('.ant-select')) pick = 'el-select';
      else if (el.closest('.el-date-editor')) pick = 'date';
      else if (el.closest('.ant-calendar-picker')) pick = 'ant-date';
      else if (el.closest('.ant-picker')) pick = 'date';
      else if (el.tagName === 'INPUT' && /^(毕业院校|学校|就读学校|学校名称|院校)$/.test(lab0) && /请选择|请输入|选择/.test(ph) && !el.readOnly) pick = 'school-picker';
    }
    let dateType = '';
    if (pick === 'date') {
      const de = el.closest('.el-date-editor,.ant-picker');
      const m = ((de && de.className) || '').toString().match(/el-date-editor--([a-z-]+)/);
      dateType = m ? m[1] : '';
    }

    let lab = '', opt = '', val = '';
    if (type === 'radio' || type === 'checkbox') {
      const lb = isLabel ? el : (el.closest('label') || el.parentElement);
      opt = cleanLab(lb ? (lb.innerText || '') : '');
      const fl = fi && fi.querySelector(LABEL_SEL);
      const tl = labText(fl);
      lab = (tl && tl !== opt) ? tl : (modTitleOf(el) || tl || '');
      const inp = isLabel ? el.querySelector('input[type="radio"],input[type="checkbox"]') : el;
      const lbEl = isLabel ? el : el.closest('label');
      val = ((inp && inp.checked) || (lbEl && lbEl.classList && lbEl.classList.contains('is-checked'))) ? '1' : '';
    } else {
      lab = labelOf(el);
      val = (el.value || '').trim();
    }
    const disp = isLabel ? '' : dispOf(el);
    const readonlyRaw = isLabel ? false : !!(el.readOnly || el.hasAttribute('readonly'));
    const isDate = pick === 'date' || pick === 'ant-date' || (!isLabel && (type === 'date' || type === 'month' || type === 'datetime-local')) ||
      /出生|生日|开始时间|结束时间|起止时间|起始时间|入学时间|毕业时间|获奖时间|获奖日期|发表时间|发布时间|时间|日期/.test(lab) ||
      (!isLabel && /^\d{4}-\d{1,2}(-\d{1,2})?$/.test(val));
    const isDrop = tag === 'select' || type === 'radio' || type === 'checkbox' ||
      (!!pick && pick !== 'date' && pick !== 'ant-date' && pick !== 'school-picker') || (!!pickerEl && !isDate) ||
      /请选择|select|dropdown|combobox|picker/i.test(ph + ' ' + cls + ' ' + wrapCls) ||
      (/学历|学位|民族|政治面貌|性别|城市|省份|地区|语言|语种|类型|状态|行业|级别|岗位性质|工作性质|国籍|籍贯|来源|渠道|面试地点|类别|排名/.test(lab) && !isDate);

    let dateOrd = 0;
    if (isDate && fi) {
      for (const x of fi.querySelectorAll('input')) {
        if (x === el) break;
        if (x.type === 'date' || x.type === 'month' || x.closest('.el-date-editor,.ant-picker')) dateOrd++;
      }
    }
    const clickable = !!(pickerEl || pick);
    const skip = (el.disabled && pick !== 'cascade') || (readonlyRaw && !clickable && !/请选择/.test(ph));

    el.setAttribute('data-__u_idx', String(idx));
    out.push({
      idx: idx++, tag, type, lab, opt: String(opt).slice(0, 40), ph, cls: cls.slice(0, 140), wrapCls: wrapCls.slice(0, 140),
      val: val.slice(0, 200), disp: disp.slice(0, 100), y,
      domId: (el.id || '').slice(0, 80), domCy: (el.getAttribute('data-cy') || '').slice(0, 80),
      ro: skip, dis: !!el.disabled, readonly: readonlyRaw,
      sec: cellSecOf(el) || secOf(y), mod: modTitleOf(el),
      req: !!(fi && (fi.classList.contains('is-required') || fi.classList.contains('required') || fi.classList.contains('is-needed') || (fi.classList.contains('ant-form-item') && fi.querySelector('.ant-form-item-required')))),
      isDate, isDrop, dateOrd, pick, dateType, sub, checked: val === '1',
      options: tag === 'select' ? Array.from(el.options).map(o => ({text: (o.text || '').trim(), value: o.value})) : [],
    });
  };

  for (const el of els) {
    const type = (el.type || '').toLowerCase();
    if (type === 'file') continue;
    if (type === 'radio' || type === 'checkbox') {
      const r = el.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) continue;
      if (el.closest('.common-unmodeled-layer')) continue;
    }
    addItem(el, false);
  }
  document.querySelectorAll('label.el-radio,label.ant-radio-wrapper,label.el-radio-button,.el-radio-button').forEach(l => {
    const st = getComputedStyle(l), r = l.getBoundingClientRect();
    if (st.display === 'none' || st.visibility === 'hidden' || r.width <= 0 || r.height <= 0) return;
    if (l.closest('.common-unmodeled-layer')) return;
    const inp = l.querySelector('input[type="radio"]');
    if (inp && scanned.has(inp)) return;
    if (scanned.has(l)) return;
    addItem(l, true);
  });

  // Ant Design v3 自绘下拉（.ant-select）：真实 input 常被 display:none 藏起来，
  // 这里直接把 .ant-select-selection 登记成可点击控件。
  document.querySelectorAll('.ant-select').forEach(sel => {
    let st; try { st = getComputedStyle(sel); } catch (_) { return; }
    const r = sel.getBoundingClientRect();
    if (st.display === 'none' || st.visibility === 'hidden' || r.width <= 4 || r.height <= 6) return;
    if (sel.closest('.common-unmodeled-layer,.ant-select-dropdown,.ant-modal-wrap,.ant-calendar-picker-container,[role="listbox"]')) return;
    if (Array.from(sel.querySelectorAll('input')).some(i => scanned.has(i))) return;
    const trigger = sel.querySelector('.ant-select-selection') || sel.querySelector('.ant-select-selector') || sel;
    const tr = trigger.getBoundingClientRect();
    if (tr.width <= 0 || tr.height <= 0) return;
    if (scanned.has(trigger)) return;
    scanned.add(trigger);
    const fi = sel.closest('.ant-form-item');
    let sub = 0;
    if (fi) { sub = fiSeen.get(fi) || 0; fiSeen.set(fi, sub + 1); }
    const lab = fi ? labText(fi.querySelector(LABEL_SEL) || fi.querySelector('label')) : cleanLab(sel.getAttribute('aria-label') || sel.getAttribute('title') || '');
    const phEl = sel.querySelector('.ant-select-selection__placeholder');
    const ph = phEl ? (phEl.innerText || '').trim() : '';
    const valEl = sel.querySelector('.ant-select-selection-selected-value');
    const val = valEl && getComputedStyle(valEl).display !== 'none' ? (valEl.innerText || valEl.getAttribute('title') || '').trim() : '';
    const disabled = sel.classList.contains('ant-select-disabled') || sel.classList.contains('ant-select-selection--disabled') || !!sel.querySelector('.ant-select-selection--disabled');
    const pick = sel.closest('.cascader-plugins-wrap') ? 'ant-cascade' : 'ant-select';
    const y = tr.top + scrollY;
    const required = !!(fi && (fi.classList.contains('is-required') || fi.classList.contains('required') || fi.querySelector('.ant-form-item-required')));
    trigger.setAttribute('data-__u_idx', String(idx));
    out.push({
      idx: idx++, tag: 'div', type: 'select', lab: lab, opt: '', ph: ph, cls: (sel.className || '').toString().slice(0, 140),
      wrapCls: ((sel.parentElement && sel.parentElement.className) || '').toString().slice(0, 140),
      val: val.slice(0, 200), disp: val.slice(0, 100), y,
      ro: disabled, dis: disabled, readonly: false,
      sec: cellSecOf(sel) || secOf(y), mod: modTitleOf(sel),
      req: required, isDate: false, isDrop: true, dateOrd: 0, pick: pick, dateType: '', sub: sub, checked: false, options: [],
    });
  });
  // 飞书招聘（atsx）的「起止时间」月份区间控件：真正的 input 被隐藏，页面显示的是起止年月文本
  document.querySelectorAll('.atsx-date-picker-period-month').forEach(dp => {
    let st; try { st = getComputedStyle(dp); } catch (_) { return; }
    const r = dp.getBoundingClientRect();
    if (st.display === 'none' || st.visibility === 'hidden' || r.width <= 4 || r.height <= 6) return;
    if (dp.closest('.common-unmodeled-layer,.atsx-date-picker-period-month-panel')) return;
    if (scanned.has(dp)) return;
    scanned.add(dp);
    const fi = dp.closest('.atsx-form-item') || dp.closest('[class*="form-item"]');
    const lab = (fi && labText(fi.querySelector(LABEL_SEL) || fi.querySelector('label'))) || '起止时间';
    const ymOf = (l) => {
      if (!l) return '';
      const yEl = l.querySelector('[data-cy="year"]') || l.querySelector('.atsx-date-picker-period-month-label-year');
      const mEl = l.querySelector('[data-cy="month"]') || l.querySelector('.atsx-date-picker-period-month-label-month');
      const ys = yEl ? (yEl.innerText || yEl.textContent || '').trim() : '';
      const ms = mEl ? (mEl.innerText || mEl.textContent || '').trim() : '';
      if (!/^\d{4}$/.test(ys) || !/^\d{1,2}$/.test(ms)) return '';
      return ys + '-' + (ms.length < 2 ? '0' + ms : ms);
    };
    const labels = dp.querySelectorAll('.atsx-date-picker-period-month-label');
    const a = ymOf(labels[0]);
    const b = ymOf(labels[1]);
    const val = a ? (b ? (a + ' ~ ' + b) : a) : '';
    const y = r.top + scrollY;
    const required = !!(fi && fi.querySelector('.atsx-form-item-required'));
    dp.setAttribute('data-__u_idx', String(idx));
    out.push({
      idx: idx++, tag: 'div', type: 'date', lab: lab, opt: '', ph: '', cls: (dp.className || '').toString().slice(0, 140),
      wrapCls: ((dp.parentElement && dp.parentElement.className) || '').toString().slice(0, 140),
      val: val.slice(0, 200), disp: val.slice(0, 100), y,
      domId: (dp.id || '').slice(0, 80), domCy: (dp.getAttribute('data-cy') || '').slice(0, 80),
      ro: false, dis: false, readonly: false,
      sec: cellSecOf(dp) || secOf(y), mod: modTitleOf(dp),
      req: required, isDate: true, isDrop: false, dateOrd: 0, pick: 'atsx-period', dateType: '', sub: 0,
      checked: false, options: [],
    });
  });
  return {items: out, headings, adds, dels};
}"""


OPTIONS_JS = r"""() => {
  const olds = document.querySelectorAll('[data-__u_seen]');
  const res = [];
  document.querySelectorAll('*').forEach(e => {
    const r = e.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return;
    if (e.querySelector('input,textarea,select')) return;
    const t = (e.innerText || '').trim();
    if (!t || t.length > 60) return;
    if (e.children.length > 0 && t.indexOf('\n') >= 0) return;
    res.push({t, tag: e.tagName.toLowerCase(), cls: (e.className||'').toString().slice(0,90),
              y: r.top, leaf: e.children.length === 0});
  });
  return res;
}"""


# ---------------------------------------------------------------- 数据池

def build_data(resume, cfg):
    p = dict(resume.get("基本信息") or {})
    # cfg 个人信息优先级更高（用户可能在配置里手工补充）
    for k, v in (cfg.get("个人信息") or {}).items():
        if str(v or "").strip():
            p[k] = v
    for k, v in (resume.get("实习可用性") or {}).items():
        p.setdefault(k, v)

    edu = list(resume.get("教育背景") or [])
    if edu:
        e = dict(edu[0])
        desc = []
        if e.get("学院"):
            desc.append("%s %s %s专业" % (e.get("学校", ""), e.get("学院", ""), e.get("专业", "")))
        if e.get("学历"):
            desc.append(e["学历"])
        if e.get("时间"):
            desc.append("（%s）" % e["时间"])
        if e.get("层次"):
            desc.append(e["层次"])
        if e.get("成绩排名"):
            desc.append("专业成绩排名%s" % e["成绩排名"])
        if e.get("保研去向"):
            desc.append("已保研至%s" % e["保研去向"])
        if e.get("奖励荣誉"):
            desc.append("在校期间获%s" % "、".join(e["奖励荣誉"]))
        e["描述"] = "，".join(x for x in desc if x)
        edu[0] = e
    else:
        e = {
            "学校": p.get("毕业院校", ""), "专业": p.get("专业", ""), "学历": p.get("学历", ""),
            "时间": "%s 至 %s" % (p.get("入学时间", ""), p.get("毕业时间", "")),
            "描述": p.get("自我评价", ""),
        }
        edu = [e]
    # 学校所在省市（用于「学校所在地」级联）
    # 学校所在地如需自动填写，请在 resume.json 的教育背景里写 "学校所在地"（如 "浙江省杭州市"）

    work = list(resume.get("实习经历") or resume.get("工作经历") or [])
    project = list(resume.get("项目经历") or [])
    awards = []
    excluding = {norm(x.get("名称", "")) for x in project}
    for a in resume.get("奖项清单") or []:
        nm = norm(a.get("名称", ""))
        if project and a.get("来源") == "项目" and nm in excluding:
            continue
        awards.append(a)

    campus = list(resume.get("校园经历") or [])
    lang = resume.get("语言能力") or []
    award_txt = {"校内奖学金": [], "校外奖学金": [], "其他奖励": []}
    for a in awards:
        nm = str(a.get("全称") or a.get("名称", "") or "").strip()
        tm = str(a.get("时间", "") or "").strip()
        if not nm:
            continue
        s = "%s（%s）" % (nm, tm) if tm else nm
        if a.get("类别") == "奖学金":
            if any(k in nm for k in ("国家", "全国", "省", "国际")):
                award_txt["校外奖学金"].append(s)
            else:
                award_txt["校内奖学金"].append(s)
        else:
            award_txt["其他奖励"].append(s)
    return {
        "profile": p, "edu": edu, "work": work, "project": project,
        "awards": awards, "award_txt": award_txt, "lang": lang, "resume": resume,
        "self_eval": p.get("自我评价") or resume.get("自我评价", ""),
        "skills": p.get("专业技能") or resume.get("专业技能", {}),
        "campus": campus,
        "campus_leader": campus[:1],
        "campus_activity": campus[1:],
        "certs": list(resume.get("技能证书") or []),
    }


# ---------------------------------------------------------------- 语义匹配

SECTION_KEY = [
    ("教育", "教育"),
    ("工作/实习", "实习"), ("工作／实习", "实习"), ("实习", "实习"), ("工作", "工作"),
    ("项目", "项目"),
    ("竞赛/获奖", "获奖"), ("获奖", "获奖"), ("荣誉", "获奖"), ("奖项", "获奖"), ("奖励", "获奖"),
    ("语言", "语言"), ("英语能力", "语言"), ("外语能力", "语言"), ("其他外语", "语言"),
    ("学生干部", "干部"), ("校内活动", "校园"), ("校园", "校园"), ("社会实践", "校园"),
    ("其他技能/证书", "技能"), ("技能", "技能"), ("证书", "证书"),
    ("自我评价", "自评"), ("自我描述", "自评"),
    ("求职意向", "意向"),
    ("个人基本信息", "个人"), ("个人信息", "个人"), ("基本信息", "个人"), ("基础信息", "个人"), ("个人资料", "个人"),
    ("附加信息", "忽略"),
    ("简历附件", "附件"),
    ("紧急联系人", "忽略"), ("亲属", "忽略"), ("作品", "忽略"), ("论文", "忽略"), ("发明专利", "忽略"),
]


def sec_kind(sec):
    s = norm(sec)
    for k, v in SECTION_KEY:
        if norm(k) in s:
            return v
    return ""


def _match_one(lab, words, exact=False):
    n = norm(lab)
    if not n:
        return False
    for w in words:
        nw = norm(w)
        if not nw:
            continue
        if exact:
            if n == nw:
                return True
        elif nw in n:
            return True
    return False


def _parse_region(text):
    """'浙江省杭州市' -> ['中国','浙江省','杭州市']；'江苏省南京市' 同理"""
    s = str(text or "").strip()
    if not s:
        return []
    s = re.sub(r"^中国", "", s)
    s = re.sub(r"（中国）|\(中国\)", "", s)
    m = re.match(r"^(.+?(?:省|自治区|特别行政区)|北京市|天津市|上海市|重庆市)(.*)$", s)
    if m:
        prov = m.group(1)
        city = (m.group(2) or "").strip()
        if not city:
            city = prov
        mm = re.match(r"^(.+?(?:市|自治州|地区|盟))", city)
        if mm:
            city = mm.group(1)
        return ["中国", prov, city]
    return ["中国", s, ""]


def resolve(item, data, rec=0):
    """根据板块 + 字段标签，返回 (值, 日期精度day/month, 语义名)；无法识别返回 ('','','')
    值可能是 list（籍贯/户口/学校所在地等三级联动，用 item['sub'] 取对应级）。"""
    lab = item.get("lab") or ""
    sec = item.get("sec") or ""
    kind = sec_kind(sec)
    p = data["profile"]
    nl = norm(lab)
    pick = item.get("pick") or ""
    tag = item.get("tag") or ""
    if any(k in nl for k in ["搜索", "查询", "关键词", "筛选"]):
        return "", "", ""
    if kind == "忽略":
        return "", "", ""
    # 证件：下拉「证件类型」可选；同项里的文本框是证件号码，绝不填
    if "证件" in nl:
        if pick in ("el-select", "ant-select") or tag == "select":
            return "中国-居民身份证", "", "证件类型"
        return "", "", ""
    if "推荐码" in nl or "内推" in nl:
        return "", "", ""
    if "导师" in nl or "辅导员" in nl:
        return "", "", ""
    if "紧急联系" in nl or "紧急联络" in nl or "紧急联系人" in nl:
        return "", "", ""

    # ---------- 日期类：优先处理 ----------
    if item.get("isDate") or _match_one(lab, ["出生日期", "出生年月", "生日", "开始时间", "结束时间", "起止时间", "起始时间", "入学时间", "毕业时间", "获奖时间", "获奖日期", "发表时间", "发布时间"]):
        if "出生" in lab or "生日" in lab:
            return time_str(first_time(p.get("出生日期", ""), 0), True), "day", "出生日期"
        if "入学" in lab:
            src0 = p.get("入学时间", "") or (data["edu"][0].get("时间", "") if data["edu"] else "")
            return time_str(first_time(src0, 0)), "month", "入学时间"
        if "毕业" in lab:
            src0 = p.get("毕业时间", "") or (data["edu"][0].get("时间", "") if data["edu"] else "")
            t = first_time(src0, 1)
            if not t[0] and data["edu"]:
                t = first_time(data["edu"][0].get("时间", ""), 1)
            if not t[0] and data["edu"]:
                t = first_time(data["edu"][0].get("时间", ""), 0)
            return time_str(t), "month", "毕业时间"
        src = ""
        if kind in ("工作", "实习") and rec < len(data["work"]):
            src = data["work"][rec].get("时间", "")
        elif kind == "项目" and rec < len(data["project"]):
            src = data["project"][rec].get("时间", "")
        elif kind == "教育" and rec < len(data["edu"]):
            src = data["edu"][rec].get("时间", "")
        elif kind == "获奖" and rec < len(data["awards"]):
            src = data["awards"][rec].get("时间", "")
        elif kind == "干部" and rec < len(data["campus_leader"]):
            src = data["campus_leader"][rec].get("时间", "")
        elif kind == "校园" and rec < len(data["campus_activity"]):
            src = data["campus_activity"][rec].get("时间", "")
        if src:
            if "起止" in lab or "时间段" in lab or "起止日期" in lab:
                ts = parse_time(src)
                if ts:
                    a = ts[0]
                    b = ts[1] if len(ts) > 1 else ts[0]
                    return "%s ~ %s" % (time_str(a), time_str(b)), "month", "起止时间"
            ti = 1 if ("结束" in lab or "截止" in lab or int(item.get("dateOrd") or 0) == 1) else 0
            t = first_time(src, ti)
            if ti == 1 and not t[0]:
                t = first_time(src, 0)
            prec = "day" if ("获奖" in lab or "发表" in lab or "发布" in lab) else "month"
            return time_str(t), prec, "时间"
        ai = item.get("ai") or {}
        if ai.get("action") == "fill" and str(ai.get("value", "")).strip():
            val = str(ai["value"]).strip()
            prec = "day" if ("出生" in lab or "生日" in lab or "获奖" in lab or "发表" in lab or "发布" in lab) else "month"
            return val, prec, "AI:" + str(ai.get("reason", ""))[:10]
        return "", "", ""

    # ---------- 地区级联（籍贯 / 户口 / 学校所在地 / 期望工作地点）----------
    addr_keys = ["籍贯", "户口所在地", "户籍所在地", "出生地", "现居住地", "现居地", "学校所在地"]
    if any(k in nl for k in addr_keys):
        src = ""
        if "学校所在地" in nl:
            if data["edu"]:
                src = data["edu"][0].get("学校所在地", "")
        elif "籍贯" in nl or "户籍" in nl or "户口" in nl or "出生地" in nl:
            src = p.get("籍贯") or p.get("现居住地", "")
        else:
            src = p.get("现居住地", "")
        if src:
            if pick in ("cascade", "ant-cascade"):
                lv = _parse_region(src)
                if pick == "ant-cascade":
                    if lv and lv[0] == "中国":
                        lv = lv[1:]
                    if len(lv) == 1:
                        lv = [lv[0], lv[0]]
                    elif len(lv) >= 2 and not lv[-1]:
                        lv[-1] = lv[0]
                return (lv or src), "", "地区"
            return src, "", "地区"
    if pick == "ant-cascade" and any(k in nl for k in ["工作地点", "期望城市", "意向城市", "工作城市", "期望工作城市"]):
        src = p.get("期望工作城市", "")
        if src:
            lv = _parse_region(src)
            if lv and lv[0] == "中国":
                lv = lv[1:]
            if len(lv) == 1:
                lv = [lv[0], lv[0]]
            elif len(lv) >= 2 and not lv[-1]:
                lv[-1] = lv[0]
            return (lv or src), "", "期望工作城市"

    # ---------- 下拉特殊控件按控件类型区分 ----------
    if pick in ("el-select", "ant-select") or tag == "select":
        if "联系电话" in nl or "手机" in nl:
            return "中国（+86）", "", "手机区号"
        if "国籍" in nl or "国家/地区" in nl:
            return "中国", "", "国籍"
        if "民族" in nl:
            return p.get("民族", ""), "", "民族"
        if "政治面貌" in nl:
            return p.get("政治面貌", ""), "", "政治面貌"
        if "性别" in nl:
            return p.get("性别", ""), "", "性别"

    rules = []
    if kind == "教育":
        e = data["edu"][min(rec, len(data["edu"]) - 1)] if data["edu"] else {}
        if "排名" in nl:
            if pick in ("el-select", "ant-select") or tag == "select":
                return "前5%", "", "年级成绩排名"
            return str(e.get("成绩排名", "")).strip(), "", "成绩排名"
        if "gpa" in nl or "绩点" in nl:
            return "", "", ""
        if "成绩" in nl:
            return str(e.get("成绩排名", "")).strip(), "", "成绩排名"
        edu_name = str(e.get("学历", "本科") or "本科")
        deg = "学士"
        if "博士" in edu_name:
            deg = "博士"
        elif "硕士" in edu_name:
            deg = "硕士"
        elif "大专" in edu_name or "专科" in edu_name:
            deg = ""
        major_name = str(e.get("专业", "") or "")
        cat_hint = ""
        for _kw, _cat in (("市场营销", "工商管理类"), ("会计", "工商管理类"), ("财务", "工商管理类"), ("人力", "工商管理类"),
                          ("广告", "新闻传播学类"), ("新闻", "新闻传播学类"), ("传播", "新闻传播学类"),
                          ("计算机", "计算机类"), ("软件", "计算机类"), ("人工智能", "计算机类"),
                          ("金融", "金融学类"), ("经济", "经济学类"), ("英语", "外国语言文学类"),
                          ("设计", "设计学类"), ("电子", "电子信息类"), ("机械", "机械类")):
            if _kw in major_name:
                cat_hint = _cat
                break
        rules += [
            (["学校全称", "学校名称", "毕业院校", "就读学校", "学校"], e.get("学校", ""), "学校"),
            (["所在院系", "院系", "学院", "研究所"], e.get("学院", ""), "学院"),
            (["所学专业", "专业名称", "专业"], e.get("专业", ""), "专业"),
            (["学历"], e.get("学历", "本科"), "学历"),
            (["学位"], deg, "学位"),
            (["专业描述", "在校经历", "教育描述", "专业简介", "描述", "简介"], e.get("描述", ""), "专业描述"),
            (["受教育类型", "学习形式", "教育类型", "培养方式"], "全日制", "受教育类型"),
            (["交流学习", "联合办学"], "否", "否"),
            (["专业类别", "学科类别"], cat_hint, "专业类别"),
        ]
    if kind in ("工作", "实习"):
        if "校内" in nl:
            return "", "", ""
        w = data["work"][min(rec, len(data["work"]) - 1)] if data["work"] else {}
        co = w.get("公司", "")
        ind = ""
        for _iv, _iks in (("互联网/电子商务", ("互联网", "科技", "网络", "信息", "数据", "软件", "智能", "电商", "游戏")),
                          ("广告/营销", ("广告", "营销", "传媒", "公关", "文化", "传播", "品牌")),
                          ("金融/银行", ("银行", "证券", "基金", "保险", "金融")),
                          ("教育/培训", ("教育", "学校", "培训")),
                          ("咨询/服务", ("咨询", "人力", "服务", "事务所"))):
            if any(_k in co for _k in _iks):
                ind = _iv
                break
        cl0 = (data.get("campus_leader") or [{}])[0] or {}
        lead_txt = ("%s %s" % (cl0.get("组织", ""), cl0.get("角色", ""))).strip()
        act_items = data.get("campus_activity") or []
        act_txt = "；".join("%s（%s）" % (x.get("组织", ""), x.get("角色", "")) for x in act_items[:3] if x.get("组织"))
        rules += [
            (["公司名称", "单位名称", "企业名称", "公司", "企业", "单位"], co, "公司"),
            (["任职部门", "所属部门", "部门"], w.get("部门", ""), "部门"),
            (["担任岗位", "职位名称", "岗位名称", "职位", "岗位", "职务"], w.get("职位", ""), "职位"),
            (["工作职责", "工作内容", "工作描述", "主要职责", "职责", "描述"], join_text(w.get("职责与成果")), "工作职责"),
            (["行业类别", "所属行业", "行业"], ind, "行业类别"),
        ]
    if kind == "项目":
        pr = data["project"][min(rec, len(data["project"]) - 1)] if data["project"] else {}
        rules += [
            (["项目名称", "项目/课题名称", "项目"], pr.get("名称", ""), "项目名称"),
            (["项目角色", "担任角色", "角色", "职务", "职位"], pr.get("角色", ""), "角色"),
            (["项目中职责", "项目职责", "承担职责"], pr.get("项目中职责", ""), "项目职责"),
            (["项目描述", "项目简介", "项目内容", "描述"], pr.get("项目描述", ""), "项目描述"),
            (["项目成果", "成果"], pr.get("成果", ""), "成果"),
        ]
    if kind in ("校园", "干部"):
        lst = data["campus_leader"] if kind == "干部" else data["campus_activity"]
        c = lst[min(rec, len(lst) - 1)] if lst else {}
        org = str(c.get("组织", "") or "")
        lvl = ""
        if "大学" in org or "校级" in org or "校" in org:
            lvl = "校级"
        elif "学院" in org or "院" in org:
            lvl = "院系级"
        elif "班" in org:
            lvl = "班级"
        rules += [
            (["活动名称", "学生干部名称", "组织名称", "社团名称", "组织"], org, "活动名称"),
            (["学生干部级别", "干部级别"], lvl, "级别"),
            (["活动内容", "工作职责", "主要职责", "职责", "内容", "描述"], join_text(c.get("内容", [])), "活动内容"),
        ]
    if kind == "获奖":
        at = data.get("award_txt") or {}
        if "校内奖学金" in nl:
            return join_text(at.get("校内奖学金") or []), "", "校内奖学金"
        if "校外奖学金" in nl:
            return join_text(at.get("校外奖学金") or []), "", "校外奖学金"
        if "其他奖励" in nl or "其它奖励" in nl:
            return join_text(at.get("其他奖励") or []), "", "其他奖励"
        a = data["awards"][min(rec, len(data["awards"]) - 1)] if data["awards"] else {}
        full = a.get("全称") or a.get("名称", "")
        cat = a.get("类别", "")
        if nl in ("竞赛/奖学金", "竞赛或奖学金", "奖项类型", "类型"):
            return (cat or "竞赛"), "", "获奖类型"
        if "类别" in nl:
            return ("科研竞赛类" if cat == "竞赛" else "其他类别"), "", "获奖类别"
        lvl = ""
        if "国家" in full or "全国" in full:
            lvl = "国家级"
        elif "省" in full:
            lvl = "省市级"
        elif "校级" in full or "校" in full:
            lvl = "校级"
        elif "院" in full:
            lvl = "院系级"
        elif cat == "奖学金":
            lvl = "校级"
        grade = ""
        for w in ("特等奖", "一等奖", "二等奖", "三等奖", "金奖", "银奖", "铜奖", "优秀奖", "冠军", "亚军", "季军", "扶持作品", "人气作品"):
            if w in full:
                grade = w
                break
        rules += [
            (["竞赛/奖学金名称", "奖项名称", "获奖名称", "荣誉名称", "奖项", "荣誉"], a.get("名称", "") or full, "奖项名称"),
            (["竞赛/奖学金级别", "获奖级别", "级别"], lvl, "级别"),
            (["竞赛/奖学金等级", "获奖等级", "等级", "名次"], grade, "等级"),
            (["获奖描述", "获奖内容", "描述", "内容"], full, "获奖描述"),
        ]
    if kind == "语言":
        ln = data["lang"][min(rec, len(data["lang"]) - 1)] if data["lang"] else {}
        if "证书" in nl and (pick in ("el-select", "ant-select") or tag == "select"):
            return "英语六级", "", "语言证书"
        if "等级" in nl or "分数" in nl or "成绩" in nl:
            lv = str(ln.get("水平", "") or "").strip()
            sc = str(ln.get("分数", "") or "").strip()
            if "等级" in nl or "水平" in nl or "级别" in nl:
                return ("%s %s" % (lv, sc)).strip(), "", "等级/分数"
            return sc, "", "分数"
        rules += [
            (["语种", "语言类型", "语言"], ln.get("语言", "英语"), "语言"),
            (["英语水平", "外语水平", "水平", "熟练程度"], ln.get("水平", ""), "英语水平"),
            (["分数", "成绩"], ln.get("分数", ""), "英语分数"),
            (["证书"], "英语六级" if (pick in ("el-select", "ant-select") or tag == "select") else join_text(p.get("技能证书", "")), "证书"),
        ]
    if kind == "自评":
        rules += [(["自我评价", "自我描述", "个人简介", "简介", "评价"], data["self_eval"], "自我评价")]
    if kind in ("技能", "证书"):
        sk = data["skills"]
        sk_txt = "；".join("%s：%s" % (k, v) for k, v in sk.items()) if isinstance(sk, dict) else join_text(sk)
        certs = data.get("certs") or []
        cert = certs[min(rec, len(certs) - 1)] if certs else ""
        rules += [
            (["技能/证书名称", "证书名称", "技能名称", "技能证书", "资格证书", "证书", "资格"], cert or join_text(p.get("技能证书", "")), "技能证书"),
            (["说明", "描述", "熟练程度"], "已取得证书" if cert else "", "说明"),
            (["英语水平", "英语等级", "外语", "英语", "六级", "cet"], p.get("英语水平", ""), "英语水平"),
            (["专业技能", "技能特长", "职业技能", "技能", "特长"], sk_txt, "专业技能"),
        ]
    if kind == "意向":
        rules += [
            (["期望职位", "意向岗位", "应聘岗位", "期望岗位", "求职意向", "从事职业", "现从事职业"], p.get("求职意向", ""), "求职意向"),
            (["意向面试地点", "面试地点", "面试城市"], p.get("期望工作城市", ""), "意向面试地点"),
            (["期望工作城市", "期望城市", "意向城市", "工作城市", "期望工作地点"], p.get("期望工作城市", ""), "期望工作城市"),
            (["最早可入职时间", "可入职时间", "到岗时间", "入职时间"], p.get("最早可入职时间", ""), "最早可入职时间"),
            (["可实习时长", "实习时长", "实习期限"], p.get("可实习时长", ""), "可实习时长"),
            (["每周可实习天数", "每周实习天数", "实习天数"], p.get("每周可实习天数", ""), "每周可实习天数"),
        ]

    if kind in ("个人", "", "意向"):
        rules += [
            (["姓名", "名字"], p.get("姓名", ""), "姓名"),
            (["性别"], p.get("性别", ""), "性别"),
            (["手机号码", "手机号", "联系电话", "移动电话", "手机", "电话"], p.get("手机号", ""), "手机号"),
            (["电子邮箱", "电子邮件", "邮箱"], p.get("电子邮箱") or p.get("邮箱", ""), "邮箱"),
            (["出生日期", "出生年月", "生日"], p.get("出生日期", ""), "出生日期"),
            (["民族"], p.get("民族", ""), "民族"),
            (["政治面貌"], p.get("政治面貌", ""), "政治面貌"),
            (["现居住地", "现居地", "居住地址", "通讯地址"], p.get("现居住地", ""), "现居住地"),
            (["户口所在地", "户籍所在地", "籍贯"], p.get("籍贯") or p.get("现居住地", ""), "籍贯"),
            (["最高学历", "学历"], p.get("最高学历") or p.get("学历", ""), "学历"),
            (["学位"], "学士" if "本科" in str(p.get("学历", "") or p.get("最高学历", "")) else "", "学位"),
            (["毕业院校", "就读学校", "学校名称", "学校"], p.get("毕业院校", ""), "学校"),
            (["专业名称", "专业"], p.get("专业", ""), "专业"),
            (["学院", "院系"], p.get("学院", ""), "学院"),
            (["自我评价", "自我描述", "个人简介"], data["self_eval"], "自我评价"),
            (["期望工作城市", "意向城市", "期望城市"], p.get("期望工作城市", ""), "期望工作城市"),
            (["意向面试地点", "面试地点", "面试城市"], p.get("期望工作城市", ""), "意向面试地点"),
            (["求职意向", "意向岗位", "期望职位"], p.get("求职意向", ""), "求职意向"),
            (["英语水平", "英语等级", "六级"], p.get("英语水平", ""), "英语水平"),
            (["技能证书", "证书"], join_text(p.get("技能证书", "")), "技能证书"),
            (["工作经验", "工作年限"], p.get("工作经验", "应届生"), "工作经验"),
            (["学习形式"], "全日制", "学习形式"),
            (["国籍（国家/地区）", "国籍", "国家/地区"], "中国", "国籍"),
            (["招聘信息获取来源", "招聘渠道", "信息来源", "获取渠道", "获取招聘信息来源"], "官网", "招聘渠道"),
        ]
    else:
        rules += [
            (["姓名"], p.get("姓名", ""), "姓名"),
            (["手机号", "手机号码"], p.get("手机号", ""), "手机号"),
            (["电子邮箱", "邮箱"], p.get("电子邮箱") or p.get("邮箱", ""), "邮箱"),
        ]

    n = norm(lab)
    best_score, best_val, best_field = 0, "", ""
    for words, val, field in rules:
        if val is None or str(val).strip() == "":
            continue
        for w in words:
            nw = norm(w)
            if nw and nw in n and len(nw) > best_score:
                best_score, best_val, best_field = len(nw), str(val), field
    if best_val:
        return best_val, "", best_field

    # ---------- AI 兜底（开头 AI 字段判定 / 结尾人工补填共用） ----------
    ai = item.get("ai") or {}
    if ai.get("action") == "fill" and str(ai.get("value", "")).strip():
        kind_ai = ai.get("kind") or ""
        prec = "day" if (kind_ai == "date" and ("出生" in lab or "生日" in lab)) else ("month" if kind_ai == "date" else "")
        return str(ai["value"]).strip(), prec, "AI:" + str(ai.get("reason", ""))[:10]
    return "", "", ""


# ---------------------------------------------------------------- 选项语义匹配

DROP_ALIAS = {
    "本科": ["本科", "学士", "大学本科", "统招本科"],
    "学士": ["学士", "本科"],
    "女": ["女", "女性"],
    "男": ["男", "男性"],
    "汉族": ["汉族", "汉"],
    "预备党员": ["中共预备党员", "预备党员"],
    "应届生": ["应届生", "在校/应届", "应届毕业生", "在校生"],
    "浙江省杭州市": ["浙江", "杭州"],
    "北京": ["北京", "北京市"],
    "中国": ["中国", "中华人民共和国", "中国大陆", "中国（+86）", "中国(+86)"],
    "中国（+86）": ["中国（+86）", "中国大陆", "+86", "中国"],
    "中国-居民身份证": ["中国-居民身份证", "居民身份证", "中国居民身份证", "身份证"],
    "英语": ["英语", "English", "英文"],
    "CET-6/六级": ["六级", "cet-6", "cet6", "英语六级", "大学英语六级"],
    "产品运营": ["产品运营", "运营"],
    "媒介投放": ["媒介投放", "媒介", "广告投放", "媒介专员"],
    "负责人": ["负责人", "主导", "组长", "项目负责人"],
    "全日制": ["全日制", "统招", "普通全日制", "全国普通高等院校全日制", "普通高等教育"],
    "否": ["否", "不是", "无"],
    "是": ["是", "有"],
    "新闻传播学类": ["新闻传播学类", "新闻传播学", "新闻传播"],
    "前5%": ["前5%", "前5％", "5%"],
    "国家级": ["国家级", "国家", "全国"],
    "省市级": ["省市级", "省级", "省", "市级"],
    "校级": ["校级", "学校", "校一级", "校奖"],
    "院系级": ["院系级", "院级", "院系"],
    "国际级": ["国际级", "国际"],
    "竞赛": ["竞赛", "比赛"],
    "奖学金": ["奖学金", "奖助学金"],
    "科研竞赛类": ["科研竞赛类", "科研竞赛", "竞赛类"],
    "其他类别": ["其他类别", "其他"],
    "OPPO校招官网": ["OPPO校招官网", "校招官网", "官网"],
    "没有": ["没有", "无", "否"],
    "有": ["有", "是"],
    "六级": ["六级", "CET-6"],
    "英语四级": ["英语四级", "四级", "CET-4"],
    "计算机一级": ["计算机一级", "计算机等级一级", "一级"],
    "英语六级": ["英语六级", "CET-6", "六级", "大学英语六级"],
}


def best_option(options, wanted):
    """从弹出选项里挑最贴合的一项，返回原始文本"""
    w = norm(wanted)
    if not w or not options:
        return None
    texts = [o if isinstance(o, str) else o.get("t", "") for o in options]
    texts = [t for t in texts if t and t.strip()]
    # 1 精确
    for t in texts:
        if norm(t) == w:
            return t
    # 2 别名表：只在别名表确实指向 wanted 时才采用，且避免「否」被「不是」反向包含成「是」这类误配
    for k, words in DROP_ALIAS.items():
        if norm(k) != w and not any(norm(x) == w for x in words):
            continue
        alias_names = [norm(k)] + [norm(x) for x in words]
        # 2.1 选项文本本身就是该键/别名（或别名是选项的完整子串且选项更长）
        for t in texts:
            nt = norm(t)
            if nt in alias_names:
                return t
            for key in alias_names:
                if len(key) >= 2 and key in nt:
                    return t
        # 2.2 选项文本比键短时要求选项本身也是≥2字的词，防止单字「是」被「不是」命中
        for key in alias_names:
            if len(key) < 2:
                continue
            for t in texts:
                nt = norm(t)
                if len(nt) >= 2 and nt in key:
                    return t
    # 3 纯数字禁止子串匹配（1 不能命中 12）
    if w.isdigit():
        for t in texts:
            if norm(t) == w or norm(t) == w + "月" or norm(t) == w + "年":
                return t
        return None
    # 4 年份 / 月份精确
    m = re.fullmatch(r"(\d{4})-?(\d{1,2})", w)
    if m:
        pass
    # 5 包含匹配（要求双方都≥2字，避免「是」被「不是」这类单字误配）
    cands = [k for k, words in DROP_ALIAS.items() if norm(k) == w]
    keys = [w] + [norm(x) for x in DROP_ALIAS.get(cands[0], [])] if cands else [w]
    for key in keys:
        if len(key) < 2:
            continue
        for t in texts:
            nt = norm(t)
            if key in nt or (len(nt) >= 2 and nt in key):
                return t
    return None


# ---------------------------------------------------------------- 控件写入（通用底层）

# ---------------------------------------------------------------- 控件写入

def _loc(page, item):
    loc = page.locator('[data-__u_idx="%d"]' % item["idx"])
    try:
        if loc.count() > 0:
            return loc
    except Exception:
        return loc
    # 有些 React 表单在选完日期/下拉后会重建节点，之前打的编号会丢；按 data-cy / id 找回
    for key, attr in (("domCy", "data-cy"), ("domId", "id")):
        val = str(item.get(key) or "").strip()
        if not val:
            continue
        try:
            esc = val.replace("\\", "\\\\").replace('"', '\\"')
            alt = page.locator('[%s="%s"]' % (attr, esc))
            if alt.count() > 0:
                return alt.first
        except Exception:
            continue
    return loc


def _center(page, loc, wait=120):
    """把控件滚到视口中间：避免被页面底部固定栏（保存/返回等）挡住导致点击落空"""
    try:
        loc.evaluate("e => e.scrollIntoView({block: 'center', inline: 'nearest'})")
    except Exception:
        pass
    try:
        page.wait_for_timeout(wait)
    except Exception:
        pass


def _read(page, item):
    try:
        e = _loc(page, item)
        v = (e.input_value() or "").strip()
    except Exception:
        v = ""
    if v and v not in ("请选择", "请输入"):
        return v
    d = (item.get("disp") or "").strip()
    return "" if d in ("请选择", "请输入") else d


def _mark_seen(page):
    try:
        page.evaluate("document.querySelectorAll('*').forEach(e=>e.setAttribute('data-__u_seen','1'))")
    except Exception:
        pass


def _new_texts(page, max_len=60):
    try:
        return page.evaluate("""(ml) => Array.from(document.querySelectorAll('*'))
          .filter(e => !e.hasAttribute('data-__u_seen')
            && e.getBoundingClientRect().width > 0 && e.getBoundingClientRect().height > 0
            && !e.querySelector('input,textarea,select')
            && (e.innerText||'').trim().length <= ml)
          .map(e => (e.innerText||'').trim()).filter(Boolean)""", max_len)
    except Exception:
        return []


def _click_date_text(page, target, exact=True):
    """日期面板专用：按精确文本点选年/月/日格子，不套用下拉的 row/icon 逻辑"""
    try:
        return page.evaluate("""([t, ex]) => {
          const n = (t||'').trim();
          const okEl = (e) => !e.hasAttribute('data-__u_seen')
            && e.getBoundingClientRect().width > 0 && e.getBoundingClientRect().height > 0;
          const all = Array.from(document.querySelectorAll('*'));
          const titleLike = (c) => /select|header|title|current|placeHolder/i.test(c)
            && !/panel-cell|panel-month|cell|item|option|list/i.test(c);
          for (const pass of [0, 1, 2]) {
            for (const e of all) {
              if (!okEl(e)) continue;
              const c = (e.className || '').toString();
              if (pass === 0 && titleLike(c)) continue;
              const s = (e.innerText || '').trim();
              if (!(ex ? s === n : s.includes(n))) continue;
              if (pass < 2 && e.children.length !== 0) continue;
              if (pass === 2 && s.length > n.length + 4) continue;
              e.click(); return true;
            }
          }
          return false;
        }""", [target, exact])
    except Exception:
        return False


def _click_text(page, target, exact=True, allow_header=True):
    """点击弹层中文本匹配的节点；用真实鼠标事件，优先选项格子/行内单选图标"""
    try:
        ok = page.evaluate("""([t, ex]) => {
          document.querySelectorAll('[data-__u_hit]').forEach(e => e.removeAttribute('data-__u_hit'));
          const n = (t||'').trim();
          const okEl = (e) => !e.hasAttribute('data-__u_seen')
            && e.getBoundingClientRect().width > 0 && e.getBoundingClientRect().height > 0;
          const all = Array.from(document.querySelectorAll('*'));
          const titleLike = (c) => /select|header|title|current|placeHolder/i.test(c)
            && !/panel-cell|panel-month|cell|item|option|list/i.test(c);
          for (const pass of [0, 1, 2]) {
            for (const e of all) {
              if (!okEl(e)) continue;
              const c = (e.className || '').toString();
              if (pass === 0 && titleLike(c)) continue;
              const s = (e.innerText || '').trim();
              if (!(ex ? s === n : s.includes(n))) continue;
              if (pass < 2 && e.children.length !== 0) continue;
              if (pass === 2 && s.length > n.length + 4) continue;
              const row = e.closest('.list-item-container,.area-item-container,[class*="list-item"],[class*="option-item"],[class*="area-item"]');
              const inner = (row || e).querySelector('.icon-container,[class*="icon-container"],[class*="radio"],input[type="radio"],input[type="checkbox"]');
              const hit = (inner && inner.getBoundingClientRect().width > 0) ? inner : (row || e);
              hit.setAttribute('data-__u_hit', '1');
              return true;
            }
          }
          return false;
        }""", [target, exact])
        if not ok:
            return False
        try:
            page.locator('[data-__u_hit="1"]').first.click(timeout=2000)
        except Exception:
            page.locator('[data-__u_hit="1"]').first.click(force=True, timeout=1000)
        return True
    except Exception:
        return False


def _close_float(page):
    try:
        page.keyboard.press("Escape")
        page.wait_for_timeout(80)
    except Exception:
        pass


def _pick_date(page, item, value, precision="month", stats=None):
    """通用日期/年月填写：支持输入型日历、年+月面板、拆分年月日下拉、原生 date"""
    t = first_time(value, 0)
    y, mo, d = t[0], t[1], t[2]
    if not y:
        return False
    if precision == "day" and not d:
        d = "01"
    loc = _loc(page, item)

    # 原生 date / month
    if item["type"] in ("date", "month", "datetime-local"):
        try:
            v = "%s-%s" % (y, mo or "01")
            if item["type"] == "date" or precision == "day":
                v += "-%s" % (d or "01")
            loc.fill(v, timeout=2000)
            return True
        except Exception:
            return False

    for attempt in range(2):
        _close_float(page)
        _mark_seen(page)
        try:
            loc.click(timeout=2500)
        except Exception:
            return False
        page.wait_for_timeout(450)

        # A) 弹层里有可直接输入的日期框（哈啰出生日期、Ant/Element DatePicker）
        try:
            inp = page.evaluate("""() => {
              const els = Array.from(document.querySelectorAll('input'))
                .filter(e => !e.hasAttribute('data-__u_seen')
                  && e.getBoundingClientRect().width > 0
                  && !e.disabled && !e.readOnly);
              for (const e of els) {
                const cls = ((e.className||'') + ' ' + (e.parentElement&&e.parentElement.className||'')).toLowerCase();
                if (/date|calendar|picker|time/.test(cls)) return true;
              }
              return false;
            }""")
            if inp:
                s = "%s-%s" % (y, mo or "01")
                if precision == "day" and d:
                    s += "-%s" % d
                cands = page.locator('input:not([data-__u_seen])').all()
                for c in cands:
                    try:
                        cls = (c.get_attribute("class") or "").lower()
                        if not re.search(r"date|calendar|picker|time", cls):
                            continue
                        c.fill(s, timeout=1500)
                        c.press("Enter", timeout=800)
                        page.wait_for_timeout(250)
                        if y in (_read(page, item) or "") and (mo in (_read(page, item) or "") or precision != "day"):
                            _close_float(page)
                            if stats is not None:
                                stats["filled"] += 1
                            return True
                    except Exception:
                        continue
        except Exception:
            pass

        # B) 年 / 月 / 日 面板
        opts = _new_texts(page, 40)
        joined = " ".join(opts)
        # 若当前面板年份不对，先切年
        cur_y = re.search(r"(20\d{2})\s*年", joined)
        if cur_y and cur_y.group(1) != y:
            # 先尝试点年份标题弹出年份列表
            ytitle = cur_y.group(0)
            if _click_date_text(page, ytitle, exact=True):
                page.wait_for_timeout(300)
                if _click_date_text(page, y, exact=True) or _click_date_text(page, y + "年", exact=True):
                    page.wait_for_timeout(300)
            # 再尝试上一年 / 下一年按钮
            if y not in " ".join(_new_texts(page, 40)):
                cur = int(cur_y.group(1))
                step = 1 if int(y) > cur else -1
                btn = ".phoenix-calendar-next-year-btn,.ant-picker-header-next-btn,[class*='next-year']" if step > 0 else \
                      ".phoenix-calendar-prev-year-btn,.ant-picker-header-prev-btn,[class*='prev-year']"
                try:
                    for _ in range(min(30, abs(int(y) - cur))):
                        page.locator(btn).first.click(timeout=600)
                    page.wait_for_timeout(250)
                except Exception:
                    pass

        # 选完年后若仍停留在年份网格（特征：出现「2020-2029」这类十年区间），
        # 需要先点当前月份标题切回月份网格，再点目标月
        if mo:
            want_m = "%d月" % int(mo)
            opts_now = _new_texts(page, 40)
            joined_now = " ".join(opts_now)
            if re.search(r"20\d{2}\s*[-~]\s*20\d{2}", joined_now) or want_m not in opts_now:
                cur_m = None
                for t in opts_now:
                    if re.fullmatch(r"(\d{1,2})月", t):
                        cur_m = t
                        break
                if cur_m:
                    if _click_date_text(page, cur_m, exact=True):
                        page.wait_for_timeout(250)

            month_labels = [want_m, mo]
            for ml in month_labels:
                if _click_date_text(page, ml, exact=True):
                    page.wait_for_timeout(250)
                    break
        # 选日（若需要）
        if precision == "day" and d:
            opts2 = _new_texts(page, 40)
            day_lbl = str(int(d))
            if day_lbl in opts2 or d in opts2:
                _click_date_text(page, day_lbl, exact=True)
                page.wait_for_timeout(200)

        got = _read(page, item)
        if y in got and (not mo or mo in got or ("%d月" % int(mo)) in got):
            _close_float(page)  # 关闭弹层，避免浮层里的输入框干扰后续控件编号
            if stats is not None:
                stats["filled"] += 1
            return True
        _close_float(page)
    return False


def _pick_dropdown(page, item, value, stats=None):
    """通用下拉：click 展开 → 读新出现选项 → 语义匹配 → 逐级点选 → 确定 → 回读
    value 可以是字符串，也可以是多级列表（如省市区级联 ['浙江省','杭州市']）"""
    levels = list(value) if isinstance(value, (list, tuple)) else [str(value or "").strip()]
    levels = [str(x).strip() for x in levels if str(x).strip()]
    if not levels:
        return False
    w = levels[0]
    loc = _loc(page, item)
    try:
        _close_float(page)
        _mark_seen(page)
        try:
            loc.click(timeout=2500)
        except Exception:
            loc.click(force=True, timeout=1500)
        page.wait_for_timeout(250)
    except Exception:
        return False

    opts = _new_texts(page, 60)
    target = best_option(opts, w)

    # 只有当前列表里没有语义匹配项时，才用弹层搜索框缩小范围
    # （否则「本科」输入搜索框会把只有「学士」的学位列表过滤空）
    if not target:
        try:
            s_inp = page.locator('input:not([data-__u_seen])').all()
            search = None
            for c in s_inp:
                ph = (c.get_attribute("placeholder") or "")
                cls = (c.get_attribute("class") or "").lower()
                if "搜索" in ph or "search" in cls or "请输入" in ph:
                    search = c
                    break
            if search:
                key = w
                for k, words in DROP_ALIAS.items():
                    if norm(k) == w or any(norm(x) == w for x in words):
                        key = k
                        break
                search.fill(key, timeout=1200)
                page.wait_for_timeout(350)
                opts = _new_texts(page, 60)
                target = best_option(opts, w)
        except Exception:
            pass
    if target:
        _click_text(page, target, exact=True)
        page.wait_for_timeout(150)
        # 级联后续层级（如省 → 市）：在当前弹层的新选项里继续点选
        for lv in levels[1:]:
            opts_lv = _new_texts(page, 60)
            t_lv = best_option(opts_lv, lv)
            if t_lv:
                _click_text(page, t_lv, exact=True)
                page.wait_for_timeout(150)
        # 等 React/Vue 异步渲染显示值
        for _ in range(4):
            page.wait_for_timeout(100)
            if _read(page, item):
                break
        # 带「确定」的面板（如哈啰 phoenix-select）需再点确定；用真实鼠标事件
        try:
            ok = page.evaluate("""() => {
              document.querySelectorAll('[data-__u_ok]').forEach(e => e.removeAttribute('data-__u_ok'));
              for (const e of document.querySelectorAll('*')) {
                if (e.hasAttribute('data-__u_seen')) continue;
                const r = e.getBoundingClientRect();
                if (r.width<=0 || r.height<=0 || e.children.length>0) continue;
                if ((e.innerText||'').trim() === '确定') { e.setAttribute('data-__u_ok','1'); return true; }
              }
              return false;
            }""")
            if ok:
                try:
                    page.locator('[data-__u_ok="1"]').first.click(timeout=1500)
                except Exception:
                    page.locator('[data-__u_ok="1"]').first.click(force=True, timeout=1000)
                for _ in range(3):
                    page.wait_for_timeout(100)
                    if _read(page, item):
                        break
        except Exception:
            pass
        got = _read(page, item)
        _close_float(page)
        got = got or _read(page, item)
        if got and (norm(got) == norm(target) or norm(target) in norm(got) or norm(got) in norm(target)):
            if stats is not None:
                stats["filled"] += 1
            return True
        return False
    _close_float(page)
    return False



def _read(page, item):
    """回读控件当前值：兼容 Element/Ant 只读下拉（值在 input.value）、单选选中态"""
    try:
        loc = _loc(page, item)
        if item.get("pick") == "atsx-period":
            try:
                v = loc.evaluate("""(e) => {
                  const ymOf = (l) => {
                    if (!l) return '';
                    const yEl = l.querySelector('[data-cy="year"]') || l.querySelector('.atsx-date-picker-period-month-label-year');
                    const mEl = l.querySelector('[data-cy="month"]') || l.querySelector('.atsx-date-picker-period-month-label-month');
                    const ys = yEl ? (yEl.innerText || yEl.textContent || '').trim() : '';
                    const ms = mEl ? (mEl.innerText || mEl.textContent || '').trim() : '';
                    if (!/^\\d{4}$/.test(ys) || !/^\\d{1,2}$/.test(ms)) return '';
                    return ys + '-' + (ms.length < 2 ? '0' + ms : ms);
                  };
                  const labels = (e.matches && e.matches('.atsx-date-picker-period-month'))
                    ? e.querySelectorAll('.atsx-date-picker-period-month-label')
                    : (e.closest('.atsx-date-picker-period-month') || e).querySelectorAll('.atsx-date-picker-period-month-label');
                  const a = ymOf(labels[0]), b = ymOf(labels[1]);
                  return a ? (b ? a + ' ~ ' + b : a) : '';
                }""")
                return (v or "").strip()
            except Exception:
                return ""
        if item.get("pick") in ("ant-select", "ant-cascade"):
            try:
                v = loc.evaluate("""(e) => {
                  const s = e.closest('.ant-select') || e;
                  const el = s.querySelector('.ant-select-selection-selected-value');
                  if (el && getComputedStyle(el).display !== 'none') { const t = (el.innerText || el.getAttribute('title') || '').trim(); if (t) return t; }
                  const ph = s.querySelector('.ant-select-selection__placeholder');
                  if (ph && getComputedStyle(ph).display !== 'none') return '';
                  const inp = s.querySelector('input.ant-select-search__field');
                  return inp ? (inp.value || '').trim() : '';
                }""")
                return (v or "").strip()
            except Exception:
                return ""
        if item.get("type") == "radio":
            try:
                checked = loc.evaluate("""(e) => {
                  const inp = e.matches('input') ? e : e.querySelector('input[type=radio],input[type=checkbox]');
                  const lb = e.closest('label') || e;
                  return !!(inp && inp.checked) || !!(lb && lb.classList && lb.classList.contains('is-checked'));
                }""")
                if checked:
                    return item.get("opt") or "1"
            except Exception:
                pass
            return ""
        v = (loc.input_value(timeout=1200) or "").strip()
    except Exception:
        v = ""
    if v and v not in ("请选择", "请输入", "请填写"):
        return v
    d = (item.get("disp") or "").strip()
    return "" if d in ("请选择", "请输入", "请填写") else d


# ---------------------------------------------------------------- 覆盖层 / 模块识别 JS

ROOT_FN_JS = r"""
  const __vis = (e) => { if (!e) return false; let p = e; for (let k = 0; k < 7 && p; k++) { const s = getComputedStyle(p); if (s.display === 'none' || s.visibility === 'hidden') return false; p = p.parentElement; } const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const __norm = (s) => (s || '').replace(/\s+/g, '');
  const __title = (t) => { const lab = t.querySelector('.module-title__label'); let x = (lab ? lab.innerText : t.innerText) || ''; x = x.replace(/\s+/g, ' ').trim(); return x.split(' ').filter(w => w && w !== '必填' && w !== '选填').join(' '); };
  const __root = (el) => { let p = el.parentElement, best = el; while (p && p !== document.body) { if (p.querySelectorAll('.module-title').length > 1) break; best = p; p = p.parentElement; } return best; };
  const __find = (title) => { const nt = __norm(title); for (const t of document.querySelectorAll('.module-title')) { if (!__vis(t)) continue; if (__norm(__title(t)) === nt) return t; } return null; };
"""

MODULES_JS = "() => {" + ROOT_FN_JS + r"""
  const out = [];
  for (const t of document.querySelectorAll('.module-title')) {
    if (!__vis(t)) continue;
    const title = __title(t);
    if (!title) continue;
    const root = __root(t);
    const edit = root.querySelector('.module-title__edit');
    const radios = Array.from(root.querySelectorAll('label.el-radio')).filter(__vis).map(l => ({
      t: (l.innerText || '').trim(),
      checked: l.classList.contains('is-checked') || !!(l.querySelector('input:checked'))
    }));
    const btns = Array.from(root.querySelectorAll('button')).filter(__vis).map(b => (b.innerText || '').replace(/\s+/g, ''));
    const r = t.getBoundingClientRect();
    out.push({title: title, y: Math.round(r.top + scrollY), hasEdit: !!edit && __vis(edit), radios: radios, hasSave: btns.indexOf('保存') >= 0, hasAdd: btns.some(x => x.indexOf('添加') >= 0)});
  }
  out.sort((a, b) => a.y - b.y);
  return out;
}"""

MODULE_ACTION_JS = "(args) => {" + ROOT_FN_JS + r"""
  const title = args[0], action = args[1];
  const t = __find(title);
  if (!t) return false;
  const root = __root(t);
  if (action === 'edit') {
    const e = root.querySelector('.module-title__edit');
    if (e && __vis(e)) { e.click(); return true; }
    return false;
  }
  if (action === 'yes' || action === 'no') {
    const want = action === 'yes' ? '有' : '没有';
    for (const l of Array.from(root.querySelectorAll('label.el-radio')).filter(__vis)) {
      if ((l.innerText || '').trim() === want) { l.click(); return true; }
    }
    return false;
  }
  const label = action === 'save' ? '保存' : action === 'cancel' ? '取消' : '添加';
  for (const b of Array.from(root.querySelectorAll('button')).filter(__vis)) {
    const tx = (b.innerText || '').replace(/\s+/g, '');
    if ((action === 'add' && tx.indexOf('添加') >= 0) || tx === label) { b.click(); return true; }
  }
  return false;
}"""

MODULE_STATUS_JS = "(title) => {" + ROOT_FN_JS + r"""
  const t = __find(title);
  if (!t) return null;
  const root = __root(t);
  const btns = Array.from(root.querySelectorAll('button')).filter(__vis).map(b => (b.innerText || '').replace(/\s+/g, ''));
  const errs = Array.from(root.querySelectorAll('.el-form-item__error,.form-item__error,[class*="error-text"]')).filter(__vis).map(e => (e.innerText || '').trim()).filter(Boolean);
  return {hasSave: btns.indexOf('保存') >= 0, btns: btns, errors: errs};
}"""

TOASTS_JS = r"""() => {
  const vis = (e) => { if (!e) return false; let p = e; for (let k = 0; k < 6 && p; k++) { const s = getComputedStyle(p); if (s.display === 'none' || s.visibility === 'hidden') return false; p = p.parentElement; } const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const out = [];
  for (const e of document.querySelectorAll('.el-message,.ant-message-notice,.el-notification,[class*="toast"],[class*="Toast"]')) {
    if (!vis(e)) continue;
    const t = (e.innerText || '').trim().replace(/\s+/g, ' ');
    if (t) out.push(t.slice(0, 80));
  }
  return out;
}"""

# ---------------------------------------------------------------- Element / 现代下拉 JS

DROPDOWN_OPTS_JS = r"""() => {
  const vis = (e) => { if (!e) return false; let p = e; for (let k = 0; k < 7 && p; k++) { const s = getComputedStyle(p); if (s.display === 'none' || s.visibility === 'hidden') return false; p = p.parentElement; } const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const out = [];
  const boxes = document.querySelectorAll('.el-select-dropdown,.el-autocomplete-suggestion,.el-cascader__dropdown,.el-dropdown-menu,.ant-select-dropdown,.ant-dropdown-menu');
  for (const dd of boxes) {
    if (!vis(dd)) continue;
    for (const sel of ['.el-select-dropdown__item','.el-autocomplete-suggestion li','.el-cascader-node','.el-dropdown-menu__item','.ant-select-item-option','.ant-select-dropdown-menu-item','.ant-dropdown-menu-item']) {
      for (const it of dd.querySelectorAll(sel)) {
        if (!vis(it)) continue;
        const t = (it.innerText || '').trim();
        if (t) out.push(t);
      }
    }
  }
  return out;
}"""

CLICK_OPTION_JS = r"""([target]) => {
  const vis = (e) => { if (!e) return false; let p = e; for (let k = 0; k < 7 && p; k++) { const s = getComputedStyle(p); if (s.display === 'none' || s.visibility === 'hidden') return false; p = p.parentElement; } const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const nt = (target || '').trim();
  const boxes = document.querySelectorAll('.el-select-dropdown,.el-autocomplete-suggestion,.el-cascader__dropdown,.el-dropdown-menu,.ant-select-dropdown,.ant-dropdown-menu');
  for (let i = boxes.length - 1; i >= 0; i--) {
    const dd = boxes[i];
    if (!vis(dd)) continue;
    for (const sel of ['.el-select-dropdown__item','.el-autocomplete-suggestion li','.el-cascader-node','.el-dropdown-menu__item','.ant-select-item-option','.ant-select-dropdown-menu-item','.ant-dropdown-menu-item']) {
      for (const it of dd.querySelectorAll(sel)) {
        if (!vis(it)) continue;
        if ((it.innerText || '').trim() === nt) { it.click(); return true; }
      }
    }
  }
  return false;
}"""

PANEL_JS_PREFIX = r"""
  const __vis = (e) => { if (!e) return false; let p = e; for (let k = 0; k < 7 && p; k++) { const s = getComputedStyle(p); if (s.display === 'none' || s.visibility === 'hidden') return false; p = p.parentElement; } const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const __panels = () => Array.from(document.querySelectorAll('.el-picker-panel')).filter(__vis);
  const __P = () => { const ps = __panels(); return ps.length ? ps[ps.length - 1] : null; };
  const __norm = (s) => (s || '').replace(/\s+/g, '');
"""

EL_PANEL_STATE_JS = "() => {" + PANEL_JS_PREFIX + r"""
  const p = __P();
  if (!p) return null;
  const hasDay = !!p.querySelector('.el-date-table');
  const hasMonth = !!p.querySelector('.el-month-table');
  const hasYear = !!p.querySelector('.el-year-table');
  const labels = Array.from(p.querySelectorAll('.el-date-picker__header-label')).map(h => (h.innerText || '').trim());
  let year = '', month = '';
  for (const l of labels) {
    let m = l.match(/(\d{4})\s*年/);
    if (m && !year) year = m[1];
    let mm = l.match(/^(\d{1,2})\s*月$/);
    if (mm) month = mm[1];
  }
  const head = p.querySelector('.el-date-picker__header') || p;
  const ht = (head.innerText || '').replace(/\s+/g, ' ');
  if (!year) { const ym = ht.match(/(\d{4})\s*年/); if (ym) year = ym[1]; }
  return {hasDay: hasDay, hasMonth: hasMonth, hasYear: hasYear, labels: labels, year: year, month: month, text: ht.slice(0, 120)};
}"""

EL_PANEL_CLICK_JS = "(args) => {" + PANEL_JS_PREFIX + r"""
  const action = args[0], value = args[1];
  const p = __P();
  if (!p) return false;
  const nv = __norm(value);
  if (action === 'year_label') {
    for (const h of p.querySelectorAll('.el-date-picker__header-label')) {
      const t = __norm(h.innerText);
      if (/^\d{4}年/.test(t)) { h.click(); return true; }
    }
    return false;
  }
  if (action === 'month_label') {
    for (const h of p.querySelectorAll('.el-date-picker__header-label')) {
      const t = __norm(h.innerText);
      if (/^\d{1,2}月$/.test(t)) { h.click(); return true; }
    }
    return false;
  }
  if (action === 'year_cell') {
    for (const td of p.querySelectorAll('.el-year-table td')) {
      if (__norm(td.innerText) === nv) { td.click(); return true; }
    }
    return false;
  }
  if (action === 'month_cell') {
    for (const td of p.querySelectorAll('.el-month-table td')) {
      if (__norm(td.innerText) === nv) { td.click(); return true; }
    }
    return false;
  }
  if (action === 'day_cell') {
    for (const td of p.querySelectorAll('.el-date-table td')) {
      const cls = (td.className || '').toString();
      if (cls.indexOf('prev-month') >= 0 || cls.indexOf('next-month') >= 0) continue;
      if (cls.indexOf('available') < 0 && cls.indexOf('current') < 0 && cls.indexOf('today') < 0) continue;
      if (__norm(td.innerText) === nv) { td.click(); return true; }
    }
    return false;
  }
  if (action === 'nav_prev' || action === 'nav_next') {
    const key = action === 'nav_prev' ? 'd-arrow-left' : 'd-arrow-right';
    for (const b of p.querySelectorAll('button')) {
      if (!__vis(b)) continue;
      const cls = (b.className || '').toString();
      const al = b.getAttribute('aria-label') || '';
      if (cls.indexOf(key) >= 0) { b.click(); return true; }
      if (action === 'nav_prev' && (al.indexOf('前一年') >= 0 || al.indexOf('上一年') >= 0 || al.indexOf('前十年') >= 0)) { b.click(); return true; }
      if (action === 'nav_next' && (al.indexOf('后一年') >= 0 || al.indexOf('下一年') >= 0 || al.indexOf('后十年') >= 0)) { b.click(); return true; }
    }
    return false;
  }
  if (action === 'confirm') {
    for (const b of p.querySelectorAll('button')) {
      if (__vis(b) && __norm(b.innerText) === '确定') { b.click(); return true; }
    }
    return false;
  }
  return false;
}"""

EL_YEAR_CELLS_JS = "() => {" + PANEL_JS_PREFIX + r"""
  const p = __P();
  if (!p) return [];
  return Array.from(p.querySelectorAll('.el-year-table td')).map(td => __norm(td.innerText));
}"""

# ---------------------------------------------------------------- Ant Design v3 日期面板

ANT_CAL_STATE_JS = r"""() => {
  const vis = (e) => { if (!e) return false; let p = e; for (let k = 0; k < 7 && p; k++) { const s = getComputedStyle(p); if (s.display === 'none' || s.visibility === 'hidden') return false; p = p.parentElement; } const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const cs = Array.from(document.querySelectorAll('.ant-calendar-picker-container')).filter(e => {
    if (e.style && e.style.display === 'none') return false;
    const r = e.getBoundingClientRect();
    return vis(e) && r.width > 0 && r.height > 0;
  });
  const c = cs.length ? cs[cs.length - 1] : null;
  if (!c) return null;
  const q = (s) => c.querySelector(s);
  const yp = q('.ant-calendar-year-panel'), mp = q('.ant-calendar-month-panel');
  const yearPanel = !!yp && vis(yp) && yp.getBoundingClientRect().height > 20;
  const monthPanel = !yearPanel && !!mp && vis(mp) && mp.getBoundingClientRect().height > 20;
  let year = '', month = '';
  const yl = q('.ant-calendar-year-select'), ml = q('.ant-calendar-month-select');
  if (yl) { const m = (yl.innerText || '').match(/(\d{4})/); if (m) year = m[1]; }
  if (ml) { const m = (ml.innerText || '').match(/(\d{1,2})/); if (m) month = m[1]; }
  const ys = yearPanel ? Array.from(yp.querySelectorAll('.ant-calendar-year-panel-year')).map(e => (e.innerText || '').trim()).filter(Boolean) : [];
  const ms = monthPanel ? Array.from(mp.querySelectorAll('.ant-calendar-month-panel-month')).map(e => (e.innerText || '').trim()).filter(Boolean) : [];
  return {hasYearPanel: yearPanel, hasMonthPanel: monthPanel, year: year, month: month, yearCells: ys, monthCells: ms};
}"""

ANT_CAL_CLICK_JS = r"""([action, value]) => {
  const vis = (e) => { if (!e) return false; let p = e; for (let k = 0; k < 7 && p; k++) { const s = getComputedStyle(p); if (s.display === 'none' || s.visibility === 'hidden') return false; p = p.parentElement; } const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const cs = Array.from(document.querySelectorAll('.ant-calendar-picker-container')).filter(e => {
    const r = e.getBoundingClientRect();
    return vis(e) && r.width > 0 && r.height > 0;
  });
  const c = cs.length ? cs[cs.length - 1] : null;
  if (!c) return false;
  if (action === 'year_select') { const e = c.querySelector('.ant-calendar-year-select'); if (e && vis(e)) { e.click(); return true; } return false; }
  if (action === 'month_select') { const e = c.querySelector('.ant-calendar-month-select'); if (e && vis(e)) { e.click(); return true; } return false; }
  if (action === 'year_cell') {
    const yp = c.querySelector('.ant-calendar-year-panel');
    if (!yp) return false;
    for (const e of yp.querySelectorAll('.ant-calendar-year-panel-year')) {
      if (vis(e) && (e.innerText || '').trim() === value) { e.click(); return true; }
    }
    return false;
  }
  if (action === 'decade_prev' || action === 'decade_next') {
    const yp = c.querySelector('.ant-calendar-year-panel');
    if (!yp) return false;
    const sel = action === 'decade_prev'
      ? '.ant-calendar-year-panel-prev-decade-btn,.ant-calendar-year-panel-prev-year-btn'
      : '.ant-calendar-year-panel-next-decade-btn,.ant-calendar-year-panel-next-year-btn';
    let b = yp.querySelector(sel);
    if (b) { b.click(); return true; }
    for (const a of yp.querySelectorAll('a')) {
      const t = a.getAttribute('title') || '';
      if (action === 'decade_prev' && /前十年|上十年|上一年/.test(t)) { a.click(); return true; }
      if (action === 'decade_next' && /后十年|下十年|下一年/.test(t)) { a.click(); return true; }
    }
    return false;
  }
  if (action === 'month_cell') {
    const mp = c.querySelector('.ant-calendar-month-panel');
    if (!mp) return false;
    for (const e of mp.querySelectorAll('.ant-calendar-month-panel-month')) {
      if (vis(e) && (e.innerText || '').trim() === value) { e.click(); return true; }
    }
    return false;
  }
  if (action === 'day_cell') {
    for (const td of c.querySelectorAll('.ant-calendar-tbody td')) {
      const cls = (td.className || '').toString();
      if (/last-month-cell|next-month-cell|prev-month|next-month/.test(cls)) continue;
      if (td.getAttribute('aria-disabled') === 'true') continue;
      const d = td.querySelector('.ant-calendar-date') || td;
      if (vis(td) && (d.innerText || '').trim() === value) { td.click(); return true; }
    }
    return false;
  }
  if (action === 'ok') {
    const b = c.querySelector('.ant-calendar-ok-btn');
    if (b && vis(b)) { b.click(); return true; }
    return false;
  }
  return false;
}"""

CN_MONTH_NAMES = ["一月", "二月", "三月", "四月", "五月", "六月", "七月", "八月", "九月", "十月", "十一月", "十二月"]

MONTH_NAMES = ["一月", "二月", "三月", "四月", "五月", "六月", "七月", "八月", "九月", "十月", "十一月", "十二月"]


# ---------------------------------------------------------------- Element 控件操作

def _dismiss_overlays(page):
    """点掉 cookie/隐私弹层（同意/知道了），避免遮挡"""
    for _ in range(3):
        try:
            hit = page.evaluate("""() => {
              const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
              const words = ['同意', '同意并继续', '我同意', '接受', '知道了', '我知道了'];
              for (const e of document.querySelectorAll('button,a,div,span')) {
                if (!vis(e) || e.children.length > 1) continue;
                const t = (e.innerText || '').replace(/\\s+/g, '');
                if (words.indexOf(t) >= 0) {
                  const box = e.closest('[class*="cookie"],[class*="Cookie"],[class*="privacy"],[class*="agree"],[class*="dialog"],[class*="modal"],[class*="notice"],[class*="consent"]');
                  if (box) { e.click(); return true; }
                }
              }
              return false;
            }""")
            if not hit:
                break
            page.wait_for_timeout(250)
        except Exception:
            break


def _modules(page):
    try:
        return page.evaluate(MODULES_JS) or []
    except Exception:
        return []


def _module_action(page, title, action):
    try:
        return bool(page.evaluate(MODULE_ACTION_JS, [title, action]))
    except Exception:
        return False


def _module_status(page, title):
    try:
        return page.evaluate(MODULE_STATUS_JS, title)
    except Exception:
        return None


def _open_module(page, title):
    st = _module_status(page, title)
    if not st:
        return False
    if st.get("hasSave"):
        return True
    info = {norm(m["title"]): m for m in _modules(page)}.get(norm(title))
    if info:
        yes = next((r for r in info.get("radios", []) if r["t"] == "有"), None)
        if yes and not yes.get("checked"):
            if _module_action(page, title, "yes"):
                page.wait_for_timeout(700)
    st = _module_status(page, title)
    if st and st.get("hasSave"):
        return True
    if info and info.get("hasEdit"):
        if _module_action(page, title, "edit"):
            page.wait_for_timeout(650)
    st = _module_status(page, title)
    return bool(st and st.get("hasSave"))


def _save_module(page, title, stats=None):
    st = _module_status(page, title)
    if not st or not st.get("hasSave"):
        return True, [], []
    try:
        toasts_before = set(page.evaluate(TOASTS_JS) or [])
    except Exception:
        toasts_before = set()
    _module_action(page, title, "save")
    page.wait_for_timeout(1100)
    st2 = _module_status(page, title) or {}
    errs = list(dict.fromkeys(st2.get("errors") or []))
    try:
        toasts_all = page.evaluate(TOASTS_JS) or []
    except Exception:
        toasts_all = []
    toasts = [t for t in toasts_all if t not in toasts_before and "成功" not in t]
    still_edit = bool(st2.get("hasSave"))
    if errs or (still_edit and toasts):
        msg = errs or toasts
        if any("证件" in str(x) for x in msg):
            print("      提示：「证件号码」属于敏感信息，脚本不会填；请在浏览器里手动补全证件号码后再点保存。")
        if stats is not None:
            stats.setdefault("issues", [])
            stats["issues"] = [x for x in stats["issues"] if x[0] != title]
            stats["issues"].append((title, list(dict.fromkeys(msg))[:4]))
        print("  [!] %s 保存未通过，还有 %d 项必填/校验问题：" % (title, len(msg)))
        for e in list(dict.fromkeys(msg))[:6]:
            print("        - %s" % str(e)[:60])
        return False, errs, toasts
    if stats is not None:
        stats["saved"] = True
    print("  [ok] %s 已点击「保存」" % title)
    return True, [], []


def _module_items(page, title):
    scan = _scan(page)
    nt = norm(title)
    items = [it for it in scan["items"] if norm(it.get("mod", "")) == nt]
    if items:
        return items, scan
    mods = _modules(page)
    y0 = None
    y1 = 1e9
    for i, m in enumerate(mods):
        if norm(m["title"]) == nt:
            y0 = m["y"]
            if i + 1 < len(mods):
                y1 = mods[i + 1]["y"]
            break
    if y0 is None:
        return [], scan
    items = [it for it in scan["items"] if y0 - 20 <= it.get("y", 0) < y1 - 5]
    return items, scan


def _harvest_options(page, item):
    """点开下拉收集当前所有可见选项文本（用于 AI 判定与人工确认）"""
    if item.get("tag") == "select":
        return [o.get("text", "") for o in item.get("options", []) if o.get("text")]
    if item.get("pick") not in ("el-select", "el-cascader", "ant-select", "ant-cascade"):
        return []
    loc = _loc(page, item)
    try:
        page.keyboard.press("Escape")
        page.wait_for_timeout(70)
        loc.scroll_into_view_if_needed(timeout=700)
        try:
            loc.click(force=True, timeout=1300)
        except Exception:
            loc.click(timeout=1200)
        page.wait_for_timeout(320)
        opts = page.evaluate(DROPDOWN_OPTS_JS) or []
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        page.wait_for_timeout(90)
        return list(dict.fromkeys([t for t in opts if t]))
    except Exception:
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        return []


def _pick_el_select(page, item, wanted, stats=None, retries=3):
    """Element/Ant 等自定义下拉：点开 → 读可见选项 → 语义匹配 → 点选 → 回读"""
    w = str(wanted or "").strip()
    if not w:
        return False
    loc = _loc(page, item)
    for attempt in range(retries):
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        page.wait_for_timeout(70)
        try:
            loc.scroll_into_view_if_needed(timeout=900)
        except Exception:
            pass
        _center(page, loc)
        clicked = False
        try:
            loc.click(force=True, timeout=1500)
            clicked = True
        except Exception:
            pass
        if not clicked:
            try:
                loc.click(timeout=1500)
                clicked = True
            except Exception:
                pass
        if not clicked:
            page.wait_for_timeout(350)
            continue
        opts = []
        for _w in range(6):
            page.wait_for_timeout(180)
            opts = page.evaluate(DROPDOWN_OPTS_JS) or []
            if opts:
                break
        target = best_option(opts, w)
        if not target or all(norm(o) == "暂无数据" for o in opts):
            # 可搜索 / 可创建的下拉（如 Ant 的「请填写专业」）：键入关键词后再读一次候选
            try:
                page.keyboard.type(w, delay=45)
            except Exception:
                pass
            opts2 = []
            target2 = None
            for _w in range(6):
                page.wait_for_timeout(180)
                opts2 = page.evaluate(DROPDOWN_OPTS_JS) or []
                if not opts2:
                    continue
                target2 = best_option(opts2, w)
                if not target2:
                    for t in opts2:
                        if w in t and ("使用" in t or "创建" in t or "自定义" in t):
                            target2 = t
                            break
                if target2:
                    break
            if target2:
                opts = opts2
                target = target2
        if not target:
            try:
                page.keyboard.press("Escape")
            except Exception:
                pass
            if attempt + 1 < retries:
                page.wait_for_timeout(480)
                continue
            return False
        ok = page.evaluate(CLICK_OPTION_JS, [target])
        if not ok:
            try:
                page.keyboard.press("Escape")
            except Exception:
                pass
            if attempt + 1 < retries:
                page.wait_for_timeout(300)
                continue
            return False
        page.wait_for_timeout(200)
        got = _read(page, item)
        if not got:
            page.wait_for_timeout(180)
            got = _read(page, item)
        if got and (norm(got) == norm(target) or norm(target) in norm(got)
                    or norm(got) in norm(target) or norm(w) in norm(got)):
            if stats is not None:
                stats["filled"] += 1
            page.wait_for_timeout(320)
            return True
        page.wait_for_timeout(420)
    try:
        page.keyboard.press("Escape")
    except Exception:
        pass
    return False


def _pick_date_el_once(page, item, value, precision="month", stats=None):
    """Element Plus 日期/月份面板：切年 → 切月 → 点日 → 确定"""
    t = first_time(value, 0)
    y, mo, d = t[0], t[1], t[2]
    if not y:
        return False
    if precision == "day" and not d:
        d = "01"
    loc = _loc(page, item)
    try:
        page.keyboard.press("Escape")
    except Exception:
        pass
    page.wait_for_timeout(80)
    try:
        loc.scroll_into_view_if_needed(timeout=900)
    except Exception:
        pass
    try:
        loc.click(force=True, timeout=1800)
    except Exception:
        try:
            loc.click(timeout=1500)
        except Exception:
            return False
    page.wait_for_timeout(300)
    st = page.evaluate(EL_PANEL_STATE_JS)
    if not st:
        page.wait_for_timeout(450)
        st = page.evaluate(EL_PANEL_STATE_JS)
    if not st:
        return False
    month_mode = (precision != "day")
    ok = False
    for _ in range(50):
        st = page.evaluate(EL_PANEL_STATE_JS)
        if not st:
            break
        if st.get("hasYear"):
            if page.evaluate(EL_PANEL_CLICK_JS, ["year_cell", str(int(y))]):
                page.wait_for_timeout(230)
                continue
            cells = page.evaluate(EL_YEAR_CELLS_JS) or []
            yrs = [int(x) for x in cells if x.isdigit()]
            if not yrs:
                break
            go_prev = int(y) < min(yrs)
            page.evaluate(EL_PANEL_CLICK_JS, ["nav_prev" if go_prev else "nav_next", ""])
            page.wait_for_timeout(230)
            continue
        cur_y = st.get("year")
        if cur_y and str(int(cur_y)) != str(int(y)):
            if page.evaluate(EL_PANEL_CLICK_JS, ["year_label", ""]):
                page.wait_for_timeout(230)
                continue
            if page.evaluate(EL_PANEL_CLICK_JS, ["nav_prev" if int(y) < int(cur_y) else "nav_next", ""]):
                page.wait_for_timeout(250)
                continue
            break
        if st.get("hasMonth") and not st.get("hasDay"):
            mn = MONTH_NAMES[int(mo) - 1] if mo else ""
            hit = False
            for cand in [mn, ("%d月" % int(mo)) if mo else "", str(int(mo)) if mo else ""]:
                if cand and page.evaluate(EL_PANEL_CLICK_JS, ["month_cell", cand]):
                    hit = True
                    break
            if hit:
                page.wait_for_timeout(260)
                if month_mode:
                    ok = True
                    break
                continue
            break
        if month_mode:
            if st.get("hasDay") and page.evaluate(EL_PANEL_CLICK_JS, ["month_label", ""]):
                page.wait_for_timeout(230)
                continue
            break
        if st.get("hasDay"):
            cur_m = st.get("month")
            if cur_m and mo and str(int(cur_m)) != str(int(mo)):
                if page.evaluate(EL_PANEL_CLICK_JS, ["month_label", ""]):
                    page.wait_for_timeout(230)
                    continue
                break
            hit = False
            for cand in [str(int(d)), d]:
                if cand and page.evaluate(EL_PANEL_CLICK_JS, ["day_cell", cand]):
                    hit = True
                    break
            if hit:
                page.wait_for_timeout(230)
                ok = True
                break
            break
        break
    if ok:
        st2 = page.evaluate(EL_PANEL_STATE_JS)
        if st2:
            page.evaluate(EL_PANEL_CLICK_JS, ["confirm", ""])
            page.wait_for_timeout(200)
    else:
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
    got = _read(page, item)
    good = bool(got) and (y in got) and (not mo or mo in got or str(int(mo)) in got)
    if good:
        if stats is not None:
            stats["filled"] += 1
        return True
    try:
        page.keyboard.press("Escape")
    except Exception:
        pass
    return False


def _pick_date_el(page, item, value, precision="month", stats=None):
    """带一次重试的 Element 日期选择（防止首次点击被滚动/动画吞掉）"""
    for attempt in range(2):
        if _pick_date_el_once(page, item, value, precision, stats):
            return True
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        if attempt == 0:
            page.wait_for_timeout(260)
    return False


def _atsx_panel_open(page):
    try:
        return bool(page.evaluate("""() => Array.from(document.querySelectorAll('.atsx-date-picker-period-month-panel')).some(e => {
          const r = e.getBoundingClientRect();
          return r.width > 0 && r.height > 0;
        })"""))
    except Exception:
        return False


def _atsx_panel_click(page, text):
    try:
        return bool(page.evaluate("""(text) => {
          const panels = Array.from(document.querySelectorAll('.atsx-date-picker-period-month-panel')).filter(e => {
            const r = e.getBoundingClientRect();
            return r.width > 0 && r.height > 0;
          });
          if (!panels.length) return false;
          const p = panels[panels.length - 1];
          let hit = null;
          for (const it of p.querySelectorAll('.atsx-date-picker-period-month-panel-list-item')) {
            if ((it.innerText || '').trim() === text) { hit = it; break; }
          }
          if (!hit) return false;
          hit.scrollIntoView({block: 'center'});
          hit.click();
          return true;
        }""", str(text)))
    except Exception:
        return False


def _set_atsx_period(page, item, value, stats=None):
    """飞书招聘（atsx）月份区间控件：点击「起止时间」后先选开始年月，面板会自动切到结束年月"""
    ts = parse_time(value or "")
    if not ts:
        return False
    start = ts[0]
    end = ts[1] if len(ts) > 1 else ts[0]
    sy, sm = start[0], start[1]
    ey, em = end[0], end[1]
    loc = _loc(page, item)
    labels = loc.locator(".atsx-date-picker-period-month-label")
    for attempt in range(2):
        try:
            loc.scroll_into_view_if_needed(timeout=1200)
        except Exception:
            pass
        try:
            if labels.count() >= 2:
                labels.nth(0).click(timeout=2500)
            else:
                loc.click(timeout=2500)
        except Exception:
            try:
                loc.click(force=True, timeout=2000)
            except Exception:
                continue
        page.wait_for_timeout(400)
        if not _atsx_panel_open(page):
            continue
        ok = True
        for idx_sel, (yy, mm) in enumerate(((sy, sm), (ey, em))):
            if idx_sel == 1 and not ok:
                break
            if idx_sel == 1 and not _atsx_panel_open(page):
                try:
                    labels.nth(1).click(timeout=2000)
                    page.wait_for_timeout(350)
                except Exception:
                    pass
            if not _atsx_panel_open(page):
                ok = False
                break
            if not _atsx_panel_click(page, str(yy)):
                ok = False
                break
            page.wait_for_timeout(300)
            if not _atsx_panel_click(page, str(mm)):
                ok = False
                break
            page.wait_for_timeout(500)
        got = _read(page, item)
        want1 = "%s-%s" % (sy, sm)
        want2 = "%s-%s" % (ey, em)
        if got and want1 in got and want2 in got:
            if stats is not None:
                stats["filled"] += 1
            return True
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        page.wait_for_timeout(300)
    return False


def _pick_ant_date(page, item, value, precision="month", stats=None):
    """Ant Design v3 日期选择器（.ant-calendar-picker）：年表/月表/日表逐级点选"""
    t = first_time(value, 0)
    y, mo, d = t[0], t[1], t[2]
    if not y:
        return False
    if not mo:
        mo = "01"
    if not d:
        d = "01"
    loc = _loc(page, item)
    for attempt in range(2):
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        page.wait_for_timeout(80)
        try:
            loc.scroll_into_view_if_needed(timeout=900)
        except Exception:
            pass
        _center(page, loc)
        try:
            loc.click(force=True, timeout=1800)
        except Exception:
            try:
                loc.click(timeout=1500)
            except Exception:
                return False
        page.wait_for_timeout(400)
        st = page.evaluate(ANT_CAL_STATE_JS)
        if not st:
            page.wait_for_timeout(350)
            st = page.evaluate(ANT_CAL_STATE_JS)
        if not st:
            continue
        ok = False
        for _ in range(70):
            st = page.evaluate(ANT_CAL_STATE_JS)
            if not st:
                break
            if st.get("hasYearPanel"):
                if page.evaluate(ANT_CAL_CLICK_JS, ["year_cell", str(int(y))]):
                    page.wait_for_timeout(260)
                    continue
                cells = [c for c in (st.get("yearCells") or []) if c.isdigit()]
                if not cells:
                    break
                go_prev = int(y) < min(int(c) for c in cells)
                page.evaluate(ANT_CAL_CLICK_JS, ["decade_prev" if go_prev else "decade_next", ""])
                page.wait_for_timeout(280)
                continue
            if st.get("year") and str(int(st["year"])) != str(int(y)):
                if page.evaluate(ANT_CAL_CLICK_JS, ["year_select", ""]):
                    page.wait_for_timeout(280)
                    continue
                break
            if st.get("hasMonthPanel"):
                mn = CN_MONTH_NAMES[int(mo) - 1]
                hit = page.evaluate(ANT_CAL_CLICK_JS, ["month_cell", mn])
                if not hit:
                    # 兼容英文/数字月份
                    for alt in ("%d月" % int(mo), str(int(mo))):
                        if page.evaluate(ANT_CAL_CLICK_JS, ["month_cell", alt]):
                            hit = True
                            break
                if hit:
                    page.wait_for_timeout(280)
                    if not st.get("hasDay"):
                        ok = True
                        break
                    continue
                break
            if st.get("month") and str(int(st["month"])) != str(int(mo)):
                if page.evaluate(ANT_CAL_CLICK_JS, ["month_select", ""]):
                    page.wait_for_timeout(280)
                    continue
                break
            # 日视图：点目标日（月份精度时点 1 号）
            if st.get("hasDay") or st.get("year"):
                if page.evaluate(ANT_CAL_CLICK_JS, ["day_cell", str(int(d))]):
                    page.wait_for_timeout(220)
                    page.evaluate(ANT_CAL_CLICK_JS, ["ok", ""])
                    ok = True
                break
            break
        got = _read(page, item) or ""
        good = bool(got) and (str(int(y)) in got) and (not mo or ("-%s" % mo) in got or ("-%d-" % int(mo)) in got or ("%d-%s" % (int(y), mo)) in got)
        if ok and good:
            if stats is not None:
                stats["filled"] += 1
            return True
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        page.wait_for_timeout(180)
    return False


def _fill_school_picker(page, item, value, stats=None):
    """学校/毕业院校选择器：优先处理「请选择学校」弹窗（输入关键词 → 点学校 → 选择），
    没有弹窗时退化为普通输入框/联想候选。"""
    keyword = re.sub(r"[（(].*?[)）]", "", str(value or "")).strip() or str(value or "").strip()
    if not keyword:
        return False
    loc = _loc(page, item)
    try:
        page.keyboard.press("Escape")
    except Exception:
        pass
    page.wait_for_timeout(70)
    box = None
    for attempt in range(3):
        try:
            loc.scroll_into_view_if_needed(timeout=900)
        except Exception:
            pass
        _center(page, loc)
        try:
            loc.click(force=(attempt > 0), timeout=1600)
        except Exception:
            try:
                loc.click(timeout=1200)
            except Exception:
                pass
        box = page.locator(".ant-modal-wrap:visible").filter(
            has=page.locator(".school-item, input[placeholder*='学校']")).last
        opened = False
        for _w in range(8):
            page.wait_for_timeout(250)
            try:
                if box.count():
                    opened = True
                    break
            except Exception:
                pass
        if opened:
            break
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        page.wait_for_timeout(200)
    used_modal = False
    try:
        if box is not None and box.count():
            minp = box.locator("input.ant-input, input[type='text']").first
            try:
                minp.click(timeout=2000)
                page.keyboard.press("Control+A")
                page.keyboard.press("Backspace")
            except Exception:
                pass
            page.keyboard.type(keyword, delay=55)
            page.wait_for_timeout(250)
            items = box.locator(".school-item")

            def _school_texts():
                out = []
                try:
                    cnt = min(items.count(), 120)
                except Exception:
                    cnt = 0
                for i in range(cnt):
                    try:
                        t = (items.nth(i).inner_text(timeout=350) or "").strip()
                    except Exception:
                        continue
                    if t:
                        out.append((i, t))
                return out

            # 北森学校弹窗的搜索是回车触发：输入关键词后按回车才会刷新学校列表
            texts = []
            for _try in range(4):
                try:
                    page.keyboard.press("Enter")
                except Exception:
                    pass
                page.wait_for_timeout(800)
                texts = _school_texts()
                if any(norm(keyword) in norm(t) or norm(t) in norm(keyword) for _, t in texts):
                    break
            chosen = None
            for i, t in texts:
                if norm(t) == norm(keyword):
                    chosen = i
                    break
            if chosen is None and texts:
                tgt = best_option([t for _, t in texts], keyword)
                for i, t in texts:
                    if t == tgt:
                        chosen = i
                        break
            if chosen is not None:
                try:
                    items.nth(chosen).click(timeout=1500)
                    page.wait_for_timeout(260)
                except Exception:
                    pass
            try:
                btn = box.locator(".ant-modal-footer .ant-btn-primary, .ant-modal-footer button").filter(
                    has_text=re.compile("选择|确定|确认")).first
                if btn.count():
                    btn.click(timeout=1500)
                    used_modal = True
                    page.wait_for_timeout(450)
            except Exception:
                pass
            if not used_modal:
                try:
                    box.locator(".ant-modal-footer button, .ant-modal-close").first.click(timeout=800)
                except Exception:
                    try:
                        page.keyboard.press("Escape")
                    except Exception:
                        pass
    except Exception:
        used_modal = False
    if not used_modal:
        # 没有弹窗：按普通输入框 / 联想搜索处理
        try:
            loc.click(force=True, timeout=1200)
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")
            page.keyboard.type(keyword, delay=35)
            page.wait_for_timeout(750)
            opts = page.evaluate(DROPDOWN_OPTS_JS) or []
            tgt = best_option(opts, keyword) if opts else None
            if tgt:
                page.evaluate(CLICK_OPTION_JS, [tgt])
                page.wait_for_timeout(300)
            try:
                loc.blur(timeout=300)
            except Exception:
                pass
            page.wait_for_timeout(120)
        except Exception:
            pass
    got = _read(page, item)
    if keyword and not (norm(keyword) in norm(got) or (norm(got) and norm(got) in norm(keyword))):
        # 选中后表单可能局部重渲染导致标记失效：按标签兜底回读一次
        try:
            got2 = page.evaluate("""(lab) => {
              const lb = (lab || '').replace(/[?？*＊\\s]/g, '');
              for (const fi of document.querySelectorAll('.ant-form-item')) {
                const l = fi.querySelector('label');
                if (!l) continue;
                if ((l.innerText || '').replace(/[*＊\\s]/g, '').indexOf(lb) < 0) continue;
                const inp = fi.querySelector('input');
                if (inp && (inp.value || '').trim()) return inp.value.trim();
                const v = fi.querySelector('.ant-select-selection-selected-value');
                if (v && (v.innerText || '').trim()) return v.innerText.trim();
              }
              return '';
            }""", item.get("lab", "")) or ""
            if got2:
                got = got2
        except Exception:
            pass
    if keyword and (norm(keyword) in norm(got) or (norm(got) and norm(got) in norm(keyword))):
        if stats is not None:
            stats["filled"] += 1
        return True
    return False


def _fill_mul_school(page, item, value, stats=None):
    """联想搜索型控件（如学校全称 mul-school）：去只读 → 键入 → 点候选"""
    keyword = re.sub(r"[（(].*?[)）]", "", str(value or "")).strip() or str(value or "").strip()
    if not keyword:
        return False
    loc = _loc(page, item)
    try:
        page.keyboard.press("Escape")
    except Exception:
        pass
    try:
        loc.scroll_into_view_if_needed(timeout=900)
    except Exception:
        pass
    try:
        loc.click(force=True, timeout=1500)
    except Exception:
        try:
            loc.click(timeout=1200)
        except Exception:
            pass
    page.wait_for_timeout(120)
    try:
        page.evaluate("""(idx) => {
          const e = document.querySelector('[data-__u_idx="' + idx + '"]');
          if (!e) return false;
          e.removeAttribute('readonly');
          e.removeAttribute('disabled');
          e.focus();
          try { e.select(); } catch(_) {}
          return true;
        }""", item["idx"])
        page.wait_for_timeout(80)
        try:
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")
        except Exception:
            pass
        page.keyboard.type(keyword, delay=45)
    except Exception:
        return False
    page.wait_for_timeout(900)
    opts = page.evaluate(DROPDOWN_OPTS_JS) or []
    if not opts:
        page.wait_for_timeout(450)
        opts = page.evaluate(DROPDOWN_OPTS_JS) or []
    target = None
    if opts:
        target = best_option(opts, keyword)
        if not target:
            for t in opts:
                if norm(keyword) in norm(t):
                    target = t
                    break
    if target:
        page.evaluate(CLICK_OPTION_JS, [target])
        page.wait_for_timeout(380)
    got = _read(page, item)
    if keyword and (norm(keyword) in norm(got) or (norm(got) and norm(got) in norm(keyword))):
        if stats is not None:
            stats["filled"] += 1
        return True
    try:
        page.keyboard.press("Enter")
        page.wait_for_timeout(350)
        got = _read(page, item)
    except Exception:
        pass
    if keyword and (norm(keyword) in norm(got) or (norm(got) and norm(got) in norm(keyword))):
        if stats is not None:
            stats["filled"] += 1
        return True
    try:
        page.keyboard.press("Escape")
    except Exception:
        pass
    return False


def _click_radio(page, item):
    try:
        page.evaluate("""(idx) => {
          const e = document.querySelector('[data-__u_idx="' + idx + '"]');
          if (!e) return false;
          const lb = e.closest('label');
          if (lb) { lb.click(); return true; }
          e.click();
          return true;
        }""", item["idx"])
        page.wait_for_timeout(120)
        return True
    except Exception:
        return False


def set_control(page, item, value, precision="", stats=None):
    """把一个值写入控件；返回 True/False（兼容 Element Plus / Ant / 原生 / 通用）"""
    if value is None:
        return False
    if isinstance(value, (list, tuple)) and not value:
        return False
    if not isinstance(value, (list, tuple)) and not str(value).strip():
        return False
    tag, typ = item.get("tag", ""), item.get("type", "")
    pick = item.get("pick", "")
    try:
        if typ == "checkbox":
            return False
        if typ == "radio":
            opt = item.get("opt", "")
            if not opt:
                return False
            if not best_option([opt], value):
                return False
            if _read(page, item):
                if stats is not None:
                    stats["filled"] += 1
                return True
            if _click_radio(page, item) and _read(page, item):
                if stats is not None:
                    stats["filled"] += 1
                return True
            return False
        if tag == "select":
            opts = [o.get("text", "") for o in item.get("options", [])]
            target = best_option(opts, value[0] if isinstance(value, (list, tuple)) else value)
            if target:
                _loc(page, item).select_option(label=target, timeout=2000)
                if stats is not None:
                    stats["filled"] += 1
                return True
            return False
        if pick in ("cascade", "ant-cascade"):
            if isinstance(value, (list, tuple)):
                sub = int(item.get("sub") or 0)
                if sub >= len(value):
                    return False
                value = value[sub]
                if not str(value or "").strip():
                    return False
            if _pick_el_select(page, item, value, stats):
                return True
            return False
        if pick == "ant-select":
            if isinstance(value, (list, tuple)):
                value = value[0] if value else ""
            if _pick_el_select(page, item, value, stats):
                return True
            return False
        if pick == "ant-date":
            if isinstance(value, (list, tuple)):
                value = value[0] if value else ""
            return _pick_ant_date(page, item, value, precision or "month", stats)
        if pick == "school-picker":
            if isinstance(value, (list, tuple)):
                value = value[0] if value else ""
            return _fill_school_picker(page, item, value, stats)
        if pick == "atsx-period":
            if isinstance(value, (list, tuple)):
                value = value[0] if value else ""
            return _set_atsx_period(page, item, value, stats)
        if item.get("isDate") or precision:
            if isinstance(value, (list, tuple)):
                value = value[0] if value else ""
            if pick == "date":
                prec = precision or "month"
                dt = str(item.get("dateType") or "")
                if "month" in dt:
                    prec = "month"
                elif dt in ("date", "datetime"):
                    prec = "day"
                elif "year" in dt:
                    prec = "year"
                return _pick_date_el(page, item, value, prec, stats)
            return _pick_date(page, item, value, precision or "month", stats)
        if pick == "mul-school":
            return _fill_mul_school(page, item, value, stats)
        if pick in ("el-select", "el-cascader", "ant-select"):
            if isinstance(value, (list, tuple)):
                value = value[0] if value else ""
            if _pick_el_select(page, item, value, stats):
                return True
            return False
        if item.get("isDrop"):
            ph = str(item.get("ph", ""))
            cls = (str(item.get("cls", "")) + " " + str(item.get("wrapCls", ""))).lower()
            if ("请选择" in ph) or ("select" in cls) or ("dropdown" in cls):
                if isinstance(value, (list, tuple)):
                    return _pick_dropdown(page, item, list(value), stats)
                if any(k in str(item.get("lab", "")) for k in ["现居住地", "户口所在地", "籍贯", "出生地"]):
                    parts = [x for x in re.split(r"省|市|自治区", str(value)) if x.strip()]
                    if len(parts) >= 2:
                        return _pick_dropdown(page, item, [parts[0] + "省", parts[1] + "市"], stats)
                return _pick_dropdown(page, item, str(value), stats)
        loc = _loc(page, item)
        val_s = str(value)

        def _same_text(g):
            ng, nv = norm(g), norm(val_s)
            return ng == nv or nv in ng or bool(ng and ng in nv)

        for attempt in range(3):
            if attempt == 0:
                try:
                    loc.fill(val_s, timeout=2500)
                except Exception:
                    try:
                        loc.click(force=True, timeout=1200)
                        loc.fill(val_s, timeout=2000)
                    except Exception:
                        pass
            elif attempt == 1:
                # 有些 React 受控文本框（如飞书招聘选完日期后）第一次 fill 会被组件回滚，改走键盘输入
                try:
                    loc.click(timeout=1800)
                    page.keyboard.press("Control+A")
                    page.keyboard.press("Backspace")
                    page.keyboard.insert_text(val_s)
                except Exception:
                    try:
                        loc.fill(val_s, timeout=2000)
                    except Exception:
                        pass
            else:
                try:
                    loc.fill(val_s, timeout=2000)
                except Exception:
                    pass
            try:
                loc.blur(timeout=350)
            except Exception:
                pass
            page.wait_for_timeout(160)
            got = _read(page, item)
            if _same_text(got):
                if stats is not None:
                    stats["filled"] += 1
                return True
            page.wait_for_timeout(220)
        return False
    except Exception:
        return False


# ---------------------------------------------------------------- 敏感 / 描述 / AI 规划

SENSITIVE = ["密码", "验证码", "短信", "身份证", "证件号", "内推码", "银行卡",
             "password", "captcha", "推荐码"]


def _is_sensitive_item(it, extra=()):
    s = norm(str(it.get("lab", "")) + " " + str(it.get("ph", "")))
    for w in list(SENSITIVE) + [str(x) for x in (extra or [])]:
        if w and norm(w) in s:
            return True
    # 「证件类型」表单项里的文本框实为证件号码：只允许选下拉类型，文本框不填
    if "证件" in norm(str(it.get("lab", ""))) and it.get("pick") != "el-select" and it.get("tag") != "select":
        return True
    return False


def _ctrl_desc(it):
    if it.get("isDate"):
        dt = str(it.get("dateType", ""))
        if "month" in dt:
            return "日期(年月)"
        if "date" in dt or dt == "":
            return "日期"
    if it.get("type") == "radio":
        return "单选"
    if it.get("tag") == "select" or it.get("pick") in ("el-select", "el-cascader", "ant-select", "ant-cascade"):
        return "下拉选择" if it.get("pick") != "ant-cascade" else "地区级联"
    if it.get("pick") == "cascade":
        return "地区级联"
    if it.get("pick") == "mul-school":
        return "联想搜索"
    if it.get("tag") == "textarea":
        return "多行文本"
    return "文本"


def _queue_pending(stats, title, it, rec=0):
    rec_pending = stats.setdefault("pending", {}).setdefault(title, [])
    entry = {
        "lab": it.get("lab", ""), "sec": it.get("sec", ""), "sub": int(it.get("sub") or 0), "rec": int(rec or 0),
        "pick": it.get("pick", ""), "type": it.get("type", ""),
        "isDate": bool(it.get("isDate")), "dateType": it.get("dateType", ""),
        "dateOrd": int(it.get("dateOrd") or 0),
        "opts": list(it.get("opts") or [o.get("text", "") for o in (it.get("options") or []) if o.get("text")]),
        "req": bool(it.get("req", True)),
    }
    key = (norm(entry["lab"]), entry["sub"], entry["rec"])
    for x in rec_pending:
        if (norm(x["lab"]), x["sub"], x["rec"]) == key:
            return
    rec_pending.append(entry)


def _queue_pending_radio(stats, title, lab, opt_items):
    rec_pending = stats.setdefault("pending", {}).setdefault(title, [])
    opts = [x.get("opt", "") for x in opt_items if x.get("opt")]
    for x in rec_pending:
        if x.get("type") == "radio" and norm(x.get("lab", "")) == norm(lab):
            return
    rec_pending.append({"lab": lab, "sec": (opt_items[0].get("sec", "") if opt_items else ""), "sub": 0, "rec": 0, "pick": "", "type": "radio",
                        "isDate": False, "dateType": "", "opts": opts,
                        "req": bool(any(x.get("req", True) for x in opt_items))})


def _date_part(it):
    """「起止时间」这类双日期控件：返回 '开始' / '结束'（其他日期字段返回 ''）"""
    lab = str(it.get("lab", "") or "")
    if not it.get("isDate"):
        return ""
    if not ("起止" in lab or "起" in lab or "开始" in lab or "结束" in lab):
        return ""
    idx = int(it.get("dateOrd") or 0)
    if idx == 0 and int(it.get("sub") or 0) > 0:
        idx = int(it.get("sub") or 0)
    return "结束" if idx == 1 else "开始"


def _pending_label(p):
    lab = p.get("lab", "")
    if p.get("isDate") and "起止" in lab:
        idx = int(p.get("dateOrd") or 0) or int(p.get("sub") or 0)
        lab += "(结束)" if idx == 1 else "(开始)"
    return lab


def _record_context(title, data, rec):
    """给 AI 判定用的「这条字段属于哪条记录」的简短摘要，避免多条同名字段张冠李戴"""
    kind = sec_kind(title)
    if kind not in ("教育", "实习", "工作", "项目", "获奖", "语言", "技能", "证书", "干部", "校园"):
        return ""
    recs = _module_records(data, kind) or []
    if rec < 0 or rec >= len(recs):
        return ""
    r = recs[rec]
    if isinstance(r, str):
        return r[:60]
    if not isinstance(r, dict):
        return ""
    if kind == "获奖":
        return str(r.get("全称") or r.get("名称", ""))[:60]
    if kind in ("干部", "校园"):
        return ("%s %s" % (r.get("组织", ""), r.get("角色", ""))).strip()[:60]
    if kind == "语言":
        return " ".join(str(r.get(k, "")) for k in ("语言", "水平", "分数", "证书") if r.get(k))[:60]
    for k in ("名称", "公司", "学校", "组织", "项目", "证书", "技能", "语种"):
        if r.get(k):
            return str(r[k])[:60]
    vals = [str(v)[:30] for v in r.values() if isinstance(v, str) and v.strip()]
    return " ".join(vals[:2])[:60]


def _prepare_ai(page, title, pairs, data, resume, cfg, stats, allow_dates=True):
    """开头 AI 判定：对脚本规则没命中的字段（含无法匹配的单选组），让 AI 决定
    「直接填 / 下拉选 / 日期 / 跳过」。结果挂到 item['ai']，由 resolve() 末尾兜底使用。
    不同记录、起止时间的开始/结束各自独立判定，不共用结果。"""
    try:
        settings = ai_filler.get_ai_settings(cfg)
    except Exception:
        return 0
    if not settings.get("启用AI"):
        return 0

    # entries: [kind_flag, targets, base_field, radio_lab]
    entries = []
    index = {}
    radio_groups = {}
    for it, rec in pairs:
        if it.get("ro") or it.get("type") == "checkbox" or it.get("pick") == "upload":
            continue
        if sec_kind(it.get("sec", "")) in ("忽略", "附件"):
            continue
        if sec_kind(it.get("sec", "")) in ("工作", "实习") and "校内" in str(it.get("lab", "")):
            continue
        if not (it.get("lab") or "").strip():
            continue
        if it.get("type") == "radio":
            k = (norm(it.get("lab", "")), int(rec or 0))
            radio_groups.setdefault(k, []).append(it)
            continue
        if (not allow_dates) and it.get("isDate"):
            continue
        val, _, _ = resolve(it, data, rec)
        if val:
            continue
        key = (norm(it.get("lab", "")), it.get("pick", ""), it.get("dateType", ""),
               int(rec or 0), int(it.get("dateOrd") or 0), int(it.get("sub") or 0))
        if key in index:
            entries[index[key]][1].append(it)
            continue
        index[key] = len(entries)
        entries.append(["item", [it], None, "", int(rec or 0)])

    # 单选组：脚本规则一个选项都没匹配上时，才交给 AI 选（或跳过）
    for (labn, rec), grp in radio_groups.items():
        hit = False
        for it in grp:
            opt = it.get("opt", "")
            val, _, _ = resolve(it, data, rec)
            if val and opt and best_option([opt], val):
                hit = True
                break
        if hit:
            continue
        entries.append(["radio", grp, None, grp[0].get("lab", ""), int(rec or 0)])

    if not entries:
        return 0

    fields = []
    for kind_flag, targets, _, rlab, rec in entries:
        it = targets[0]
        if kind_flag == "radio":
            opts = list(dict.fromkeys([x.get("opt", "") for x in targets if x.get("opt")]))
            f = {"idx": len(fields), "板块": title, "字段": rlab, "控件": "单选（只能选一个）",
                 "可选项": opts[:40]}
            ctx = _record_context(title, data, rec)
            if ctx:
                f["所属记录"] = ctx
            fields.append(f)
            continue
        if it.get("pick") in ("el-select", "el-cascader", "ant-select") and not it.get("opts"):
            it["opts"] = _harvest_options(page, it)
        opts = it.get("opts") or [o.get("text", "") for o in (it.get("options") or []) if o.get("text")]
        f = {"idx": len(fields), "板块": title, "字段": it.get("lab", ""), "控件": _ctrl_desc(it)}
        part = _date_part(it)
        if part:
            f["控件"] = "日期（起止时间的%s）" % part
        ctx = _record_context(title, data, rec)
        if ctx:
            recs = _module_records(data, sec_kind(title)) or []
            f["所属记录"] = ("第%d条：%s" % (rec + 1, ctx)) if len(recs) > 1 else ctx
        if opts:
            f["可选项"] = opts[:40]
        fields.append(f)
    if not fields:
        return 0
    plans = ai_filler.plan_fields(fields, resume, cfg)
    if not plans:
        return 0
    n = 0
    for i, (kind_flag, targets, _, rlab, rec) in enumerate(entries):
        plan = plans.get(i)
        if plan is None:
            plan = plans.get(str(i))
        if not isinstance(plan, dict):
            continue
        action = str(plan.get("action", "") or "").strip().lower()
        value = str(plan.get("value", "") or "").strip()
        reason = str(plan.get("reason", "") or "").strip()[:14]
        it0 = targets[0]
        lab0 = rlab or it0.get("lab", "")
        if action not in ("fill", "select", "date", "choose") or not value:
            stats.setdefault("ai", []).append((title, lab0, "skip", reason or "简历无依据"))
            print("  [AI] %s / %s → 跳过（%s）" % (title, lab0, reason or "简历无依据"))
            continue
        if kind_flag == "radio":
            opts = [x.get("opt", "") for x in targets if x.get("opt")]
            tgt = best_option(opts, value)
            if not tgt:
                stats.setdefault("ai", []).append((title, lab0, "skip", "给出的选项页面里没有"))
                print("  [AI] %s / %s → 跳过（给出的选项页面里没有）" % (title, lab0))
                continue
            for x in targets:
                if x.get("opt", "") == tgt:
                    x["ai"] = {"action": "fill", "value": tgt, "kind": "radio", "reason": reason}
            n += 1
            stats["ai"].append((title, lab0, action, tgt[:26]))
            print("  [AI] %s / %s → %s（%s）" % (title, lab0, tgt[:30], action))
            continue
        if it0.get("isDate"):
            if not re.match(r"^\d{4}", value):
                continue
            kind_ai = "date"
        else:
            kind_ai = "text"
        for it in targets:
            it["ai"] = {"action": "fill", "value": value, "kind": kind_ai, "reason": reason}
        n += 1
        stats.setdefault("ai", []).append((title, lab0, action, value[:26]))
        print("  [AI] %s / %s → %s（%s）" % (title, lab0, value[:30], action))
    return n


# ---------------------------------------------------------------- 记录对齐

MODULE_ANCHORS = {
    "教育": ["学校全称", "学校名称", "毕业院校"],
    "实习": ["公司名称", "单位名称", "企业名称"],
    "工作": ["公司名称", "单位名称", "企业名称"],
    "项目": ["项目名称", "项目/课题名称"],
    "获奖": ["竞赛/奖学金", "竞赛或奖学金", "奖项名称", "获奖名称"],
    "语言": ["语种", "语言类型"],
    "技能": ["技能/证书名称", "证书名称"],
    "证书": ["证书名称"],
    "干部": ["学生干部级别", "学生干部名称"],
    "校园": ["活动名称"],
}


def _anchor_items(items, kind):
    anchors = MODULE_ANCHORS.get(kind, [])
    picked = []
    for a in anchors:
        na = norm(a)
        if not na:
            continue
        exact = sorted([it for it in items if norm(it.get("lab", "")) == na], key=lambda x: x["y"])
        if exact:
            picked = exact
            break
        part = sorted([it for it in items if na in norm(it.get("lab", ""))], key=lambda x: x["y"])
        if part:
            cur = []
            for it in part:
                if not cur or it["y"] - cur[-1]["y"] > 60:
                    cur.append(it)
            if cur:
                picked = cur
                break
    # 有些站点（如北森 hotjob）每条记录的第一个字段是「开始时间」、公司/项目名称排在它后面：
    # 这时用「开始时间」当记录锚点，才能把同一条记录里排在名称前面的日期等字段归到正确的记录。
    starts = sorted([it for it in items if norm(it.get("lab", "")) == norm("开始时间")], key=lambda x: x["y"])
    if picked and starts and len(starts) == len(picked) and starts[0]["y"] < picked[0]["y"] - 5:
        return starts
    return picked


def _assign_records(items, kind, target):
    anchors = _anchor_items(items, kind)
    if not anchors:
        return [(it, 0) for it in items]
    ys = [a["y"] for a in anchors]
    out = []
    for it in items:
        rec = 0
        for i, y in enumerate(ys):
            if it["y"] + 2 >= y:
                rec = i
        if target and rec >= target:
            rec = target - 1
        out.append((it, rec))
    return out


def _module_records(data, kind):
    if kind == "教育":
        return data["edu"]
    if kind in ("实习", "工作"):
        return data["work"]
    if kind == "项目":
        return data["project"]
    if kind == "获奖":
        return data["awards"]
    if kind == "语言":
        return data["lang"]
    if kind in ("技能", "证书"):
        return list(data.get("certs") or [])
    if kind == "干部":
        return data.get("campus_leader") or []
    if kind == "校园":
        return data.get("campus_activity") or []
    return []


# ---------------------------------------------------------------- 分模块填写

def _clean_items(page, title, cfg):
    items, _ = _module_items(page, title)
    extra = cfg.get("永不自动填写") or []
    keep = []
    for it in items:
        if _is_sensitive_item(it, extra):
            continue
        if it.get("ro"):
            if it.get("dis") or it.get("pick") == "cascade":
                # 联动字段（如先选专业类别才启用专业、先选学校才启用学校所在地）稍后会变为可用
                it["ro"] = False
            else:
                continue
        keep.append(it)
    keep.sort(key=lambda x: (x.get("y", 0), int(x.get("sub") or 0)))
    return keep


def _fill_single(page, title, kind, items, data, resume, cfg, stats):
    pairs = [(it, 0) for it in items]
    _prepare_ai(page, title, pairs, data, resume, cfg, stats, allow_dates=True)
    done_radio_labs = set()
    for it, rec in pairs:
        if it.get("ro") or it.get("type") == "checkbox":
            continue
        if it.get("type") == "radio":
            val, prec, field = resolve(it, data, 0)
            if val and set_control(page, it, val, prec, stats):
                done_radio_labs.add(norm(it.get("lab", "")))
                print("  [ok] %s / %s [%s]" % (title, it.get("lab", ""), it.get("opt", "")))
            continue
        existing = _read(page, it)
        if existing:
            continue
        val, prec, field = resolve(it, data, 0)
        if val:
            if set_control(page, it, val, prec, stats):
                print("  [ok] %s / %s ← %s" % (title, it.get("lab", ""), str(val)[:34].replace("\n", " ")))
                continue
        if it.get("req", True):
            _queue_pending(stats, title, it, 0)
    # 未命中的单选组
    groups = {}
    for it, rec in pairs:
        if it.get("type") != "radio" or it.get("ro"):
            continue
        lab = it.get("lab", "")
        if norm(lab) in done_radio_labs:
            continue
        groups.setdefault(lab, []).append(it)
    for lab, opt_items in groups.items():
        if any(_read(page, x) for x in opt_items):
            continue
        if any(x.get("req", True) for x in opt_items):
            _queue_pending_radio(stats, title, lab, opt_items)


def _fill_record_module(page, title, kind, items, data, resume, cfg, stats, target):
    # 1) 通过模块内「+添加」补齐记录条数
    for _ in range(target + 2):
        anchors = _anchor_items(items, kind)
        if len(anchors) >= target:
            break
        before = len(anchors)
        if not _module_action(page, title, "add"):
            break
        page.wait_for_timeout(600)
        items = _clean_items(page, title, cfg)
        if len(_anchor_items(items, kind)) <= before:
            break
    anchors = _anchor_items(items, kind)
    if target and len(anchors) < target:
        print("  [i] %s：页面展开 %d/%d 条记录，先填已有条目" % (title, len(anchors), target))
        target = max(1, len(anchors))
    pairs = _assign_records(items, kind, target)
    pairs = [(it, rec) for it, rec in pairs if rec < target]
    _prepare_ai(page, title, pairs, data, resume, cfg, stats, allow_dates=False)

    pending = []
    radio_groups = {}
    for it, rec in pairs:
        if it.get("ro") or it.get("type") == "checkbox":
            continue
        if it.get("type") == "radio":
            val, prec, field = resolve(it, data, rec)
            if val:
                set_control(page, it, val, prec, stats)
            else:
                radio_groups.setdefault(it.get("lab", ""), []).append(it)
            continue
        existing = _read(page, it)
        if existing:
            continue
        val, prec, field = resolve(it, data, rec)
        if val:
            if set_control(page, it, val, prec, stats):
                continue
        if it.get("req", True):
            pending.append((it, rec))
    for rec in range(target):
        got_labs = []
        for it, r in pairs:
            if r == rec and it.get("type") != "radio" and it.get("lab") and _read(page, it):
                got_labs.append(it.get("lab", ""))
        print("  [ok] %s 第 %d/%d 条：%s" % (title, rec + 1, target,
                                          "、".join(list(dict.fromkeys(got_labs)))[:70] or "（未填到内容）"))
    for it, rec in pending:
        _queue_pending(stats, title, it, rec)
    for lab, opt_items in radio_groups.items():
        if any(_read(page, x) for x in opt_items):
            continue
        if any(x.get("req", True) for x in opt_items):
            _queue_pending_radio(stats, title, lab, opt_items)


def _second_pass(page, title, kind, data, cfg, stats):
    """补填动态字段：选择语种/专业类别等之后页面新出现的必填项"""
    for _ in range(2):
        items = _clean_items(page, title, cfg)
        if kind in ("教育", "实习", "工作", "项目", "获奖", "语言", "干部", "校园"):
            recs = _module_records(data, kind) or []
            target = max(1, len(recs))
            pairs = _assign_records(items, kind, target)
        else:
            pairs = [(it, 0) for it in items]
        changed = 0
        for it, rec in pairs:
            if it.get("ro") or it.get("type") in ("checkbox", "radio"):
                continue
            if _read(page, it):
                continue
            val, prec, field = resolve(it, data, rec)
            if val and set_control(page, it, val, prec, stats):
                print("  [ok] %s / %s（动态字段）← %s" % (title, it.get("lab", ""), str(val)[:30]))
                changed += 1
        if not changed:
            break


def _fill_module(page, title, kind, data, resume, cfg, stats):
    items = _clean_items(page, title, cfg)
    if not items:
        print("  [!] %s：未扫描到可填控件" % title)
        return
    if kind in ("个人", "意向", "自评", "技能", "证书"):
        recs = _module_records(data, kind)
        if kind in ("技能", "证书"):
            target = len(recs) if recs else 1
            if _anchor_items(items, kind) and target > 0:
                _fill_record_module(page, title, kind, items, data, resume, cfg, stats, target)
            else:
                _fill_single(page, title, kind, items, data, resume, cfg, stats)
        else:
            _fill_single(page, title, kind, items, data, resume, cfg, stats)
    elif kind in ("教育", "实习", "工作", "项目", "获奖", "语言", "干部", "校园"):
        recs = _module_records(data, kind)
        if not recs:
            print("  [i] %s：resume.json 没有对应经历，跳过" % title)
            return
        _fill_record_module(page, title, kind, items, data, resume, cfg, stats, len(recs))
    else:
        _fill_single(page, title, kind, items, data, resume, cfg, stats)


def _run_module_flow(page, mods, data, resume, cfg, stats):
    for m in mods:
        title = m["title"]
        kind = sec_kind(title)
        if "是否有" in title and ("亲属" in title or "亲友" in title):
            info = {norm(x["title"]): x for x in _modules(page)}.get(norm(title))
            if info:
                no = next((r for r in info.get("radios", []) if r["t"] == "没有"), None)
                if no and not no.get("checked"):
                    _module_action(page, title, "no")
                    page.wait_for_timeout(500)
                    print("  [ok] %s ← 没有" % title)
            _save_module(page, title, stats)
            continue
        if kind in ("忽略", "附件", "") or title == "简历附件":
            print("  [skip] %s（脚本不处理的模块）" % title)
            continue
        if not _open_module(page, title):
            print("  [!] %s：无法进入编辑状态，跳过" % title)
            continue
        page.wait_for_timeout(450)
        print("  >> 正在处理模块：%s" % title)
        if title == "基础信息":
            print("  [i] 个人照片需在浏览器里手动上传；未上传时保存会被「个人照片不能为空」拦截，其余已填内容会保留。")
        _fill_module(page, title, kind, data, resume, cfg, stats)
        _second_pass(page, title, kind, data, cfg, stats)
        _save_module(page, title, stats)


# ---------------------------------------------------------------- 结尾人工确认

def _ask_fill_one(page, title, cand, p, rec_txt, stats):
    """黑窗口交互填写一个控件；返回 'ok' | 'skip' | 'quit' | 'skipmod'"""
    while True:
        desc = _ctrl_desc(cand)
        part = _date_part(cand)
        if part:
            desc = "日期(年月·%s，如 2024.09)" % part
        q = "  %s / %s%s（%s）\n    >> " % (title, rec_txt, _pending_label(p), desc)
        try:
            ans = input(q).strip()
        except EOFError:
            return "quit"
        if ans == "":
            return "skip"
        low = ans.lower()
        if low == "q":
            return "quit"
        if low == "a":
            return "skipmod"
        if ans == "?":
            opts = cand.get("opts") or []
            if not opts and (cand.get("pick") in ("el-select", "el-cascader", "ant-select", "ant-cascade") or cand.get("tag") == "select"):
                opts = _harvest_options(page, cand)
                cand["opts"] = opts
            if opts:
                for i2, o in enumerate(opts[:50], 1):
                    print("      %d) %s" % (i2, o))
            else:
                print("      （该控件没有可选项，直接输入文字即可）")
            continue
        val = ans
        opts = cand.get("opts") or []
        if opts:
            if ans.isdigit() and 1 <= int(ans) <= len(opts):
                val = opts[int(ans) - 1]
            else:
                t = best_option(opts, ans)
                if t:
                    val = t
        prec = ""
        if cand.get("isDate"):
            dt = str(cand.get("dateType", ""))
            prec = "day" if ("date" in dt and "month" not in dt) else "month"
        cand["ai"] = {"action": "fill", "value": val,
                      "kind": "date" if cand.get("isDate") else "text", "reason": "人工"}
        if set_control(page, cand, val, prec, stats):
            print("    [ok] 已填入：%s" % val[:40])
            return "ok"
        opts = cand.get("opts") or []
        if not opts and (cand.get("pick") in ("el-select", "el-cascader", "ant-select", "ant-cascade") or cand.get("tag") == "select"):
            opts = _harvest_options(page, cand)
            cand["opts"] = opts
        if opts:
            print("    [!] 没匹配上，可选项如下（可输入序号或原文再试）：")
            for i2, o in enumerate(opts[:50], 1):
                print("      %d) %s" % (i2, o))
        else:
            print("    [!] 填入失败（%s），可换个写法再试" % _ctrl_desc(cand))


def _human_check(page, stats, data, resume, cfg):
    pending = {k: v for k, v in (stats.get("pending") or {}).items() if v}
    if not pending:
        return
    print("\n" + "-" * 56)
    print("【人工确认环节】以下字段脚本和 AI 都没能确定，交给你决定：")
    total = 0
    for title, lst in pending.items():
        total += len(lst)
        names = []
        for x in lst[:10]:
            tag = _pending_label(x)
            if x.get("type") == "radio":
                tag += "(单选:" + "/".join(x.get("opts", [])[:4]) + ")"
            elif x.get("rec"):
                tag += "(第%d条)" % (x["rec"] + 1)
            names.append(tag)
        print("  · %s：%d 项 —— %s%s" % (title, len(lst), "、".join(names), " 等" if len(lst) > 10 else ""))
    print("操作说明：直接回车=跳过；输入内容=填入；?=查看可选项；a=跳过本模块剩余；q=结束人工环节")
    print("日期类请输入 2024.09 或 2024-09（出生/获奖精确到日则 2005-05-13）；起止时间分「开始」「结束」两次输入。")
    print("提示：照片/附件等文件上传需你在浏览器里手动上传，脚本不会碰文件上传。")
    print("-" * 56)
    quit_all = False
    for title, lst in pending.items():
        if quit_all:
            break
        if not _open_module(page, title):
            print("  [!] 无法重新进入「%s」编辑状态，跳过该模块人工项" % title)
            continue
        page.wait_for_timeout(550)
        items = _clean_items(page, title, cfg)
        kind = sec_kind(title)
        recs = _module_records(data, kind)
        multi = kind in ("教育", "实习", "工作", "项目", "获奖", "语言", "干部", "校园") and len(recs) > 1
        if multi:
            pairs = _assign_records(items, kind, len(recs))
            item_rec = {it["idx"]: rec for it, rec in pairs}
        else:
            item_rec = {it["idx"]: 0 for it in items}
        print("\n>> 模块：%s" % title)
        skip_module = False
        changed = False
        for p in lst:
            if quit_all or skip_module:
                break
            if p.get("type") == "radio":
                group = [it for it in items if it.get("type") == "radio"
                         and norm(it.get("lab", "")) == norm(p.get("lab", ""))]
                if any(_read(page, it) for it in group):
                    continue
                ans = input("  %s / %s（单选：%s）\n    >> " % (title, p.get("lab", ""), " / ".join(p.get("opts", [])))).strip()
                if not ans:
                    continue
                if ans.lower() == "q":
                    quit_all = True
                    break
                if ans.lower() == "a":
                    skip_module = True
                    break
                hit = False
                for it in group:
                    opt = it.get("opt", "")
                    if opt and best_option([opt], ans):
                        it["ai"] = {"action": "fill", "value": opt, "kind": "radio", "reason": "人工"}
                        if set_control(page, it, opt, "", stats):
                            print("    [ok] 已选择：%s" % opt)
                            hit = True
                            changed = True
                            break
                if not hit:
                    print("    [!] 没匹配到该选项（可选：%s）" % " / ".join(p.get("opts", [])))
                continue
            cand = None
            for it in items:
                if norm(it.get("lab", "")) != norm(p.get("lab", "")):
                    continue
                if int(it.get("sub") or 0) != int(p.get("sub") or 0):
                    continue
                if item_rec.get(it["idx"], 0) != int(p.get("rec") or 0):
                    continue
                cand = it
                break
            if cand is None:
                for it in items:
                    if norm(it.get("lab", "")) == norm(p.get("lab", "")) and int(it.get("sub") or 0) == int(p.get("sub") or 0):
                        cand = it
                        break
            if cand is None:
                print("  [!] %s / %s：页面上找不到该控件，跳过" % (title, p.get("lab", "")))
                continue
            if cand.get("ro"):
                print("  [!] %s / %s：控件只读/禁用，跳过" % (title, p.get("lab", "")))
                continue
            rec_txt = ("第%d条 " % (int(p.get("rec") or 0) + 1)) if multi else ""
            r = _ask_fill_one(page, title, cand, p, rec_txt, stats)
            if r == "ok":
                changed = True
            elif r == "quit":
                quit_all = True
            elif r == "skipmod":
                skip_module = True
        if not quit_all and changed:
            _save_module(page, title, stats)
    print("\n【人工确认环节结束】请继续在浏览器里核对，提交需你本人自己点击。")


# ---------------------------------------------------------------- 旧通用流程（非分模块页面）

def _scan(page):
    return page.evaluate(SCAN_JS)


REC_ANCHORS = {
    "教育": ["学校名称", "毕业院校", "就读学校", "开始时间"],
    "实习": ["单位名称", "公司名称", "开始时间"],
    "工作": ["单位名称", "公司名称", "开始时间"],
    "项目": ["项目名称", "开始时间"],
    "获奖": ["奖项名称", "获奖名称", "开始时间", "获奖时间"],
    "语言": ["语言类型", "语种"],
    "校园": ["组织名称", "学校名称", "开始时间"],
}


def _sec_items(items, kind):
    return [it for it in items if sec_kind(it.get("sec", "")) == kind]


def _count_records(items, kind):
    sec_items = sorted(_sec_items(items, kind), key=lambda x: x["y"])
    if not sec_items:
        return 0
    starts = [it for it in sec_items if "开始时间" in it.get("lab", "")]
    if starts:
        return len(starts)
    for a in REC_ANCHORS.get(kind, ["开始时间"]):
        hits = [it for it in sec_items if norm(a) in norm(it.get("lab", ""))]
        if hits:
            return len(hits)
    dates = [it for it in sec_items if it.get("isDate")]
    if dates:
        return max(1, len(dates) // 2)
    return 1


def _click_add(page, scan, kind):
    for a in scan.get("adds", []):
        if sec_kind(a.get("sec", "")) == kind or (kind in a.get("txt", "") and "添加" in a.get("txt", "")):
            try:
                marked = page.evaluate("""([y, txt]) => {
                  document.querySelectorAll('[data-__u_addcur]').forEach(e => e.removeAttribute('data-__u_addcur'));
                  const key = (txt || '').slice(0, 8);
                  let best = null;
                  for (const e of document.querySelectorAll('[data-__u_add="1"]')) {
                    const r = e.getBoundingClientRect();
                    const t = (e.innerText || '').trim();
                    if (Math.abs((r.top + scrollY) - y) > 70) continue;
                    if (key && t.indexOf(key) < 0 && t.indexOf('添加') < 0) continue;
                    best = e; break;
                  }
                  if (!best) return false;
                  // 真正的点击事件绑在内层按钮上（外层容器点了可能没反应，如飞书招聘的添加按钮）
                  const inner = best.closest('.formOperate-addBtn,.add-more-btn,.add-more,.addMore') ||
                    best.querySelector('.formOperate-addBtn,.add-more-btn,.add-more,.addMore-add,.add-btn') || best;
                  inner.setAttribute('data-__u_addcur', '1');
                  return true;
                }""", [a["y"], a.get("txt", "")])
                if marked:
                    loc = page.locator('[data-__u_addcur="1"]').first
                    try:
                        loc.scroll_into_view_if_needed(timeout=800)
                    except Exception:
                        pass
                    _center(page, loc)
                    loc.click(timeout=2500)
                    page.wait_for_timeout(550)
                    try:
                        page.evaluate("document.querySelectorAll('[data-__u_addcur]').forEach(e=>e.removeAttribute('data-__u_addcur'))")
                    except Exception:
                        pass
                    return True
            except Exception:
                pass
    return False


def _clear_excess(page, scan, kind, keep):
    items = sorted(_sec_items(scan["items"], kind), key=lambda x: x["y"])
    starts = [it for it in items if "开始时间" in it.get("lab", "")]
    if starts and len(starts) > keep:
        cut_y = starts[keep]["y"]
        for it in items:
            if it["y"] < cut_y or it.get("ro") or it.get("type") in ("radio", "checkbox"):
                continue
            try:
                _loc(page, it).fill("", timeout=1000)
            except Exception:
                pass
        for d in scan.get("dels", []):
            if sec_kind(d.get("sec", "")) == kind and d["y"] >= cut_y - 60:
                try:
                    page.evaluate("""(y) => {
                      for (const e of document.querySelectorAll('[data-__u_del="1"]')) {
                        const r = e.getBoundingClientRect();
                        if (Math.abs((r.top + scrollY) - y) < 40) { e.click(); return true; }
                      }
                      return false;
                    }""", d["y"])
                    page.wait_for_timeout(300)
                    return True
                except Exception:
                    pass
    return False


def _legacy_assign(items, kind, target):
    anchors = _anchor_items(items, kind)
    if anchors:
        return _assign_records(items, kind, target)
    starts = sorted([it for it in items if ("开始时间" in it.get("lab", "") or "起始时间" in it.get("lab", ""))],
                    key=lambda x: x["y"])
    if not starts:
        return [(it, 0) for it in items]
    out = []
    for it in items:
        rec = 0
        for i, s in enumerate(starts):
            if it["y"] + 2 >= s["y"] - 60:
                rec = i
        if target and rec >= target:
            rec = target - 1
        out.append((it, rec))
    return out


REC_IDENT_LABELS = {
    "教育": ["学校名称", "学校全称", "毕业院校", "就读学校", "学校"],
    "实习": ["公司名称", "单位名称", "企业名称", "公司"],
    "工作": ["公司名称", "单位名称", "企业名称", "公司"],
    "项目": ["项目名称", "项目/课题名称"],
    "获奖": ["奖项名称", "获奖名称", "竞赛/奖学金名称", "荣誉名称"],
    "语言": ["语言", "语种", "语言类型"],
    "校园": ["组织名称", "活动名称", "社团名称"],
    "干部": ["学生干部名称", "组织名称", "活动名称"],
}
REC_IDENT_FIELDS = {
    "教育": ["学校"], "实习": ["公司"], "工作": ["公司"], "项目": ["名称"],
    "获奖": ["名称", "全称"], "语言": ["语言"], "校园": ["组织"], "干部": ["组织"],
}


def _read_ui_record_idents(page, kind, pairs, n_ui):
    labels = [norm(x) for x in (REC_IDENT_LABELS.get(kind) or [])]
    ids = [""] * max(1, n_ui)
    if not labels:
        return ids
    for it, ui in pairs:
        if ui < 0 or ui >= len(ids) or ids[ui]:
            continue
        lab = norm(it.get("lab", ""))
        if not lab:
            continue
        if any(l == lab or (len(l) >= 2 and l in lab) for l in labels):
            try:
                v = norm(_read(page, it))
            except Exception:
                v = ""
            if v:
                ids[ui] = v
    return ids


def _resume_record_idents(kind, records):
    fields = REC_IDENT_FIELDS.get(kind) or []
    out = []
    for r in records or []:
        v = ""
        for f in fields:
            if str((r or {}).get(f, "") or "").strip():
                v = str(r.get(f))
                break
        out.append(norm(v))
    return out


def _match_ident(uid, data_ids, used):
    if not uid:
        return None
    for i, did in enumerate(data_ids):
        if i in used or not did:
            continue
        if uid == did or uid in did or did in uid:
            return i
    return None


def _existing_extra_records(page, kind, items, records):
    """页面上已有、但简历里找不到对应的非空记录有几条（这些不能覆盖，要另加位置）"""
    if not items or not records or kind not in REC_IDENT_LABELS:
        return 0
    pairs0 = _assign_records(items, kind, 0)
    n_ui = (max(ui for _, ui in pairs0) + 1) if pairs0 else 0
    if n_ui <= 0:
        return 0
    ids = _read_ui_record_idents(page, kind, pairs0, n_ui)
    data_ids = _resume_record_idents(kind, records)
    used = set()
    extra = 0
    for uid in ids:
        if not uid:
            continue
        hit = _match_ident(uid, data_ids, used)
        if hit is None:
            extra += 1
        else:
            used.add(hit)
    return extra


def _map_records_to_data(page, kind, pairs, records):
    """按公司名/学校名等把页面上的已有记录和简历条目对上号。
    例如页面已有「白鹭传媒」，简历顺序是 [青禾科技, 白鹭传媒]：白鹭那条保持不动，
    新增的空记录填剩下的青禾科技，而不是把第二条白鹭再填一遍。"""
    if not pairs or not records or kind not in REC_IDENT_LABELS:
        return pairs
    n_ui = max(ui for _, ui in pairs) + 1
    ids = _read_ui_record_idents(page, kind, pairs, n_ui)
    if not any(ids):
        return pairs
    data_ids = _resume_record_idents(kind, records)
    used = set()
    mapping = {}
    for ui, uid in enumerate(ids):
        if uid:
            hit = _match_ident(uid, data_ids, used)
            if hit is None:
                mapping[ui] = -1
            else:
                mapping[ui] = hit
                used.add(hit)
    remaining = [i for i in range(len(records)) if i not in used]
    for ui, uid in enumerate(ids):
        if not uid:
            mapping[ui] = remaining.pop(0) if remaining else -1
    out = []
    for it, ui in pairs:
        mr = mapping.get(ui, -1)
        if mr < 0:
            continue
        out.append((it, mr))
    return out


def _legacy_simple_section(page, kind, items, data, stats):
    sel = [x for x in items if sec_kind(x.get("sec", "")) == kind]
    sel.sort(key=lambda x: (x.get("y", 0), int(x.get("sub") or 0)))
    done_radio = set()
    for it in sel:
        if it.get("ro") or it.get("type") == "checkbox":
            continue
        if it.get("type") == "radio":
            val, prec, field = resolve(it, data, 0)
            if val and set_control(page, it, val, prec, stats):
                done_radio.add(norm(it.get("lab", "")))
            continue
        if _read(page, it):
            continue
        val, prec, field = resolve(it, data, 0)
        if val:
            if set_control(page, it, val, prec, stats):
                print("  [ok] %s/%s ← %s" % (kind or "页面", it.get("lab", ""), str(val)[:30].replace("\n", " ")))
                continue
        if it.get("req", True):
            _queue_pending(stats, "当前页面", it, 0)
    groups = {}
    for it in sel:
        if it.get("type") != "radio" or it.get("ro") or norm(it.get("lab", "")) in done_radio:
            continue
        groups.setdefault(it.get("lab", ""), []).append(it)
    for lab, opt_items in groups.items():
        if any(_read(page, x) for x in opt_items):
            continue
        _queue_pending_radio(stats, "当前页面", lab, opt_items)


def _legacy_records(page, kind, records, data, resume, cfg, stats):
    if not records:
        return
    scan0 = _scan(page)
    extra = _existing_extra_records(page, kind, scan0.get("items", []), records)
    target = len(records) + extra
    for _ in range(target + 3):
        scan = _scan(page)
        n = _count_records(scan["items"], kind)
        if n < target:
            if not _click_add(page, scan, kind):
                print("  [!] %s：未找到「添加」按钮，当前 %d/%d 条" % (kind, n, target))
                break
            page.wait_for_timeout(450)
            continue
        if n > target:
            _clear_excess(page, scan, kind, target)
            page.wait_for_timeout(300)
            continue
        break
    scan = _scan(page)
    items = sorted([it for it in scan["items"] if sec_kind(it.get("sec", "")) == kind],
                   key=lambda x: (x.get("y", 0), int(x.get("sub") or 0)))
    pairs = _legacy_assign(items, kind, target)
    pairs = _map_records_to_data(page, kind, pairs, records)
    _prepare_ai(page, "当前页面", pairs, data, resume, cfg, stats, allow_dates=False)
    pending = []
    ok_n = 0
    fail_labs = []
    for it, rec in pairs:
        if it.get("ro") or it.get("type") == "checkbox":
            continue
        if it.get("type") == "radio":
            val, prec, field = resolve(it, data, rec)
            if val and set_control(page, it, val, prec, stats):
                ok_n += 1
            continue
        if _read(page, it):
            ok_n += 1
            continue
        val, prec, field = resolve(it, data, rec)
        if val:
            if set_control(page, it, val, prec, stats):
                ok_n += 1
                continue
            fail_labs.append(it.get("lab", ""))
        if it.get("req", True):
            pending.append((it, rec))
    print("  [ok] %s：%d 条记录，共写入 %d 项%s" % (
        kind, target, ok_n,
        ("；未写上的字段：" + "、".join(dict.fromkeys([x for x in fail_labs if x]))[:80]) if fail_labs else ""))
    for it, rec in pending:
        _queue_pending(stats, "当前页面", it, rec)


def _human_check_flat(page, data, resume, cfg, stats):
    all_pending = (stats.get("pending") or {}).get("当前页面") or []
    pending = [p for p in all_pending if not p.get("asked")]
    if not pending:
        return
    scan = _scan(page)
    items = scan["items"]
    print("\n" + "-" * 56)
    print("【人工确认环节】以下字段脚本和 AI 都没能确定（多为简历里没有的信息）：")
    for p in pending[:30]:
        lab = p.get("lab", "") or "(未命名字段)"
        if p.get("type") == "radio":
            lab += "（单选：%s）" % " / ".join(p.get("opts", [])[:6])
        sec = p.get("sec", "")
        print("  · %s%s" % (lab, ("（%s）" % sec) if sec else ""))
    print("操作说明：直接回车=跳过；输入内容=填入；单选输入选项原文；?=查看可选项；q=结束人工环节")
    print("日期类请输入 2024.09 或 2024-09；带红色 * 的必填项建议都填上，最后会自动帮你点一次「保存」。")
    quit_all = False
    for p in pending:
        if quit_all:
            break
        p["asked"] = True
        if p.get("type") == "radio":
            group = [it for it in items if it.get("type") == "radio"
                     and norm(it.get("lab", "")) == norm(p.get("lab", ""))
                     and (not p.get("sec") or norm(it.get("sec", "")) == norm(p.get("sec", "")))]
            if not group:
                print("  [!] %s：页面上找不到这个单选组，跳过" % p.get("lab", ""))
                continue
            if any(_read(page, it) for it in group):
                continue
            try:
                ans = input("  当前页面 / %s（单选：%s）\n    >> " % (p.get("lab", ""), " / ".join(p.get("opts", [])[:8]))).strip()
            except EOFError:
                quit_all = True
                break
            if not ans:
                continue
            if ans.lower() == "q":
                quit_all = True
                break
            hit = False
            for it in group:
                opt = it.get("opt", "")
                if opt and best_option([opt], ans):
                    it["ai"] = {"action": "fill", "value": opt, "kind": "radio", "reason": "人工"}
                    if set_control(page, it, opt, "", stats):
                        print("    [ok] 已选择：%s" % opt)
                        hit = True
                        break
            if not hit:
                print("    [!] 没匹配到该选项（可选：%s）" % " / ".join(p.get("opts", [])[:8]))
            continue
        cand = None
        for it in items:
            if norm(it.get("lab", "")) != norm(p.get("lab", "")):
                continue
            if int(it.get("sub") or 0) != int(p.get("sub") or 0):
                continue
            if p.get("sec") and norm(it.get("sec", "")) != norm(p.get("sec", "")):
                continue
            cand = it
            break
        if cand is None:
            for it in items:
                if norm(it.get("lab", "")) == norm(p.get("lab", "")) and int(it.get("sub") or 0) == int(p.get("sub") or 0):
                    cand = it
                    break
        if cand is None:
            print("  [!] %s：页面上找不到这个控件（可能在折叠/弹窗里），跳过" % p.get("lab", ""))
            continue
        if cand.get("ro"):
            print("  [!] %s：控件只读/禁用，跳过" % p.get("lab", ""))
            continue
        r = _ask_fill_one(page, "当前页面", cand, p, "", stats)
        if r == "quit":
            quit_all = True
    if quit_all:
        stats["hc_quit"] = True


def _collect_new_required(page, stats):
    """人工选择/填写后页面可能新冒出必填项（例如「接受海外派遣=是」后出现「期望派遣区域」），
    重新扫描把还没问过的必填空字段补进人工确认队列。返回新增数量。"""
    try:
        scan = _scan(page)
    except Exception:
        return 0
    lst = stats.setdefault("pending", {}).setdefault("当前页面", [])
    known = {(norm(p.get("lab", "")), p.get("sec", ""), p.get("type", "")) for p in lst}
    added = 0
    radio_groups = {}
    for it in scan.get("items", []):
        if it.get("ro") or it.get("type") == "checkbox" or it.get("pick") == "upload":
            continue
        sec = it.get("sec", "")
        if sec_kind(sec) in ("忽略", "附件"):
            continue
        if it.get("type") == "radio":
            if not it.get("req"):
                continue
            radio_groups.setdefault((it.get("lab", ""), sec), []).append(it)
            continue
        if not it.get("req"):
            continue
        if _read(page, it):
            continue
        key = (norm(it.get("lab", "")), sec, it.get("type", ""))
        if key in known:
            continue
        _queue_pending(stats, "当前页面", it, 0)
        known.add(key)
        added += 1
    for (lab, sec), group in radio_groups.items():
        if any(_read(page, it) for it in group):
            continue
        if (norm(lab), sec, "radio") in known:
            continue
        if not any(p.get("type") == "radio" and norm(p.get("lab", "")) == norm(lab) for p in lst):
            _queue_pending_radio(stats, "当前页面", lab, group)
            added += 1
    return added


def _fill_custom_radios(page, data, stats):
    want = str(data["profile"].get("性别", "")).strip()
    if not want:
        return
    try:
        ok = page.evaluate("""([w]) => {
          document.querySelectorAll('[data-__u_radio]').forEach(e => e.removeAttribute('data-__u_radio'));
          const groups = Array.from(document.querySelectorAll('[class*="radio-group"],[role="radiogroup"]'));
          for (const g of groups) {
            const items = Array.from(g.querySelectorAll('[class*="radioItem"],[role="radio"],[class*="radio__wrapper"]'))
              .filter(e => e.getBoundingClientRect().width > 0);
            for (const it of items) {
              if ((it.innerText || '').trim() === w) { it.setAttribute('data-__u_radio', '1'); return true; }
            }
          }
          return false;
        }""", [want])
        if ok:
            page.locator('[data-__u_radio="1"]').first.click(timeout=1500)
            page.evaluate("document.querySelectorAll('[data-__u_radio]').forEach(e=>e.removeAttribute('data-__u_radio'))")
            stats["filled"] += 1
            print("  [ok] 自定义单选/性别 ← %s" % want)
    except Exception:
        pass


def _click_save(page, stats):
    """只点保存/保存草稿/暂存，绝不点提交/投递"""
    try:
        clicked = page.evaluate(r"""() => {
          const bad = /提交|投递|发送|申请|确认投递|submit/;
          for (const b of document.querySelectorAll('button,a,[role="button"]')) {
            const t = (b.innerText || '').trim();
            const r = b.getBoundingClientRect();
            if (r.width <= 0 || r.height <= 0) continue;
            if (bad.test(t)) continue;
            if (t === '保存' || t === '保存草稿' || t === '暂存' || t === '保存简历') {
              b.click(); return t;
            }
          }
          return '';
        }""")
        if clicked:
            page.wait_for_timeout(1800)
            miss = page.evaluate(r"""() => {
              const out = [];
              const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden'; };
              for (const e of document.querySelectorAll('.ant-form-explain,.ant-form-item-explain,.ant-form-item-explain-error,[class*="error-tip"],[class*="form-item-error"],[class*="field-error"],[class*="validate-error"]')) {
                if (!vis(e)) continue;
                const t = (e.innerText || '').trim().replace(/\s+/g, ' ');
                if (t) out.push(t.slice(0, 40));
              }
              document.querySelectorAll('[class*="form-item"],[class*="required"]').forEach(e => {
                const t = (e.innerText || '').trim().replace(/\s+/g, ' ');
                if (t.length < 80 && /必填/.test(t) && /上传文件|请选择|请输入/.test(t)) out.push(t);
              });
              return Array.from(new Set(out)).slice(0, 12);
            }""")
            # 顺带读一下页面弹出的提示（如「保存成功」「请勾选隐私政策」等）
            toasts = page.evaluate(r"""() => {
              const out = [];
              for (const e of document.querySelectorAll('.ant-message-notice,.ant-message,.ant-notification-notice,.el-message,[class*="toast"]')) {
                const r = e.getBoundingClientRect();
                if (r.width <= 0 || r.height <= 0) continue;
                const t = (e.innerText || '').trim().replace(/\s+/g, ' ');
                if (t) out.push(t.slice(0, 50));
              }
              return Array.from(new Set(out)).slice(-3);
            }""") or []
            for t in toasts:
                print("  [页面提示] %s" % t)
            if toasts and not miss:
                bad_toast = [t for t in toasts if re.search(r"失败|错误|异常|必填|请(选择|填写|勾选|阅读|同意)", t)]
                if bad_toast:
                    miss = bad_toast
            if miss:
                stats["blocked"] = miss
                print("  [!] 已点击「%s」，但网站提示还有必填项未补齐：" % clicked)
                for m in miss:
                    print("        - %s" % m)
                print("      请在浏览器里补全上面这些项（证件照/附件等文件需手动上传；若底部有隐私协议勾选框需手动勾选），再点一次「保存」。")
            else:
                stats["saved"] = True
                print("  [ok] 已点击「%s」保存草稿（不会点提交/投递）" % clicked)
    except Exception:
        pass


def _final_summary(stats):
    print("  [通用自适应引擎] 完成：填充 %d 处；AI 判定 %d 项" % (stats.get("filled", 0), len(stats.get("ai") or [])))
    if stats.get("ai"):
        for mod, lab, act, val in stats["ai"][:30]:
            if act == "skip":
                print("      AI 跳过：%s / %s（%s）" % (mod, lab, val))
            else:
                print("      AI 填写：%s / %s = %s" % (mod, lab, val))
    issues = stats.get("issues") or []
    if issues:
        print("  [注意] 以下模块保存时仍有未通过校验的必填项：")
        for title, msgs in issues:
            print("      - %s：%s" % (title, "；".join(str(m)[:30] for m in msgs[:3])))
        print("      这些模块还停在编辑状态，你补全后点对应模块的「保存」即可。")
    if stats.get("blocked"):
        print("  [注意] 整页保存时网站还提示以下必填项未通过：%s" % "；".join(str(x)[:20] for x in stats["blocked"][:8]))
        print("      请按提示补全后，手动再点一次页面上的「保存」（数据还在当前页面，别关闭窗口）。")


def run(page, resume, cfg):
    stats = {"filled": 0, "added": 0, "removed": 0, "saved": False,
             "ai": [], "issues": [], "pending": {}}
    data = build_data(resume, cfg)
    _dismiss_overlays(page)
    print("  [通用自适应引擎] 正在扫描页面结构……")
    mods = _modules(page)
    module_like = bool(mods) and sum(1 for m in mods if m.get("hasEdit") or m.get("radios") or m.get("hasSave")) >= 2
    if module_like:
        show = [m["title"] for m in mods if sec_kind(m["title"]) not in ("忽略", "附件", "") or "是否有" in m["title"]]
        print("  [通用自适应引擎] 识别到分模块编辑型页面，共 %d 个模块：%s" % (len(mods), "、".join(show)))
        _run_module_flow(page, mods, data, resume, cfg, stats)
        _human_check(page, stats, data, resume, cfg)
        _final_summary(stats)
        return stats

    # ---------- 整页扫描流程（非分模块页面） ----------
    scan = _scan(page)
    kinds = sorted({sec_kind(h["txt"]) for h in scan["headings"] if sec_kind(h["txt"])})
    print("  [通用自适应引擎] 识别到板块：%s" % ("、".join(k for k in kinds if k) or "未识别标题"))
    items = scan["items"]
    extra = cfg.get("永不自动填写") or []
    for it in items:
        if _is_sensitive_item(it, extra):
            it["ro"] = True
    _prepare_ai(page, "当前页面", [(it, 0) for it in items], data, resume, cfg, stats, allow_dates=True)
    for kind in ["个人", "意向", "自评", "技能", "证书", "语言"]:
        if kind in kinds or (kind == "个人" and not kinds):
            _legacy_simple_section(page, kind, items, data, stats)
    if "实习" in kinds:
        _legacy_records(page, "实习", data["work"], data, resume, cfg, stats)
    elif "工作" in kinds:
        _legacy_records(page, "工作", data["work"], data, resume, cfg, stats)
    if "教育" in kinds:
        _legacy_records(page, "教育", data["edu"], data, resume, cfg, stats)
    if "项目" in kinds:
        _legacy_records(page, "项目", data["project"], data, resume, cfg, stats)
    if "获奖" in kinds:
        aw_items = [it for it in items if sec_kind(it.get("sec", "")) == "获奖"]
        if not aw_items:
            # 初始为空（只有「添加」按钮）时先加一条看看结构：有的站点（如 TCL）不是一条条记录，
            # 而是「校内奖学金 / 校外奖学金 / 其他奖励」三个大文本框，只需加一组、不能按奖项数反复加
            scan2 = _scan(page)
            if _click_add(page, scan2, "获奖"):
                page.wait_for_timeout(700)
                scan2 = _scan(page)
                items = scan2["items"]
                aw_items = [it for it in items if sec_kind(it.get("sec", "")) == "获奖"]
        summary_block = bool(aw_items) and not any(
            it.get("isDate") or "名称" in str(it.get("lab", "")) or "时间" in str(it.get("lab", ""))
            for it in aw_items)
        if summary_block:
            _legacy_simple_section(page, "获奖", items, data, stats)
        else:
            _legacy_records(page, "获奖", data["awards"], data, resume, cfg, stats)
    if "校园" in kinds:
        _legacy_records(page, "校园", data["campus"], data, resume, cfg, stats)
    if "干部" in kinds:
        _legacy_records(page, "干部", data.get("campus_leader") or [], data, resume, cfg, stats)
    if not kinds:
        _legacy_simple_section(page, "", items, data, stats)
    _fill_custom_radios(page, data, stats)
    _human_check_flat(page, data, resume, cfg, stats)
    for _round in range(2):
        if stats.get("hc_quit"):
            break
        if _collect_new_required(page, stats):
            print("\n  [提示] 刚才的选择让页面出现了新的必填项，继续交给你确认……")
            _human_check_flat(page, data, resume, cfg, stats)
        else:
            break
    _click_save(page, stats)
    _final_summary(stats)
    return stats
