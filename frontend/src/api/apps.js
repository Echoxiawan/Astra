import request from './index'

export function getApps(params) {
  return request.get('/apps', { params })
}

export function getApp(id) {
  return request.get(`/apps/${id}`)
}

export function createApp(data) {
  return request.post('/apps', data)
}

export function updateApp(id, data) {
  return request.put(`/apps/${id}`, data)
}

export function deleteApp(id) {
  return request.delete(`/apps/${id}`)
}

// AppVersion APIs
export function getAppVersions(appId) {
  return request.get(`/apps/${appId}/versions`)
}

export function getAppVersion(versionId) {
  return request.get(`/apps/versions/${versionId}`)
}

// 把 axios 的上传进度事件换算成百分比回调，供后端中转上传路径显示进度
function buildProgressConfig(onProgress) {
  const config = {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 1800000, // 30分钟超时（大文件上传）
    maxContentLength: Infinity,
    maxBodyLength: Infinity
  }
  if (typeof onProgress === 'function') {
    config.onUploadProgress = event => {
      // total 在部分环境下可能缺失，此时无法换算百分比
      if (!event.total) return
      onProgress(Math.max(1, Math.round((event.loaded / event.total) * 100)))
    }
  }
  return config
}

export function createAppVersion(appId, data, file = null, onProgress = null) {
  const formData = new FormData()
  formData.append('platform', data.platform)
  formData.append('version_name', data.version_name)
  formData.append('bundle_id', data.bundle_id)
  if (data.version_code) formData.append('version_code', data.version_code)
  if (data.install_url) formData.append('install_url', data.install_url)
  if (file) formData.append('file', file)

  return request.post(`/apps/${appId}/versions`, formData, buildProgressConfig(onProgress))
}

export function updateAppVersion(versionId, data, file = null, onProgress = null) {
  const formData = new FormData()
  if (data.platform) formData.append('platform', data.platform)
  if (data.version_name) formData.append('version_name', data.version_name)
  if (data.bundle_id) formData.append('bundle_id', data.bundle_id)
  if (data.version_code) formData.append('version_code', data.version_code)
  if (data.install_url) formData.append('install_url', data.install_url)
  if (file) formData.append('file', file)

  return request.put(`/apps/versions/${versionId}`, formData, buildProgressConfig(onProgress))
}

export function deleteAppVersion(versionId) {
  return request.delete(`/apps/versions/${versionId}`)
}

// contentType 必须与后续 PUT 请求实际发送的 Content-Type 一致，
// OSS V4 签名会校验该头，不一致会返回 SignatureDoesNotMatch
export function getPackageUploadUrl(filename, contentType) {
  return request.get('/files/upload-url', {
    params: {
      filename,
      directory: 'packages',
      content_type: contentType
    }
  })
}

export function deleteUploadedFile(objectKey) {
  return request.delete('/files/delete', {
    params: { object_key: objectKey }
  })
}

// File upload APIs
export function uploadAppPackage(file, versionId = null, appId = null) {
  const formData = new FormData()
  formData.append('file', file)
  if (versionId) {
    formData.append('version_id', versionId)
  }
  if (appId) {
    formData.append('app_id', appId)
  }
  return request.post('/apps/upload-package', formData, {
    headers: { 'Content-Type': 'multipart/form-data' }
  })
}

export function uploadAppIcon(file, appId = null) {
  const formData = new FormData()
  formData.append('file', file)
  // app_id 作为路径参数传递
  return request.post(`/apps/${appId}/upload-icon`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' }
  })
}

// 前置条件配置 APIs
export function getPreconditionConfig(appId) {
  return request.get(`/apps/${appId}/precondition-config`)
}

export function savePreconditionConfig(appId, config) {
  return request.put(`/apps/${appId}/precondition-config`, config)
}

export function clearPreconditionCache(appId) {
  return request.delete(`/apps/${appId}/precondition-cache`)
}
