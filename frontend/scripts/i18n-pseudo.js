#!/usr/bin/env node
const fs = require('fs');
const path = require('path');

const projectRoot = path.resolve(__dirname, '..');
const i18nDir = path.join(projectRoot, 'src', 'i18n');
const sourcePath = path.join(i18nDir, 'en.js');
const targetPath = path.join(i18nDir, 'pseudo.js');

function loadMessages(filePath) {
  const content = fs.readFileSync(filePath, 'utf8');
  const normalized = content.replace(/export default\s*/, 'return ');
  return new Function(normalized)();
}

function pseudoizeText(text) {
  if (typeof text !== 'string') return text;
  const parts = text.split(/(\{[^}]+\}|<[^>]+>)/g);
  const transformed = parts.map(part => {
    if (!part) return part;
    if (part.startsWith('{') && part.endsWith('}')) return part;
    if (part.startsWith('<') && part.endsWith('>')) return part;
    let out = '';
    for (const ch of part) {
      if (/[aeiouAEIOU]/.test(ch)) {
        out += ch + ch;
      } else {
        out += ch;
      }
    }
    const extra = Math.ceil(out.length * 0.3);
    return out + '~'.repeat(extra);
  }).join('');
  return `[[${transformed}]]`;
}

function transform(obj) {
  if (typeof obj === 'string') return pseudoizeText(obj);
  if (Array.isArray(obj)) return obj.map(transform);
  if (!obj || typeof obj !== 'object') return obj;
  const result = {};
  for (const key of Object.keys(obj)) {
    result[key] = transform(obj[key]);
  }
  return result;
}

const source = loadMessages(sourcePath);
const pseudo = transform(source);
const output = `// Pseudo locale (auto-generated)\nexport default ${JSON.stringify(pseudo, null, 2)}\n`;
fs.writeFileSync(targetPath, output, 'utf8');
console.log('[i18n-pseudo] Generated:', targetPath);
