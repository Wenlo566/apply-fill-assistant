# -*- coding: utf-8 -*-
"""一次性诊断：读取 Moka 真实页面的控件结构，写入 诊断结果.txt。
只读取，不填写、不保存、不提交。"""
import json
import os
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_RUNTIME_BROWSERS = os.path.join(BASE_DIR, "运行时", "ms-playwright")
if os.path.isdir(_RUNTIME_BROWSERS) and not os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = _RUNTIME_BROWSERS

from playwright.sync_api import sync_playwright

USER_DATA = os.path.join(BASE_DIR, "浏览器数据")
OUT = os.path.join(BASE_DIR, "诊断结果.txt")

DIAG_JS = r"""
() => {
  const out = { url: location.href, title: document.title, sections: [], controls: [], addButtons: [], saveButtons: [] };

  // 1) 所有可交互控件：原生 + 自定义下拉（div/span 长得像下拉的）
  const sels = 'input,textarea,select,[contenteditable="true"],[role="combobox"],[role="listbox"],[class*="select"],[class*="picker"],[class*="dropdown"]';
  const els = Array.from(document.querySelectorAll(sels));
  let n = 0;
  for (const el of els) {
    const st = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    if (st.display === 'none' || st.visibility === 'hidden' || r.width === 0 || r.height === 0) continue;
    if (n++ > 160) break;
    const tag = el.tagName.toLowerCase();
    const type = (el.type || '').toLowerCase();
    // 标签文字：向上找同组短文本
    const labels = [];
    const push = (t) => { if (t && t.trim() && t.length <= 24) labels.push(t.trim()); };
    let box = el.parentElement;
    for (let lv = 0; box && lv < 3; lv++) {
      for (const c of box.children) {
        if (c === el || c.contains(el)) continue;
        if (c.querySelector('input,textarea,select,[contenteditable="true"]')) continue;
        const t = (c.innerText || '').trim();
        if (t && t.length <= 24 && t.indexOf('\n') < 0) push(t);
      }
      box = box.parentElement;
    }
    push(el.getAttribute('placeholder'));
    push(el.getAttribute('aria-label'));
    push(el.innerText && el.innerText.length <= 24 ? el.innerText : '');

    let options = [];
    if (tag === 'select') {
      options = Array.from(el.options).map(o => ({ text: o.text.trim(), value: o.value }));
    }
    out.controls.push({
      i: out.controls.length,
      tag: tag,
      type: type,
      cls: (el.className && el.className.toString ? el.className.toString() : '').slice(0, 100),
      role: el.getAttribute('role') || '',
      ph: el.getAttribute('placeholder') || '',
      txt: (el.innerText || '').trim().slice(0, 40),
      ro: !!(el.disabled || el.readOnly),
      cur: (tag === 'select' || tag === 'input' || tag === 'textarea') ? (el.value || '').slice(0, 40) : '',
      labels: labels.slice(0, 6),
      options: options.slice(0, 15),
      html: el.outerHTML.slice(0, 220)
    });
  }

  // 2) 板块标题
  const heads = ['个人信息', '求职意向', '工作经历', '教育背景', '实习经历', '项目经验', '语言能力', '自我描述', '获奖经历'];
  for (const h of heads) {
    if (document.body.innerText.includes(h)) out.sections.push(h);
  }

  // 3) 添加按钮（含图标按钮）
  const all = Array.from(document.querySelectorAll('button,a,span,div'));
  for (const el of all) {
    const t = (el.innerText || '').trim().replace(/\s+/g, '');
    if (t === '+添加' || t === '添加' || t === '新增' || t === '+新增') {
      if (el.children.length > 3) continue;
      out.addButtons.push({
        tag: el.tagName.toLowerCase(),
        txt: t,
        cls: (el.className && el.className.toString ? el.className.toString() : '').slice(0, 100),
        html: el.outerHTML.slice(0, 260)
      });
    }
  }

  // 4) 保存按钮
  for (const el of Array.from(document.querySelectorAll('button,a,[role="button"]'))) {
    const t = (el.innerText || '').trim();
    if (t === '保存' || t === '提交' || t.indexOf('保存') >= 0) {
      out.saveButtons.push({ txt: t, cls: (el.className || '').toString().slice(0, 100) });
    }
  }
  return out;
}
"""


def main():
    print("=" * 56)
    print("Moka 页面结构诊断（只读取，不填写、不保存、不提交）")
    print("=" * 56)
    cfg_path = os.path.join(BASE_DIR, "config.json")
    with open(cfg_path, "r", encoding="utf-8") as f:
        url = json.load(f).get("网址", "")

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=USER_DATA, headless=False,
            args=["--start-maximized"], no_viewport=True,
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        print("\n正在打开：", url)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            print("打开提示：", str(e)[:200])
        print("\n请在浏览器里【登录】并翻到填写信息的表单页。")
        input("到达表单页后，回到这里按【回车】开始诊断：")
        try:
            data = page.evaluate(DIAG_JS)
            data["诊断时间"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(OUT, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            print("\n诊断完成！已写入：", OUT)
            print("控件数：%d，板块：%s，添加按钮：%d，保存按钮：%d" % (
                len(data["controls"]), "/".join(data["sections"]),
                len(data["addButtons"]), len(data["saveButtons"])))
        except Exception as e:
            print("诊断失败：", type(e).__name__, str(e)[:300])
        print("\n诊断不会修改任何填写内容。请关闭本窗口后重新运行主脚本。")
        try:
            input("按回车关闭浏览器和窗口：")
        except Exception:
            pass
        ctx.close()


if __name__ == "__main__":
    main()
