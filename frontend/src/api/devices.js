import request from './index'

// 获取 Appium 服务器列表
export function getAppiumServers() {
  return request.get('/appium-servers')
}

export function discoverDevices(autoAdd = false, params = {}) {
  return request.get('/devices/discover', {
    params: { auto_add: autoAdd, ...params }
  })
}

export function syncDevices(params = {}) {
  return request.post('/devices/sync', null, { params })
}

export function getDevices(params) {
  return request.get('/devices', { params })
}

export function getDevice(id) {
  return request.get(`/devices/${id}`)
}

export function createDevice(data) {
  return request.post('/devices', data)
}

export function updateDevice(id, data) {
  return request.put(`/devices/${id}`, data)
}

export function deleteDevice(id) {
  return request.delete(`/devices/${id}`)
}

// 查询 iOS 设备 WDA 就绪状态（refresh=true 强制重新检测，否则读 device_agent 内存缓存）
export function getDeviceWdaStatus(id, refresh = false) {
  return request.get(`/devices/${id}/wda-status`, { params: { refresh } })
}

// 为 iOS 设备编译并安装 WDA（同步等待，2-5 分钟；busy 设备会被后端拒绝）
export function buildDeviceWda(id) {
  return request.post(`/devices/${id}/build-wda`)
}

export function getDeviceGroups(params) {
  return request.get('/device-groups', { params })
}

export function getDeviceGroup(id) {
  return request.get(`/device-groups/${id}`)
}

export function createDeviceGroup(data) {
  return request.post('/device-groups', data)
}

export function updateDeviceGroup(id, data) {
  return request.put(`/device-groups/${id}`, data)
}

export function deleteDeviceGroup(id) {
  return request.delete(`/device-groups/${id}`)
}

// 设备标签 API
export function getDeviceTags(params) {
  return request.get('/device-tags', { params })
}

export function getDeviceTag(id) {
  return request.get(`/device-tags/${id}`)
}

export function createDeviceTag(data) {
  return request.post('/device-tags', data)
}

export function updateDeviceTag(id, data) {
  return request.put(`/device-tags/${id}`, data)
}

export function deleteDeviceTag(id) {
  return request.delete(`/device-tags/${id}`)
}

// 批量操作 API
export function batchSetGroup(deviceIds, groupId) {
  return request.post('/devices/batch-group', {
    device_ids: deviceIds,
    group_id: groupId
  })
}

export function batchSetTags(deviceIds, tagIds, mode = 'replace') {
  return request.post('/devices/batch-tags', {
    device_ids: deviceIds,
    tag_ids: tagIds,
    mode
  })
}

export function setDeviceTags(deviceId, tagIds) {
  return request.put(`/devices/${deviceId}/tags`, tagIds)
}
