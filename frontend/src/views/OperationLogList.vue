<template>
  <div class="modern-ui-page operation-log-list">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <h1>{{ $t('operationLog.title') }}</h1>
          <span class="page-subtitle">{{ $t('operationLog.viewRecords') }}</span>
        </div>
      </div>

      <div class="page-card">
        <!-- 筛选区域 -->
        <div class="filter-container filter-container--form">
          <el-form :inline="true" :model="filters" class="filter-form" size="small">
            <el-form-item :label="$t('login.username')">
              <el-input
                v-model="filters.username"
                :placeholder="$t('operationLog.pleaseInputUsername')"
                clearable
                @clear="handleSearch"
                @keyup.enter.native="handleSearch"
              />
            </el-form-item>
            <el-form-item :label="$t('operationLog.resourceType')">
              <el-select v-model="filters.resource_type" :placeholder="$t('common.all')" clearable @change="handleSearch">
                <el-option :label="$t('operationLog.resourceApp')" value="app" />
                <el-option :label="$t('testCase.title')" value="test_case" />
                <el-option :label="$t('testPlan.title')" value="test_plan" />
                <el-option :label="$t('device.title')" value="device" />
                <el-option :label="$t('deviceGroup.title')" value="device_group" />
                <el-option :label="$t('deviceTag.title')" value="device_tag" />
                <el-option :label="$t('module.title')" value="module" />
                <el-option :label="$t('operationLog.execute')" value="execution" />
                <el-option :label="$t('operationLog.resourceAuth')" value="auth" />
              </el-select>
            </el-form-item>
            <el-form-item>
              <el-button type="primary" icon="el-icon-search" @click="handleSearch">{{ $t('common.search') }}</el-button>
              <el-button plain icon="el-icon-refresh" @click="handleReset">{{ $t('common.reset') }}</el-button>
            </el-form-item>
          </el-form>
        </div>

        <!-- 日志列表 -->
        <el-table
          v-loading="loading"
          :data="logs"
          style="width: 100%"
        >
          <el-table-column prop="created_at" :label="$t('operationLog.operationTime')" width="180">
            <template slot-scope="{ row }">
              {{ formatTime(row.created_at) }}
            </template>
          </el-table-column>
          <el-table-column prop="username" :label="$t('operationLog.operator')" width="120" />
          <el-table-column prop="operation_type" :label="$t('operationLog.operationType')" width="100">
            <template slot-scope="{ row }">
              <el-tag :type="getOperationTagType(row.operation_type)" size="small">
                {{ getOperationLabel(row.operation_type) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="resource_type" :label="$t('operationLog.resourceType')" width="120">
            <template slot-scope="{ row }">
              {{ getResourceLabel(row.resource_type) }}
            </template>
          </el-table-column>
          <el-table-column prop="resource_name" :label="$t('operationLog.resourceName')" width="180" show-overflow-tooltip />
          <el-table-column prop="description" :label="$t('common.description')" show-overflow-tooltip />
          <el-table-column prop="client_ip" :label="$t('operationLog.ipAddress')" width="130" />
          <el-table-column prop="request_method" :label="$t('operationLog.method')" width="80">
            <template slot-scope="{ row }">
              <el-tag :type="getMethodTagType(row.request_method)" size="mini">
                {{ row.request_method }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('common.actions')" width="80" fixed="right">
            <template slot-scope="{ row }">
              <el-button type="text" size="small" @click="showDetail(row)">
                {{ $t('common.view') }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>

      <!-- 分页 -->
      <div class="pagination-wrapper">
        <el-pagination
          background
          layout="total, sizes, prev, pager, next, jumper"
          :total="total"
          :page-size="pageSize"
          :page-sizes="[20, 50, 100]"
          :current-page="currentPage"
          @size-change="handleSizeChange"
          @current-change="handlePageChange"
        />
      </div>
    </div>

    </div>

    <!-- 详情弹窗 -->
    <el-dialog
      :title="$t('operationLog.logDetail')"
      :visible.sync="detailVisible"
      width="700px"
      custom-class="modern-dialog"
    >
      <div v-if="currentLog" class="log-detail">
        <el-descriptions :column="2" border>
          <el-descriptions-item :label="$t('operationLog.operationTime')">{{ formatTime(currentLog.created_at) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('operationLog.operator')">{{ currentLog.username }}</el-descriptions-item>
          <el-descriptions-item :label="$t('operationLog.operationType')">
            <el-tag :type="getOperationTagType(currentLog.operation_type)" size="small">
              {{ getOperationLabel(currentLog.operation_type) }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('operationLog.resourceType')">{{ getResourceLabel(currentLog.resource_type) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('operationLog.resourceId')">{{ currentLog.resource_id || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('operationLog.resourceName')">{{ currentLog.resource_name || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('operationLog.requestPath')" :span="2">{{ currentLog.request_path }}</el-descriptions-item>
          <el-descriptions-item :label="$t('operationLog.requestMethod')">{{ currentLog.request_method }}</el-descriptions-item>
          <el-descriptions-item :label="$t('operationLog.clientIp')">{{ currentLog.client_ip }}</el-descriptions-item>
        </el-descriptions>
        
        <div v-if="currentLog.request_body" class="request-body-section">
          <h4>{{ $t('operationLog.requestBody') }}</h4>
          <pre class="request-body">{{ formatJson(currentLog.request_body) }}</pre>
        </div>
      </div>
    </el-dialog>
  </div>
</template>

<script>
import { getOperationLogs } from '@/api/auth'

export default {
  name: 'OperationLogList',
  data() {
    return {
      loading: false,
      logs: [],
      total: 0,
      currentPage: 1,
      pageSize: 50,
      filters: {
        username: '',
        resource_type: ''
      },
      detailVisible: false,
      currentLog: null
    }
  },
  mounted() {
    this.loadLogs()
  },
  methods: {
    async loadLogs() {
      this.loading = true
      try {
        const params = {
          skip: (this.currentPage - 1) * this.pageSize,
          limit: this.pageSize
        }
        if (this.filters.username) {
          params.username = this.filters.username
        }
        if (this.filters.resource_type) {
          params.resource_type = this.filters.resource_type
        }
        
        const res = await getOperationLogs(params)
        this.logs = res.items || []
        this.total = res.total || 0
      } catch (error) {
        console.error('加载操作日志失败:', error)
        this.$message.error(this.$t('operationLog.loadFailed'))
      } finally {
        this.loading = false
      }
    },
    handleSearch() {
      this.currentPage = 1
      this.loadLogs()
    },
    handleReset() {
      this.filters = {
        username: '',
        resource_type: ''
      }
      this.currentPage = 1
      this.loadLogs()
    },
    handleSizeChange(size) {
      this.pageSize = size
      this.currentPage = 1
      this.loadLogs()
    },
    handlePageChange(page) {
      this.currentPage = page
      this.loadLogs()
    },
    showDetail(row) {
      this.currentLog = row
      this.detailVisible = true
    },
    formatTime(time) {
      if (!time) return '-'
      const date = new Date(time)
      const locale = this.$i18n.locale === 'zh' ? 'zh-CN' : 'en-US'
      return date.toLocaleString(locale, { 
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit'
      })
    },
    formatJson(data) {
      if (!data) return ''
      try {
        if (typeof data === 'string') {
          data = JSON.parse(data)
        }
        return JSON.stringify(data, null, 2)
      } catch {
        return String(data)
      }
    },
    getOperationTagType(type) {
      const map = {
        create: 'success',
        update: 'warning',
        delete: 'danger',
        login: 'primary',
        logout: 'info',
        execute: 'primary'
      }
      return map[type] || 'info'
    },
    getOperationLabel(type) {
      const map = {
        create: this.$t('operationLog.create'),
        update: this.$t('operationLog.update'),
        delete: this.$t('operationLog.delete'),
        login: this.$t('operationLog.login'),
        logout: this.$t('operationLog.logout'),
        execute: this.$t('operationLog.execute')
      }
      return map[type] || type
    },
    getResourceLabel(type) {
      const map = {
        app: this.$t('operationLog.resourceApp'),
        app_version: this.$t('operationLog.resourceAppVersion'),
        test_case: this.$t('testCase.title'),
        test_plan: this.$t('testPlan.title'),
        test_plan_execution: this.$t('operationLog.resourcePlanExecution'),
        device: this.$t('device.title'),
        device_group: this.$t('deviceGroup.title'),
        device_tag: this.$t('deviceTag.title'),
        module: this.$t('module.title'),
        execution: this.$t('operationLog.execute'),
        auth: this.$t('operationLog.resourceAuth')
      }
      return map[type] || type
    },
    getMethodTagType(method) {
      const map = {
        GET: 'info',
        POST: 'success',
        PUT: 'warning',
        PATCH: 'warning',
        DELETE: 'danger'
      }
      return map[method] || 'info'
    }
  }
}
</script>

<style scoped>
.log-detail {
  padding: 10px 0;
}

.request-body-section {
  margin-top: 20px;
}

.request-body-section h4 {
  margin: 0 0 10px 0;
  font-size: 14px;
  color: #606266;
}

.request-body {
  background: #f5f7fa;
  padding: 15px;
  border-radius: 4px;
  font-size: 12px;
  line-height: 1.6;
  overflow-x: auto;
  max-height: 300px;
  margin: 0;
}
</style>
