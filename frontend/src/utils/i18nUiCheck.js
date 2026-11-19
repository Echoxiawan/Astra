const DEFAULT_IGNORE_SELECTORS = [
  '.el-table__body-wrapper',
  '.el-table__header-wrapper',
  '.el-scrollbar__wrap',
  '.el-select-dropdown',
  '.el-dialog__wrapper',
  'pre',
  'code'
];

function isVisible(element) {
  return !!(element.offsetWidth || element.offsetHeight || element.getClientRects().length);
}

function isIgnored(element, selectors) {
  for (const selector of selectors) {
    if (element.closest(selector)) return true;
  }
  return false;
}

function scanOverflow(options) {
  const { ignoreSelectors, tolerance } = options;
  const elements = document.body ? document.body.querySelectorAll('*') : [];
  const offenders = [];

  for (const element of elements) {
    if (!isVisible(element)) continue;
    if (isIgnored(element, ignoreSelectors)) continue;
    if (element.scrollWidth - element.clientWidth > tolerance) {
      offenders.push(element);
      element.dataset.i18nOverflow = 'true';
      element.style.outline = '2px solid #f56c6c';
      element.style.outlineOffset = '2px';
    } else if (element.dataset.i18nOverflow) {
      delete element.dataset.i18nOverflow;
      element.style.outline = '';
      element.style.outlineOffset = '';
    }
  }

  const rootOverflow = document.documentElement
    ? document.documentElement.scrollWidth - document.documentElement.clientWidth > tolerance
    : false;

  if (rootOverflow || offenders.length > 0) {
    console.warn('[i18n-ui-check] 检测到可能的横向溢出', {
      rootOverflow,
      offenders
    });
  }
}

export function startI18nUiCheck(options = {}) {
  const resolvedOptions = {
    ignoreSelectors: options.ignoreSelectors || DEFAULT_IGNORE_SELECTORS,
    interval: options.interval || 2000,
    tolerance: options.tolerance == null ? 2 : options.tolerance
  };

  scanOverflow(resolvedOptions);
  const timer = setInterval(() => scanOverflow(resolvedOptions), resolvedOptions.interval);

  return () => clearInterval(timer);
}
