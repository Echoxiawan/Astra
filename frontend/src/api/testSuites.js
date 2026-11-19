/**
 * 测试套件 API
 */
import request from '@/api'

// 获取测试套件列表
export function getTestSuites(params) {
    return request.get('/test-suites', { params })
}

// 获取单个套件详情
export function getTestSuite(id) {
    return request.get(`/test-suites/${id}`)
}

// 创建套件
export function createTestSuite(data) {
    return request.post('/test-suites', data)
}

// 更新套件
export function updateTestSuite(id, data) {
    return request.put(`/test-suites/${id}`, data)
}

// 删除套件
export function deleteTestSuite(id) {
    return request.delete(`/test-suites/${id}`)
}

// 获取套件关联的用例（支持分页）
export function getSuiteCases(suiteId, params = {}) {
    return request.get(`/test-suites/${suiteId}/cases`, { params })
}

// 添加用例到套件
export function addCaseToSuite(suiteId, caseId) {
    return request.post(`/test-suites/${suiteId}/cases/${caseId}`)
}

// 从套件移除单个用例
export function removeCaseFromSuite(suiteId, caseId) {
    return request.delete(`/test-suites/${suiteId}/cases/${caseId}`)
}

// 从套件批量移除用例
export function batchRemoveCasesFromSuite(suiteId, caseIds) {
    return request.delete(`/test-suites/${suiteId}/cases`, { data: { case_ids: caseIds } })
}
