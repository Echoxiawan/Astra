<template>
  <div class="modern-ui-page plan-execution-list">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <h1>{{ $t('executionRecord.planExecutions') }}</h1>
        </div>
        <div class="header-actions">
           <el-button size="small" icon="el-icon-refresh" @click="loadData" circle></el-button>
        </div>
      </div>

      <div class="page-card">
        <div class="filter-container">
          <div class="filter-left">
            <el-select 
              v-model="filters.testPlanId" 
              :placeholder="$t('executionRecord.searchTestPlan')" 
              clearable 
              filterable
              remote
              :remote-method="searchTestPlans"
              :loading="planLoading"
              size="small"
              class="filter-item"
              @change="loadData" 
              style="width: 240px"
            >
              <i slot="prefix" class="el-icon-search"></i>
              <el-option v-for="plan in testPlans" :key="plan.id" :label="plan.name" :value="plan.id" />
            </el-select>
            <el-select v-model="filters.status" :placeholder="$t('device.allStatus')" clearable size="small" class="filter-item" @change="loadData">
              <el-option :label="$t('executionRecord.running')" value="running">
                <span style="color: #E6A23C">● {{ $t('executionRecord.running') }}</span>
              </el-option>
              <el-option :label="$t('testPlan.statusCompleted')" value="completed">
                <span style="color: #67C23A">● {{ $t('testPlan.statusCompleted') }}</span>
              </el-option>
              <el-option :label="$t('executionRecord.cancelled')" value="cancelled">
                <span style="color: #F56C6C">● {{ $t('executionRecord.cancelled') }}</span>
              </el-option>
            </el-select>
          </div>
        </div>

        <el-table :data="list" style="width: 100%" v-loading="loading" @row-click="viewDetail">
          <el-table-column prop="id" :label="$t('common.id')" width="80" align="center">
            <template slot-scope="scope">
              <span class="text-muted">#{{ scope.row.id }}</span>
            </template>
          </el-table-column>
          
          <el-table-column prop="test_plan_name" :label="$t('testPlan.title')" show-overflow-tooltip min-width="200">
             <template slot-scope="scope">
               <span class="plan-name-link">{{ scope.row.test_plan_name }}</span>
             </template>
          </el-table-column>
          
          <el-table-column :label="$t('common.status')" width="120" align="center">
            <template slot-scope="scope">
              <span class="status-badge-text" :class="scope.row.status">
                {{ getStatusText(scope.row.status) }}
              </span>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('executionRecord.triggerType')" width="100" align="center">
            <template slot-scope="scope">
              <el-tag size="mini" effect="plain" type="info">{{ getTriggerText(scope.row.trigger_type) }}</el-tag>
            </template>
          </el-table-column>

          <el-table-column :label="$t('executionDetail.executionMode')" width="100" align="center">
            <template slot-scope="scope">
              <el-tag size="mini" :type="scope.row.execution_mode === 'script' ? 'warning' : 'info'">
                {{ scope.row.execution_mode === 'script' ? $t('execution.scriptRun') : $t('execution.aiRun') }}
              </el-tag>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('executionRecord.caseProgress')" width="220" align="center">
            <template slot-scope="scope">
              <div class="progress-cell">
                 <div class="progress-text">
                   <span class="success-text">{{ scope.row.passed_cases }}</span>
                   <span class="divider">/</span>
                   <span class="total-text">{{ scope.row.total_cases }}</span>
                 </div>
                 <el-progress 
                   :percentage="getPassRate(scope.row)" 
                   :color="getPassRateColor(getPassRate(scope.row))"
                   :show-text="false"
                   :stroke-width="4"
                 ></el-progress>
              </div>
            </template>
          </el-table-column>
          
          <el-table-column prop="total_devices" :label="$t('executionRecord.device')" width="80" align="center">
             <template slot-scope="scope">
               <i class="el-icon-mobile-phone text-muted" style="margin-right: 4px"></i>
               <span>{{ scope.row.total_devices }}</span>
             </template>
          </el-table-column>
          
          <el-table-column :label="$t('executionRecord.startTime')" width="160" align="right">
            <template slot-scope="scope">
              <span class="text-muted small">{{ formatTime(scope.row.started_at) }}</span>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('common.actions')" width="200" fixed="right" align="center">
            <template slot-scope="scope">
               <div class="action-group">
                <el-button type="text" size="small" @click.stop="viewDetail(scope.row)">{{ $t('executionRecord.viewDetail') }}</el-button>
                <el-divider direction="vertical"></el-divider>
                <el-button type="text" size="small" @click.stop="viewReport(scope.row)">{{ $t('executionRecord.viewReport') }}</el-button>
                <template v-if="scope.row.status !== 'running'">
                  <el-divider direction="vertical"></el-divider>
                  <el-button type="text" size="small" class="danger" @click.stop="handleDelete(scope.row)">{{ $t('common.delete') }}</el-button>
                </template>
              </div>
            </template>
          </el-table-column>
        </el-table>

        <div class="pagination-wrapper" v-if="total > 0">
          <el-pagination
            background
            layout="total, sizes, prev, pager, next"
            :total="total"
            :page-size="pageSize"
            :page-sizes="[10, 20, 50, 100]"
            :current-page.sync="page"
            @current-change="loadData"
            @size-change="handleSizeChange"
          />
        </div>
      </div>
    </div>

    <!-- 详情弹窗 -->
    <el-dialog 
      :title="detailTitle"
      :visible.sync="detailVisible"
      width="1000px"
      custom-class="modern-dialog large-dialog"
      append-to-body
      top="5vh"
    >
      <div v-loading="detailLoading" class="detail-content">
        <!-- 摘要卡片 -->
        <div class="info-grid-card">
           <div class="info-item">
             <label>{{ $t('common.status') }}</label>
             <div class="value">
                <el-tag :type="getStatusType(execDetail?.status)" v-if="execDetail" size="small">
                  {{ getStatusText(execDetail.status) }}
                </el-tag>
             </div>
           </div>
           <div class="info-item">
             <label>{{ $t('executionRecord.triggerType') }}</label>
             <div class="value">{{ getTriggerText(execDetail?.trigger_type) }}</div>
           </div>
           <div class="info-item">
             <label>{{ $t('executionDetail.executionMode') }}</label>
             <div class="value">
                <el-tag v-if="execDetail" :type="execDetail.execution_mode === 'script' ? 'warning' : 'info'" size="small">
                  {{ execDetail.execution_mode === 'script' ? $t('execution.scriptRun') : $t('execution.aiRun') }}
                </el-tag>
             </div>
           </div>
           <div class="info-item">
             <label>{{ $t('app.appLabel') }}</label>
             <div class="value">{{ execDetail?.app_name || '-' }}</div>
           </div>
           <div class="info-item">
             <label>{{ $t('executionRecord.appLanguage') }}</label>
             <div class="value">{{ getLanguageText(execDetail?.app_language) }}</div>
           </div>
           <div class="info-item full-width">
             <label>{{ $t('executionRecord.versionInfo') }}</label>
             <div class="value">
                <div class="version-row" v-if="execDetail?.android_version_name">
                   <i class="el-icon-mobile text-muted"></i> {{ $t('device.android') }}: {{ execDetail.android_version_name }} ({{ execDetail.android_bundle_id }})
                </div>
                <div class="version-row" v-if="execDetail?.ios_version_name">
                   <i class="el-icon-apple text-muted"></i> {{ $t('device.ios') }}: {{ execDetail.ios_version_name }} ({{ execDetail.ios_bundle_id }})
                </div>
             </div>
           </div>
           <div class="info-item full-width">
              <label>{{ $t('executionRecord.passRate') }}</label>
              <div class="value" style="width: 100%; display: flex; align-items: center; gap: 12px;">
                 <el-progress 
                   :percentage="getPassRate(execDetail)" 
                   :color="getPassRateColor(getPassRate(execDetail))"
                   :stroke-width="12"
                   style="flex: 1; max-width: 300px"
                 />
                 <span class="stats-detail">
                   <span class="success-text">{{ execDetail?.passed_cases }}</span> {{ $t('executionRecord.passedCases') }} / 
                   <span class="danger-text">{{ execDetail?.failed_cases }}</span> {{ $t('executionRecord.failedCases') }} / 
                   <span class="warning-text">{{ execDetail?.skipped_cases }}</span> {{ $t('executionRecord.skippedCases') }} /
                   {{ execDetail?.total_cases }} {{ $t('executionRecord.totalCases') }}
                 </span>
              </div>
           </div>
        </div>

        <!-- 用例-设备矩阵 -->
        <div class="matrix-section">
          <h4>{{ $t('executionRecord.executionMatrix') }}</h4>
          <el-table :data="execDetail?.cases || []" border class="inner-table" max-height="400">
            <el-table-column :label="$t('executionRecord.testCase')" show-overflow-tooltip min-width="250" fixed>
              <template slot-scope="scope">
                <div class="case-cell">
                  <el-tag size="mini" :type="getPriorityType(scope.row.priority)" effect="dark" class="priority-tag">{{ scope.row.priority }}</el-tag>
                  <span class="case-title" :title="scope.row.test_case_title">{{ scope.row.test_case_title }}</span>
                </div>
              </template>
            </el-table-column>
            <el-table-column 
              v-for="device in execDetail?.devices || []"
              :key="device.id"
              :label="device.name"
              width="140"
              align="center"
              show-overflow-tooltip
            >
              <template slot-scope="scope">
                <template v-if="scope.row.devices[device.id]">
                  <el-popover trigger="hover" placement="top" :disabled="scope.row.devices[device.id].status === 'pending'">
                     <div>
                       <p>{{ $t('common.status') }}: {{ getDeviceStatusText(scope.row.devices[device.id].status) }}</p>
                       <p v-if="scope.row.devices[device.id].duration">{{ $t('executionRecord.duration') }}: {{ Math.round(scope.row.devices[device.id].duration) }}s</p>
                     </div>
                     <div slot="reference" class="result-cell" :class="scope.row.devices[device.id].status">
                        <i :class="getResultIcon(scope.row.devices[device.id].status)"></i>
                        <span>{{ getDeviceStatusText(scope.row.devices[device.id].status) }}</span>
                     </div>
                  </el-popover>
                </template>
                <span v-else class="text-muted">-</span>
              </template>
            </el-table-column>
          </el-table>
        </div>

        <!-- 跳过的设备 -->
        <div v-if="execDetail?.skipped_devices?.length > 0" class="skipped-section">
          <el-alert type="warning" :closable="false" show-icon>
            <template slot="title">
              <strong>{{ $t('executionRecord.skippedDevices') }} ({{ $t('device.deviceCount', { count: execDetail.skipped_devices.length }) }})</strong>
            </template>
            <div class="skipped-tags">
              <el-tag 
                v-for="(dev, idx) in execDetail.skipped_devices" 
                :key="idx"
                type="warning"
                size="small"
                effect="plain"
              >
                {{ dev.device_name }} ({{ dev.reason }})
              </el-tag>
            </div>
          </el-alert>
        </div>
      </div>
       <span slot="footer">
        <el-button @click="detailVisible = false" size="small">{{ $t('common.close') }}</el-button>
        <el-button type="primary" @click="viewReport(currentExec)" size="small">{{ $t('executionRecord.viewFullReport') }}</el-button>
      </span>
    </el-dialog>
  </div>
</template>

<script>
import { getAllPlanExecutions, getTestPlanExecution, getTestPlans, deletePlanExecution } from '@/api/testPlans'

export default {
  name: 'PlanExecutionList',
  data() {
    return {
      loading: false,
      list: [],
      testPlans: [],
      planLoading: false,
      total: 0,
      page: 1,
      pageSize: 20,
      filters: {
        testPlanId: null,
        status: null
      },
      detailVisible: false,
      detailLoading: false,
      currentExec: null,
      execDetail: null
    }
  },
  computed: {
    detailTitle() {
      if (!this.currentExec) return this.$t('executionRecord.executionDetail')
      const base = this.$t('executionRecord.executionDetailWithId', { id: this.currentExec.id })
      return this.currentExec.test_plan_name ? `${base} - ${this.currentExec.test_plan_name}` : base
    }
  },
  created() {
    this.loadData()
  },
  methods: {
    async searchTestPlans(query) {
      if (!query || query.length < 1) {
        this.testPlans = []
        return
      }
      this.planLoading = true
      try {
        const res = await getTestPlans({ limit: 20, search: query })
        this.testPlans = res.items || []
      } catch (e) {
        console.error('搜索测试计划失败', e)
      } finally {
        this.planLoading = false
      }
    },
    async loadData() {
      this.loading = true
      try {
        const params = {
          skip: (this.page - 1) * this.pageSize,
          limit: this.pageSize
        }
        if (this.filters.status) params.status = this.filters.status
        if (this.filters.testPlanId) params.test_plan_id = this.filters.testPlanId
        
        const res = await getAllPlanExecutions(params)
        this.list = res.items || []
        this.total = res.total
      } catch (e) {
        console.error('加载失败', e)
        this.$message.error(this.$t('executionRecord.loadFailed'))
      } finally {
        this.loading = false
      }
    },
    async viewDetail(row) {
      this.currentExec = row
      this.detailVisible = true
      this.detailLoading = true
      this.execDetail = null // reset
      try {
        this.execDetail = await getTestPlanExecution(row.id)
      } catch (e) {
        console.error('加载详情失败', e)
        this.$message.error(this.$t('executionRecord.detailLoadFailed'))
      } finally {
        this.detailLoading = false
      }
    },
    handleSizeChange(size) {
      this.pageSize = size
      this.page = 1
      this.loadData()
    },
    viewReport(row) {
      if (!row || !row.id) return
      this.detailVisible = false
      this.$router.push({ path: '/reports', query: { plan_execution_id: row.id } }).catch(err => {
        if (err && err.name !== 'NavigationDuplicated') {
          throw err
        }
      })
    },
    async handleDelete(row) {
      try {
        await this.$confirm(this.$t('common.confirmDelete'), this.$t('common.warning'), { type: 'warning' })
        await deletePlanExecution(row.id)
        this.$message.success(this.$t('common.deleteSuccess'))
        this.loadData()
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
          this.$message.error(this.$t('common.operationFailed'))
        }
      }
    },
    getStatusType(status) {
      const map = { running: 'warning', completed: 'success', cancelled: 'danger', draft: 'info' }
      return map[status] || 'info'
    },
    getStatusText(status) {
      const map = { 
        running: this.$t('executionRecord.running'), 
        completed: this.$t('testPlan.statusCompleted'), 
        failed: this.$t('executionRecord.failed'),
        cancelled: this.$t('executionRecord.cancelled'), 
        draft: this.$t('testCase.statusDraft') 
      }
      return map[status] || status
    },
    getTriggerText(type) {
      const map = { 
        manual: this.$t('executionRecord.triggerManual'), 
        schedule: this.$t('executionRecord.triggerSchedule'), 
        api: 'API' 
      }
      return map[type] || type
    },
    getPriorityType(priority) {
      const map = { P0: 'danger', P1: 'warning', P2: 'info', P3: 'info', P4: 'info' }
      return map[priority] || 'info'
    },
    getDeviceStatusType(status) {
      const map = { success: 'success', failed: 'danger', skipped: 'warning', running: 'warning', pending: 'info' }
      return map[status] || 'info'
    },
    getDeviceStatusText(status) {
      const map = { 
        success: this.$t('executionRecord.passed'), 
        failed: this.$t('common.failed'), 
        skipped: this.$t('executionRecord.skippedCases'),
        running: this.$t('executionRecord.running'), 
        pending: this.$t('executionRecord.pending') 
      }
      return map[status] || status
    },
    getResultIcon(status) {
       const map = { success: 'el-icon-check', failed: 'el-icon-close', skipped: 'el-icon-minus', running: 'el-icon-loading', pending: 'el-icon-more' }
       return map[status] || ''
    },
    getPassRate(exec) {
      if (!exec) return 0
      const executed = Number(exec.passed_cases || 0) + Number(exec.failed_cases || 0)
      if (!executed) return 0
      return Math.round((Number(exec.passed_cases || 0) / executed) * 100)
    },
    getPassRateColor(rate) {
      if (rate >= 90) return '#67C23A'
      if (rate >= 60) return '#E6A23C'
      return '#F56C6C'
    },
    formatTime(time) {
      if (!time) return '-'
      const locale = this.$i18n.locale === 'zh' ? 'zh-CN' : 'en-US'
      return new Date(time).toLocaleString(locale, { hour12: false })
    },
    getLanguageText(lang) {
      if (!lang) return '-'
      const map = {
        chinese: this.$t('execution.chinese'),
        english: this.$t('execution.english'),
        arabic: this.$t('execution.arabic')
      }
      return map[lang.toLowerCase()] || lang
    }
  }
}
</script>

<style lang="scss" scoped>
.plan-name-link {
  font-weight: 500;
  color: #303133;
}

.status-badge-text {
  font-weight: 500;
  &.running { color: #E6A23C; }
  &.completed { color: #67C23A; }
  &.cancelled { color: #F56C6C; }
}

.progress-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
  .progress-text {
    display: flex;
    justify-content: center;
    gap: 4px;
    font-size: 13px;
    .success-text { color: #67C23A; font-weight: 500; }
    .total-text { color: #909399; }
    .divider { color: #DCDFE6; }
  }
}

.stats-detail {
  .success-text { color: #67C23A; font-weight: 500; }
  .danger-text { color: #F56C6C; font-weight: 500; }
  .warning-text { color: #E6A23C; font-weight: 500; }
}


/* Detail Styles */
.info-grid-card {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 16px;
  background: #f8f9fa;
  padding: 20px;
  border-radius: 8px;
  border: 1px solid #ebeef5;
  margin-bottom: 24px;

  .info-item {
    display: flex;
    flex-direction: column;
    gap: 6px;
    label { font-size: 12px; color: #909399; }
    .value { font-size: 14px; color: #303133; font-weight: 500; }
    &.full-width { grid-column: span 2; }
  }
  
  .version-row {
    font-family: 'SF Mono', monospace;
    font-size: 13px;
    margin-bottom: 4px;
    color: #606266;
  }
}

.matrix-section {
  h4 {
    margin: 0 0 12px 0;
    font-size: 16px;
    color: #303133;
    border-left: 4px solid #409EFF;
    padding-left: 10px;
  }
}

.case-cell {
  display: flex;
  align-items: center;
  gap: 8px;
  .priority-tag { font-family: 'SF Mono'; font-weight: bold; width: 24px; text-align: center; padding: 0; }
  .case-title { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
}

.result-cell {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 12px;
  cursor: default;
  
  &.success { color: #67C23A; background: #f0f9eb; }
  &.failed { color: #F56C6C; background: #fef0f0; }
  &.running { color: #E6A23C; background: #fdf6ec; }
  &.pending { color: #909399; background: #f4f4f5; }
}

.skipped-section {
  margin-top: 24px;
  .skipped-tags {
    margin-top: 8px;
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
}
</style>
