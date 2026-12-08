const SUPPORTED_LANGUAGES = ['chinese', 'english', 'arabic']

function normalizeLanguage(value) {
  if (value === null || value === undefined || String(value).trim() === '') return 'english'
  return SUPPORTED_LANGUAGES.includes(value) ? value : 'invalid'
}

export function isExecutableScript(metadata) {
  return Boolean(metadata && metadata.key &&
    metadata.framework === 'pytest' && metadata.locator_only === true &&
    ['android', 'ios', 'web'].includes(String(metadata.platform || '').toLowerCase()) &&
    SUPPORTED_LANGUAGES.includes(normalizeLanguage(metadata.language)))
}

export function scriptVariants(scripts) {
  const variants = []
  Object.entries(scripts || {}).forEach(([key, metadata]) => {
    if (!isExecutableScript(metadata)) return
    const platform = String(metadata.platform).toLowerCase()
    const language = normalizeLanguage(metadata.language)
    const identity = platform + ':' + language
    if (key !== identity) return
    variants.push({
      ...metadata,
      platform,
      language,
      variantKey: identity
    })
  })
  return variants.sort((a, b) => a.variantKey.localeCompare(b.variantKey))
}

/**
 * 脚本模板版本信息。版本落后不影响下载和执行，只用于提示可以重跑刷新：
 * 模板改动通常只涉及单个平台（改 Android 不影响 iOS），后端也不再按版本
 * 屏蔽存量脚本。
 */
export function scriptVersionInfo(metadata) {
  const scriptVersion = Number(metadata && metadata.format_version) || null
  const templateVersion = Number(metadata && metadata.template_version) || null
  return {
    scriptVersion,
    templateVersion,
    outdated: Boolean(scriptVersion && templateVersion && scriptVersion < templateVersion)
  }
}

export function availableScriptLanguages(scripts, platforms = []) {
  const variants = scriptVariants(scripts)
  const requiredPlatforms = [...new Set(platforms.filter(Boolean))]
  if (requiredPlatforms.length === 0) {
    return SUPPORTED_LANGUAGES.filter(language => variants.some(item => item.language === language))
  }
  return SUPPORTED_LANGUAGES.filter(language => requiredPlatforms.every(platform =>
    variants.some(item => item.platform === platform && item.language === language)
  ))
}

export { SUPPORTED_LANGUAGES }
