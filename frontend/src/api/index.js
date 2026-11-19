import axios from 'axios'
import { Message } from 'element-ui'
import router from '@/router'
import i18n from '@/i18n'

const request = axios.create({
  baseURL: process.env.VUE_APP_API_BASE_URL || '/api',
  timeout: 600000  // 10分钟，支持大文件上传
})

// 递归遍历并转换时间
function traverseAndFormat(data) {
  if (!data) return data

  if (data instanceof Date) {
    return toLocalTimeString(data) // 转换 Date 对象为本地时间字符串
  }

  if (Array.isArray(data)) {
    return data.map(item => traverseAndFormat(item))
  }

  if (typeof data === 'object') {
    const newData = {}
    for (const key in data) {
      if (Object.prototype.hasOwnProperty.call(data, key)) {
        newData[key] = traverseAndFormat(data[key])
      }
    }
    return newData
  }

  return data
}

// 将 Date 对象转换为本地时间字符串 (YYYY-MM-DD HH:mm:ss)
function toLocalTimeString(date) {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  const h = String(date.getHours()).padStart(2, '0')
  const min = String(date.getMinutes()).padStart(2, '0')
  const s = String(date.getSeconds()).padStart(2, '0')

  return `${y}-${m}-${d} ${h}:${min}:${s}`
}

// 请求拦截器 - 添加 Token 并处理时间
request.interceptors.request.use(
  config => {
    const token = localStorage.getItem('token')
    if (token) {
      config.headers['Authorization'] = `Bearer ${token}`
    }

    // 自动转换请求参数中的时间为东八区
    if (config.params) {
      config.params = traverseAndFormat(config.params)
    }
    if (config.data && typeof config.data === 'object' && !(config.data instanceof FormData)) {
      config.data = traverseAndFormat(config.data)
    }

    return config
  },
  error => {
    return Promise.reject(error)
  }
)

// 响应拦截器 - 处理 401
request.interceptors.response.use(
  response => {
    return response.data
  },
  error => {
    const status = error.response?.status
    const message = error.response?.data?.detail || error.message || i18n.t('common.requestFailed')

    // 401 未授权 - 清除 Token 并跳转登录
    if (status === 401) {
      localStorage.removeItem('token')
      localStorage.removeItem('username')
      localStorage.removeItem('tokenExpires')

      // 避免重复跳转
      if (router.currentRoute.path !== '/login') {
        Message.warning(i18n.t('common.loginExpired'))
        router.push({
          path: '/login',
          query: { redirect: router.currentRoute.fullPath }
        })
      }
      return Promise.reject(error)
    }

    Message.error(message)
    return Promise.reject(error)
  }
)

export const pureAxios = axios.create()
export default request
