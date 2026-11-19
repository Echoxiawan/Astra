<template>
  <div class="modern-ui-page execution-console">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <h1>{{ $t('executionRecord.singleExecutions') }}</h1>
        </div>
        <div class="header-actions">
           <el-button size="small" icon="el-icon-refresh" @click="loadData" circle></el-button>
        </div>
      </div>

      <div class="page-card">
        <div class="filter-container">
          <div class="filter-left">
            <el-select
              v-model="filters.appId"
              :placeholder="$t('testCase.selectProduct')"
              clearable
              size="small"
              class="filter-item"
              @change="handleAppChange"
            >
              <el-option
                v-for="app in apps"
                :key="app.id"
                :label="app.name"
                :value="app.id"
              />
            </el-select>

            <el-select
              v-model="filters.testCaseId"
              :placeholder="$t('executionConsole.searchTestCase')"
              clearable
              filterable
              remote
              size="small"
              class="filter-item"
              :remote-method="searchTestCases"
              :loading="testCaseLoading"
              @change="loadData"
              style="width: 240px"
            >
              <i slot="prefix" class="el-icon-search"></i>
              <el-option
                v-for="tc in testCases"
                :key="tc.id"
                :label="tc.title"
                :value="tc.id"
              />
            </el-select>

            <el-select v-model="filters.status" :placeholder="$t('device.allStatus')" clearable size="small" class="filter-item" @change="loadData">
              <el-option :label="$t('executionRecord.pending')" value="pending" />
              <el-option :label="$t('executionRecord.running')" value="running" />
              <el-option :label="$t('common.success')" value="success" />
              <el-option :label="$t('common.failed')" value="failed" />
              <el-option :label="$t('executionConsole.partialSuccess')" value="partial_success" />
            </el-select>
          </div>
        </div>

        <el-table :data="executions" v-loading="loading" style="width: 100%" class="execution-table">
          <el-table-column prop="id" :label="$t('common.id')" width="72" align="center">
            <template slot-scope="scope">
              <span class="text-muted">#{{ scope.row.id }}</span>
            </template>
          </el-table-column>

          <el-table-column :label="$t('executionRecord.planExecutionId')" width="92" align="center">
            <template slot-scope="scope">
              <el-link
                v-if="scope.row.plan_execution_id"
                type="primary"
                :underline="false"
                @click="$router.push({ path: '/reports', query: { plan_execution_id: scope.row.plan_execution_id } })"
              >
                #{{ scope.row.plan_execution_id }}
              </el-link>
              <span v-else class="text-muted">-</span>
            </template>
          </el-table-column>
          
          <el-table-column prop="test_case_name" :label="$t('executionRecord.testCase')" min-width="200" show-overflow-tooltip>
             <template slot-scope="scope">
               <span class="test-case-title">{{ scope.row.test_case_name }}</span>
             </template>
          </el-table-column>

          <el-table-column :label="$t('executionConsole.coveredDevices')" min-width="150">
            <template slot-scope="scope">
              <div class="device-tags">
                <el-tooltip
                  v-for="ed in visibleDevices(scope.row.execution_devices)"
                  :key="ed.id"
                  :content="ed.device_name || $t('executionConsole.deviceLabel', { id: ed.device_id })"
                  placement="top"
                >
                  <el-tag
                    size="mini"
                    :type="getDeviceStatusType(ed.status)"
                    effect="plain"
                    class="device-tag-item"
                  >
                    <i :class="getDeviceIcon(ed.status)"></i>
                    {{ ed.device_name || $t('executionConsole.deviceShortLabel', { id: ed.device_id }) }}
                  </el-tag>
                </el-tooltip>
                <el-tooltip
                  v-if="hiddenDeviceCount(scope.row.execution_devices) > 0"
                  :content="hiddenDeviceNames(scope.row.execution_devices)"
                  placement="top"
                >
                  <el-tag size="mini" type="info" effect="plain" class="device-tag-item device-tag-more">
                    +{{ hiddenDeviceCount(scope.row.execution_devices) }}
                  </el-tag>
                </el-tooltip>
              </div>
            </template>
          </el-table-column>

          <el-table-column prop="trigger_type" :label="$t('executionRecord.triggerType')" width="82" align="center">
            <template slot-scope="scope">
              <el-tag size="mini" type="info" effect="light">{{ getTriggerText(scope.row.trigger_type) }}</el-tag>
            </template>
          </el-table-column>

          <el-table-column prop="status" :label="$t('common.status')" width="88" align="center">
            <template slot-scope="scope">
              <span class="status-badge-text" :class="scope.row.status">
                {{ getStatusText(scope.row.status) }}
              </span>
            </template>
          </el-table-column>

          <el-table-column prop="created_at" :label="$t('common.createTime')" width="132" align="right" show-overflow-tooltip>
            <template slot-scope="scope">
              <span class="text-muted small">{{ formatDate(scope.row.created_at) }}</span>
            </template>
          </el-table-column>

          <el-table-column :label="$t('common.actions')" width="156" align="center">
            <template slot-scope="scope">
              <div class="action-group">
                <el-button type="text" size="small" @click="$router.push(`/executions/${scope.row.id}`)">{{ $t('executionRecord.viewDetail') }}</el-button>
                <el-divider direction="vertical"></el-divider>
                <el-button type="text" size="small" @click="$router.push(`/reports/${scope.row.id}`)">{{ $t('executionRecord.viewReport') }}</el-button>
                  <template v-if="['pending', 'running'].includes(scope.row.status)">
                    <el-divider direction="vertical"></el-divider>
                    <el-button
                      type="text"
                      size="small"
                      class="danger"
                      @click="handleCancel(scope.row)"
                    >{{ $t('common.cancel') }}</el-button>
                  </template>
                  <template v-else>
                    <el-divider direction="vertical"></el-divider>
                    <el-button
                      type="text"
                      size="small"
                      class="danger"
                      @click="handleDelete(scope.row)"
                    >{{ $t('common.delete') }}</el-button>
                  </template>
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
  </div>
</template>

<script>
import { getExecutions, cancelExecution, deleteExecution } from '@/api/executions'

export default {
  name: 'ExecutionConsole',
  data() {
    return {
      loading: false,
      executionForm: {
        testCaseId: null,
        androidVersionId: null,
        iosVersionId: null,
        deviceIds: [],
        platformFilter: null
      },
      apps: [],
      testCases: [],
      androidVersions: [],
      iosVersions: [],
      devices: [],
      executions: [],
      total: 0,
      page: 1,
      pageSize: 20,
      filters: {
        appId: null,
        testCaseId: null,
        status: ''
      },
      testCaseLoading: false
    }
  },
  created() {
    this.loadApps()
    this.loadData()
  },
  methods: {
    async loadApps() {
      try {
        const { getApps } = await import('@/api/apps')
        const res = await getApps()
        this.apps = res.items || res
      } catch (error) {
        console.error('加载APP列表失败:', error)
      }
    },
    async searchTestCases(query) {
      if (!query || query.length < 1) {
        this.testCases = []
        return
      }
      this.testCaseLoading = true
      try {
        const { getTestCases } = await import('@/api/testCases')
        const params = { limit: 20, search: query }
        if (this.filters.appId) params.app_id = this.filters.appId
        const res = await getTestCases(params)
        this.testCases = res.items || res
      } catch (error) {
        console.error('搜索测试用例失败:', error)
      } finally {
        this.testCaseLoading = false
      }
    },
    handleAppChange() {
      this.filters.testCaseId = null
      this.testCases = []
      this.loadData()
    },
    async loadData() {
      this.loading = true
      try {
        const params = {
          skip: (this.page - 1) * this.pageSize,
          limit: this.pageSize
        }
        if (this.filters.status) params.status = this.filters.status
        if (this.filters.testCaseId) params.test_case_id = this.filters.testCaseId
        
        const res = await getExecutions(params)
        this.executions = res.items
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
    async handleCancel(row) {
      try {
        await this.$confirm(this.$t('executionConsole.confirmCancel'), this.$t('common.warning'), { type: 'warning' })
        await cancelExecution(row.id)
        this.$message.success(this.$t('executionConsole.cancelled'))
        this.loadData()
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    async handleDelete(row) {
      try {
        await this.$confirm(this.$t('common.confirmDelete'), this.$t('common.warning'), { type: 'warning' })
        await deleteExecution(row.id)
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
      const map = {
        pending: 'info',
        running: '',
        success: 'success',
        failed: 'danger',
        partial_success: 'warning'
      }
      return map[status] || 'info'
    },
    getStatusText(status) {
      const map = {
        pending: this.$t('executionRecord.pending'),
        running: this.$t('executionRecord.running'),
        success: this.$t('common.success'),
        failed: this.$t('common.failed'),
        partial_success: this.$t('executionConsole.partialSuccess')
      }
      return map[status] || status
    },
    getDeviceStatusType(status) {
      return this.getStatusType(status)
    },
    // 覆盖设备列最多展示 2 个标签，其余折叠成 +N，避免设备多时把列撑爆
    visibleDevices(devices) {
      return (devices || []).slice(0, 2)
    },
    hiddenDeviceCount(devices) {
      return Math.max((devices || []).length - 2, 0)
    },
    hiddenDeviceNames(devices) {
      return (devices || [])
        .slice(2)
        .map(ed => ed.device_name || this.$t('executionConsole.deviceLabel', { id: ed.device_id }))
        .join('、')
    },
    getDeviceIcon(status) {
      const map = {
        success: 'el-icon-check',
        failed: 'el-icon-close',
        running: 'el-icon-loading',
        pending: 'el-icon-more'
      }
      return map[status] || ''
    },
    getTriggerText(type) {
      const map = { 
        manual: this.$t('executionRecord.triggerManual'), 
        schedule: this.$t('executionRecord.triggerSchedule'), 
        api: this.$t('executionRecord.triggerApi')
      }
      return map[type] || type
    },
    async handleTestCaseChange(testCaseId) {
      if (!testCaseId) {
        this.androidVersions = []
        this.iosVersions = []
        return
      }
      
      // 获取测试用例关联的APP
      const testCase = this.testCases.find(tc => tc.id === testCaseId)
      if (testCase && testCase.app_id) {
        await this.loadVersions(testCase.app_id)
      }
    },
    async loadVersions(appId) {
      try {
        const { getAppVersions } = await import('@/api/apps')
        const versions = await getAppVersions(appId)
        
        this.androidVersions = versions.filter(v => v.platform === 'android')
        this.iosVersions = versions.filter(v => v.platform === 'ios')
      } catch (error) {
        console.error('加载版本列表失败:', error)
      }
    },
    formatDate(date) {
      if (!date) return '-'
      const locale = this.$i18n.locale === 'zh' ? 'zh-CN' : 'en-US'
      return new Date(date).toLocaleString(locale, { hour12: false })
    }
  }
}
</script>

<style lang="scss" scoped>
.header-left {
  display: flex;
  align-items: center;
  gap: 16px;
  
  .status-badge {
    display: flex;
    align-items: center;
    gap: 6px;
    background: #fdf6ec;
    color: #e6a23c;
    padding: 4px 10px;
    border-radius: 20px;
    font-size: 12px;
    
    .pulse-dot {
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: #e6a23c;
    }
    
    &.online {
      background: #f0f9eb;
      color: #67c23a;
      .pulse-dot {
        background: #67c23a;
        box-shadow: 0 0 0 0 rgba(103, 194, 58, 0.7);
        animation: pulse 2s infinite;
      }
    }
    
    &.offline {
       background: #fef0f0;
       color: #f56c6c;
       .pulse-dot { background: #f56c6c; }
    }
  }
}

@keyframes pulse {
	0% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(103, 194, 58, 0.7); }
	70% { transform: scale(1); box-shadow: 0 0 0 6px rgba(103, 194, 58, 0); }
	100% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(103, 194, 58, 0); }
}

.test-case-title {
  font-weight: 500;
  color: #303133;
}

// 单元格内容一律截断，不允许溢出到相邻列
.execution-table {
  ::v-deep .cell {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  // 覆盖设备列需要横向排布标签，保留 flex 布局
  ::v-deep .device-tags {
    overflow: hidden;
  }

  ::v-deep .el-table__row .cell {
    line-height: 22px;
  }
}

.device-tags {
  display: flex;
  align-items: center;
  flex-wrap: nowrap;
  gap: 4px;

  .device-tag-item {
    max-width: 92px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    flex-shrink: 1;
  }

  .device-tag-more {
    flex-shrink: 0;
    max-width: none;
  }
}

.action-group {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: nowrap;

  ::v-deep .el-button--text {
    padding: 0 2px;
  }

  ::v-deep .el-divider--vertical {
    margin: 0 4px;
  }
}

.status-badge-text {
  font-weight: 500;
  &.running { color: #E6A23C; }
  &.success { color: #67C23A; }
  &.failed { color: #F56C6C; }
  &.partial_success { color: #E6A23C; }
}

</style>
