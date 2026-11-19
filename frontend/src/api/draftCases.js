import request from './index'

/**
 * 草稿用例 API
 */

// 获取草稿列表
export function getDraftCases(params) {
    return request.get('/draft-cases', { params })
}

// 获取单个草稿
export function getDraftCase(id) {
    return request.get(`/draft-cases/${id}`)
}

// 更新草稿
export function updateDraftCase(id, data) {
    return request.put(`/draft-cases/${id}`, data)
}

// 删除草稿
export function deleteDraftCase(id) {
    return request.delete(`/draft-cases/${id}`)
}

// 批量删除草稿
export function batchDeleteDrafts(ids) {
    return request.post('/draft-cases/batch-delete', { ids })
}

// 批量更新草稿（优先级、关联应用、关联模块）
export function batchUpdateDrafts(data) {
    return request.post('/draft-cases/batch-update', data)
}

// 提交草稿（校验并入库）
export function submitDrafts(data) {
    return request.post('/draft-cases/submit', data)
}
