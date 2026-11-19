import request from './index'

/**
 * 获取 Worker 监控大盘数据
 */
export function getWorkerStatus() {
  return request.get('/monitor/worker-status')
}

/**
 * 终止指定任务
 * @param {object} data - { task_id, worker_pid? }
 */
export function terminateTask(data) {
  return request.post('/monitor/terminate-task', data)
}
