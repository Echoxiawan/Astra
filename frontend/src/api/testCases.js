import request from './index'

export function getTestCases(params) {
  return request.get('/test-cases', { params })
}

export function getTestCase(id) {
  return request.get(`/test-cases/${id}`)
}

export function getAppiumScriptDownload(id, platform, language) {
  return request.get('/test-cases/' + id + '/appium-script/' + platform + '/download', {
    params: { language },
    responseType: 'blob'
  })
}

export function executeTestCaseScript(id, data) {
  return request.post(`/test-cases/${id}/execute-script`, data)
}

export function createTestCase(data) {
  return request.post('/test-cases', data)
}

export function updateTestCase(id, data) {
  return request.put(`/test-cases/${id}`, data)
}

export function deleteTestCase(id) {
  return request.delete(`/test-cases/${id}`)
}

// 导入功能 API
export function importPreview(file, useAi = false) {
  const formData = new FormData()
  formData.append('file', file)
  return request.post(`/test-cases/import/preview?use_ai=${useAi}`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' }
  })
}

export function importConfirm(testCases, appId = null, moduleId = null) {
  return request.post('/test-cases/import/confirm', testCases, {
    params: { app_id: appId, module_id: moduleId }
  })
}

export function getImportFormats() {
  return request.get('/test-cases/import/formats')
}

// 录制用例导入：仅解析返回草稿数据，不写入数据库
export function parseRecordedCases(file) {
  const formData = new FormData()
  formData.append('file', file)
  return request.post('/test-cases/import/parse', formData, {
    headers: { 'Content-Type': 'multipart/form-data' }
  })
}

// 录制用例草稿提交入库
export function submitRecordedCases(testCases) {
  return request.post('/test-cases/import/submit', testCases)
}

// 导入外部脚本（前端已完成 PLAN → CASE 转换）
export function importAppiumScript(caseId, payload) {
  return request.post(`/test-cases/${caseId}/appium-script/import`, payload)
}

// 上传期望结果图片
export function uploadExpectedImage(file) {
  const formData = new FormData()
  formData.append('file', file)
  return request.post('/test-cases/upload-image', formData, {
    headers: { 'Content-Type': 'multipart/form-data' }
  })
}

// 批量更新用例
export function batchUpdateTestCases(data) {
  return request.post('/test-cases/batch-update', data)
}

// 批量删除用例
export function batchDeleteTestCases(data) {
  return request.post('/test-cases/batch-delete', data)
}
