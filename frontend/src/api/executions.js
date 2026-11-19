import request from './index'

export function getExecutions(params) {
  return request.get('/executions', { params })
}

export function getExecution(id) {
  return request.get(`/executions/${id}`)
}

export function createExecution(data) {
  return request.post('/executions', data)
}

export function cancelExecution(id) {
  return request.post(`/executions/${id}/cancel`)
}

export function getExecutionDeviceSteps(executionId, executionDeviceId) {
  return request.get(`/executions/${executionId}/devices/${executionDeviceId}/steps`)
}

export function deleteExecution(id) {
  return request.delete(`/executions/${id}`)
}
