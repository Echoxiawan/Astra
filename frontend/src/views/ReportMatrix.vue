<template>
  <div class="modern-ui-page report-matrix">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <h1>{{ $t('report.title') }}</h1>
        </div>
      </div>

      <div class="page-card no-padding">
        <el-tabs v-model="reportType" @tab-click="handleReportTypeChange" class="modern-tabs">
          <el-tab-pane :label="$t('report.planExecutionReport')" name="plan">
             <div class="tab-content-wrapper">
                <div class="filter-container">
                  <div class="filter-left">
                    <el-select
                      v-model="selectedPlanExecutionId"
                      :placeholder="$t('report.selectPlanExecution')"
                      style="width: 320px"
                      class="filter-item"
                      size="small"
                      @change="handlePlanExecutionChange"
                      clearable
                      filterable
                    >
                      <i slot="prefix" class="el-icon-data-analysis"></i>
                      <el-option
                        v-for="exec in planExecutions"
                        :key="exec.id"
                        :label="`#${exec.id} - ${exec.test_plan_name}`"
                        :value="exec.id"
                      >
                         <span style="float: left">{{ exec.test_plan_name }}</span>
                         <span style="float: right; color: #8492a6; font-size: 12px">#{{ exec.id }}</span>
                      </el-option>
                    </el-select>
                    
                    <el-select
                      v-if="planExecDetail && planExecDetail.devices && planExecDetail.devices.length > 0"
                      v-model="selectedPlanDeviceIds"
                      :placeholder="$t('report.filterDevices')"
                      style="width: 240px"
                      class="filter-item"
                      size="small"
                      multiple
                      collapse-tags
                      clearable
                    >
                       <i slot="prefix" class="el-icon-mobile-phone"></i>
                      <el-option
                        v-for="device in planExecDetail.devices"
                        :key="device.id"
                        :label="device.name"
                        :value="device.id"
                      />
                    </el-select>

                    <el-button 
                      v-if="planExecDetail && planExecDetail.status === 'running'"
                      type="danger" 
                      size="small"
                      plain
                      icon="el-icon-video-pause" 
                      @click="handleCancelExecution" 
                      :loading="cancelling"
                    >
                      {{ $t('report.cancelExecution') }}
                    </el-button>
                    <el-button
                      v-if="planExecDetail && planExecDetail.can_retry_all"
                      type="warning"
                      size="small"
                      plain
                      icon="el-icon-refresh-right"
                      :loading="retryingAll"
                      :disabled="retryingDeviceId !== null"
                      @click="handleRetryAll"
                    >
                      {{ $t('report.retryAllFailed', { count: planExecDetail.retryable_failed_count }) }}
                    </el-button>
                    <el-button
                      v-if="canSendFeishu"
                      type="primary"
                      size="small"
                      plain
                      icon="el-icon-s-promotion"
                      :loading="sendingFeishu"
                      @click="handleSendFeishu"
                    >
                      {{ $t('report.sendFeishu') }}
                    </el-button>
                  </div>
                  <div class="filter-right">
                    <!-- 刷新按钮已隐藏 -->
                  </div>
                </div>

                <!-- 测试计划执行报告 -->
                <template v-if="selectedPlanExecutionId && planExecDetail">
                  <div class="info-grid-card">
                      <div class="info-item">
                         <label>{{ $t('testPlan.title') }}</label>
                         <div class="value">{{ planExecDetail.test_plan_name }}</div>
                      </div>
                      <div class="info-item">
                         <label>{{ $t('executionDetail.executionMode') }}</label>
                         <div class="value">
                            <el-tag :type="planExecDetail.execution_mode === 'script' ? 'warning' : 'info'" size="mini">
                              {{ planExecDetail.execution_mode === 'script' ? $t('execution.scriptRun') : $t('execution.aiRun') }}
                            </el-tag>
                         </div>
                      </div>
                      <div class="info-item">
                         <label>{{ $t('report.appInfo') }}</label>
                         <div class="value">{{ planExecDetail.app_name }} <span class="text-muted">({{ getLanguageText(planExecDetail.app_language) }})</span></div>
                      </div>
                      <div class="info-item full-width">
                         <label>{{ $t('executionRecord.versionInfo') }}</label>
                         <div class="value">
                            <el-tag size="mini" effect="plain" type="success" v-if="planExecDetail.android_version_name"><i class="el-icon-mobile"></i> {{ $t('device.android') }} {{ planExecDetail.android_version_name }}</el-tag>
                            <el-tag size="mini" effect="plain" type="info" v-if="planExecDetail.ios_version_name" style="margin-left: 8px"><i class="el-icon-apple"></i> {{ $t('device.ios') }} {{ planExecDetail.ios_version_name }}</el-tag>
                         </div>
                      </div>
                      <div class="info-item">
                         <label>{{ $t('report.executionTime') }}</label>
                         <div class="value time-value">
                            <span>{{ formatDate(planExecDetail.started_at) }}</span>
                            <span class="divider">→</span>
                            <span>{{ formatDate(planExecDetail.finished_at) || $t('executionRecord.running') }}</span>
                         </div>
                      </div>
                      <div class="info-item">
                         <label>{{ $t('report.overallStatus') }}</label>
                         <div class="value">
                            <span class="status-badge-text" :class="planExecDetail.status">{{ getStatusText(planExecDetail.status) }}</span>
                         </div>
                      </div>
                      <div class="info-item">
                         <label>{{ $t('executionRecord.createdBy') }}</label>
                         <div class="value">{{ planExecDetail.created_by || '-' }}</div>
                      </div>
                      <div class="info-item full-width">
                          <label>{{ $t('report.executionStats') }} ({{ filteredStats.total }} {{ $t('testCase.title') }})</label>
                          <div class="value" style="width: 100%; display: flex; align-items: center; gap: 12px;">
                             <el-progress 
                               :percentage="getFilteredPassRate()" 
                               :color="getPassRateColor(getFilteredPassRate())"
                               :stroke-width="12"
                               style="flex: 1; max-width: 400px"
                             />
                             <span class="stats-detail">
                               <span class="success-text">{{ filteredStats.passed }}</span> {{ $t('executionRecord.passedCases') }} / 
                               <span class="danger-text">{{ filteredStats.failed }}</span> {{ $t('executionRecord.failedCases') }} /
                               <span class="warning-text">{{ filteredStats.skipped }}</span> {{ $t('executionRecord.skippedCases') }}
                             </span>
                          </div>
                       </div>
                  </div>

                  <div class="table-section">
                    <div class="section-header">
                      <h3>{{ $t('report.caseExecutionDetails') }}</h3>
                      <div class="hint-text">
                        <i class="el-icon-info"></i> {{ $t('report.clickToExpand') }}
                      </div>
                    </div>

                    <el-table
                      :data="planExecDetail.cases"
                      style="width: 100%"
                      row-key="id"
                      :expand-row-keys="activeCaseNames"
                      @expand-change="handleExpandChange"
                      @row-click="handleRowClick"
                      :row-class-name="() => 'clickable-row'"
                      :cell-style="{ overflow: 'hidden' }"
                    >
                      <!-- 展开行：显示详细执行步骤 -->
                      <el-table-column type="expand">
                        <template slot-scope="props">
                          <div class="nested-detail-container">
                            <execution-detail-view 
                              v-if="isCaseLoaded(props.row.id)"
                              :key="getEmbeddedDetailKey(props.row.id)"
                              :execution-id="props.row.id" 
                              :device-ids="selectedPlanDeviceIds"
                              :is-embedded="true"
                            />
                          </div>
                        </template>
                      </el-table-column>

                      <el-table-column prop="test_case_id" :label="$t('common.id')" width="80" align="center">
                        <template slot-scope="scope">
                          <span class="text-muted">#{{ scope.row.test_case_id }}</span>
                        </template>
                      </el-table-column>
                      
                      <el-table-column prop="module_name" :label="$t('module.title')" width="100">
                         <template slot-scope="scope">
                            <el-tooltip :content="scope.row.module_name" placement="top" :open-delay="300" :disabled="!scope.row.module_name">
                              <el-tag size="mini" type="info" effect="light" style="max-width:80px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;display:inline-block;vertical-align:middle;">{{ scope.row.module_name }}</el-tag>
                            </el-tooltip>
                         </template>
                      </el-table-column>
                      
                      <el-table-column :label="$t('testSuite.title')" min-width="120">
                         <template slot-scope="scope">
                            <el-tooltip v-if="scope.row.suite_id" :content="`#${scope.row.suite_id} ${scope.row.suite_name}`" placement="top" :open-delay="300">
                              <div class="suite-info cell-overflow">
                                <span class="text-muted">#{{ scope.row.suite_id }}</span> {{ scope.row.suite_name }}
                              </div>
                            </el-tooltip>
                            <span v-else class="text-muted">-</span>
                         </template>
                      </el-table-column>
                      
                      <el-table-column prop="test_case_title" :label="$t('testCase.caseTitle')" min-width="200">
                          <template slot-scope="scope">
                             <el-tooltip :content="scope.row.test_case_title" placement="top" :open-delay="300">
                               <span class="case-title cell-overflow">{{ scope.row.test_case_title }}</span>
                             </el-tooltip>
                          </template>
                      </el-table-column>
                      
                      <el-table-column prop="priority" :label="$t('testCase.priority')" width="80" align="center">
                        <template slot-scope="scope">
                          <span :class="`priority-text p-${scope.row.priority}`">{{ scope.row.priority }}</span>
                        </template>
                      </el-table-column>

                      <!-- 动态设备列 -->
                      <el-table-column
                        v-for="device in filteredPlanDevices"
                        :key="device.id"
                        :label="device.name"
                        min-width="120"
                        align="center"
                      >
                        <template slot-scope="scope">
                          <div v-if="scope.row.devices[device.id]">
                            <el-tooltip 
                              v-if="scope.row.devices[device.id].last_error"
                              class="item" 
                              effect="dark" 
                              :content="scope.row.devices[device.id].last_error" 
                              placement="top"
                            >
                               <span class="result-badge error">
                                 <i class="el-icon-warning"></i> {{ getDeviceStatusText(scope.row.devices[device.id].status) }}
                               </span>
                            </el-tooltip>
                            <span v-else class="result-badge" :class="scope.row.devices[device.id].status">
                               <i :class="getDeviceIcon(scope.row.devices[device.id].status)"></i> {{ getDeviceStatusText(scope.row.devices[device.id].status) }}
                            </span>
                            <div v-if="scope.row.devices[device.id].rerun_count" class="rerun-count">
                              {{ $t('report.rerunCount', { count: scope.row.devices[device.id].rerun_count }) }}
                            </div>
                            <el-button
                              v-if="scope.row.devices[device.id].can_retry"
                              type="text"
                              size="mini"
                              icon="el-icon-refresh-right"
                              :loading="retryingDeviceId === scope.row.devices[device.id].execution_device_id"
                              :disabled="retryingAll || (retryingDeviceId !== null && retryingDeviceId !== scope.row.devices[device.id].execution_device_id)"
                              @click.stop="handleRetryOne(scope.row, device, scope.row.devices[device.id])"
                            >
                              {{ $t('report.retryFailed') }}
                            </el-button>
                            <div
                              v-if="scope.row.devices[device.id].suite_precondition"
                              class="suite-precondition-indicator"
                            >
                              <el-tooltip
                                effect="dark"
                                :content="getSuitePreconditionTooltip(scope.row.devices[device.id].suite_precondition)"
                                placement="top"
                              >
                                <el-tag
                                  size="mini"
                                  effect="plain"
                                  :type="getSuitePreconditionTagType(scope.row.devices[device.id].suite_precondition)"
                                >
                                  {{ getSuitePreconditionText(scope.row.devices[device.id].suite_precondition) }}
                                </el-tag>
                              </el-tooltip>
                            </div>
                          </div>
                          <span v-else class="text-muted">-</span>
                        </template>
                      </el-table-column>

                      <el-table-column :label="$t('common.status')" width="100" align="center">
                        <template slot-scope="scope">
                          <span class="status-badge-text" :class="scope.row.status">
                            {{ getStatusText(scope.row.status) }}
                          </span>
                        </template>
                      </el-table-column>

                      <el-table-column :label="$t('common.actions')" width="120" align="center">
                        <template slot-scope="scope">
                          <el-button
                            type="text"
                            size="mini"
                            icon="el-icon-view"
                            @click.stop="goToExecutionDetail(scope.row.id)"
                          >
                            {{ $t('report.viewExecutionDetail') }}
                          </el-button>
                        </template>
                      </el-table-column>
                    </el-table>
                  </div>
                </template>
                <div v-else class="empty-state">
                   <i class="el-icon-data-analysis"></i>
                   <p>{{ $t('report.selectPlanHint') }}</p>
                </div>
             </div>
          </el-tab-pane>

          <el-tab-pane :label="$t('report.singleExecutionReport')" name="case">
             <div class="tab-content-wrapper">
                <div class="filter-container">
                  <div class="filter-left">
                    <el-select
                      v-model="selectedExecutionId"
                      :placeholder="$t('report.selectExecution')"
                      style="width: 320px"
                      class="filter-item"
                      size="small"
                      @change="handleExecutionChange"
                      clearable
                      filterable
                    >
                      <i slot="prefix" class="el-icon-video-play"></i>
                      <el-option
                        v-for="exec in executions"
                        :key="exec.id"
                        :label="`#${exec.id} - ${exec.test_case_name}`"
                        :value="exec.id"
                      >
                         <span style="float: left">{{ exec.test_case_name }}</span>
                         <span style="float: right; color: #8492a6; font-size: 12px">#{{ exec.id }}</span>
                      </el-option>
                    </el-select>
                    
                    <el-select
                      v-if="allDevices.length > 0"
                      v-model="selectedDeviceIds"
                      :placeholder="$t('report.filterDevices')"
                      style="width: 240px"
                      class="filter-item"
                      size="small"
                      multiple
                      collapse-tags
                      clearable
                    >
                      <i slot="prefix" class="el-icon-mobile-phone"></i>
                      <el-option
                        v-for="device in allDevices"
                        :key="device.id"
                        :label="`${device.name}`"
                        :value="device.id"
                      />
                    </el-select>
                  </div>
                  <div class="filter-right">
                    <!-- 刷新按钮已隐藏 -->
                  </div>
                </div>

                <!-- 单用例执行报告 -->
                <div v-if="selectedExecutionId">
                  <execution-detail-view 
                    :execution-id="selectedExecutionId"
                    :device-ids="selectedDeviceIds"
                    @loaded="handleMatrixLoaded"
                  />
                </div>
                 <div v-else class="empty-state">
                   <i class="el-icon-document"></i>
                   <p>{{ $t('report.selectExecutionHint') }}</p>
                </div>
             </div>
          </el-tab-pane>
        </el-tabs>
      </div>
    </div>
  </div>
</template>

<script>
import { getExecutions } from '@/api/executions'
import { getAllPlanExecutions, getTestPlanExecution, cancelPlanExecution, retryPlanExecution, notifyPlanExecutionFeishu } from '@/api/testPlans'
import ExecutionDetailView from '@/components/ExecutionDetailView.vue'

export default {
  name: 'ReportMatrix',
  components: {
    ExecutionDetailView
  },
  data() {
    return {
      reportType: 'plan',
      loading: false,
      // 单用例执行
      executions: [],
      selectedExecutionId: null,
      allDevices: [],
      selectedDeviceIds: [],
      // 测试计划执行
      planExecutions: [],
      selectedPlanExecutionId: null,
      planExecDetail: null,
      selectedPlanDeviceIds: [],
      activeCaseNames: [], // 当前展开的折叠面板
      loadedCases: [], // 已经加载过的用例ID缓存
      cancelling: false, // 取消中状态
      sendingFeishu: false, // 手动发送飞书通知中
      retryingAll: false,
      retryingDeviceId: null,
      retryPollTimer: null,
      detailRevision: 0,
    }
  },
  computed: {
    // 仅执行结束后允许补发。running 时统计还在变，后端也会拒绝。
    canSendFeishu() {
      const status = this.planExecDetail && this.planExecDetail.status
      return !!status && status !== 'running'
    },
    filteredPlanDevices() {
      if (!this.planExecDetail || !this.planExecDetail.devices) return []
      if (!this.selectedPlanDeviceIds || this.selectedPlanDeviceIds.length === 0) {
        return this.planExecDetail.devices
      }
      return this.planExecDetail.devices.filter(d => this.selectedPlanDeviceIds.includes(d.id))
    },
    // 基于设备筛选动态计算统计
    filteredStats() {
      if (!this.planExecDetail || !this.planExecDetail.cases) {
        return { total: 0, passed: 0, failed: 0, skipped: 0 }
      }
      
      const deviceIds = this.selectedPlanDeviceIds && this.selectedPlanDeviceIds.length > 0
        ? this.selectedPlanDeviceIds
        : (this.planExecDetail.devices || []).map(d => d.id)
      
      let passed = 0
      let failed = 0
      let skipped = 0
      const total = this.planExecDetail.cases.length
      
      for (const caseItem of this.planExecDetail.cases) {
        if (!caseItem.devices) continue
        
        const statuses = []
        for (const deviceId of deviceIds) {
          if (caseItem.devices[deviceId]) {
            statuses.push(caseItem.devices[deviceId].status)
          }
        }
        
        if (statuses.length === 0) continue 
        
        if (statuses.some(s => s === 'failed')) {
          failed++
        } else if (
          statuses.some(s => s === 'success') &&
          statuses.every(s => ['success', 'skipped'].includes(s))
        ) {
          passed++
        } else if (statuses.every(s => s === 'skipped')) {
          skipped++
        }
      }
      
      return { total, passed, failed, skipped }
    }
  },
  created() {
    this.syncRouteSelection()
  },
  beforeDestroy() {
    this.stopRetryPolling()
  },
  watch: {
    $route(to, from) {
      if (to.fullPath !== from.fullPath) {
        this.syncRouteSelection()
      }
    }
  },
  methods: {
    syncRouteSelection() {
      const planExecutionId = this.$route.query.plan_execution_id
        ? parseInt(this.$route.query.plan_execution_id)
        : null
      if (planExecutionId && !Number.isNaN(planExecutionId)) {
        this.reportType = 'plan'
        if (this.planExecutions.length === 0) {
          this.loadPlanExecutions()
        }
        const detailMatched = this.planExecDetail && this.planExecDetail.id === planExecutionId
        if (this.selectedPlanExecutionId !== planExecutionId || !detailMatched) {
          this.handlePlanExecutionChange(planExecutionId)
        }
        this.selectedPlanExecutionId = planExecutionId
        return
      }

      const executionId = this.$route.params.id
        ? parseInt(this.$route.params.id)
        : null
      if (executionId && !Number.isNaN(executionId)) {
        this.reportType = 'case'
        if (this.executions.length === 0) {
          this.loadExecutions()
        }
        if (this.selectedExecutionId !== executionId) {
          this.selectedExecutionId = executionId
          this.handleExecutionChange(executionId)
        }
        return
      }

      this.loadPlanExecutions()
      this.loadExecutions()
    },
    handleReportTypeChange(tab) {
      if (tab.name === 'plan' && this.planExecutions.length === 0) {
        this.loadPlanExecutions()
      } else if (tab.name === 'case' && this.executions.length === 0) {
        this.loadExecutions()
      }
    },
    async loadPlanExecutions() {
      try {
        const res = await getAllPlanExecutions({ limit: 50 })
        this.planExecutions = res.items || []
        
        if (this.planExecutions.length > 0 && !this.selectedPlanExecutionId) {
          this.selectedPlanExecutionId = this.planExecutions[0].id
          this.handlePlanExecutionChange(this.selectedPlanExecutionId)
        }
      } catch (e) {
        console.error('加载测试计划执行列表失败', e)
      }
    },
    async handlePlanExecutionChange(executionId) {
      this.stopRetryPolling()
      this.selectedPlanDeviceIds = []
      this.activeCaseNames = []
      this.loadedCases = []
      if (!executionId) {
        this.planExecDetail = null
        return
      }
      this.loading = true
      try {
        this.planExecDetail = await getTestPlanExecution(executionId)
      } catch (e) {
        console.error('加载执行详情失败', e)
        this.$message.error(this.$t('report.loadFailed'))
        this.planExecDetail = null
      } finally {
        this.loading = false
      }
    },
    handleExpandChange(row, expandedRows) {
      const id = row.id
      if (!this.loadedCases.includes(id)) {
        this.loadedCases.push(id)
      }
      this.activeCaseNames = expandedRows.map(r => r.id)
    },
    handleRowClick(row, column) {
      if (column && column.type === 'expand') return
      
      const id = row.id
      const index = this.activeCaseNames.indexOf(id)
      if (index > -1) {
        this.activeCaseNames.splice(index, 1)
      } else {
        this.activeCaseNames.push(id)
        if (!this.loadedCases.includes(id)) {
          this.loadedCases.push(id)
        }
      }
    },
    isCaseLoaded(id) {
      return this.activeCaseNames.includes(id) || this.loadedCases.includes(id)
    },
    getEmbeddedDetailKey(executionId) {
      const deviceKey = (this.selectedPlanDeviceIds || []).slice().sort((a, b) => a - b).join(',')
      return `${this.selectedPlanExecutionId || ''}:${executionId}:${deviceKey}:${this.detailRevision}`
    },
    getFilteredPassRate() {
      if (!this.filteredStats) return 0
      const executed = this.filteredStats.passed + this.filteredStats.failed
      if (!executed) return 0
      return Math.round((this.filteredStats.passed / executed) * 100)
    },
    async handleCancelExecution() {
      if (!this.selectedPlanExecutionId) return
      
      try {
        await this.$confirm(this.$t('report.cancelConfirmMessage'), this.$t('report.cancelConfirmTitle'), {
          confirmButtonText: this.$t('report.cancelConfirmOk'),
          cancelButtonText: this.$t('report.cancelConfirmCancel'),
          type: 'warning'
        })
        
        this.cancelling = true
        const res = await cancelPlanExecution(this.selectedPlanExecutionId)
        // 取消重试不会取消整个计划执行，措辞要区分，否则用户以为整个计划被取消了
        this.$message.success(
          res.retry_cancelled
            ? this.$t('report.cancelRetrySuccess')
            : this.$t('report.cancelSuccess', { count: res.cancelled_devices })
        )
        
        await this.handlePlanExecutionChange(this.selectedPlanExecutionId)
        await this.loadPlanExecutions()
      } catch (e) {
        if (e !== 'cancel') {
          console.error('取消执行失败', e)
          this.$message.error(this.$t('report.cancelFailed'))
        }
      } finally {
        this.cancelling = false
      }
    },
    async handleSendFeishu() {
      if (!this.selectedPlanExecutionId) return

      try {
        await this.$confirm(
          this.$t('report.sendFeishuConfirmMessage'),
          this.$t('report.sendFeishuConfirmTitle'),
          { type: 'warning' }
        )

        this.sendingFeishu = true
        await notifyPlanExecutionFeishu(this.selectedPlanExecutionId)
        this.$message.success(this.$t('report.sendFeishuSuccess'))
      } catch (e) {
        if (e === 'cancel') return
        // 后端把"未开启/未配置/投递失败"的具体原因放在 detail 里，直接透出
        const detail = e && e.response && e.response.data && e.response.data.detail
        this.$message.error(
          typeof detail === 'string' ? detail : this.$t('report.sendFeishuFailed')
        )
      } finally {
        this.sendingFeishu = false
      }
    },
    async handleRetryOne(caseItem, device, result) {
      try {
        await this.$confirm(
          this.$t('report.retryOneConfirm', { caseTitle: caseItem.test_case_title, deviceName: device.name }),
          this.$t('report.retryConfirmTitle'),
          { type: 'warning' }
        )
        this.retryingDeviceId = result.execution_device_id
        await retryPlanExecution(this.selectedPlanExecutionId, {
          execution_device_ids: [result.execution_device_id],
          retry_all_failed: false
        })
        this.$message.success(this.$t('report.retrySubmitted'))
        await this.refreshPlanExecutionDetail()
        this.startRetryPolling()
      } catch (e) {
        if (e !== 'cancel') this.showRetryError(e)
      } finally {
        this.retryingDeviceId = null
      }
    },
    async handleRetryAll() {
      try {
        await this.$confirm(
          this.$t('report.retryAllConfirm', { count: this.planExecDetail.retryable_failed_count }),
          this.$t('report.retryConfirmTitle'),
          { type: 'warning' }
        )
        this.retryingAll = true
        await retryPlanExecution(this.selectedPlanExecutionId, {
          execution_device_ids: [],
          retry_all_failed: true
        })
        this.$message.success(this.$t('report.retrySubmitted'))
        await this.refreshPlanExecutionDetail()
        this.startRetryPolling()
      } catch (e) {
        if (e !== 'cancel') this.showRetryError(e)
      } finally {
        this.retryingAll = false
      }
    },
    showRetryError(error) {
      const detail = error && error.response && error.response.data && error.response.data.detail
      this.$message.error(typeof detail === 'string' ? detail : this.$t('report.retryFailedMessage'))
    },
    async refreshPlanExecutionDetail() {
      if (!this.selectedPlanExecutionId) return
      this.planExecDetail = await getTestPlanExecution(this.selectedPlanExecutionId)
      this.detailRevision += 1
    },
    startRetryPolling() {
      this.stopRetryPolling()
      const poll = async () => {
        try {
          await this.refreshPlanExecutionDetail()
          if (this.planExecDetail && this.planExecDetail.status === 'running') {
            this.retryPollTimer = window.setTimeout(poll, 3000)
          } else {
            await this.loadPlanExecutions()
          }
        } catch (e) {
          this.retryPollTimer = window.setTimeout(poll, 5000)
        }
      }
      this.retryPollTimer = window.setTimeout(poll, 1000)
    },
    stopRetryPolling() {
      if (this.retryPollTimer) {
        window.clearTimeout(this.retryPollTimer)
        this.retryPollTimer = null
      }
    },
    async loadExecutions() {
      try {
        const res = await getExecutions({ limit: 50 })
        this.executions = res.items || []
        
        if (this.executions.length > 0 && !this.selectedExecutionId) {
          this.selectedExecutionId = this.executions[0].id
          this.handleExecutionChange(this.selectedExecutionId)
        }
      } catch (e) {
        console.error(e)
      }
    },
    handleExecutionChange(executionId) {
      this.selectedDeviceIds = []
      this.allDevices = []
      this.selectedExecutionId = executionId
    },
    handleMatrixLoaded(devices) {
      this.allDevices = devices || []
    },
    goToExecutionDetail(executionId) {
      if (!executionId) return
      this.$router.push({ path: `/executions/${executionId}` })
    },
    getSuitePreconditionText(precondition) {
      const map = {
        executed: this.$t('suitePrecondition.executed'),
        skipped: this.$t('suitePrecondition.skipped'),
        pending: this.$t('suitePrecondition.pending')
      }
      return map[precondition.state] || this.$t('suitePrecondition.fallback')
    },
    getSuitePreconditionTagType(precondition) {
      if (precondition.state === 'executed') {
        if (precondition.result_status === 'failed') return 'danger'
        if (precondition.result_status === 'running') return 'warning'
        return 'success'
      }
      if (precondition.state === 'skipped') return 'info'
      return 'warning'
    },
    getSuitePreconditionTooltip(precondition) {
      const title = precondition.case_title || `${this.$t('executionRecord.testCase')}#${precondition.case_id}`
      if (precondition.state === 'executed') {
        const status = precondition.result_status ? this.getDeviceStatusText(precondition.result_status) : ''
        return this.$t('suitePrecondition.tooltipExecuted', { title, status: status ? ` (${status})` : '' })
      }
      if (precondition.state === 'skipped') {
        return this.$t('suitePrecondition.tooltipSkipped', { title })
      }
      return this.$t('suitePrecondition.tooltipPending', { title })
    },
    getStatusType(status) {
      const map = { running: 'warning', completed: 'success', cancelled: 'danger', draft: 'info' }
      return map[status] || 'info'
    },
    getStatusText(status) {
      const map = {
        running: this.$t('executionRecord.running'),
        completed: this.$t('testPlan.statusCompleted'),
        cancelled: this.$t('executionRecord.cancelled'),
        draft: this.$t('testCase.statusDraft'),
        success: this.$t('common.success'),
        failed: this.$t('common.failed'),
        pending: this.$t('executionRecord.pending'),
        partial_success: this.$t('executionConsole.partialSuccess'),
        skipped: this.$t('executionDetail.skipped')
      }
      return map[status] || status
    },
    getPriorityType(priority) {
      const map = { P0: 'danger', P1: 'warning', P2: 'info', P3: 'info', P4: 'info' }
      return map[priority] || 'info'
    },
    getDeviceStatusType(status) {
      const map = { success: 'success', failed: 'danger', running: 'warning', pending: 'info', skipped: 'warning' }
      return map[status] || 'info'
    },
    getDeviceStatusText(status) {
      const map = { 
        success: this.$t('executionRecord.passed'), 
        failed: this.$t('common.failed'), 
        running: this.$t('executionRecord.running'), 
        pending: this.$t('executionRecord.pending') 
      }
      return map[status] || status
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
    getPassRateColor(rate) {
      if (rate >= 90) return '#67C23A'
      if (rate >= 60) return '#E6A23C'
      return '#F56C6C'
    },
    formatDate(date) {
      if (!date) return ''
      const locale = this.$i18n.locale === 'zh' ? 'zh-CN' : 'en-US'
      return new Date(date).toLocaleString(locale, { hour12: false })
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
/* 报告页面级：page-card 内容不应溢出容器 */
.report-matrix {
  ::v-deep .page-card {
    overflow: hidden;
  }
}

.modern-tabs {
  ::v-deep .el-tabs__header {
    margin-bottom: 0;
    padding: 0 20px;
    border-bottom: 1px solid #f0f2f5;
  }
  ::v-deep .el-tabs__content {
    padding: 24px;
  }
}

.tab-content-wrapper {
  min-height: 400px;
}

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
    .time-value {
        font-family: 'SF Mono', monospace;
        font-size: 13px;
        display: flex;
        gap: 8px;
        .divider { color: #C0C4CC; }
    }
  }
}

.table-section {
  overflow-x: auto;
  .section-header {
      display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;
      h3 { margin: 0; font-size: 16px; color: #303133; }
      .hint-text { font-size: 12px; color: #909399; }
  }
}

.nested-detail-container {
    padding: 8px 0;
    background: transparent;
    border-radius: 0;
    box-shadow: none;
    overflow-x: auto;
    max-width: 100%;
    width: 100%;
    box-sizing: border-box;
}

::v-deep .el-table__expanded-cell {
    padding: 12px 16px !important;
}

::v-deep .el-table__expanded-cell .el-table__header-wrapper,
::v-deep .el-table__expanded-cell .el-table__body-wrapper {
    overflow-x: auto;
}

::v-deep .el-table__expanded-cell .el-table__header table,
::v-deep .el-table__expanded-cell .el-table__body table {
    table-layout: auto !important;
    width: max-content !important;
    min-width: 100% !important;
}

::v-deep .el-table__expanded-cell .el-table .cell {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    word-break: normal;
}

.empty-state {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    height: 300px;
    color: #909399;
    i { font-size: 48px; margin-bottom: 16px; color: #E4E7ED; }
    p { font-size: 14px; }
}

.stats-detail {
  .success-text { color: #67C23A; font-weight: 500; }
  .danger-text { color: #F56C6C; font-weight: 500; }
  .warning-text { color: #E6A23C; font-weight: 500; }
}

.status-badge-text {
  font-weight: 500;
  &.running { color: #E6A23C; }
  &.completed { color: #67C23A; }
  &.success { color: #67C23A; }
  &.failed { color: #F56C6C; }
  &.cancelled { color: #F56C6C; }
}

.priority-text {
    font-weight: 600;
    font-size: 12px;
    &.p-P0 { color: #F56C6C; }
    &.p-P1 { color: #E6A23C; }
    &.p-P2, &.p-P3 { color: #909399; }
}

.result-badge {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-size: 12px;
    
    &.success { color: #67C23A; }
    &.failed { color: #F56C6C; }
    &.running { color: #E6A23C; }
    
    &.error { color: #F56C6C; cursor: help; border-bottom: 1px dashed #F56C6C; }
}

.suite-precondition-indicator {
  margin-top: 4px;
  line-height: 1;
}

.rerun-count {
  margin-top: 3px;
  color: #909399;
  font-size: 11px;
}

/* 文本截断通用类：配合 el-tooltip 使用，防止长文本溢出列边界 */
.cell-overflow {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}

::v-deep .clickable-row {
  cursor: pointer;
}
</style>
