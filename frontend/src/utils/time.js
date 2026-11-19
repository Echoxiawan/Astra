/**
 * 时间工具函数
 * 简单处理时间显示，直接使用本地时间
 */

/**
 * 格式化时间显示
 * 直接将时间字符串格式化为本地时间格式
 * @param {string|Date} time - 时间字符串或 Date 对象
 * @param {boolean} showSeconds - 是否显示秒，默认 true
 * @returns {string} 格式化后的时间字符串
 */
export function formatTime(time, showSeconds = true) {
    if (!time) return '-'

    // 如果是字符串，直接解析（假定后端返回的就是本地时间）
    // 如果字符串不含时区标识，new Date 会当作本地时间解析
    let date
    if (typeof time === 'string') {
        // 去掉可能的 Z 或 +00:00 后缀，当作本地时间处理
        const localTimeStr = time.replace(/Z$/, '').replace(/\+00:00$/, '')
        date = new Date(localTimeStr)
    } else {
        date = time
    }

    if (isNaN(date.getTime())) {
        return String(time)
    }

    const y = date.getFullYear()
    const m = String(date.getMonth() + 1).padStart(2, '0')
    const d = String(date.getDate()).padStart(2, '0')
    const h = String(date.getHours()).padStart(2, '0')
    const min = String(date.getMinutes()).padStart(2, '0')
    const s = String(date.getSeconds()).padStart(2, '0')

    if (showSeconds) {
        return `${y}/${m}/${d} ${h}:${min}:${s}`
    }
    return `${y}/${m}/${d} ${h}:${min}`
}

/**
 * 将 Date 对象格式化为本地时间字符串，用于发送给后端
 * @param {Date} date - Date 对象
 * @returns {string} 本地时间字符串 (YYYY-MM-DD HH:mm:ss)
 */
export function toLocalTimeString(date) {
    if (!date || !(date instanceof Date)) return null

    const y = date.getFullYear()
    const m = String(date.getMonth() + 1).padStart(2, '0')
    const d = String(date.getDate()).padStart(2, '0')
    const h = String(date.getHours()).padStart(2, '0')
    const min = String(date.getMinutes()).padStart(2, '0')
    const s = String(date.getSeconds()).padStart(2, '0')

    return `${y}-${m}-${d} ${h}:${min}:${s}`
}

export default {
    formatTime,
    toLocalTimeString
}
