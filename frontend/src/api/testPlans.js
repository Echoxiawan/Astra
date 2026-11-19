import request from './index'

// 测试计划 API
export function getTestPlans(params) {
  return request.get('/test-plans', { params })
}

export function getTestPlan(id) {
  return request.get(`/test-plans/${id}`)
}

export function createTestPlan(data) {
  return request.post('/test-plans', data)
}

export function updateTestPlan(id, data) {
  return request.put(`/test-plans/${id}`, data)
}

export function deleteTestPlan(id) {
  return request.delete(`/test-plans/${id}`)
}

export function refreshTestPlanCases(id) {
  return request.post(`/test-plans/${id}/refresh-cases`)
}

export function executeTestPlan(id, data = {}) {
  return request.post(`/test-plans/${id}/execute`, data)
}

export function executeTestPlanScript(id, data = {}) {
  return request.post(`/test-plans/${id}/execute-script`, data)
}

export function getTestPlanScriptOptions(id) {
  return request.get('/test-plans/' + id + '/script-options')
}

export function getTestPlanExecutions(planId, params) {
  return request.get(`/test-plans/${planId}/executions`, { params })
}

export function getTestPlanExecution(executionId) {
  return request.get(`/test-plans/executions/${executionId}`)
}

export function getAllPlanExecutions(params) {
  return request.get('/test-plans/executions', { params })
}

export function cancelPlanExecution(executionId) {
  return request.post(`/test-plans/executions/${executionId}/cancel`)
}

export function notifyPlanExecutionFeishu(executionId) {
  return request.post(`/test-plans/executions/${executionId}/notify-feishu`)
}

export function retryPlanExecution(executionId, data) {
  return request.post(`/test-plans/executions/${executionId}/retry`, data)
}

export function deletePlanExecution(executionId) {
  return request.delete(`/test-plans/executions/${executionId}`)
}


export function uploadAndroidPackage(planId, file) {
  const formData = new FormData()
  formData.append('file', file)
  return request.post(`/test-plans/${planId}/upload-android-package`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' }
  })
}

export function uploadIosPackage(planId, file) {
  const formData = new FormData()
  formData.append('file', file)
  return request.post(`/test-plans/${planId}/upload-ios-package`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' }
  })
}
