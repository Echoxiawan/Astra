/**
 * 三平台（Android / iOS / Web）统一元信息工具，避免视图层散落二元三目判断。
 */

export const SUPPORTED_PLATFORMS = ['android', 'ios', 'web']

export const PLATFORM_META = {
  android: {
    key: 'android',
    i18nKey: 'device.android',
    tagType: 'success',
    icon: 'el-icon-mobile',
    requiresPackage: true,
  },
  ios: {
    key: 'ios',
    i18nKey: 'device.ios',
    tagType: '',
    icon: 'el-icon-apple',
    requiresPackage: true,
  },
  web: {
    key: 'web',
    i18nKey: 'device.web',
    tagType: 'warning',
    icon: 'el-icon-monitor',
    requiresPackage: false,
  },
}

export function getPlatformMeta(platform) {
  const key = String(platform || '').toLowerCase()
  return PLATFORM_META[key] || PLATFORM_META.android
}

export function getPlatformTagType(platform) {
  return getPlatformMeta(platform).tagType
}

export function getPlatformIcon(platform) {
  return getPlatformMeta(platform).icon
}

export function getPlatformLabel(platform, t) {
  const meta = getPlatformMeta(platform)
  if (typeof t === 'function') {
    return t(meta.i18nKey)
  }
  return meta.key.toUpperCase()
}

export function isWebPlatform(platform) {
  return String(platform || '').toLowerCase() === 'web'
}
