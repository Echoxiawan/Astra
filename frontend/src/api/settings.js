import request from './index'

/** 获取所有全局配置 */
export function getSettings() {
    return request({ url: '/settings', method: 'get' })
}

/** 批量更新全局配置 */
export function updateSettings(settings) {
    return request({ url: '/settings', method: 'patch', data: { settings } })
}
