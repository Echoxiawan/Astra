"""Web / WebView DOM -> 精简规范 XML 快照采集工具（无状态）。

同时供两处调用：
1. App+H5 混合模式（Appium WebView 上下文）：通过 ``driver.execute_script(APPIUM_DOM_SNAPSHOT_JS, opts)`` 执行；
2. 独立 WebUI 模式（Playwright Page）：通过 ``page.evaluate(PLAYWRIGHT_DOM_SNAPSHOT_JS, opts)`` 执行。

设计目标：
- 输出严格良构 XML（``<web_page ...>...</web_page>``），直接兼容 ``xml.etree.ElementTree``、
  ``AIService`` 防幻觉校验以及页面稳定性签名；
- 过滤 script/style/隐藏元素与非必要包装节点，控制单页节点数上限与文本长度，避免撑爆 LLM 上下文；
- 支持穿透开放 Shadow DOM 与同源 iframe（自动标注 ``frame-selector``）。
"""

from typing import Any, Dict, Optional
import xml.etree.ElementTree as ET


# 单一权威 JS 函数表达式：返回严格良构的精简 XML 字符串。
PLAYWRIGHT_DOM_SNAPSHOT_JS = r"""(options) => {
  const opts = Object.assign({
    maxNodes: 800,
    maxTextLen: 120,
    maxAttrLen: 160,
    viewportMargin: 400
  }, options || {});

  const SKIP_TAGS = new Set([
    'script', 'style', 'noscript', 'template', 'meta', 'link', 'head',
    'title', 'base', 'br', 'hr', 'wbr', 'defs', 'clippath', 'lineargradient',
    'radialgradient', 'path', 'g', 'rect', 'circle', 'line', 'polygon', 'polyline'
  ]);
  const INTERACTIVE_TAGS = new Set([
    'a', 'button', 'input', 'textarea', 'select', 'option', 'label',
    'summary', 'details', 'dialog', 'form'
  ]);
  const INTERACTIVE_ROLES = new Set([
    'button', 'link', 'textbox', 'searchbox', 'combobox', 'listbox', 'option',
    'checkbox', 'radio', 'switch', 'tab', 'menuitem', 'menuitemcheckbox',
    'menuitemradio', 'slider', 'spinbutton', 'treeitem', 'gridcell', 'row'
  ]);
  const LANDMARK_TAGS = new Set([
    'header', 'nav', 'main', 'aside', 'footer', 'section', 'article',
    'dialog', 'table', 'thead', 'tbody', 'tr', 'ul', 'ol', 'li'
  ]);
  const LOADING_RE = /(loading|spinner|skeleton|ant-spin|el-loading-mask|van-loading|weui-loading|mui-circularprogress)/i;
  const ATTRS_KEEP = [
    'id', 'data-testid', 'data-test', 'data-qa', 'name', 'type', 'role',
    'aria-label', 'aria-labelledby', 'aria-expanded', 'aria-selected',
    'aria-checked', 'aria-disabled', 'placeholder', 'title', 'href', 'alt',
    'for', 'value'
  ];

  function escapeXml(str) {
    return String(str == null ? '' : str)
      .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g, '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&apos;');
  }

  function cleanText(str, maxLen) {
    const normalized = String(str == null ? '' : str).replace(/\s+/g, ' ').trim();
    if (!normalized) return '';
    return normalized.length > maxLen ? normalized.slice(0, maxLen) : normalized;
  }

  function safeTagName(rawTag) {
    const tag = String(rawTag || 'div').toLowerCase().replace(/[^a-z0-9_-]/g, '_');
    return /^[a-z_]/.test(tag) ? tag : 'el_' + tag;
  }

  function isVisible(el, win) {
    if (!el || el.nodeType !== 1) return false;
    const tag = (el.tagName || '').toLowerCase();
    if (SKIP_TAGS.has(tag)) return false;
    if (el.hidden || el.getAttribute('aria-hidden') === 'true') return false;
    let style;
    try {
      style = win.getComputedStyle(el);
    } catch (e) {
      return false;
    }
    if (!style) return false;
    if (style.display === 'none' || style.visibility === 'hidden' || style.visibility === 'collapse') {
      return false;
    }
    if (parseFloat(style.opacity || '1') === 0) return false;
    if (tag === 'option') return true;
    const rect = el.getBoundingClientRect ? el.getBoundingClientRect() : null;
    if (!rect || (rect.width <= 0 && rect.height <= 0)) return false;
    const vh = win.innerHeight || 900;
    const vw = win.innerWidth || 1440;
    const margin = opts.viewportMargin;
    if (rect.bottom < -margin || rect.top > vh + margin || rect.right < -margin || rect.left > vw + margin) {
      return false;
    }
    return true;
  }

  function isInteractive(el, win) {
    const tag = (el.tagName || '').toLowerCase();
    if (INTERACTIVE_TAGS.has(tag)) return true;
    const role = (el.getAttribute('role') || '').toLowerCase().trim();
    if (INTERACTIVE_ROLES.has(role)) return true;
    if (el.isContentEditable) return true;
    if (el.hasAttribute('onclick') || el.hasAttribute('ng-click') || el.hasAttribute('@click')) return true;
    const tabIndex = el.getAttribute('tabindex');
    if (tabIndex !== null && tabIndex !== '-1') return true;
    try {
      const style = win.getComputedStyle(el);
      if (style && style.cursor === 'pointer') {
        return true;
      }
    } catch (e) {}
    return false;
  }

  function directText(el) {
    let text = '';
    for (const node of el.childNodes) {
      if (node.nodeType === 3) {
        const piece = (node.nodeValue || '').replace(/\s+/g, ' ').trim();
        if (piece) text += (text ? ' ' : '') + piece;
      }
    }
    return cleanText(text, opts.maxTextLen);
  }

  function buildFrameSelector(iframeEl, index) {
    const id = iframeEl.getAttribute('id');
    if (id) return 'iframe#' + id;
    const name = iframeEl.getAttribute('name');
    if (name) return 'iframe[name="' + name.replace(/"/g, '\\"') + '"]';
    const testId = iframeEl.getAttribute('data-testid');
    if (testId) return 'iframe[data-testid="' + testId.replace(/"/g, '\\"') + '"]';
    const src = iframeEl.getAttribute('src');
    if (src) {
      const shortSrc = src.split('?')[0].slice(-60);
      return 'iframe[src*="' + shortSrc.replace(/"/g, '\\"') + '"]';
    }
    return 'iframe:nth-of-type(' + (index + 1) + ')';
  }

  function detectLoading(doc, win) {
    try {
      const candidates = doc.querySelectorAll('[aria-busy="true"], [role="progressbar"], [class*="loading"], [class*="spinner"], [class*="skeleton"], [class*="spin"]');
      for (const el of candidates) {
        if (!isVisible(el, win)) continue;
        const cls = typeof el.className === 'string' ? el.className : '';
        const role = el.getAttribute('role') || '';
        const ariaBusy = el.getAttribute('aria-busy') || '';
        if (ariaBusy === 'true' || role === 'progressbar' || LOADING_RE.test(cls)) {
          return true;
        }
      }
    } catch (e) {}
    return false;
  }

  let nodeCount = 0;
  let interactiveCount = 0;
  let frameCounter = 0;

  function serializeElement(el, win, frameSelector) {
    if (nodeCount >= opts.maxNodes) return '';
    if (!isVisible(el, win)) return '';

    const tag = (el.tagName || '').toLowerCase();

    // 同源 iframe 穿透
    if (tag === 'iframe') {
      const sel = frameSelector
        ? frameSelector + ' >> ' + buildFrameSelector(el, frameCounter++)
        : buildFrameSelector(el, frameCounter++);
      try {
        const childDoc = el.contentDocument;
        const childWin = el.contentWindow;
        if (childDoc && childDoc.body && childWin) {
          const inner = serializeChildren(childDoc.body, childWin, sel);
          if (!inner) return '';
          nodeCount++;
          return '<iframe frame-selector="' + escapeXml(sel) + '" visible="true">' + inner + '</iframe>';
        }
      } catch (e) {
        // 跨域 iframe 仅暴露占位节点，供 AI 判断是否存在跨域嵌入
        nodeCount++;
        const src = cleanText(el.getAttribute('src') || '', opts.maxAttrLen);
        return '<iframe frame-selector="' + escapeXml(sel) + '" cross-origin="true"' + (src ? ' src="' + escapeXml(src) + '"' : '') + ' visible="true"/>';
      }
      return '';
    }

    const interactive = isInteractive(el, win);
    const ownText = directText(el);
    const attrs = {};
    let hasIdentityAttr = false;

    for (const attr of ATTRS_KEEP) {
      let val = null;
      if (attr === 'value') {
        if (tag === 'input' || tag === 'textarea' || tag === 'select') {
          const inputType = (el.getAttribute('type') || '').toLowerCase();
          if (inputType !== 'password') {
            val = el.value != null ? String(el.value) : el.getAttribute('value');
          }
        }
      } else {
        val = el.getAttribute(attr);
      }
      if (val !== null && val !== undefined) {
        const cleaned = cleanText(val, opts.maxAttrLen);
        if (cleaned) {
          attrs[attr] = cleaned;
          if (attr === 'id' || attr === 'data-testid' || attr === 'data-test' || attr === 'data-qa' || attr === 'name' || attr === 'aria-label' || attr === 'placeholder') {
            hasIdentityAttr = true;
          }
        }
      }
    }

    if (tag === 'input') {
      const inputType = (el.getAttribute('type') || '').toLowerCase();
      if (inputType === 'checkbox' || inputType === 'radio') {
        attrs.checked = el.checked ? 'true' : 'false';
      }
    }

    if (ownText) {
      attrs.text = ownText;
    } else if (interactive) {
      // 交互控件（如按钮里包 <span>文字</span>）汇总可见文本，方便锚点直接命中
      const innerText = cleanText(el.innerText || el.textContent || '', opts.maxTextLen);
      if (innerText) {
        attrs.text = innerText;
      }
    }

    const childrenXml = serializeChildren(el, win, frameSelector);
    const keepNode = interactive || hasIdentityAttr || Boolean(ownText) || LANDMARK_TAGS.has(tag);

    if (!keepNode) {
      return childrenXml;
    }

    nodeCount++;
    if (interactive) {
      interactiveCount++;
      attrs.interactive = 'true';
    }
    const disabled = Boolean(el.disabled) || el.getAttribute('aria-disabled') === 'true';
    attrs.visible = 'true';
    attrs.enabled = disabled ? 'false' : 'true';
    if (frameSelector) {
      attrs['frame-selector'] = frameSelector;
    }

    const xmlTag = safeTagName(tag);
    let attrStr = '';
    for (const [k, v] of Object.entries(attrs)) {
      attrStr += ' ' + k + '="' + escapeXml(v) + '"';
    }
    if (!childrenXml) {
      return '<' + xmlTag + attrStr + '/>';
    }
    return '<' + xmlTag + attrStr + '>' + childrenXml + '</' + xmlTag + '>';
  }

  function serializeChildren(container, win, frameSelector) {
    let out = '';
    if (container.shadowRoot) {
      for (const child of container.shadowRoot.children) {
        if (nodeCount >= opts.maxNodes) break;
        out += serializeElement(child, win, frameSelector);
      }
    }
    for (const child of container.children) {
      if (nodeCount >= opts.maxNodes) break;
      out += serializeElement(child, win, frameSelector);
    }
    return out;
  }

  const body = document.body || document.documentElement;
  const bodyXml = body ? serializeChildren(body, window, '') : '';
  const loading = detectLoading(document, window);
  const url = cleanText(window.location ? window.location.href : '', 300);
  const title = cleanText(document.title || '', 160);
  const readyState = cleanText(document.readyState || 'complete', 32);

  return '<web_page url="' + escapeXml(url) + '"' +
    ' title="' + escapeXml(title) + '"' +
    ' ready_state="' + escapeXml(readyState) + '"' +
    ' loading="' + (loading ? 'true' : 'false') + '"' +
    ' interactive_count="' + interactiveCount + '"' +
    ' node_count="' + nodeCount + '">' +
    bodyXml +
    '</web_page>';
}"""


# Appium / Selenium execute_script 包装版本（返回同一份精简 XML）。
APPIUM_DOM_SNAPSHOT_JS = (
    f"return ({PLAYWRIGHT_DOM_SNAPSHOT_JS})(arguments[0] || {{}});"
)


def is_web_snapshot_xml(page_source: Any) -> bool:
    """判断给定页面源码是否为本模块生成的 ``<web_page>`` 精简 XML。"""
    if not page_source:
        return False
    text = (
        page_source.decode("utf-8", errors="replace")
        if isinstance(page_source, bytes)
        else str(page_source)
    ).lstrip()
    return text.startswith("<web_page")


def parse_web_snapshot_meta(page_source: Any) -> Optional[Dict[str, Any]]:
    """解析 ``<web_page>`` 根节点元信息；非 Web 快照或解析失败返回 None。"""
    if not is_web_snapshot_xml(page_source):
        return None
    text = (
        page_source.decode("utf-8", errors="replace")
        if isinstance(page_source, bytes)
        else str(page_source)
    )
    try:
        root = ET.fromstring(text)
    except (ET.ParseError, ValueError, TypeError):
        return None
    if root.tag != "web_page":
        return None
    return {
        "url": root.attrib.get("url", ""),
        "title": root.attrib.get("title", ""),
        "ready_state": root.attrib.get("ready_state", ""),
        "loading": str(root.attrib.get("loading", "false")).lower() == "true",
        "interactive_count": int(root.attrib.get("interactive_count") or 0),
        "node_count": int(root.attrib.get("node_count") or 0),
    }
