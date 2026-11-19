import request from './index'

// 业务模块 API
export function getModules(params) {
  return request.get('/modules', { params })
}

export function getModuleTree(appId) {
  return request.get('/modules/tree', { params: { app_id: appId } })
}

export function getModule(id) {
  return request.get(`/modules/${id}`)
}

export function createModule(data) {
  return request.post('/modules', data)
}

export function updateModule(id, data) {
  return request.put(`/modules/${id}`, data)
}

export function deleteModule(id) {
  return request.delete(`/modules/${id}`)
}
