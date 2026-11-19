import request from './index'

export function getExecutionMatrix(executionId, deviceIds = null) {
  const params = {}
  if (deviceIds && deviceIds.length > 0) {
    params.device_ids = deviceIds.join(',')
  }
  return request.get(`/reports/execution/${executionId}/matrix`, { params })
}

export function getExecutionSummary(executionId, deviceIds = null) {
  const params = {}
  if (deviceIds && deviceIds.length > 0) {
    params.device_ids = deviceIds.join(',')
  }
  return request.get(`/reports/execution/${executionId}/summary`, { params })
}
