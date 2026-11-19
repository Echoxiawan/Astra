<template>
  <div class="modern-ui-page test-plan-list">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <h1>{{ $t('testPlan.title') }}</h1>
        </div>
        <div class="header-actions">
          <el-button type="primary" icon="el-icon-plus" size="small" @click="openCreateDialog" shadow>{{ $t('testPlan.addPlan') }}</el-button>
        </div>
      </div>

      <div class="page-card">
        <div class="filter-container">
          <div class="filter-left">
             <el-select v-model="filters.app_id" :placeholder="$t('testCase.selectProduct')" size="small" class="filter-item" @change="loadData">
              <el-option v-for="app in apps" :key="app.id" :label="app.name" :value="app.id">
                <span style="float: left">{{ app.name }}</span>
                <span style="float: right; color: #8492a6; font-size: 12px; margin-left: 8px">{{ $t('common.id') }}:{{ app.id }}</span>
              </el-option>
            </el-select>
            <el-select v-model="filters.status" :placeholder="$t('device.allStatus')" clearable size="small" class="filter-item" @change="loadData">
              <el-option :label="$t('testCase.statusDraft')" value="draft" />
              <el-option :label="$t('testPlan.statusReady')" value="ready" />
              <el-option :label="$t('executionRecord.running')" value="running" />
              <el-option :label="$t('testPlan.statusCompleted')" value="completed" />
              <el-option :label="$t('executionRecord.cancelled')" value="cancelled" />
            </el-select>
          </div>
          <div class="filter-right">
             <el-button icon="el-icon-refresh" size="small" circle @click="loadData"></el-button>
          </div>
        </div>

        <el-table :data="plans" v-loading="loading" style="width: 100%">
          <el-table-column prop="id" :label="$t('common.id')" width="80" align="center">
            <template slot-scope="scope">
              <span class="text-muted">#{{ scope.row.id }}</span>
            </template>
          </el-table-column>
          
          <el-table-column prop="name" :label="$t('testPlan.planName')" show-overflow-tooltip min-width="180">
            <template slot-scope="scope">
              <span class="plan-name">{{ scope.row.name }}</span>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('testPlan.relatedVersion')" show-overflow-tooltip min-width="220">
            <template slot-scope="scope">
              <div class="version-tags">
                <el-tag v-if="scope.row.android_version_name" size="mini" type="success" effect="plain">
                  <i class="el-icon-mobile"></i> {{ scope.row.android_version_name }}
                </el-tag>
                <el-tag v-if="scope.row.ios_version_name" size="mini" type="info" effect="plain">
                  <i class="el-icon-apple"></i> {{ scope.row.ios_version_name }}
                </el-tag>
                <span v-if="!scope.row.android_version_name && !scope.row.ios_version_name" class="text-muted">-</span>
              </div>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('testPlan.suiteDevice')" width="140" align="center">
            <template slot-scope="scope">
               <div class="stats-row">
                 <el-tooltip :content="$t('testPlan.suiteCount')" placement="top">
                    <span class="stat-item"><i class="el-icon-folder"></i> {{ scope.row.suite_count != null ? scope.row.suite_count : scope.row.case_count }}</span>
                 </el-tooltip>
                 <el-divider direction="vertical"></el-divider>
                 <el-tooltip :content="$t('testPlan.deviceCount')" placement="top">
                    <span class="stat-item"><i class="el-icon-mobile-phone"></i> {{ scope.row.device_count }}</span>
                 </el-tooltip>
               </div>
            </template>
          </el-table-column>
          
          <el-table-column prop="status" :label="$t('common.status')" width="100" align="center">
            <template slot-scope="scope">
              <span class="status-dot" :class="getStatusType(scope.row.status)"></span>
              <span class="status-text">{{ getStatusText(scope.row.status) }}</span>
            </template>
          </el-table-column>
          
          <el-table-column prop="created_at" :label="$t('common.createTime')" width="160" align="right">
            <template slot-scope="scope">
              <span class="text-muted small">{{ formatTime(scope.row.created_at) }}</span>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('common.actions')" width="370" align="center" fixed="right">
            <template slot-scope="scope">
              <div class="action-group">
                <el-button type="text" size="small" icon="el-icon-edit" @click="openEditDialog(scope.row)">{{ $t('common.edit') }}</el-button>
                <el-divider direction="vertical"></el-divider>
                 <el-button 
                   type="text" 
                   size="small" 
                   :class="scope.row.status === 'running' ? 'text-muted' : 'primary-text'"
                   icon="el-icon-video-play" 
                   @click="openExecuteDialog(scope.row)" 
                   :disabled="scope.row.status === 'running'"
                 >
                   {{ $t('common.run') }}
                 </el-button>
                 <el-divider direction="vertical"></el-divider>
                 <el-button
                   type="text"
                   size="small"
                   icon="el-icon-document-checked"
                   @click="openExecuteDialog(scope.row, 'script')"
                   :disabled="scope.row.status === 'running'"
                 >{{ $t('execution.scriptRun') }}</el-button>
                 <template v-if="scope.row.status === 'running'">
                   <el-divider direction="vertical"></el-divider>
                   <el-button
                     type="text"
                     size="small"
                     class="danger"
                     icon="el-icon-video-pause"
                     :loading="cancellingIds[scope.row.id]"
                     @click="handleCancelExecution(scope.row)"
                   >{{ $t('report.cancelExecution') }}</el-button>
                 </template>
                <el-divider direction="vertical"></el-divider>
                <el-dropdown trigger="click" @command="handleMoreCommand($event, scope.row)">
                  <el-button type="text" size="small">
                    {{ $t('common.more') }}<i class="el-icon-arrow-down el-icon--right"></i>
                  </el-button>
                  <el-dropdown-menu slot="dropdown">
                    <el-dropdown-item command="copy" icon="el-icon-document-copy">{{ $t('common.copy') }}</el-dropdown-item>
                    <el-dropdown-item command="delete" icon="el-icon-delete" divided>{{ $t('common.delete') }}</el-dropdown-item>
                  </el-dropdown-menu>
                </el-dropdown>
              </div>
            </template>
          </el-table-column>
        </el-table>

        <div class="pagination-wrapper" v-if="total > 0">
          <el-pagination
            @current-change="handlePageChange"
            @size-change="handleSizeChange"
            :current-page="page"
            :page-size="pageSize"
            :page-sizes="[10, 20, 50, 100]"
            :total="total"
            layout="total, sizes, prev, pager, next"
            background
          />
        </div>
      </div>
    </div>

    <!-- Components -->
    <test-plan-form 
      :visible.sync="formVisible"
      :editing-id="editingId"
      :copying-id="copyingId"
      :apps="apps"
      :device-groups="deviceGroups"
      :device-tags="deviceTags"
      :appium-servers="appiumServers"
      @submit="handleFormSubmit"
      @close="handleFormClose"
    />

    <execute-plan-dialog
      :visible.sync="executeVisible"
      :plan="currentPlan"
      :execution-mode="executionMode"
      @success="handleExecuteSuccess"
    />

  </div>
</template>

<script>
import { getTestPlans, deleteTestPlan, cancelPlanExecution } from '@/api/testPlans'
import { getApps } from '@/api/apps'
import { getDeviceGroups, getDeviceTags, getAppiumServers } from '@/api/devices'
import TestPlanForm from './components/TestPlanForm.vue'
import ExecutePlanDialog from './components/ExecutePlanDialog.vue'

export default {
  name: 'TestPlanList',
  components: {
    TestPlanForm,
    ExecutePlanDialog
  },
  data() {
    return {
      loading: false,
      plans: [],
      apps: [],
      deviceGroups: [],
      deviceTags: [],
      appiumServers: [],
      
      total: 0,
      page: 1,
      pageSize: 20,
      filters: {
        app_id: null,
        status: ''
      },
      
      // Form Dialog State
      formVisible: false,
      editingId: null,
      copyingId: null,
      
      // Execute Dialog State
      executeVisible: false,
      currentPlan: null,
      executionMode: 'ai',

      // 取消执行 loading 状态
      cancellingIds: {}
    }
  },
  created() {
    this.loadApps()
    this.loadData()
    this.loadDeviceGroups()
    this.loadDeviceTags()
    this.loadAppiumServers()
  },
  methods: {
    async loadApps() {
      try {
        const res = await getApps({ limit: 100 })
        this.apps = res.items
        if (!this.filters.app_id && this.apps.length > 0) {
          this.filters.app_id = this.apps[0].id
          this.loadData()
        }
      } catch (e) {
        console.error(e)
      }
    },
    async loadDeviceGroups() {
      try {
        const res = await getDeviceGroups({ limit: 100 })
        this.deviceGroups = res.items || []
      } catch (e) {
        console.error('加载设备分组失败', e)
      }
    },
    async loadDeviceTags() {
      try {
        const res = await getDeviceTags({ limit: 100 })
        this.deviceTags = res.items || []
      } catch (e) {
        console.error('加载设备标签失败', e)
      }
    },
    async loadAppiumServers() {
      try {
        const res = await getAppiumServers()
        this.appiumServers = res || []
      } catch (e) {
        console.error('加载Appium服务器失败', e)
      }
    },
    async loadData() {
      this.loading = true
      try {
        const params = {
          skip: (this.page - 1) * this.pageSize,
          limit: this.pageSize,
          ...this.filters
        }
        const res = await getTestPlans(params)
        this.plans = res.items
        this.total = res.total
      } finally {
        this.loading = false
      }
    },
    handlePageChange(page) {
      this.page = page
      this.loadData()
    },
    handleSizeChange(size) {
      this.pageSize = size
      this.page = 1
      this.loadData()
    },
    getStatusType(status) {
      const map = { draft: 'info', ready: 'primary', running: 'warning', completed: 'success', cancelled: 'danger' }
      return map[status] || 'info'
    },
    getStatusText(status) {
      const map = {
        draft: this.$t('testCase.statusDraft'),
        ready: this.$t('testPlan.statusReady'),
        running: this.$t('executionRecord.running'),
        completed: this.$t('testPlan.statusCompleted'),
        cancelled: this.$t('executionRecord.cancelled')
      }
      return map[status] || status
    },
    formatTime(time) {
      if (!time) return ''
      const locale = this.$i18n.locale === 'zh' ? 'zh-CN' : 'en-US'
      return new Date(time).toLocaleString(locale, { hour12: false })
    },
    
    // Dialog Handlers
    openCreateDialog() {
      this.editingId = null
      this.copyingId = null
      this.formVisible = true
    },
    openEditDialog(row) {
      this.editingId = row.id
      this.copyingId = null
      this.formVisible = true
    },
    openCopyDialog(row) {
      this.editingId = null
      this.copyingId = row.id
      this.formVisible = true
    },
    handleMoreCommand(command, row) {
      if (command === 'copy') {
        this.openCopyDialog(row)
      } else if (command === 'delete') {
        this.handleDelete(row)
      }
    },
    handleFormSubmit() {
      this.loadData()
      this.formVisible = false
    },
    handleFormClose() {
      this.formVisible = false
      this.editingId = null
      this.copyingId = null
    },
    
    openExecuteDialog(row, executionMode = 'ai') {
      this.currentPlan = row
      this.executionMode = executionMode
      this.executeVisible = true
    },
    handleExecuteSuccess(res) {
      if (res && res.id) {
        this.$router.push({
          path: '/reports',
          query: { plan_execution_id: res.id }
        })
      } else {
        this.loadData()
      }
    },
    
    async handleDelete(row) {
      try {
        await this.$confirm(this.$t('testPlan.confirmDelete'), this.$t('common.warning'), { type: 'warning' })
        await deleteTestPlan(row.id)
        this.$message.success(this.$t('common.deleteSuccess'))
        this.loadData()
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },

    async handleCancelExecution(row) {
      if (!row.current_execution_id) {
        this.$message.warning(this.$t('testPlan.cancelNoExecution'))
        return
      }
      try {
        await this.$confirm(
          this.$t('testPlan.cancelRunningConfirm', { name: row.name }),
          this.$t('testPlan.cancelExecutionTitle'),
          { confirmButtonText: this.$t('testPlan.cancelExecutionConfirm'), cancelButtonText: this.$t('common.back'), type: 'warning',
            confirmButtonClass: 'el-button--danger' }
        )
        this.$set(this.cancellingIds, row.id, true)
        const res = await cancelPlanExecution(row.current_execution_id)
        // 重试期间计划同样是 running，取消按钮会出现；但取消重试并未取消整个计划执行
        this.$message.success(
          res && res.retry_cancelled
            ? this.$t('testPlan.cancelRetrySuccess')
            : this.$t('testPlan.cancelExecutionSuccess')
        )
        this.loadData()
      } catch (e) {
        if (e !== 'cancel') {
          this.$message.error(this.$t('testPlan.cancelExecutionFailed', { message: e.message || e }))
        }
      } finally {
        this.$set(this.cancellingIds, row.id, false)
      }
    }
  }
}
</script>

<style lang="scss" scoped>
.plan-name {
  font-weight: 500;
  color: #303133;
}

.version-tags {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.stats-row {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: #606266;
  
  .stat-item {
    font-size: 13px;
    i { margin-right: 2px; }
  }
}

.status-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  margin-right: 6px;
  background-color: #dcdfe6;
  
  &.success { background-color: #67C23A; }
  &.warning { background-color: #E6A23C; }
  &.danger { background-color: #F56C6C; }
  &.primary { background-color: #409EFF; }
  &.info { background-color: #909399; }
}

</style>
