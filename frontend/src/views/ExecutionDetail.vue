<template>
  <div class="modern-ui-page execution-detail">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <h1>{{ $t('executionRecord.executionDetail') }} #{{ executionId }}</h1>
        </div>
        <div class="header-actions">
          <el-tooltip
            v-for="variant in scriptVariants"
            :key="variant.variantKey"
            placement="bottom"
            :content="scriptVersionTip(variant)"
          >
            <el-button
              icon="el-icon-download"
              size="small"
              :loading="downloadingPlatform === variant.variantKey"
              @click="downloadAppiumScript(variant)"
            >
              {{ $t('testCase.downloadPlatformScript', { platform: variantLabel(variant) }) }}
              <span v-if="scriptVersion(variant).scriptVersion" class="script-version-inline">
                v{{ scriptVersion(variant).scriptVersion }}
              </span>
            </el-button>
          </el-tooltip>
          <el-button @click="$router.back()">{{ $t('common.back') }}</el-button>
          <el-button
            v-if="['pending', 'running'].includes(execution.status)"
            type="danger"
            @click="handleCancel"
          >{{ $t('report.cancelExecution') }}</el-button>
        </div>
      </div>

      <div class="page-card" v-loading="loading">
        <el-descriptions :title="$t('executionDetail.executionInfo')" :column="3" border>
          <el-descriptions-item :label="$t('executionRecord.testCase')">{{ execution.test_case_name }}</el-descriptions-item>
          <el-descriptions-item :label="$t('executionRecord.triggerType')">{{ getTriggerText(execution.trigger_type) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('executionDetail.executionMode')">
            <el-tag :type="execution.execution_mode === 'script' ? 'warning' : 'info'" size="small">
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
          <el-descriptions-item :label="$t('executionDetail.appName')">{{ execution.app_name || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('executionDetail.androidVersion')">{{ execution.android_version_name || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('executionDetail.androidBundleId')">{{ execution.android_bundle_id || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('executionDetail.iosVersion')">{{ execution.ios_version_name || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('executionDetail.iosBundleId')">{{ execution.ios_bundle_id || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('executionDetail.appDefaultLanguage')">{{ getLanguageText(execution.app_default_language) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('executionDetail.executionLanguage')">{{ getLanguageText(execution.app_language) }}</el-descriptions-item>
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

      <div class="page-card" style="margin-top: 20px">
        <h3>{{ $t('executionDetail.deviceExecution') }}</h3>
        <el-tabs v-model="activeDevice" @tab-click="loadDeviceSteps">
          <el-tab-pane
            v-for="ed in execution.execution_devices"
            :key="ed.id"
            :label="getDeviceTabLabel(ed)"
            :name="String(ed.id)"
          >
            <!-- 按 phase 分组展示步骤 -->
            <div v-if="!isScriptExecution && stepsLoading" v-loading="stepsLoading" style="height: 100px"></div>
            <script-execution-result v-else-if="isScriptExecution" :execution-device="ed" />
            <template v-else>
              <!-- 套件级前置条件组 -->
              <div v-if="groupedSteps.suite_precondition.length > 0" class="phase-section">
                <div class="phase-header phase-suite-precond">
                  <i class="el-icon-s-flag"></i>
                  <span>{{ $t('suitePrecondition.title') }}</span>
                  <span v-if="groupedSteps.suite_precondition[0].ref_case_title" class="ref-case-name">
                    — {{ groupedSteps.suite_precondition[0].ref_case_title }}
                  </span>
                  <!-- 已自动跳过：用 tag 提示，不再显示步骤数 -->
                  <el-tag v-if="suitePrecondAlreadyDone" size="mini" type="success" style="margin-left: 8px">{{ $t('suitePrecondition.alreadySkipped') }}</el-tag>
                  <el-tag v-else size="mini" type="info" style="margin-left: 8px">
                    {{ $t('suitePrecondition.stepCount', { count: groupedSteps.suite_precondition.length }) }}
                  </el-tag>
                </div>

                <!-- 已自动跳过：显示横幅说明，不展开步骤列表 -->
                <div v-if="suitePrecondAlreadyDone" class="suite-precond-skipped-banner">
                  <i class="el-icon-success"></i>
                  {{ $t('suitePrecondition.skippedBanner') }}
                </div>

                <!-- 正常执行：展开步骤表格 -->
                <el-table v-else :data="groupedSteps.suite_precondition" border size="small" style="margin-bottom: 4px">
                  <el-table-column prop="step_order" label="#" width="50" align="center" />
                  <el-table-column :label="$t('executionDetail.instruction')" min-width="220" show-overflow-tooltip>
                    <template slot-scope="scope"><span :class="{skipped: scope.row.status === 'skipped'}">{{ scope.row.step_action || '-' }}</span></template>
                  </el-table-column>
                  <el-table-column :label="$t('executionDetail.expectedResult')" min-width="140" show-overflow-tooltip>
                    <template slot-scope="scope">
                      <span v-if="scope.row.step_expected" :class="{skipped: scope.row.status === 'skipped'}">{{ scope.row.step_expected }}</span>
                      <span v-else style="color:#C0C4CC">-</span>
                    </template>
                  </el-table-column>
                  <el-table-column prop="status" :label="$t('common.status')" width="100">
                    <template slot-scope="scope">
                      <el-tag :type="getStepStatusType(scope.row.status)" size="mini">{{ getStepStatusText(scope.row.status) }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column prop="from_cache" :label="$t('executionDetail.source')" width="70">
                    <template slot-scope="scope">
                      <span v-if="!scope.row.id">-</span>
                      <el-tag v-else :type="scope.row.from_cache ? 'warning' : ''" size="mini">{{ scope.row.from_cache ? $t('executionDetail.cache') : $t('executionDetail.ai') }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column prop="duration_ms" :label="$t('executionRecord.duration')" width="80">
                    <template slot-scope="scope">{{ scope.row.duration_ms ? `${(scope.row.duration_ms / 1000).toFixed(2)}s` : '-' }}</template>
                  </el-table-column>
                  <el-table-column :label="$t('executionDetail.errorMessage')" width="180">
                    <template slot-scope="scope">
                      <el-tooltip v-if="scope.row.error_message" placement="top" effect="dark" :open-delay="300">
                        <div slot="content" style="max-width: 400px; word-break: break-all; white-space: pre-wrap;">{{ scope.row.error_message }}</div>
                        <span class="error-cell-truncate">{{ scope.row.error_message }}</span>
                      </el-tooltip>
                      <span v-else>-</span>
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('executionDetail.actualScreenshot')" width="80" align="center">
                    <template slot-scope="scope">
                      <el-button v-if="scope.row.main_screenshot_path" type="text" size="small" @click="viewScreenshot(scope.row.main_screenshot_path)">{{ $t('common.view') }}</el-button>
                      <span v-else>-</span>
                    </template>
                  </el-table-column>
                </el-table>
              </div>

              <!-- 用例级前置条件组 -->
              <div v-if="groupedSteps.case_precondition.length > 0" class="phase-section">
                <div class="phase-header phase-case-precond">
                  <i class="el-icon-document"></i>
                  <span>{{ $t('suitePrecondition.casePrecondition') }}</span>
                  <span v-if="groupedSteps.case_precondition[0].ref_case_title" class="ref-case-name">
                    — {{ groupedSteps.case_precondition[0].ref_case_title }}
                  </span>
                  <el-tag size="mini" type="info" style="margin-left: 8px">
                    {{ $t('suitePrecondition.stepCount', { count: groupedSteps.case_precondition.length }) }}
                  </el-tag>
                </div>
                <el-table :data="groupedSteps.case_precondition" border size="small" style="margin-bottom: 4px">
                  <el-table-column prop="step_order" label="#" width="50" align="center" />
                  <el-table-column :label="$t('executionDetail.instruction')" min-width="220" show-overflow-tooltip>
                    <template slot-scope="scope"><span :class="{skipped: scope.row.status === 'skipped'}">{{ scope.row.step_action || '-' }}</span></template>
                  </el-table-column>
                  <el-table-column :label="$t('executionDetail.expectedResult')" min-width="140" show-overflow-tooltip>
                    <template slot-scope="scope">
                      <span v-if="scope.row.step_expected" :class="{skipped: scope.row.status === 'skipped'}">{{ scope.row.step_expected }}</span>
                      <span v-else style="color:#C0C4CC">-</span>
                    </template>
                  </el-table-column>
                  <el-table-column prop="status" :label="$t('common.status')" width="100">
                    <template slot-scope="scope">
                      <el-tag :type="getStepStatusType(scope.row.status)" size="mini">{{ getStepStatusText(scope.row.status) }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column prop="from_cache" :label="$t('executionDetail.source')" width="70">
                    <template slot-scope="scope">
                      <span v-if="!scope.row.id">-</span>
                      <el-tag v-else :type="scope.row.from_cache ? 'warning' : ''" size="mini">{{ scope.row.from_cache ? $t('executionDetail.cache') : $t('executionDetail.ai') }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column prop="duration_ms" :label="$t('executionRecord.duration')" width="80">
                    <template slot-scope="scope">{{ scope.row.duration_ms ? `${(scope.row.duration_ms / 1000).toFixed(2)}s` : '-' }}</template>
                  </el-table-column>
                  <el-table-column :label="$t('executionDetail.errorMessage')" width="180">
                    <template slot-scope="scope">
                      <el-tooltip v-if="scope.row.error_message" placement="top" effect="dark" :open-delay="300">
                        <div slot="content" style="max-width: 400px; word-break: break-all; white-space: pre-wrap;">{{ scope.row.error_message }}</div>
                        <span class="error-cell-truncate">{{ scope.row.error_message }}</span>
                      </el-tooltip>
                      <span v-else>-</span>
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('executionDetail.actualScreenshot')" width="80" align="center">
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
                  <el-tag size="mini" style="margin-left: 8px">{{ $t('suitePrecondition.stepCount', { count: groupedSteps.main.length }) }}</el-tag>
                </div>
                <el-table :data="groupedSteps.main" border size="small" style="margin-bottom: 4px">
                  <el-table-column prop="step_order" :label="$t('executionDetail.step')" width="60" align="center" />
                  <el-table-column :label="$t('executionDetail.instruction')" min-width="280" show-overflow-tooltip>
                    <template slot-scope="scope">{{ scope.row.step_action || '-' }}</template>
                  </el-table-column>
                  <el-table-column :label="$t('executionDetail.expectedResult')" min-width="160" show-overflow-tooltip>
                    <template slot-scope="scope">{{ scope.row.step_expected || '-' }}</template>
                  </el-table-column>
                  <el-table-column prop="status" :label="$t('common.status')" width="100">
                    <template slot-scope="scope">
                      <el-tag :type="getStepStatusType(scope.row.status)" size="small">{{ getStepStatusText(scope.row.status) }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column prop="from_cache" :label="$t('executionDetail.source')" width="70">
                    <template slot-scope="scope">
                      <span v-if="!scope.row.id">-</span>
                      <el-tag v-else :type="scope.row.from_cache ? 'warning' : ''" size="mini">{{ scope.row.from_cache ? $t('executionDetail.cache') : $t('executionDetail.ai') }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column prop="duration_ms" :label="$t('executionRecord.duration')" width="90">
                    <template slot-scope="scope">{{ scope.row.duration_ms ? `${(scope.row.duration_ms / 1000).toFixed(2)}s` : '-' }}</template>
                  </el-table-column>
                  <el-table-column :label="$t('executionDetail.errorMessage')" width="180">
                    <template slot-scope="scope">
                      <el-tooltip v-if="scope.row.error_message" placement="top" effect="dark" :open-delay="300">
                        <div slot="content" style="max-width: 400px; word-break: break-all; white-space: pre-wrap;">{{ scope.row.error_message }}</div>
                        <span class="error-cell-truncate">{{ scope.row.error_message }}</span>
                      </el-tooltip>
                      <span v-else>-</span>
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('executionDetail.actualScreenshot')" width="80" align="center">
                    <template slot-scope="scope">
                      <el-button v-if="scope.row.main_screenshot_path" type="text" size="small" @click="viewScreenshot(scope.row.main_screenshot_path)">{{ $t('common.view') }}</el-button>
                      <span v-else>-</span>
                    </template>
                  </el-table-column>
                </el-table>
              </div>

              <!-- 后置条件组 -->
              <div v-if="groupedSteps.postcondition.length > 0" class="phase-section">
                <div class="phase-header phase-postcond">
                  <i class="el-icon-check"></i>
                  <span>{{ $t('suitePrecondition.postcondition') }}</span>
                  <span v-if="groupedSteps.postcondition[0].ref_case_title" class="ref-case-name">
                    — {{ groupedSteps.postcondition[0].ref_case_title }}
                  </span>
                  <el-tag size="mini" type="success" style="margin-left: 8px">
                    {{ $t('suitePrecondition.stepCount', { count: groupedSteps.postcondition.length }) }}
                  </el-tag>
                </div>
                <el-table :data="groupedSteps.postcondition" border size="small">
                  <el-table-column prop="step_order" label="#" width="50" align="center" />
                  <el-table-column :label="$t('executionDetail.instruction')" min-width="220" show-overflow-tooltip>
                    <template slot-scope="scope">{{ scope.row.step_action || '-' }}</template>
                  </el-table-column>
                  <el-table-column :label="$t('executionDetail.expectedResult')" min-width="140" show-overflow-tooltip>
                    <template slot-scope="scope">
                      <span v-if="scope.row.step_expected">{{ scope.row.step_expected }}</span>
                      <span v-else style="color:#C0C4CC">-</span>
                    </template>
                  </el-table-column>
                  <el-table-column prop="status" :label="$t('common.status')" width="100">
                    <template slot-scope="scope">
                      <el-tag :type="getStepStatusType(scope.row.status)" size="mini">{{ getStepStatusText(scope.row.status) }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column prop="from_cache" :label="$t('executionDetail.source')" width="70">
                    <template slot-scope="scope">
                      <span v-if="!scope.row.id">-</span>
                      <el-tag v-else :type="scope.row.from_cache ? 'warning' : ''" size="mini">{{ scope.row.from_cache ? $t('executionDetail.cache') : $t('executionDetail.ai') }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column prop="duration_ms" :label="$t('executionRecord.duration')" width="80">
                    <template slot-scope="scope">{{ scope.row.duration_ms ? `${(scope.row.duration_ms / 1000).toFixed(2)}s` : '-' }}</template>
                  </el-table-column>
                  <el-table-column :label="$t('executionDetail.errorMessage')" width="180">
                    <template slot-scope="scope">
                      <el-tooltip v-if="scope.row.error_message" placement="top" effect="dark" :open-delay="300">
                        <div slot="content" style="max-width: 400px; word-break: break-all; white-space: pre-wrap;">{{ scope.row.error_message }}</div>
                        <span class="error-cell-truncate">{{ scope.row.error_message }}</span>
                      </el-tooltip>
                      <span v-else>-</span>
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('executionDetail.actualScreenshot')" width="80" align="center">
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
    </div>

    <el-dialog :title="screenshotTitle" :visible.sync="screenshotVisible" width="80%" custom-class="modern-dialog">
      <div class="screenshot-wrapper">
        <img :src="screenshotUrl" :alt="$t('common.screenshot')" />
      </div>
    </el-dialog>
  </div>
</template>

<script>
import { getExecution, getExecutionDeviceSteps, cancelExecution } from '@/api/executions'
import { getAppiumScriptDownload } from '@/api/testCases'
import ScriptExecutionResult from '@/components/ScriptExecutionResult.vue'
import ExecutionCaseContent from '@/components/ExecutionCaseContent.vue'
import { scriptVariants as parseScriptVariants, scriptVersionInfo } from '@/utils/appiumScripts'

export default {
  name: 'ExecutionDetail',
  components: { ScriptExecutionResult, ExecutionCaseContent },
  data() {
    return {
      loading: false,
      stepsLoading: false,
      execution: {},
      activeDevice: '',
      deviceSteps: [],
      screenshotVisible: false,
      screenshotUrl: '',
      screenshotTitle: '',
      downloadingPlatform: '',
      refreshTimer: null
    }
  },
  computed: {
    executionId() {
      return this.$route.params.id
    },
    isScriptExecution() {
      return this.execution.execution_mode === 'script'
    },
    scriptVariants() {
      return parseScriptVariants(this.execution.appium_scripts)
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
    // 套件前置是否已被正常跳过（本次计划中已由第一个用例执行，后续自动略过）
    suitePrecondAlreadyDone() {
      const steps = this.groupedSteps.suite_precondition
      if (steps.length === 0) return false
      // 所有步骤均为 skipped 且 error_message 包含「已在当前设备」或「已完成」关键词
      const allSkipped = steps.every(s => s.status === 'skipped')
      const hasSkipReason = steps.some(s =>
        s.error_message && (
          s.error_message.includes('已在当前设备') ||
          s.error_message.includes('已完成') ||
          s.error_message.includes('已执行')
        )
      )
      return allSkipped && hasSkipReason
    },
    plannedPhaseGroups() {
      const plannedGroups = this.execution.planned_step_groups || {}
      const phases = ['suite_precondition', 'case_precondition', 'postcondition']
      return phases.reduce((groups, phase) => {
        const steps = Array.isArray(plannedGroups[phase]) ? plannedGroups[phase] : []
        groups[phase] = steps.map(step => ({
          ...step,
          id: null,
          execution_device_id: Number(this.activeDevice) || null,
          status: step.status || 'pending',
          error_message: null,
          from_cache: false,
          duration_ms: null,
          main_screenshot_path: null,
          phase,
          _planned: true
        }))
        return groups
      }, {
        suite_precondition: [],
        case_precondition: [],
        postcondition: []
      })
    },
    plannedMainSteps() {
      const plannedGroups = this.execution.planned_step_groups || {}
      const steps = Array.isArray(plannedGroups.main) ? plannedGroups.main : []
      return steps
        .slice()
        .sort((a, b) => (a.step_order || 0) - (b.step_order || 0))
        .map(step => ({
          id: null,
          execution_device_id: Number(this.activeDevice) || null,
          test_step_id: step.test_step_id,
          step_order: step.step_order,
          status: 'pending',
          error_message: null,
          from_cache: false,
          duration_ms: null,
          main_screenshot_path: null,
          phase: 'main',
          step_action: step.step_action,
          step_expected: step.step_expected,
          expected_image_url: step.expected_image_url,
          _planned: true
        }))
    },
    // 按 phase 分组步骤。主体步骤以测试用例步骤为骨架，执行结果回来后覆盖状态和截图。
    groupedSteps() {
      const groups = {
        suite_precondition: this.plannedPhaseGroups.suite_precondition,
        case_precondition: this.plannedPhaseGroups.case_precondition,
        main: this.plannedMainSteps,
        postcondition: this.plannedPhaseGroups.postcondition
      }
      const mainIndex = new Map()
      groups.main.forEach((step, index) => {
        if (step.test_step_id) {
          mainIndex.set(`id:${step.test_step_id}`, index)
        }
        mainIndex.set(`order:${step.step_order}`, index)
      })
      const phaseIndexes = {}
      for (const phase of ['suite_precondition', 'case_precondition', 'postcondition']) {
        phaseIndexes[phase] = this.createStepIndex(groups[phase])
      }

      for (const step of this.deviceSteps) {
        const phase = step.phase || 'main'
        if (phase === 'main' || !groups[phase]) {
          const byId = step.test_step_id ? mainIndex.get(`id:${step.test_step_id}`) : undefined
          const byOrder = mainIndex.get(`order:${step.step_order}`)
          const index = byId !== undefined ? byId : byOrder

          if (index !== undefined) {
            groups.main.splice(index, 1, {
              ...groups.main[index],
              ...step,
              step_action: step.step_action || groups.main[index].step_action,
              step_expected: step.step_expected || groups.main[index].step_expected,
              expected_image_url: groups.main[index].expected_image_url
            })
          } else {
            groups.main.push(step)
          }
          continue
        }

        const phaseIndex = phaseIndexes[phase]
        const byId = step.test_step_id ? phaseIndex.get(`case:${step.ref_case_id || ''}:id:${step.test_step_id}`) : undefined
        const byOrder = phaseIndex.get(`case:${step.ref_case_id || ''}:order:${step.step_order}`)
        const index = byId !== undefined ? byId : byOrder

        if (index !== undefined) {
          groups[phase].splice(index, 1, {
            ...groups[phase][index],
            ...step,
            step_action: step.step_action || groups[phase][index].step_action,
            step_expected: step.step_expected || groups[phase][index].step_expected
          })
        } else {
          groups[phase].push(step)
        }
      }

      groups.main.sort((a, b) => (a.step_order || 0) - (b.step_order || 0))
      return groups
    },
    isExecutionActive() {
      return ['pending', 'running'].includes(this.execution.status)
    }
  },
  beforeDestroy() {
    this.stopAutoRefresh()
  },
  activated() {
    this.updateAutoRefresh()
  },
  deactivated() {
    this.stopAutoRefresh()
  },
  created() {
    this.screenshotTitle = this.$t('common.screenshot')
    this.loadExecution()
  },
  watch: {
    '$i18n.locale'() {
      this.screenshotTitle = this.$t('common.screenshot')
    }
  },
  methods: {
    platformLabel(platform) {
      return platform === 'ios' ? 'iOS' : 'Android'
    },
    variantLabel(variant) {
      return this.platformLabel(variant.platform) + ' / ' + this.getLanguageText(variant.language)
    },
    scriptVersion(variant) {
      return scriptVersionInfo(variant)
    },
    scriptVersionTip(variant) {
      const info = scriptVersionInfo(variant)
      if (!info.outdated) {
        return this.$t('testCase.scriptVersionLatest')
      }
      return this.$t('testCase.scriptVersionOutdated', {
        script: info.scriptVersion,
        template: info.templateVersion
      })
    },
    async downloadAppiumScript(variant) {
      this.downloadingPlatform = variant.variantKey
      try {
        const content = await getAppiumScriptDownload(this.execution.test_case_id, variant.platform, variant.language)
        const blob = content instanceof Blob ? content : new Blob([content], { type: 'text/x-python;charset=utf-8' })
        const downloadUrl = window.URL.createObjectURL(blob)
        const link = document.createElement('a')
        link.href = downloadUrl
        link.download = 'test_case_' + this.execution.test_case_id + '_' + variant.platform + '_' + variant.language + '_appium.py'
        document.body.appendChild(link)
        link.click()
        document.body.removeChild(link)
        window.URL.revokeObjectURL(downloadUrl)
      } finally {
        this.downloadingPlatform = ''
      }
    },
    createStepIndex(steps) {
      const index = new Map()
      steps.forEach((step, position) => {
        const refCaseId = step.ref_case_id || ''
        if (step.test_step_id) {
          index.set(`case:${refCaseId}:id:${step.test_step_id}`, position)
        }
        index.set(`case:${refCaseId}:order:${step.step_order}`, position)
      })
      return index
    },
    async loadExecution(options = {}) {
      const silent = options.silent === true
      if (!silent) {
        this.loading = true
      }
      try {
        const previousActiveDevice = this.activeDevice
        this.execution = await getExecution(this.executionId)

        if (this.execution.execution_devices && this.execution.execution_devices.length > 0) {
          const stillExists = previousActiveDevice && this.execution.execution_devices.some(ed => String(ed.id) === previousActiveDevice)
          this.activeDevice = stillExists ? previousActiveDevice : String(this.execution.execution_devices[0].id)
          await this.loadDeviceSteps(null, { silent })
        }

        this.updateAutoRefresh()
      } finally {
        if (!silent) {
          this.loading = false
        }
      }
    },
    async loadDeviceSteps(tab, options = {}) {
      if (this.isScriptExecution) {
        this.deviceSteps = []
        this.stepsLoading = false
        return
      }
      const deviceId = tab && tab.name ? tab.name : this.activeDevice
      if (!deviceId) return

      const silent = options.silent === true
      if (!silent) {
        this.stepsLoading = true
      }
      try {
        // 直接使用 API 返回数据（已按 phase 排序，含快照字段和 phase 字段）
        // 旧数据 phase=main，通过 groupedSteps 计算属性自动归入主体步骤组
        this.deviceSteps = await getExecutionDeviceSteps(this.executionId, deviceId)
      } finally {
        if (!silent) {
          this.stepsLoading = false
        }
      }
    },
    updateAutoRefresh() {
      if (this.isExecutionActive) {
        this.startAutoRefresh()
      } else {
        this.stopAutoRefresh()
      }
    },
    startAutoRefresh() {
      if (this.refreshTimer) return
      this.refreshTimer = setInterval(() => {
        this.loadExecution({ silent: true })
      }, 3000)
    },
    stopAutoRefresh() {
      if (!this.refreshTimer) return
      clearInterval(this.refreshTimer)
      this.refreshTimer = null
    },

    getDeviceTabLabel(ed) {
      const status = this.getStatusText(ed.status)
      return `${ed.device_name || `Device${ed.device_id}`} (${status})`
    },
    viewScreenshot(path) {
      if (!path) {
        this.$message.warning(this.$t('executionDetail.screenshotNotFound'))
        return
      }
      
      // 如果已经是完整URL（OSS），直接使用
      if (path.startsWith('http://') || path.startsWith('https://')) {
        this.screenshotUrl = path
      } else {
        // 本地文件，需要通过后端API访问
        this.screenshotUrl = `${this.$axios.defaults.baseURL || 'http://localhost:8000'}/api/files/screenshots?path=${encodeURIComponent(path)}`
      }
      
      this.screenshotVisible = true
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
    getStepStatusType(status) {
      const map = {
        pending: 'info',
        running: '',
        success: 'success',
        failed: 'danger',
        skipped: 'warning'
      }
      return map[status] || 'info'
    },
    getStepStatusText(status) {
      const map = {
        pending: this.$t('executionRecord.pending'),
        running: this.$t('executionRecord.running'),
        success: this.$t('common.success'),
        failed: this.$t('common.failed'),
        skipped: this.$t('executionDetail.skipped')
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
    async handleCancel() {
      try {
        await this.$confirm(this.$t('executionDetail.confirmCancel'), this.$t('common.info'), { type: 'warning' })
        await cancelExecution(this.executionId)
        this.$message.success(this.$t('executionConsole.cancelled'))
        
        // 停止自动刷新
        if (this.refreshTimer) {
          clearInterval(this.refreshTimer)
          this.refreshTimer = null
        }
        
        // 重新加载执行信息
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
h3 {
  margin: 0 0 16px;
  font-size: 16px;
}

.script-version-inline {
  margin-left: 4px;
  color: #909399;
  font-size: 12px;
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

.phase-section ::v-deep .el-table .cell {
  word-break: break-word;
  white-space: normal;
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
}
</style>
