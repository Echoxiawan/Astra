<template>
  <div class="monitor-page">
    <!-- 顶部工具栏 -->
    <div class="monitor-toolbar">
      <span class="page-title">
        <i class="el-icon-monitor"></i> {{ $t('workerMonitor.title') }}
      </span>
      <div class="toolbar-right">
        <span v-if="lastUpdated" class="last-updated">
          <i class="el-icon-time"></i> {{ lastUpdated }}
        </span>
        <el-button
          size="small"
          :type="autoRefresh ? 'success' : 'default'"
          :icon="autoRefresh ? 'el-icon-video-pause' : 'el-icon-video-play'"
          @click="toggleAutoRefresh"
          plain
        >{{ autoRefresh ? $t('workerMonitor.autoRefreshStop') : $t('workerMonitor.autoRefreshStart') }}</el-button>
        <el-button size="small" icon="el-icon-refresh" @click="fetchData" :loading="loading">{{ $t('workerMonitor.refresh') }}</el-button>
      </div>
    </div>

    <!-- 骨架屏 -->
    <div v-if="loading && !data" class="skeleton-wrap">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else-if="data">
      <!-- 汇总卡片 -->
      <div class="summary-cards">
        <div class="stat-card" :class="data.summary.total_pending_exec_devices > 10 ? 'orange' : 'green'">
          <div class="stat-icon"><i class="el-icon-time"></i></div>
          <div class="stat-body">
            <div class="stat-value">{{ data.summary.total_pending_exec_devices }}</div>
            <div class="stat-label">{{ $t('workerMonitor.pendingDevices') }}</div>
          </div>
        </div>
        <div class="stat-card blue">
          <div class="stat-icon"><i class="el-icon-loading"></i></div>
          <div class="stat-body">
            <div class="stat-value">{{ data.summary.total_running_exec_devices }}</div>
            <div class="stat-label">{{ $t('workerMonitor.runningDevices') }}</div>
          </div>
        </div>
        <div class="stat-card" :class="data.summary.total_queued > 0 ? 'orange' : 'green'">
          <div class="stat-icon"><i class="el-icon-receiving"></i></div>
          <div class="stat-body">
            <div class="stat-value">{{ data.summary.total_queued }}</div>
            <div class="stat-label">{{ $t('workerMonitor.queuedTasks') }}</div>
          </div>
        </div>
        <div class="stat-card blue">
          <div class="stat-icon"><i class="el-icon-s-grid"></i></div>
          <div class="stat-body">
            <div class="stat-value">{{ data.summary.total_active_tasks }}</div>
            <div class="stat-label">{{ $t('workerMonitor.activeTasks') }}</div>
          </div>
        </div>
        <div class="stat-card" :class="data.devices.online_busy > 0 ? 'blue' : 'green'">
          <div class="stat-icon"><i class="el-icon-mobile-phone"></i></div>
          <div class="stat-body">
            <div class="stat-value">{{ data.devices.online_busy }} / {{ data.devices.online_busy + data.devices.online_idle }}</div>
            <div class="stat-label">{{ $t('workerMonitor.deviceUsageOnline') }}</div>
          </div>
        </div>
      </div>

      <el-row :gutter="20" style="margin-top: 20px;">
        <!-- 左列：{{ $t('workerMonitor.workerStatus') }} -->
        <el-col :span="15">
          <el-card class="monitor-card" shadow="never">
            <div slot="header" class="card-header">
              <span><i class="el-icon-s-grid"></i> {{ $t('workerMonitor.workerStatus') }}</span>
              <el-tag v-if="!data.workers_ok" type="danger" size="mini">{{ $t('workerMonitor.connectionFailed') }}</el-tag>
              <el-tag v-else type="success" size="mini">{{ $t('workerMonitor.normal') }}</el-tag>
            </div>

            <div v-if="Object.keys(data.workers).length === 0" class="empty-hint">
              <i class="el-icon-warning-outline"></i> {{ $t('workerMonitor.workerUnavailable') }}
            </div>

            <div v-for="(worker, name) in data.workers" :key="name" class="worker-block">
              <div class="worker-header">
                <span class="worker-name">{{ formatWorkerName(name) }}</span>
                <div class="worker-stats">
                  <el-tag size="mini" type="primary">{{ $t('workerMonitor.active', { count: worker.active_count }) }}</el-tag>
                  <el-tag size="mini" type="info">{{ $t('workerMonitor.reserved', { count: worker.reserved_count }) }}</el-tag>
                </div>
              </div>

              <!-- {{ $t('workerMonitor.concurrencySlots') }}进度条 -->
              <div class="concurrency-bar" v-if="worker.max_concurrency > 0">
                <div class="bar-label">
                  <span>{{ $t('workerMonitor.concurrencySlots') }}</span>
                  <span>{{ worker.active_count }} / {{ worker.max_concurrency }}</span>
                </div>
                <el-progress
                  :percentage="Math.min(Math.round(worker.active_count / worker.max_concurrency * 100), 100)"
                  :status="getProgressStatus(worker.active_count, worker.max_concurrency)"
                  :stroke-width="10"
                  :show-text="false"
                />
              </div>

              <!-- 活跃任务表格 -->
              <el-table
                v-if="worker.active_tasks.length > 0"
                :data="worker.active_tasks"
                size="mini"
                stripe
                class="task-table"
              >
                <el-table-column :label="$t('workerMonitor.task')" min-width="130">
                  <template slot-scope="{row}">
                    <div class="task-name-cell">
                      <i class="el-icon-loading" style="color:#409EFF;margin-right:4px;"></i>
                      <span class="task-name-text">{{ row.task_name }}</span>
                    </div>
                    <div class="task-id-text">{{ row.task_id_short }}</div>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('workerMonitor.businessInfo')" min-width="180">
                  <template slot-scope="{row}">
                    <!-- execute_test_on_device -->
                    <template v-if="row.exec_device_id">
                      <div class="biz-line">
                        <span class="biz-label">{{ $t('workerMonitor.device') }}</span>
                        <span class="biz-value">{{ row.device_name || row.device_id || '-' }}</span>
                      </div>
                      <div class="biz-line">
                        <span class="biz-label">{{ $t('workerMonitor.case') }}</span>
                        <span class="biz-value">{{ row.test_case_name || '-' }}</span>
                      </div>
                      <div class="biz-line">
                        <span class="biz-label">ExecDevice</span>
                        <span class="biz-value">#{{ row.exec_device_id }}</span>
                      </div>
                    </template>
                    <!-- prepare_plan_packages -->
                    <template v-else-if="row.plan_id">
                      <div class="biz-line">
                        <span class="biz-label">{{ $t('workerMonitor.planId') }}</span>
                        <span class="biz-value">#{{ row.plan_id }}</span>
                      </div>
                    </template>
                    <!-- 其他任务 -->
                    <template v-else>
                      <span class="biz-args" v-if="row.args && row.args.length">
                        args: {{ row.args.join(', ') }}
                      </span>
                      <span v-else style="color:#c0c4cc;">—</span>
                    </template>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('workerMonitor.runningDuration')" width="90" align="center">
                  <template slot-scope="{row}">
                    <el-tag size="mini" type="info">{{ $t('workerMonitor.minutes', { count: row.running_minutes }) }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="PID" width="60" align="center">
                  <template slot-scope="{row}">
                    <span style="font-size:11px;color:#909399;">{{ row.worker_pid || '-' }}</span>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('workerMonitor.operation')" width="80" align="center">
                  <template slot-scope="{row}">
                    <el-button
                      size="mini"
                      type="danger"
                      plain
                      icon="el-icon-close"
                      :loading="terminatingIds[row.task_id]"
                      @click="confirmTerminate(row)"
                    >{{ $t('workerMonitor.terminate') }}</el-button>
                  </template>
                </el-table-column>
              </el-table>
              <div v-else class="no-tasks">{{ $t('workerMonitor.noActiveTasks') }}</div>

              <!-- 预取任务（简要） -->
              <div v-if="worker.reserved_tasks && worker.reserved_tasks.length > 0" class="reserved-hint">
                <i class="el-icon-s-order"></i>
                {{ $t('workerMonitor.reservedWaiting', { tasks: worker.reserved_tasks.map(t => t.task_name).join(', ') }) }}
                {{ $t('workerMonitor.totalCount', { count: worker.reserved_count }) }}
              </div>
            </div>
          </el-card>
        </el-col>

        <!-- 右列：队列 + 设备 + 执行分布 -->
        <el-col :span="9">
          <!-- Redis 队列 -->
          <el-card class="monitor-card" shadow="never">
            <div slot="header" class="card-header">
              <span><i class="el-icon-s-order"></i> {{ $t('workerMonitor.redisQueueBacklog') }}</span>
              <el-tag v-if="!data.queues_ok" type="danger" size="mini">{{ $t('workerMonitor.connectionFailed') }}</el-tag>
              <el-tag v-else type="success" size="mini">{{ $t('workerMonitor.normal') }}</el-tag>
            </div>
            <div class="queue-list">
              <div v-for="(count, qname) in data.queues" :key="qname" class="queue-item">
                <div class="queue-name">
                  <i class="el-icon-s-fold"></i>
                  <span>{{ qname }}</span>
                  <el-tag size="mini" :type="getQueueTagType(count)">{{ $t('workerMonitor.items', { count: count >= 0 ? count : '?' }) }}</el-tag>
                </div>
                <el-progress
                  v-if="count >= 0"
                  :percentage="Math.min(count * 5, 100)"
                  :status="count > 10 ? 'exception' : count > 3 ? 'warning' : 'success'"
                  :show-text="false"
                  :stroke-width="8"
                />
              </div>
            </div>
          </el-card>

          <!-- {{ $t('workerMonitor.deviceStatus') }} -->
          <el-card class="monitor-card" shadow="never" style="margin-top:16px;">
            <div slot="header" class="card-header">
              <span><i class="el-icon-mobile-phone"></i> {{ $t('workerMonitor.deviceStatus') }}</span>
            </div>
            <div class="device-stats">
              <div class="device-row">
                <span class="device-label"><i class="dot dot-green"></i> {{ $t('workerMonitor.onlineIdle') }}</span>
                <span class="device-count green">{{ data.devices.online_idle }}</span>
              </div>
              <div class="device-row">
                <span class="device-label"><i class="dot dot-blue"></i> {{ $t('workerMonitor.onlineBusy') }}</span>
                <span class="device-count blue">{{ data.devices.online_busy }}</span>
              </div>
              <div class="device-row">
                <span class="device-label"><i class="dot dot-gray"></i> {{ $t('workerMonitor.offline') }}</span>
                <span class="device-count gray">{{ data.devices.offline }}</span>
              </div>
              <div class="device-row total">
                <span class="device-label">{{ $t('workerMonitor.total') }}</span>
                <span class="device-count">{{ data.devices.total }}</span>
              </div>
            </div>
            <div v-if="data.devices.total > 0" style="margin-top:12px;">
              <div class="bar-label" style="margin-bottom:6px;font-size:12px;color:#606266;">
                <span>{{ $t('workerMonitor.deviceUtilization') }}</span>
                <span>{{ $t('workerMonitor.onlineCount', { busy: data.devices.online_busy, online: data.devices.online_busy + data.devices.online_idle }) }}</span>
              </div>
              <el-progress :percentage="deviceUtilization" :stroke-width="12" />
            </div>
          </el-card>

          <!-- 执行状态分布 -->
          <el-card class="monitor-card" shadow="never" style="margin-top:16px;">
            <div slot="header" class="card-header">
              <span><i class="el-icon-data-analysis"></i> {{ $t('workerMonitor.executionDistribution') }}</span>
            </div>
            <div class="exec-stats">
              <div class="exec-item pending">
                <div class="exec-num">{{ data.executions.pending }}</div>
                <div class="exec-lbl">{{ $t('workerMonitor.pending') }}</div>
              </div>
              <div class="exec-sep"></div>
              <div class="exec-item running">
                <div class="exec-num">{{ data.executions.running }}</div>
                <div class="exec-lbl">{{ $t('workerMonitor.running') }}</div>
              </div>
            </div>
          </el-card>
        </el-col>
      </el-row>
    </template>

    <!-- 加载失败 -->
    <div v-else-if="error" class="error-state">
      <i class="el-icon-warning-outline"></i>
      <p>{{ $t('workerMonitor.loadFailed', { error }) }}</p>
      <el-button size="small" @click="fetchData">{{ $t('workerMonitor.retry') }}</el-button>
    </div>
  </div>
</template>

<script>
import { getWorkerStatus, terminateTask } from '@/api/monitor'

export default {
  name: 'WorkerMonitor',
  data() {
    return {
      data: null,
      loading: false,
      error: null,
      lastUpdated: null,
      autoRefresh: true,
      refreshTimer: null,
      REFRESH_INTERVAL: 30000,
      terminatingIds: {}  // task_id → boolean 控制loading状态
    }
  },
  computed: {
    deviceUtilization() {
      if (!this.data) return 0
      const total = this.data.devices.online_busy + this.data.devices.online_idle
      if (total === 0) return 0
      return Math.round(this.data.devices.online_busy / total * 100)
    }
  },
  created() {
    this.fetchData()
    if (this.autoRefresh) this.startTimer()
  },
  beforeDestroy() {
    this.stopTimer()
  },
  methods: {
    async fetchData() {
      this.loading = true
      this.error = null
      try {
        const res = await getWorkerStatus()
        this.data = res
        this.lastUpdated = res.generated_at
      } catch (e) {
        this.error = e.message || this.$t('workerMonitor.requestFailed')
      } finally {
        this.loading = false
      }
    },
    toggleAutoRefresh() {
      this.autoRefresh = !this.autoRefresh
      if (this.autoRefresh) {
        this.startTimer()
      } else {
        this.stopTimer()
      }
    },
    startTimer() {
      this.stopTimer()
      this.refreshTimer = setInterval(() => { this.fetchData() }, this.REFRESH_INTERVAL)
    },
    stopTimer() {
      if (this.refreshTimer) {
        clearInterval(this.refreshTimer)
        this.refreshTimer = null
      }
    },
    formatWorkerName(name) {
      const part = name.split('@')[0]
      return part.replace(/-/g, ' ').replace(/\b\w/g, c => c.toUpperCase())
    },
    getProgressStatus(active, max) {
      const ratio = active / max
      if (ratio >= 0.9) return 'exception'
      if (ratio >= 0.7) return 'warning'
      return ''
    },
    getQueueTagType(count) {
      if (count < 0) return 'info'
      if (count > 10) return 'danger'
      if (count > 3) return 'warning'
      return 'success'
    },
    confirmTerminate(task) {
      const label = task.device_name
        ? this.$t('workerMonitor.terminateDeviceLabel', { name: task.device_name, id: task.exec_device_id })
        : this.$t('workerMonitor.terminateTaskLabel', { id: task.task_id_short })
      this.$confirm(
        this.$t('workerMonitor.terminateConfirm', { label }),
        this.$t('workerMonitor.terminateTitle'),
        {
          confirmButtonText: this.$t('workerMonitor.terminateConfirmButton'),
          cancelButtonText: this.$t('common.cancel'),
          type: 'warning',
          confirmButtonClass: 'el-button--danger'
        }
      ).then(() => {
        this.doTerminate(task)
      }).catch(() => {})
    },
    async doTerminate(task) {
      this.$set(this.terminatingIds, task.task_id, true)
      try {
        await terminateTask({
          task_id: task.task_id,
          worker_pid: task.worker_pid || null,
          exec_device_id: task.exec_device_id || null  // 传入业务ID用于清理DB和释放设备
        })
        this.$message.success(this.$t('workerMonitor.terminateSuccess'))
        setTimeout(() => this.fetchData(), 3000)
      } catch (e) {
        this.$message.error(this.$t('workerMonitor.terminateFailed', { message: e.message }))
      } finally {
        this.$set(this.terminatingIds, task.task_id, false)
      }
    }
  }
}
</script>

<style lang="scss" scoped>
.monitor-page {
  font-family: 'Inter', 'PingFang SC', sans-serif;
}

.monitor-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 20px;

  .page-title {
    font-size: 18px;
    font-weight: 600;
    color: #1b2532;
    i { margin-right: 6px; color: #2a9d8f; }
  }
  .toolbar-right { display: flex; align-items: center; gap: 10px; }
  .last-updated { font-size: 12px; color: #909399; }
}

.summary-cards {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 16px;
  margin-bottom: 4px;
}

.stat-card {
  background: #fff;
  border-radius: 12px;
  padding: 18px 20px;
  display: flex;
  align-items: center;
  gap: 14px;
  border: 1.5px solid #eaeaea;
  transition: box-shadow 0.2s, transform 0.2s;
  &:hover { box-shadow: 0 4px 20px rgba(0,0,0,0.08); transform: translateY(-2px); }

  .stat-icon {
    width: 44px; height: 44px; border-radius: 10px;
    display: flex; align-items: center; justify-content: center;
    font-size: 22px;
    background: rgba(42,157,143,0.1); color: #2a9d8f; flex-shrink: 0;
  }
  .stat-value { font-size: 26px; font-weight: 700; line-height: 1; color: #1b2532; }
  .stat-label { font-size: 12px; color: #909399; margin-top: 4px; }

  &.orange { border-color: #fde9d0; .stat-icon { background: rgba(230,162,60,0.1); color: #E6A23C; } }
  &.green { border-color: #d4edda; .stat-icon { background: rgba(103,194,58,0.1); color: #67C23A; } }
  &.blue { border-color: #d0e9ff; .stat-icon { background: rgba(64,158,255,0.1); color: #409EFF; } }
}

.monitor-card {
  border-radius: 12px;
  border: 1.5px solid #eaeaea;
  .card-header {
    display: flex; align-items: center; justify-content: space-between;
    font-weight: 600; font-size: 14px; color: #303133;
    i { margin-right: 6px; color: #2a9d8f; }
  }
}

.worker-block {
  padding: 14px 0;
  border-bottom: 1px solid #f0f0f0;
  &:last-child { border-bottom: none; }
}

.worker-header {
  display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px;
  .worker-name { font-weight: 600; font-size: 13px; color: #303133; }
  .worker-stats { display: flex; gap: 6px; }
}

.concurrency-bar {
  margin-bottom: 10px;
  .bar-label {
    display: flex; justify-content: space-between;
    font-size: 11px; color: #909399; margin-bottom: 4px;
  }
}

/* 任务表格 */
.task-table {
  border-radius: 8px;
  overflow: hidden;
  margin-top: 4px;
}

.task-name-cell { display: flex; align-items: center; }
.task-name-text { font-weight: 500; font-size: 12px; color: #303133; }
.task-id-text { font-size: 10px; color: #c0c4cc; margin-top: 2px; margin-left: 16px; }

/* 业务信息 */
.biz-line {
  display: flex; align-items: center; gap: 4px;
  font-size: 12px; line-height: 1.6;
}
.biz-label {
  background: #f0f4ff; color: #409EFF;
  border-radius: 3px; padding: 0 4px;
  font-size: 10px; flex-shrink: 0;
}
.biz-value { color: #303133; font-size: 12px; }
.biz-args { font-size: 11px; color: #909399; }

.reserved-hint {
  font-size: 12px; color: #909399;
  margin-top: 8px; padding: 6px 10px;
  background: #f9f9f9; border-radius: 6px;
  i { margin-right: 4px; }
}

.no-tasks, .empty-hint {
  font-size: 13px; color: #c0c4cc; text-align: center; padding: 16px 0;
}

.queue-list { display: flex; flex-direction: column; gap: 14px; }
.queue-item {
  .queue-name {
    display: flex; align-items: center; gap: 6px;
    font-size: 13px; color: #303133; margin-bottom: 6px;
    i { color: #909399; } span { flex: 1; }
  }
}

.device-stats { display: flex; flex-direction: column; gap: 0; }
.device-row {
  display: flex; align-items: center; justify-content: space-between;
  padding: 8px 0; border-bottom: 1px solid #f5f5f5; font-size: 13px;
  &.total { border-bottom: none; font-weight: 600; padding-top: 10px; }
}
.device-label { display: flex; align-items: center; gap: 8px; color: #606266; }
.device-count { font-weight: 700; font-size: 16px; color: #303133;
  &.green { color: #67C23A; } &.blue { color: #409EFF; } &.gray { color: #C0C4CC; }
}

.dot {
  width: 8px; height: 8px; border-radius: 50%; display: inline-block;
  &.dot-green { background: #67C23A; }
  &.dot-blue { background: #409EFF; }
  &.dot-gray { background: #C0C4CC; }
}

.bar-label { display: flex; justify-content: space-between; }

.exec-stats { display: flex; align-items: center; justify-content: space-around; padding: 10px 0; }
.exec-item {
  text-align: center;
  .exec-num { font-size: 32px; font-weight: 700; line-height: 1; }
  .exec-lbl { font-size: 12px; color: #909399; margin-top: 6px; }
  &.pending .exec-num { color: #E6A23C; }
  &.running .exec-num { color: #409EFF; }
}
.exec-sep { width: 1px; height: 50px; background: #eaeaea; }

.skeleton-wrap { padding: 20px; }
.error-state {
  text-align: center; padding: 60px 0; color: #909399; font-size: 14px;
  i { font-size: 40px; display: block; margin-bottom: 10px; color: #F56C6C; }
}
</style>
