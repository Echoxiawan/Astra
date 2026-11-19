<template>
  <div class="execution-detail-view" :class="{ embedded: isEmbedded }">
    <div v-if="!isEmbedded" class="page-card" v-loading="loading">
      <div v-if="!isEmbedded" class="detail-header" style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 15px;">
        <h3 style="margin: 0; font-size: 16px; font-weight: bold;">{{ $t('executionDetail.titleWithId', { id: executionId }) }}</h3>
        <el-button
          v-if="['pending', 'running'].includes(execution.status)"
          type="danger"
          size="small"
          @click="handleCancel"
        >{{ $t('executionDetail.cancelExecution') }}</el-button>
      </div>

      <el-descriptions :column="3" border size="small">
        <el-descriptions-item :label="$t('executionDetail.caseId')">#{{ execution.test_case_id }}</el-descriptions-item>
        <el-descriptions-item :label="$t('executionDetail.caseModule')">{{ execution.test_case_module || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('executionDetail.testCase')">{{ execution.test_case_name }}</el-descriptions-item>
        <el-descriptions-item :label="$t('executionRecord.triggerType')">{{ getTriggerText(execution.trigger_type) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('executionDetail.executionMode')">
          <el-tag :type="execution.execution_mode === 'script' ? 'warning' : 'info'" size="mini">
            {{ execution.execution_mode === 'script' ? $t('execution.scriptRun') : $t('execution.aiRun') }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item :label="$t('executionRecord.planExecutionId')">
          <el-link
            v-if="execution.plan_execution_id"
            type="primary"
            :underline="false"
            @click="$router.push({ path: '/reports', query: { plan_execution_id: execution.plan_execution_id } })"
          >
            #{{ execution.plan_execution_id }}
          </el-link>
          <span v-else>-</span>
        </el-descriptions-item>
        <el-descriptions-item :label="$t('common.status')">
          <el-tag :type="getStatusType(execution.status)" size="small">
            {{ getStatusText(execution.status) }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item :label="$t('common.createTime')">{{ formatDate(execution.created_at) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('executionRecord.startTime')">{{ formatDate(execution.started_at) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('executionRecord.endTime')">{{ formatDate(execution.finished_at) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('executionRecord.createdBy')">{{ execution.created_by || '-' }}</el-descriptions-item>
      </el-descriptions>
    </div>

    <execution-case-content v-if="isScriptExecution" :execution="execution" />

    <!-- 熔断器状态提示 -->
    <el-alert
      v-if="isCircuitBreakerTriggered"
      :title="$t('executionDetail.circuitBreakerTriggered')"
      type="warning"
      :description="$t('executionDetail.circuitBreakerDescription')"
      show-icon
      :closable="false"
      style="margin-top: 20px"
    />

    <div class="page-card steps-card">
      <h3 v-if="!isEmbedded">{{ $t('executionDetail.deviceExecution') }}</h3>
      <el-tabs v-model="activeDevice" @tab-click="loadDeviceSteps">
        <el-tab-pane
          v-for="ed in filteredDevices"
          :key="ed.id"
          :label="getDeviceTabLabel(ed)"
          :name="String(ed.id)"
        >
          <div v-if="!isScriptExecution && stepsLoading" v-loading="stepsLoading" style="height: 100px"></div>
          <script-execution-result v-else-if="isScriptExecution" :execution-device="ed" />
          <template v-else>
            <!-- 套件级前置条件组 -->
            <div v-if="groupedCombinedSteps.suite_precondition.length > 0" class="phase-section">
              <div class="phase-header phase-suite-precond">
                <i class="el-icon-s-flag"></i>
                <span>{{ $t('suitePrecondition.title') }}</span>
                <span v-if="groupedCombinedSteps.suite_precondition[0].ref_case_title" class="ref-case-name">
                  — {{ groupedCombinedSteps.suite_precondition[0].ref_case_title }}
                </span>
                <el-tag v-if="suitePrecondAlreadyDone" size="mini" type="success" style="margin-left: 8px">{{ $t('suitePrecondition.alreadySkipped') }}</el-tag>
                <el-tag v-else size="mini" type="info" style="margin-left: 8px">
                  {{ $t('suitePrecondition.stepCount', { count: groupedCombinedSteps.suite_precondition.length }) }}
                </el-tag>
              </div>
              <div v-if="suitePrecondAlreadyDone" class="suite-precond-skipped-banner">
                <i class="el-icon-success"></i>
                {{ $t('suitePrecondition.skippedBanner') }}
              </div>
              <el-table
                v-else
                ref="stepTables"
                :key="getStepTableKey('suite_precondition')"
                :data="groupedCombinedSteps.suite_precondition"
                :row-key="getStepRowKey"
                border
                size="small"
                class="phase-step-table"
                style="margin-bottom: 4px; width: 100%;"
              >
                <el-table-column prop="step_order" label="#" width="50" align="center" />
                <el-table-column :label="$t('executionDetail.instruction')" min-width="200" show-overflow-tooltip>
                  <template slot-scope="scope">
                    <span :class="{skipped: scope.row.status === 'skipped'}">{{ scope.row.action || '-' }}</span>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.expectedResult')" min-width="160" show-overflow-tooltip>
                  <template slot-scope="scope">
                    <span v-if="scope.row.expected_result" :class="{skipped: scope.row.status === 'skipped'}">{{ scope.row.expected_result }}</span>
                    <span v-else style="color:#C0C4CC">-</span>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.expectedScreenshot')" width="90" align="center">
                  <template slot-scope="scope">
                    <el-button v-if="scope.row.expected_image_url" type="text" size="small" @click="viewScreenshot(scope.row.expected_image_url)">{{ $t('common.view') }}</el-button>
                    <span v-else>-</span>
                  </template>
                </el-table-column>
                <el-table-column prop="status" :label="$t('common.status')" width="80" align="center">
                  <template slot-scope="scope">
                    <el-tag :type="getStepStatusType(scope.row.status)" size="mini">{{ getStepStatusText(scope.row.status) }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="from_cache" :label="$t('executionDetail.source')" width="70" align="center">
                  <template slot-scope="scope">
                    <span v-if="!scope.row.id">-</span>
                    <el-tag v-else :type="scope.row.from_cache ? 'warning' : ''" size="mini">{{ scope.row.from_cache ? $t('executionDetail.cache') : $t('executionDetail.ai') }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="duration_ms" :label="$t('executionRecord.duration')" width="75" align="center">
                  <template slot-scope="scope">{{ scope.row.duration_ms ? `${(scope.row.duration_ms / 1000).toFixed(2)}s` : '-' }}</template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.errorMessage')" min-width="180" show-overflow-tooltip>
                  <template slot-scope="scope">
                    <el-tooltip v-if="scope.row.error_message" placement="top" effect="dark" :open-delay="300">
                      <div slot="content" style="max-width: 400px; word-break: break-all; white-space: pre-wrap;">{{ scope.row.error_message }}</div>
                      <span class="error-cell-truncate">{{ scope.row.error_message }}</span>
                    </el-tooltip>
                    <span v-else>-</span>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.actualScreenshot')" width="90" align="center">
                  <template slot-scope="scope">
                    <el-button v-if="scope.row.main_screenshot_path" type="text" size="small" @click="viewScreenshot(scope.row.main_screenshot_path)">{{ $t('common.view') }}</el-button>
                    <span v-else>-</span>
                  </template>
                </el-table-column>
              </el-table>
            </div>

            <!-- 用例级前置条件组 -->
            <div v-if="groupedCombinedSteps.case_precondition.length > 0" class="phase-section">
              <div class="phase-header phase-case-precond">
                <i class="el-icon-document"></i>
                <span>{{ $t('suitePrecondition.casePrecondition') }}</span>
                <span v-if="groupedCombinedSteps.case_precondition[0].ref_case_title" class="ref-case-name">
                  — {{ groupedCombinedSteps.case_precondition[0].ref_case_title }}
                </span>
                <el-tag size="mini" type="info" style="margin-left: 8px">
                  {{ $t('suitePrecondition.stepCount', { count: groupedCombinedSteps.case_precondition.length }) }}
                </el-tag>
              </div>
              <el-table
                ref="stepTables"
                :key="getStepTableKey('case_precondition')"
                :data="groupedCombinedSteps.case_precondition"
                :row-key="getStepRowKey"
                border
                size="small"
                class="phase-step-table"
                style="margin-bottom: 4px; width: 100%;">
                <el-table-column prop="step_order" label="#" width="50" align="center" />
                <el-table-column :label="$t('executionDetail.instruction')" min-width="200" show-overflow-tooltip>
                  <template slot-scope="scope">
                    <span :class="{skipped: scope.row.status === 'skipped'}">{{ scope.row.action || '-' }}</span>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.expectedResult')" min-width="160" show-overflow-tooltip>
                  <template slot-scope="scope">
                    <span v-if="scope.row.expected_result" :class="{skipped: scope.row.status === 'skipped'}">{{ scope.row.expected_result }}</span>
                    <span v-else style="color:#C0C4CC">-</span>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.expectedScreenshot')" width="90" align="center">
                  <template slot-scope="scope">
                    <el-button v-if="scope.row.expected_image_url" type="text" size="small" @click="viewScreenshot(scope.row.expected_image_url)">{{ $t('common.view') }}</el-button>
                    <span v-else>-</span>
                  </template>
                </el-table-column>
                <el-table-column prop="status" :label="$t('common.status')" width="80" align="center">
                  <template slot-scope="scope">
                    <el-tag :type="getStepStatusType(scope.row.status)" size="mini">{{ getStepStatusText(scope.row.status) }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="from_cache" :label="$t('executionDetail.source')" width="70" align="center">
                  <template slot-scope="scope">
                    <span v-if="!scope.row.id">-</span>
                    <el-tag v-else :type="scope.row.from_cache ? 'warning' : ''" size="mini">{{ scope.row.from_cache ? $t('executionDetail.cache') : $t('executionDetail.ai') }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="duration_ms" :label="$t('executionRecord.duration')" width="75" align="center">
                  <template slot-scope="scope">{{ scope.row.duration_ms ? `${(scope.row.duration_ms / 1000).toFixed(2)}s` : '-' }}</template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.errorMessage')" min-width="180" show-overflow-tooltip>
                  <template slot-scope="scope">
                    <el-tooltip v-if="scope.row.error_message" placement="top" effect="dark" :open-delay="300">
                      <div slot="content" style="max-width: 400px; word-break: break-all; white-space: pre-wrap;">{{ scope.row.error_message }}</div>
                      <span class="error-cell-truncate">{{ scope.row.error_message }}</span>
                    </el-tooltip>
                    <span v-else>-</span>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.actualScreenshot')" width="90" align="center">
                  <template slot-scope="scope">
                    <el-button v-if="scope.row.main_screenshot_path" type="text" size="small" @click="viewScreenshot(scope.row.main_screenshot_path)">{{ $t('common.view') }}</el-button>
                    <span v-else>-</span>
                  </template>
                </el-table-column>
              </el-table>
            </div>

            <!-- 主体测试步骤组 -->
            <div class="phase-section">
              <div class="phase-header phase-main">
                <i class="el-icon-video-play"></i>
                <span>{{ $t('suitePrecondition.mainSteps') }}</span>
                <el-tag size="mini" style="margin-left: 8px">{{ $t('suitePrecondition.stepCount', { count: groupedCombinedSteps.main.length }) }}</el-tag>
              </div>
              <el-table
                ref="stepTables"
                :key="getStepTableKey('main')"
                :data="groupedCombinedSteps.main"
                :row-key="getStepRowKey"
                border
                size="small"
                class="phase-step-table"
                style="margin-bottom: 4px; width: 100%;"
                :empty-text="$t('executionDetail.noStepData')"
              >
                <el-table-column prop="step_order" :label="$t('executionDetail.step')" width="50" align="center" />
                <el-table-column :label="$t('executionDetail.instruction')" min-width="200" show-overflow-tooltip>
                  <template slot-scope="scope">{{ scope.row.action || '-' }}</template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.expectedResult')" min-width="160" show-overflow-tooltip>
                  <template slot-scope="scope">{{ scope.row.expected_result || '-' }}</template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.expectedScreenshot')" width="90" align="center">
                  <template slot-scope="scope">
                    <el-button v-if="scope.row.expected_image_url" type="text" size="small" @click="viewScreenshot(scope.row.expected_image_url)">{{ $t('common.view') }}</el-button>
                    <span v-else>-</span>
                  </template>
                </el-table-column>
                <el-table-column prop="status" :label="$t('common.status')" width="80" align="center">
                  <template slot-scope="scope">
                    <el-tag :type="getStepStatusType(scope.row.status)" size="mini">{{ getStepStatusText(scope.row.status) }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="from_cache" :label="$t('executionDetail.source')" width="70" align="center">
                  <template slot-scope="scope">
                    <el-tag :type="scope.row.from_cache ? 'warning' : ''" size="mini">
                      {{ scope.row.from_cache ? $t('executionDetail.cache') : $t('executionDetail.ai') }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="duration_ms" :label="$t('executionRecord.duration')" width="75" align="center">
                  <template slot-scope="scope">{{ scope.row.duration_ms ? `${(scope.row.duration_ms / 1000).toFixed(2)}s` : '-' }}</template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.errorMessage')" min-width="180" show-overflow-tooltip>
                  <template slot-scope="scope">
                    <el-tooltip v-if="scope.row.error_message" placement="top" effect="dark" :open-delay="300">
                      <div slot="content" style="max-width: 400px; word-break: break-all; white-space: pre-wrap;">{{ scope.row.error_message }}</div>
                      <span class="error-cell-truncate">{{ scope.row.error_message }}</span>
                    </el-tooltip>
                    <span v-else>-</span>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.actualScreenshot')" width="90" align="center">
                  <template slot-scope="scope">
                    <el-button v-if="scope.row.main_screenshot_path" type="text" size="small" @click="viewScreenshot(scope.row.main_screenshot_path)">{{ $t('common.view') }}</el-button>
                    <span v-else>-</span>
                  </template>
                </el-table-column>
              </el-table>
            </div>

            <!-- 后置条件组 -->
            <div v-if="groupedCombinedSteps.postcondition.length > 0" class="phase-section">
              <div class="phase-header phase-postcond">
                <i class="el-icon-check"></i>
                <span>{{ $t('suitePrecondition.postcondition') }}</span>
                <span v-if="groupedCombinedSteps.postcondition[0].ref_case_title" class="ref-case-name">
                  — {{ groupedCombinedSteps.postcondition[0].ref_case_title }}
                </span>
                <el-tag size="mini" type="success" style="margin-left: 8px">
                  {{ $t('suitePrecondition.stepCount', { count: groupedCombinedSteps.postcondition.length }) }}
                </el-tag>
              </div>
              <el-table
                ref="stepTables"
                :key="getStepTableKey('postcondition')"
                :data="groupedCombinedSteps.postcondition"
                :row-key="getStepRowKey"
                border
                size="small"
                class="phase-step-table"
                style="margin-bottom: 4px; width: 100%;"
              >
                <el-table-column prop="step_order" label="#" width="50" align="center" />
                <el-table-column :label="$t('executionDetail.instruction')" min-width="200" show-overflow-tooltip>
                  <template slot-scope="scope">{{ scope.row.action || '-' }}</template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.expectedResult')" min-width="160" show-overflow-tooltip>
                  <template slot-scope="scope">
                    <span v-if="scope.row.expected_result">{{ scope.row.expected_result }}</span>
                    <span v-else style="color:#C0C4CC">-</span>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.expectedScreenshot')" width="90" align="center">
                  <template slot-scope="scope">
                    <el-button v-if="scope.row.expected_image_url" type="text" size="small" @click="viewScreenshot(scope.row.expected_image_url)">{{ $t('common.view') }}</el-button>
                    <span v-else>-</span>
                  </template>
                </el-table-column>
                <el-table-column prop="status" :label="$t('common.status')" width="80" align="center">
                  <template slot-scope="scope">
                    <el-tag :type="getStepStatusType(scope.row.status)" size="mini">{{ getStepStatusText(scope.row.status) }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="from_cache" :label="$t('executionDetail.source')" width="70" align="center">
                  <template slot-scope="scope">
                    <span v-if="!scope.row.id">-</span>
                    <el-tag v-else :type="scope.row.from_cache ? 'warning' : ''" size="mini">{{ scope.row.from_cache ? $t('executionDetail.cache') : $t('executionDetail.ai') }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="duration_ms" :label="$t('executionRecord.duration')" width="75" align="center">
                  <template slot-scope="scope">{{ scope.row.duration_ms ? `${(scope.row.duration_ms / 1000).toFixed(2)}s` : '-' }}</template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.errorMessage')" min-width="180" show-overflow-tooltip>
                  <template slot-scope="scope">
                    <el-tooltip v-if="scope.row.error_message" placement="top" effect="dark" :open-delay="300">
                      <div slot="content" style="max-width: 400px; word-break: break-all; white-space: pre-wrap;">{{ scope.row.error_message }}</div>
                      <span class="error-cell-truncate">{{ scope.row.error_message }}</span>
                    </el-tooltip>
                    <span v-else>-</span>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('executionDetail.actualScreenshot')" width="90" align="center">
                  <template slot-scope="scope">
                    <el-button v-if="scope.row.main_screenshot_path" type="text" size="small" @click="viewScreenshot(scope.row.main_screenshot_path)">{{ $t('common.view') }}</el-button>
                    <span v-else>-</span>
                  </template>
                </el-table-column>
              </el-table>
            </div>
          </template>
        </el-tab-pane>
      </el-tabs>
    </div>

    <el-dialog :title="screenshotTitle" :visible.sync="screenshotVisible" width="80%" append-to-body custom-class="modern-dialog">
      <div class="screenshot-wrapper">
        <img :src="screenshotUrl" :alt="$t('common.screenshot')" />
      </div>
    </el-dialog>
  </div>
</template>

<script>
import { getExecution, getExecutionDeviceSteps, cancelExecution } from '@/api/executions'
import ScriptExecutionResult from '@/components/ScriptExecutionResult.vue'
import ExecutionCaseContent from '@/components/ExecutionCaseContent.vue'

export default {
  name: 'ExecutionDetailView',
  components: { ScriptExecutionResult, ExecutionCaseContent },
  props: {
    executionId: {
      type: Number,
      required: true
    },
    deviceIds: {
      type: Array,
      default: () => []
    },
    isEmbedded: {
      type: Boolean,
      default: false
    }
  },
  data() {
    return {
      loading: false,
      stepsLoading: false,
      execution: {},
      activeDevice: '',
      deviceSteps: [],
      stepsRequestSeq: 0,
      screenshotVisible: false,
      screenshotUrl: '',
      screenshotTitle: ''
    }
  },
  watch: {
    '$i18n.locale'() {
      this.screenshotTitle = this.$t('common.screenshot')
    },
    executionId: {
      immediate: true,
      handler(val) {
        if (val) {
          this.loadExecution()
        }
      }
    },
    deviceIds: {
      deep: true,
      handler() {
        const devices = this.filteredDevices
        if (devices.length === 0) {
          this.activeDevice = ''
          this.deviceSteps = []
          return
        }

        const nextActiveDevice = devices.find(d => String(d.id) === this.activeDevice)
          ? this.activeDevice
          : String(devices[0].id)

        if (nextActiveDevice !== this.activeDevice) {
          this.activeDevice = nextActiveDevice
          this.loadDeviceSteps()
        }
      }
    }
  },
  computed: {
    isScriptExecution() {
      return this.execution.execution_mode === 'script'
    },
    isCircuitBreakerTriggered() {
      if (this.execution.execution_devices) {
        for (const ed of this.execution.execution_devices) {
          if (ed.last_error && ed.last_error.includes('Circuit breaker triggered')) {
            return true
          }
        }
      }
      if (this.deviceSteps) {
        for (const step of this.deviceSteps) {
          if (step.error_message && step.error_message.includes('Circuit breaker triggered')) {
            return true
          }
        }
      }
      return false
    },
    filteredDevices() {
      if (!this.execution || !this.execution.execution_devices) return []
      if (!this.deviceIds || this.deviceIds.length === 0) {
        return this.execution.execution_devices
      }
      return this.execution.execution_devices.filter(d => this.deviceIds.includes(d.device_id))
    },
    combinedSteps() {
      const resultRows = (this.deviceSteps || []).map(step => this.normalizeStep(step, false))
      const resultIndexes = this.createStepIndexes(resultRows)
      const pendingRows = this.getSnapshotSteps()
        .map(step => this.normalizeStep(step, true))
        .filter(step => this.getStepKeys(step).every(key => !resultIndexes.has(key)))
      const rows = [...resultRows, ...pendingRows]

      const phaseOrder = { suite_precondition: 1, case_precondition: 2, main: 3, postcondition: 4 }
      return rows.sort((a, b) => {
        const phaseDiff = (phaseOrder[a.phase] || 3) - (phaseOrder[b.phase] || 3)
        if (phaseDiff !== 0) return phaseDiff
        return (a.step_order || 0) - (b.step_order || 0)
      })
    },
    groupedCombinedSteps() {
      const groups = { suite_precondition: [], case_precondition: [], main: [], postcondition: [] }
      for (const step of this.combinedSteps) {
        const phase = step.phase || 'main'
        const target = groups[phase] || groups.main
        target.push(step)
      }
      return groups
    },
    suitePrecondAlreadyDone() {
      const steps = this.groupedCombinedSteps.suite_precondition
      if (steps.length === 0) return false
      const allSkipped = steps.every(s => s.status === 'skipped')
      const hasSkipReason = steps.some(s =>
        s.error_message && (
          s.error_message.includes('已在当前设备') ||
          s.error_message.includes('已完成') ||
          s.error_message.includes('已执行')
        )
      )
      return allSkipped && hasSkipReason
    }
  },
  created() {
    this.screenshotTitle = this.$t('common.screenshot')
  },
  methods: {
    async loadExecution() {
      this.loading = true
      try {
        this.execution = await getExecution(this.executionId)

        if (this.execution.execution_devices && this.execution.execution_devices.length > 0) {
          const devices = this.execution.execution_devices.map(ed => ({
            id: ed.device_id,
            name: ed.device_name,
            platform: 'unknown'
          }))
          this.$emit('loaded', devices)

          if (this.deviceIds && this.deviceIds.length > 0) {
            const found = this.execution.execution_devices.find(d => this.deviceIds.includes(d.device_id))
            if (found) {
              this.activeDevice = String(found.id)
            } else {
              this.activeDevice = String(this.execution.execution_devices[0].id)
            }
          } else {
            this.activeDevice = String(this.execution.execution_devices[0].id)
          }
          this.loadDeviceSteps()
        } else {
          this.activeDevice = ''
          this.deviceSteps = []
        }
      } finally {
        this.loading = false
      }
    },
    getSnapshotSteps() {
      const groups = this.execution.planned_step_groups || {}
      return [
        ...(groups.suite_precondition || []),
        ...(groups.case_precondition || []),
        ...(groups.main || []),
        ...(groups.postcondition || [])
      ]
    },
    normalizeStep(step, planned) {
      return {
        ...step,
        id: planned ? null : step.id,
        execution_device_id: planned ? Number(this.activeDevice) || null : step.execution_device_id,
        step_order: step.step_order,
        test_step_id: step.test_step_id,
        status: step.status || 'pending',
        error_message: planned ? null : step.error_message,
        from_cache: planned ? false : step.from_cache,
        duration_ms: planned ? null : step.duration_ms,
        main_screenshot_path: planned ? null : step.main_screenshot_path,
        extra_screenshots: planned ? [] : (step.extra_screenshots || []),
        phase: step.phase || 'main',
        ref_case_id: step.ref_case_id || null,
        action: step.step_action || step.action || '-',
        expected_result: step.step_expected || step.expected_result || null,
        expected_image_url: step.expected_image_url || null
      }
    },
    createStepIndexes(steps) {
      const indexes = new Map()
      steps.forEach((step, index) => {
        for (const key of this.getStepKeys(step)) {
          if (!indexes.has(key)) {
            indexes.set(key, index)
          }
        }
      })
      return indexes
    },
    getStepKeys(step) {
      const phase = step.phase || 'main'
      const refCaseId = step.ref_case_id || ''
      const keys = []
      if (step.test_step_id) {
        keys.push(`${phase}:${refCaseId}:id:${step.test_step_id}`)
      }
      keys.push(`${phase}:${refCaseId}:order:${step.step_order || 0}`)
      return keys
    },
    async loadDeviceSteps(tab) {
      if (this.isScriptExecution) {
        this.deviceSteps = []
        this.stepsLoading = false
        return
      }
      const deviceId = tab && tab.name ? tab.name : this.activeDevice
      if (!deviceId) return

      this.activeDevice = String(deviceId)
      const requestSeq = ++this.stepsRequestSeq
      this.stepsLoading = true
      this.deviceSteps = []
      try {
        const steps = await getExecutionDeviceSteps(this.executionId, deviceId)
        if (requestSeq === this.stepsRequestSeq && String(deviceId) === this.activeDevice) {
          this.deviceSteps = steps
        }
      } finally {
        if (requestSeq === this.stepsRequestSeq) {
          this.stepsLoading = false
          this.refreshStepTableLayout()
        }
      }
    },
    getStepTableKey(phase) {
      const stepSignature = (this.deviceSteps || [])
        .map(step => `${step.id}:${step.main_screenshot_path || ''}`)
        .join(',')
      return `${this.executionId}:${this.activeDevice}:${phase}:${stepSignature}`
    },
    getStepRowKey(row) {
      if (!row) return ''
      if (row.id) return `result:${row.id}`
      return `planned:${row.phase || 'main'}:${row.ref_case_id || ''}:${row.test_step_id || ''}:${row.step_order || ''}`
    },
    refreshStepTableLayout() {
      this.$nextTick(() => {
        const tables = Array.isArray(this.$refs.stepTables)
          ? this.$refs.stepTables
          : [this.$refs.stepTables].filter(Boolean)
        tables.forEach(table => {
          if (table && typeof table.doLayout === 'function') {
            table.doLayout()
          }
        })
      })
    },
    getDeviceTabLabel(ed) {
      const status = this.getStatusText(ed.status)
      const deviceLabel = ed.device_name || this.$t('executionDetail.deviceLabel', { id: ed.device_id })
      return `${deviceLabel} (${status})`
    },
    viewScreenshot(path) {
      if (!path) {
        this.$message.warning(this.$t('executionDetail.screenshotNotFound'))
        return
      }
      if (path.startsWith('http://') || path.startsWith('https://')) {
        this.screenshotUrl = path
      } else {
        this.screenshotUrl = `${this.$axios.defaults.baseURL || 'http://localhost:8000'}/api/files/screenshots?path=${encodeURIComponent(path)}`
      }
      this.screenshotVisible = true
    },
    getStatusType(status) {
      const map = { pending: 'info', running: '', success: 'success', failed: 'danger', partial_success: 'warning', skipped: 'warning' }
      return map[status] || 'info'
    },
    getStatusText(status) {
      const map = {
        pending: this.$t('executionDetail.status.pending'),
        running: this.$t('executionDetail.status.running'),
        success: this.$t('executionDetail.status.success'),
        failed: this.$t('executionDetail.status.failed'),
        partial_success: this.$t('executionDetail.status.partialSuccess'),
        skipped: this.$t('executionDetail.status.skipped')
      }
      return map[status] || status
    },
    getStepStatusType(status) {
      const map = { pending: 'info', running: '', success: 'success', failed: 'danger', skipped: 'warning' }
      return map[status] || 'info'
    },
    getStepStatusText(status) {
      const map = {
        pending: this.$t('executionDetail.stepStatus.pending'),
        running: this.$t('executionDetail.stepStatus.running'),
        success: this.$t('executionDetail.stepStatus.success'),
        failed: this.$t('executionDetail.stepStatus.failed'),
        skipped: this.$t('executionDetail.stepStatus.skipped')
      }
      return map[status] || status
    },
    getTriggerText(type) {
      const map = {
        manual: this.$t('executionRecord.triggerManual'),
        schedule: this.$t('executionRecord.triggerSchedule'),
        api: this.$t('executionRecord.triggerApi')
      }
      return map[type] || type
    },
    async handleCancel() {
      try {
        await this.$confirm(this.$t('executionDetail.confirmCancel'), this.$t('common.warning'), { type: 'warning' })
        await cancelExecution(this.executionId)
        this.$message.success(this.$t('executionDetail.cancelled'))
        await this.loadExecution()
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    formatDate(date) {
      if (!date) return '-'
      const locale = this.$i18n.locale === 'zh' ? 'zh-CN' : 'en-US'
      return new Date(date).toLocaleString(locale)
    }
  }
}
</script>

<style lang="scss" scoped>
.page-card {
  background: #fff;
  padding: 15px;
  border-radius: 4px;
}

.steps-card {
  margin-top: 20px;
}

.embedded {
  .steps-card {
    margin-top: 0;
    padding: 0;
    background: transparent;
    border-radius: 0;
  }

  ::v-deep .el-tabs__header {
    margin-bottom: 8px;
  }

  ::v-deep .el-tabs__content {
    overflow: visible;
  }

  .phase-section {
    max-width: 100%;
  }

  .phase-step-table {
    min-width: 1200px;
  }

  ::v-deep .el-table__header-wrapper,
  ::v-deep .el-table__body-wrapper {
    overflow-x: auto;
  }

  ::v-deep .el-table__header table,
  ::v-deep .el-table__body table {
    table-layout: auto !important;
    width: max-content !important;
    min-width: 100% !important;
  }

  ::v-deep .el-table .cell {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    word-break: normal;
  }

  /* 嵌套模式下：表头不换行 */
  ::v-deep .el-table th .cell {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
}

h3 {
  margin: 0 0 16px;
  font-size: 16px;
}

.screenshot-wrapper {
  text-align: center;

  img {
    max-width: 100%;
    max-height: 70vh;
  }
}

/* 步骤阶段分组样式 */
.phase-section {
  margin-bottom: 16px;
  overflow-x: auto;
  padding-bottom: 4px;
}

/* 非嵌套独立模式下保留表格最小宽度以确保完整显示 */
.execution-detail-view:not(.embedded) .phase-step-table {
  min-width: 1200px;
}

.embedded .phase-step-table {
  min-width: 1200px;
}

.phase-section ::v-deep .el-table .cell {
  word-break: break-word;
  overflow-wrap: anywhere;
  white-space: normal;
  min-width: 0;
}

/* 指令列强制不压缩过窄 */
.phase-section ::v-deep .el-table td,
.phase-section ::v-deep .el-table th {
  vertical-align: middle;
}

.phase-header {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 14px;
  border-radius: 6px 6px 0 0;
  font-size: 13px;
  font-weight: 600;

  i {
    font-size: 14px;
  }

  .ref-case-name {
    font-size: 12px;
    font-weight: 400;
    color: inherit;
    opacity: 0.8;
  }
}

.phase-suite-precond {
  background: linear-gradient(90deg, #e8f4fd 0%, #f0f9ff 100%);
  border-left: 4px solid #409EFF;
  color: #1a6ebb;
}

.phase-case-precond {
  background: linear-gradient(90deg, #fdf6ec 0%, #fffbf5 100%);
  border-left: 4px solid #E6A23C;
  color: #b07a1a;
}

.phase-main {
  background: linear-gradient(90deg, #f0f9eb 0%, #f6ffed 100%);
  border-left: 4px solid #67C23A;
  color: #3a8c1a;
}

.phase-postcond {
  background: linear-gradient(90deg, #f5f0fd 0%, #f9f5ff 100%);
  border-left: 4px solid #909399;
  color: #5a5f6a;
}

/* 套件前置条件已自动跳过横幅 */
.suite-precond-skipped-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 16px;
  background: #f0f9ff;
  border: 1px dashed #b3d8f7;
  border-radius: 4px;
  color: #1a6ebb;
  font-size: 13px;
  margin-bottom: 4px;

  i {
    font-size: 16px;
    color: #67C23A;
  }
}

/* 跳过步骤样式 */
.skipped {
  color: #C0C4CC;
  text-decoration: line-through;
}

.error-cell-truncate {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  cursor: help;
  max-width: 200px;
}
</style>
