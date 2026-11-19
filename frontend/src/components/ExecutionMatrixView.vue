<template>
  <div class="execution-matrix-view" v-loading="loading">
    <div v-if="matrix" class="matrix-content">
      <!-- 摘要信息 -->
      <el-descriptions v-if="summary" :title="$t('executionMatrix.summaryTitle')" :column="4" border size="small" style="margin-bottom: 20px">
        <el-descriptions-item :label="$t('executionMatrix.totalSteps')">{{ summary.total_steps }}</el-descriptions-item>
        <el-descriptions-item :label="$t('executionMatrix.passed')">
          <span class="success-text">{{ summary.passed_steps }}</span>
        </el-descriptions-item>
        <el-descriptions-item :label="$t('executionMatrix.failed')">
          <span class="danger-text">{{ summary.failed_steps }}</span>
        </el-descriptions-item>
        <el-descriptions-item :label="$t('executionMatrix.passRate')">
          <el-progress
            :percentage="summary.pass_rate"
            :color="getPassRateColor(summary.pass_rate)"
            :stroke-width="15"
            :text-inside="true"
            style="width: 150px"
          />
        </el-descriptions-item>
      </el-descriptions>

      <!-- 执行矩阵表格 -->
      <h3>{{ $t('executionMatrix.detailTitle') }}</h3>
      <el-table :data="matrix.test_cases" border row-key="id" size="small">
        <el-table-column type="expand">
          <template slot-scope="props">
            <el-table :data="props.row.rows" border style="width: 100%" size="mini">
              <el-table-column :label="$t('executionDetail.step')" min-width="300">
                <template slot-scope="scope">
                  <div class="step-info">
                    <div class="step-order">{{ $t('executionDetail.step') }} {{ scope.row.step_order }}</div>
                    <div class="step-text">{{ scope.row.step_text }}</div>
                  </div>
                </template>
              </el-table-column>
              <el-table-column
                v-for="device in matrix.devices"
                :key="device.id"
                :label="device.name"
                width="180"
              >
                <template slot-scope="scope">
                  <div class="result-cell">
                    <el-tag
                      :type="getResultType(getDeviceResult(scope.row, device.id))"
                      size="mini"
                    >
                      {{ getResultText(getDeviceResult(scope.row, device.id)) }}
                    </el-tag>
                    <el-button
                      v-if="getDeviceResult(scope.row, device.id) && getDeviceResult(scope.row, device.id).screenshot_urls.length > 0"
                      type="text"
                      size="mini"
                      @click="showScreenshots(getDeviceResult(scope.row, device.id).screenshot_urls)"
                    >
                      <i class="el-icon-picture"></i> {{ $t('common.screenshot') }}
                    </el-button>
                  </div>
                </template>
              </el-table-column>
            </el-table>
          </template>
        </el-table-column>
        <el-table-column v-if="showCaseInfo" :label="$t('executionRecord.testCase')" prop="name" min-width="200" />
        <el-table-column
          v-for="device in matrix.devices"
          :key="device.id"
          :label="device.name"
          width="150"
        >
          <template slot-scope="scope">
            <el-tag :type="getCaseSummaryType(scope.row.device_summary[device.id])" size="small">
              {{ getCaseSummaryText(scope.row.device_summary[device.id]) }}
            </el-tag>
          </template>
        </el-table-column>
      </el-table>
    </div>
    <div v-else-if="!loading && executionId" class="no-data">
      {{ $t('common.noData') }}
    </div>

    <!-- 截图预览弹窗 -->
    <el-dialog :title="$t('executionMatrix.screenshotTitle')" :visible.sync="screenshotVisible" width="80%" append-to-body>
      <el-carousel :autoplay="false" indicator-position="outside" height="600px">
        <el-carousel-item v-for="(url, index) in currentScreenshots" :key="index">
          <img :src="url" style="max-width: 100%; max-height: 100%; object-fit: contain" />
        </el-carousel-item>
      </el-carousel>
    </el-dialog>
  </div>
</template>

<script>
import { getExecutionMatrix, getExecutionSummary } from '@/api/reports'

export default {
  name: 'ExecutionMatrixView',
  props: {
    executionId: {
      type: Number,
      required: false
    },
    deviceIds: {
      type: Array,
      default: () => []
    },
    showCaseInfo: {
      type: Boolean,
      default: true
    }
  },
  data() {
    return {
      loading: false,
      matrix: null,
      summary: null,
      wsConnected: false,
      screenshotVisible: false,
      currentScreenshots: []
    }
  },
  watch: {
    executionId: {
      immediate: true,
      handler(val) {
        if (val) {
          this.loadData()
        } else {
          this.matrix = null
          this.summary = null
        }
      }
    },
    deviceIds() {
      if (this.executionId) {
        this.loadData()
      }
    }
  },
  methods: {
    async loadData() {
      this.loading = true
      try {
        const deviceIds = this.deviceIds.length > 0 ? this.deviceIds : undefined
        const [matrix, summary] = await Promise.all([
          getExecutionMatrix(this.executionId, deviceIds),
          getExecutionSummary(this.executionId, deviceIds)
        ])
        
        this.matrix = this.processMatrixData(matrix)
        this.summary = summary
        
        // 通知父组件加载完成，传递所有设备信息用于筛选
        if (matrix && matrix.devices) {
          this.$emit('loaded', matrix.devices)
        }
      } catch (e) {
        console.error('加载执行详情失败', e)
        this.$message.error(this.$t('executionMatrix.loadFailed'))
      } finally {
        this.loading = false
      }
    },
    processMatrixData(matrix) {
      if (!matrix || !matrix.test_cases) return matrix
      
      matrix.test_cases.forEach(testCase => {
        // 初始化设备汇总
        testCase.device_summary = {}
        if (matrix.devices) {
          matrix.devices.forEach(d => {
            testCase.device_summary[d.id] = { passed: 0, failed: 0, skipped: 0, total: 0 }
          })
        }

        if (testCase.rows) {
          testCase.rows.forEach(row => {
            // 将 results 列表转换为 device_results 字典
            row.device_results = {}
            if (row.results) {
              row.results.forEach(res => {
                row.device_results[res.device_id] = res
                
                // 更新汇总数据
                if (testCase.device_summary[res.device_id]) {
                  const summary = testCase.device_summary[res.device_id]
                  summary.total++
                  if (res.status === 'success') summary.passed++
                  else if (res.status === 'failed') summary.failed++
                  else if (res.status === 'skipped') summary.skipped++
                }
              })
            }
          })
        }
      })
      return matrix
    },
    getPassRateColor(rate) {
      if (rate >= 90) return '#67C23A'
      if (rate >= 60) return '#E6A23C'
      return '#F56C6C'
    },
    getDeviceResult(row, deviceId) {
      return row.device_results ? row.device_results[deviceId] : null
    },
    getResultType(result) {
      if (!result) return 'info'
      const map = { success: 'success', failed: 'danger', skipped: 'warning', pending: 'info' }
      return map[result.status] || 'info'
    },
    getResultText(result) {
      if (!result) return '-'
      const map = {
        success: this.$t('executionMatrix.status.success'),
        failed: this.$t('executionMatrix.status.failed'),
        skipped: this.$t('executionMatrix.status.skipped'),
        pending: this.$t('executionMatrix.status.pending')
      }
      return map[result.status] || result.status
    },
    getCaseSummaryType(summary) {
      if (!summary) return 'info'
      if (summary.failed > 0) return 'danger'
      if (summary.passed === summary.total) return 'success'
      return 'warning'
    },
    getCaseSummaryText(summary) {
      if (!summary) return '-'
      return `${summary.passed}/${summary.total}`
    },
    showScreenshots(urls) {
      this.currentScreenshots = urls
      this.screenshotVisible = true
    }
  }
}
</script>

<style scoped>
.execution-matrix-view {
  min-height: 200px;
}
.success-text {
  color: #67C23A;
  font-weight: bold;
}
.danger-text {
  color: #F56C6C;
  font-weight: bold;
}
.step-info {
  padding: 5px 0;
}
.step-order {
  font-weight: bold;
  color: #409EFF;
  margin-bottom: 5px;
}
.step-text {
  color: #606266;
}
.result-cell {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}
.no-data {
  text-align: center;
  color: #909399;
  padding: 40px 0;
}
</style>
