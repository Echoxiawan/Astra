#!/usr/bin/env node
const fs = require('fs');
const path = require('path');

const projectRoot = path.resolve(__dirname, '..');
const srcDir = path.join(projectRoot, 'src');
const i18nDir = path.join(srcDir, 'i18n');
const reportPath = path.join(projectRoot, 'i18n-report.json');

function loadMessages(filePath) {
  const content = fs.readFileSync(filePath, 'utf8');
  const normalized = content.replace(/export default\s*/, 'return ');
  try {
    return new Function(normalized)();
  } catch (error) {
    throw new Error(`Failed to parse ${filePath}: ${error.message}`);
  }
}

function flattenMessages(obj, prefix = '', out = {}) {
  if (!obj || typeof obj !== 'object') return out;
  for (const key of Object.keys(obj)) {
    const value = obj[key];
    const nextKey = prefix ? `${prefix}.${key}` : key;
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      flattenMessages(value, nextKey, out);
    } else {
      out[nextKey] = value;
    }
  }
  return out;
}

function extractPlaceholders(value) {
  if (typeof value !== 'string') return [];
  const matches = value.match(/\{(\w+)\}/g) || [];
  return matches.map(item => item.slice(1, -1));
}

function isStaticKeyLiteral(arg) {
  const match = arg.trim().match(/^(['"`])([^'"`]+)\1/);
  if (!match) return null;
  if (match[1] === '`' && match[2].includes('${')) return null;
  return match[2];
}

function scanFiles(dir, extensions, results = []) {
  const entries = fs.readdirSync(dir, { withFileTypes: true });
  for (const entry of entries) {
    if (entry.name === 'i18n') continue;
    const fullPath = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      scanFiles(fullPath, extensions, results);
    } else if (extensions.includes(path.extname(entry.name))) {
      results.push(fullPath);
    }
  }
  return results;
}

function scanUsage(files) {
  const used = new Set();
  const dynamic = [];

  const tCallRegex = /(this\.\$t|\$t|i18n\.t)\s*\(([^)]*)\)/g;
  const staticRegex = /(this\.\$t|\$t|i18n\.t)\s*\(\s*(['"`])([^'"`]+)\2/g;
  const vtRegex = /v-t\s*=\s*["']([^"']+)["']/g;

  for (const file of files) {
    const content = fs.readFileSync(file, 'utf8');

    tCallRegex.lastIndex = 0;
    staticRegex.lastIndex = 0;
    vtRegex.lastIndex = 0;

    let match;
    while ((match = staticRegex.exec(content)) !== null) {
      const key = match[3];
      if (key && !key.includes('${')) {
        used.add(key);
      }
    }

    while ((match = tCallRegex.exec(content)) !== null) {
      const arg = match[2] || '';
      const key = isStaticKeyLiteral(arg);
      if (!key) {
        dynamic.push({ file, snippet: match[0].slice(0, 120) });
      }
    }

    while ((match = vtRegex.exec(content)) !== null) {
      let raw = match[1].trim();
      if ((raw.startsWith("'") && raw.endsWith("'")) || (raw.startsWith('"') && raw.endsWith('"'))) {
        raw = raw.slice(1, -1);
      }
      if (/^[A-Za-z0-9_.-]+$/.test(raw)) {
        used.add(raw);
      } else {
        dynamic.push({ file, snippet: match[0].slice(0, 120) });
      }
    }
  }

  return { used, dynamic };
}

function comparePlaceholders(base, target) {
  const issues = [];
  for (const key of Object.keys(base)) {
    if (!(key in target)) continue;
    const basePlaceholders = extractPlaceholders(base[key]).sort().join(',');
    const targetPlaceholders = extractPlaceholders(target[key]).sort().join(',');
    if (basePlaceholders !== targetPlaceholders) {
      issues.push({ key, base: basePlaceholders, target: targetPlaceholders });
    }
  }
  return issues;
}

// 翻译长度差异检查（英文超过中文 2.5 倍则警告）
function checkLengthDiff(zhFlat, enFlat, threshold = 2.5) {
  const issues = [];
  for (const key of Object.keys(zhFlat)) {
    if (!(key in enFlat)) continue;
    const zhLen = String(zhFlat[key]).length;
    const enLen = String(enFlat[key]).length;
    if (zhLen > 0 && enLen > zhLen * threshold) {
      issues.push({
        key,
        zhLen,
        enLen,
        ratio: (enLen / zhLen).toFixed(2),
        zh: String(zhFlat[key]).slice(0, 30),
        en: String(enFlat[key]).slice(0, 50)
      });
    }
  }
  return issues;
}

// 术语一致性检查
function checkTerminology(flat, terms) {
  const issues = [];
  const termPatterns = {
    // 中文术语检查
    '测试用例': /测试案例|用例测试/g,
    '测试套件': /套件测试|测试集/g,
    '测试计划': /计划测试|执行计划/g,
    '设备': /手机设备|终端/g,
    // 英文术语检查
    'Test Case': /test cases?(?! )/gi, // 不一致的大小写
    'Test Suite': /test suites?(?! )/gi,
  };

  for (const key of Object.keys(flat)) {
    const value = String(flat[key]);
    for (const [correct, pattern] of Object.entries(termPatterns)) {
      const matches = value.match(pattern);
      if (matches) {
        issues.push({ key, found: matches[0], suggestion: correct });
      }
    }
  }
  return issues;
}

const zhPath = path.join(i18nDir, 'zh.js');
const enPath = path.join(i18nDir, 'en.js');
const zhMessages = loadMessages(zhPath);
const enMessages = loadMessages(enPath);

const zhFlat = flattenMessages(zhMessages);
const enFlat = flattenMessages(enMessages);
const baseKeys = Object.keys(zhFlat);
const enKeys = Object.keys(enFlat);

const files = scanFiles(srcDir, ['.vue', '.js', '.ts']);
const { used, dynamic } = scanUsage(files);

const missing = {
  en: baseKeys.filter(key => !enFlat[key]),
  zh: enKeys.filter(key => !zhFlat[key])
};

const unused = baseKeys.filter(key => !used.has(key));
const placeholderIssues = comparePlaceholders(zhFlat, enFlat);
const lengthIssues = checkLengthDiff(zhFlat, enFlat);
const terminologyIssues = [...checkTerminology(zhFlat), ...checkTerminology(enFlat)];

const report = {
  summary: {
    totalKeys: baseKeys.length,
    usedKeys: used.size,
    missingEn: missing.en.length,
    missingZh: missing.zh.length,
    unused: unused.length,
    dynamic: dynamic.length,
    placeholderIssues: placeholderIssues.length,
    lengthIssues: lengthIssues.length,
    terminologyIssues: terminologyIssues.length
  },
  missing,
  unused,
  dynamic,
  placeholderIssues,
  lengthIssues,
  terminologyIssues
};

fs.writeFileSync(reportPath, JSON.stringify(report, null, 2));

console.log('[i18n-check] Report saved:', reportPath);
console.log('[i18n-check] Missing keys (en):', missing.en.length);
console.log('[i18n-check] Missing keys (zh):', missing.zh.length);
console.log('[i18n-check] Unused keys:', unused.length);
console.log('[i18n-check] Dynamic keys:', dynamic.length);
console.log('[i18n-check] Placeholder issues:', placeholderIssues.length);
console.log('[i18n-check] Length issues (>2.5x):', lengthIssues.length);
console.log('[i18n-check] Terminology issues:', terminologyIssues.length);
