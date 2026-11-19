#!/usr/bin/env node
const path = require('path');
const { spawn } = require('child_process');

const projectRoot = path.resolve(__dirname, '..');
const binName = process.platform === 'win32' ? 'vue-cli-service.cmd' : 'vue-cli-service';
const vueCliService = path.join(projectRoot, 'node_modules', '.bin', binName);

const env = {
  ...process.env,
  VUE_APP_I18N_LOCALE: 'pseudo',
  VUE_APP_I18N_CHECK: 'true'
};

console.log('[i18n-ui] 已启用 pseudo 语言和 UI 溢出检查');
console.log('[i18n-ui] 请在浏览器控制台查看溢出警告');

const child = spawn(vueCliService, ['serve'], {
  cwd: projectRoot,
  env,
  stdio: 'inherit'
});

child.on('exit', code => {
  process.exit(code ?? 0);
});
