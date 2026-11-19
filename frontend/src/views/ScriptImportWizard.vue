<template>
  <div class="modern-ui-page script-import-wizard">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <el-button icon="el-icon-arrow-left" size="small" plain @click="handleCancel">{{ $t('common.back') }}</el-button>
          <h1>{{ $t('testCase.scriptImportTitle') }}</h1>
        </div>
        <div class="header-actions">
          <el-button size="small" @click="handleCancel">{{ $t('common.cancel') }}</el-button>
          <el-button
            type="primary"
            size="small"
            icon="el-icon-check"
            :loading="submitting"
            :disabled="!canSubmit"
            @click="handleSubmit"
          >{{ $t('testCase.scriptSubmit') }}</el-button>
        </div>
      </div>

      <el-alert class="draft-hint" type="info" :closable="false" show-icon :title="$t('testCase.scriptImportHint')" />

      <div class="page-card">
        <div class="section-title">{{ $t('testCase.scriptUpload') }}</div>
        <div class="upload-row">
          <el-upload
            action="#"
            :auto-upload="false"
            :show-file-list="false"
            :on-change="handleScriptChange"
            accept=".py,.json"
          >
            <el-button size="small" icon="el-icon-upload2">{{ $t('testCase.scriptChooseFile') }}</el-button>
          </el-upload>
          <span v-if="scriptName" class="file-name">{{ scriptName }}</span>
          <el-tag v-if="detectedPlatform" type="success" size="small">
            {{ $t('testCase.scriptDetectedPlatform', { platform: platformLabel(detectedPlatform) }) }}
          </el-tag>
        </div>
        <div class="upload-tip">{{ $t('testCase.scriptUploadTip') }}</div>

        <div class="form-row">
          <span class="form-label">{{ $t('testCase.scriptLanguage') }}</span>
          <el-select v-model="language" size="small" class="language-select" :placeholder="$t('testCase.scriptLanguagePlaceholder')">
            <el-option v-for="item in languageOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
          <span class="form-hint">{{ $t('testCase.scriptOverwriteHint') }}</span>
        </div>
      </div>

      <div class="page-card">
        <div class="section-title">{{ $t('testCase.scriptTargetTitle') }}</div>
        <el-radio-group v-model="targetMode" size="small" @change="handleTargetModeChange">
          <el-radio-button label="existing">{{ $t('testCase.scriptTargetExisting') }}</el-radio-button>
          <el-radio-button label="csv">{{ $t('testCase.scriptTargetCsv') }}</el-radio-button>
        </el-radio-group>

        <div v-if="targetMode === 'existing'" class="target-block">
          <el-select
            v-model="targetCaseId"
            filterable
            remote
            clearable
            reserve-keyword
            size="small"
            class="case-select"
            :remote-method="searchCases"
            :loading="caseSearchLoading"
            :placeholder="$t('testCase.scriptSelectCase')"
            @focus="ensureCaseOptions"
            @change="handleCaseChange"
          >
            <el-option
              v-for="item in caseOptions"
              :key="item.id"
              :label="`#${item.id} ${item.title}`"
              :value="item.id"
            />
          </el-select>
        </div>

        <div v-else class="target-block">
          <div class="upload-row">
            <el-upload
              action="#"
              :auto-upload="false"
              :show-file-list="false"
              :on-change="handleCsvChange"
              accept=".csv"
            >
              <el-button size="small" icon="el-icon-upload2">{{ $t('testCase.scriptChooseCsv') }}</el-button>
            </el-upload>
            <span v-if="csvName" class="file-name">{{ csvName }}</span>
            <el-button size="small" :loading="csvParsing" :disabled="!csvFile" @click="handleParseCsv">
              {{ $t('testCase.scriptCsvParse') }}
            </el-button>
          </div>
          <div class="upload-tip">{{ $t('testCase.scriptCsvHint') }}</div>
          <el-radio-group v-if="csvCases.length" v-model="selectedCsvIndex" class="csv-cases" @change="handleCsvCaseChange">
            <el-radio v-for="(item, idx) in csvCases" :key="idx" :label="idx" class="csv-case">
              {{ item.title }}（{{ item.steps.length }} {{ $t('testCase.steps') }}）
            </el-radio>
          </el-radio-group>

          <div v-if="selectedCsvCase" class="csv-draft">
            <div class="section-title csv-draft-title">{{ $t('testCase.scriptCsvDraftTitle') }}</div>
            <div class="form-row">
              <span class="form-label">{{ $t('testCase.caseTitle') }}</span>
              <el-input v-model="csvDraft.title" size="small" class="draft-title-input" />
            </div>
            <div class="form-row">
              <span class="form-label">{{ $t('testCase.linkedApp') }}</span>
              <el-select
                v-model="csvDraft.app_id"
                size="small"
                clearable
                class="draft-select"
                @change="handleCsvDraftAppChange"
              >
                <el-option v-for="app in apps" :key="app.id" :label="app.name" :value="app.id" />
              </el-select>
              <span class="form-label">{{ $t('testCase.belongModule') }}</span>
              <el-cascader
                v-model="csvDraft.module_id"
                :options="getModuleTree(csvDraft.app_id)"
                :props="{ value: 'id', label: 'name', checkStrictly: true, emitPath: false }"
                :placeholder="$t('testCase.selectModule')"
                clearable
                size="small"
                class="draft-module"
              />
              <span class="form-label">{{ $t('testCase.priority') }}</span>
              <el-select v-model="csvDraft.priority" size="small" class="draft-priority">
                <el-option v-for="p in ['P0', 'P1', 'P2', 'P3', 'P4']" :key="p" :label="p" :value="p" />
              </el-select>
            </div>

            <div class="section-subtitle">
              {{ $t('testCase.scriptCsvStepsHint') }}（{{ selectedCsvCase.steps.length }}）
            </div>
            <el-table :data="selectedCsvCase.steps" size="mini" max-height="220" class="csv-step-table">
              <el-table-column type="index" width="50" align="center" />
              <el-table-column prop="action" :label="$t('testCase.recordedStepColumn')" min-width="220" />
              <el-table-column prop="expected_result" :label="$t('testCase.recordedAssertionColumn')" min-width="200" />
            </el-table>

            <div class="section-subtitle">{{ $t('testCase.preconditions') }}</div>
            <condition-list-editor
              v-model="csvDraft.preconditionList"
              :options="availableCases"
              :action-label="$t('testCase.preconditionAction')"
              :case-label="$t('testCase.preconditionRefCase')"
              :action-placeholder="$t('testCase.preconditionActionPlaceholder')"
              :case-placeholder="$t('testCase.preconditionCasePlaceholder')"
              :add-text="$t('testCase.addPrecondition')"
            />

            <div class="section-subtitle">{{ $t('executionDetail.postconditions') }}</div>
            <condition-list-editor
              v-model="csvDraft.postconditionList"
              :options="availableCases"
              :action-label="$t('executionDetail.actionInstruction')"
              :case-label="$t('executionDetail.referenceCase')"
              :action-placeholder="$t('executionDetail.postconditionActionPlaceholder')"
              :case-placeholder="$t('executionDetail.postconditionRefCasePlaceholder')"
              :add-text="$t('executionDetail.addPostcondition')"
            />
          </div>
        </div>
      </div>

      <div v-if="conversion" class="page-card">
        <div class="section-title">{{ $t('testCase.scriptPreview') }}</div>
        <div class="preview-summary">
          {{ $t('testCase.scriptPreviewSteps', { total: conversion.rows.length, valid: conversion.caseData.steps.length }) }}
        </div>

        <el-alert
          v-if="blockingItems.length"
          type="error"
          :closable="false"
          show-icon
          class="preview-alert"
          :title="$t('testCase.scriptBlockingTitle')"
        >
          <div v-for="(item, idx) in blockingItems" :key="idx">{{ item }}</div>
        </el-alert>

        <el-alert
          v-if="warningItems.length"
          type="warning"
          :closable="false"
          show-icon
          class="preview-alert"
          :title="$t('testCase.scriptWarningsTitle')"
        >
          <div v-for="(item, idx) in warningItems" :key="idx">{{ item }}</div>
        </el-alert>

        <el-table :data="conversion.rows" size="small" style="width: 100%">
          <el-table-column :label="$t('common.index')" width="60" align="center">
            <template slot-scope="scope">{{ scope.row.index + 1 }}</template>
          </el-table-column>
          <el-table-column prop="description" :label="$t('testCase.scriptColumnDescription')" min-width="200" show-overflow-tooltip />
          <el-table-column prop="action" :label="$t('testCase.scriptColumnAction')" width="110" align="center" />
          <el-table-column :label="$t('testCase.scriptColumnLocator')" min-width="260">
            <template slot-scope="scope">
              <el-select
                v-if="scope.row.candidates.length > 1"
                :value="scope.row.selected"
                size="mini"
                style="width: 100%"
                @change="handleLocatorChange(scope.row.index, $event)"
              >
                <el-option
                  v-for="(candidate, idx) in scope.row.candidates"
                  :key="idx"
                  :label="`${candidate.strategy}: ${candidate.value}`"
                  :value="idx"
                />
              </el-select>
              <span v-else-if="scope.row.candidates.length === 1" class="locator-text">
                {{ scope.row.candidates[0].strategy }}: {{ scope.row.candidates[0].value }}
              </span>
              <el-tag v-else type="danger" size="mini">{{ $t('testCase.scriptNoLocator') }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('testCase.scriptColumnAssertion')" width="180">
            <template slot-scope="scope">
              <el-tag v-if="scope.row.assertion" :type="scope.row.assertionDefault ? 'info' : 'success'" size="mini">
                {{ assertionLabel(scope.row) }}
              </el-tag>
              <el-tag v-else type="danger" size="mini">{{ $t('testCase.scriptNoAssertion') }}</el-tag>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </div>
</template>

<script>
import { getTestCases, importAppiumScript, parseRecordedCases, submitRecordedCases } from '@/api/testCases'
import { getApps } from '@/api/apps'
import { getModuleTree } from '@/api/modules'
import { convertPlanToCase, parsePlanFromText } from '@/utils/appStepScript'
import ConditionListEditor from '@/components/ConditionListEditor.vue'

export default {
  name: 'ScriptImportWizard',
  components: { ConditionListEditor },
  data() {
    return {
      scriptName: '',
      plan: null,
      language: 'english',
      locatorSelections: [],
      targetMode: 'existing',
      targetCaseId: null,
      caseOptions: [],
      caseSearchLoading: false,
      csvName: '',
      csvFile: null,
      csvCases: [],
      selectedCsvIndex: 0,
      csvParsing: false,
      apps: [],
      moduleTrees: {},
      availableCases: [],
      csvDraft: {
        title: '',
        priority: 'P2',
        app_id: null,
        module_id: null,
        preconditionList: [],
        postconditionList: []
      },
      submitting: false,
      createdCaseId: null
    }
  },
  computed: {
    detectedPlatform() {
      return this.plan ? String(this.plan.platform || '').toLowerCase() : ''
    },
    languageOptions() {
      return [
        { value: 'chinese', label: this.$t('execution.chinese') },
        { value: 'english', label: this.$t('execution.english') },
        { value: 'arabic', label: this.$t('execution.arabic') }
      ]
    },
    conversion() {
      if (!this.plan) return null
      return convertPlanToCase(this.plan, { locatorSelections: this.locatorSelections })
    },
    blockingItems() {
      if (!this.conversion) return []
      return this.conversion.blockingIssues.map(item => this.blockingMessage(item))
    },
    warningItems() {
      if (!this.conversion) return []
      const counts = this.conversion.warningCounts
      const items = []
      const push = (code, count) => {
        if (count > 0) items.push(this.$t(`testCase.${code}`, { count }))
      }
      push('warningMultiLocator', counts.multiLocator)
      push('warningCoordinate', counts.coordinateDropped)
      push('warningNoAssertion', counts.noAssertion)
      push('warningWeakAssertion', counts.weakAssertion)
      push('warningWait', counts.waitDegraded)
      push('warningClearFirst', counts.clearFirstIgnored)
      push('warningSwipeCoordinate', counts.swipeCoordinate)
      return items
    },
    targetReady() {
      if (this.targetMode === 'existing') return Boolean(this.targetCaseId)
      return Boolean(this.selectedCsvCase && this.csvDraft.title.trim())
    },
    selectedCsvCase() {
      return this.csvCases[this.selectedCsvIndex] || null
    },
    canSubmit() {
      return Boolean(
        this.plan &&
        this.language &&
        this.conversion &&
        this.conversion.caseData.steps.length > 0 &&
        this.conversion.blockingIssues.length === 0 &&
        this.targetReady
      )
    }
  },
  created() {
    // 首屏只解析脚本；用例候选延迟到用户实际使用下拉框时再加载。
  },
  methods: {
    platformLabel(platform) {
      return platform === 'ios' ? this.$t('device.ios') : this.$t('device.android')
    },
    assertionLabel(row) {
      const assertion = row.assertion
      if (!assertion) return this.$t('testCase.scriptNoAssertion')
      if (assertion.condition === 'text_contains') {
        return row.assertionDefault
          ? this.$t('testCase.scriptDefaultInputAssertion', { value: assertion.expected_value })
          : this.$t('testCase.scriptAssertionText', { value: assertion.expected_value })
      }
      if (assertion.condition === 'visible') {
        return row.assertionWeak
          ? this.$t('testCase.scriptDefaultWeakAssertion')
          : this.$t('testCase.scriptDefaultTransitionAssertion')
      }
      return String(assertion.condition || '-')
    },
    blockingMessage(item) {
      if (item.code === 'unsupportedAction') {
        return this.$t('testCase.blockingUnsupportedAction', { index: item.index, action: item.action })
      }
      if (item.code === 'swipeNoLocator') {
        return this.$t('testCase.blockingSwipeNoLocator', { index: item.index })
      }
      return this.$t('testCase.blockingNoLocator', { index: item.index })
    },
    readFile(file) {
      return new Promise((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(String(reader.result || ''))
        reader.onerror = () => reject(new Error('read-failed'))
        reader.readAsText(file)
      })
    },
    async handleScriptChange(file) {
      if (!file || !file.raw) return
      if (!/\.(py|json)$/i.test(file.name || '')) {
        this.$message.warning(this.$t('testCase.scriptOnlyFiles'))
        return
      }
      try {
        const text = await this.readFile(file.raw)
        const plan = parsePlanFromText(text)
        this.plan = plan
        this.scriptName = file.name
        this.locatorSelections = plan.steps.map(() => 0)
        this.createdCaseId = null
      } catch (e) {
        this.plan = null
        this.scriptName = ''
        this.locatorSelections = []
        this.$message.error(this.parseErrorMessage(e.message))
      }
    },
    parseErrorMessage(code) {
      const map = {
        'plan-empty': 'scriptParseErrorEmpty',
        'plan-not-found': 'scriptParseErrorNotFound',
        'platform-invalid': 'scriptParseErrorPlatform',
        'steps-empty': 'scriptParseErrorSteps'
      }
      return this.$t(`testCase.${map[code] || 'scriptParseErrorInvalid'}`)
    },
    handleLocatorChange(index, value) {
      this.$set(this.locatorSelections, index, value)
    },
    handleTargetModeChange() {
      this.createdCaseId = null
      if (this.targetMode === 'existing') {
        this.ensureCaseOptions()
      } else {
        this.ensureCsvDraftData()
      }
    },
    ensureCaseOptions() {
      if (this.caseOptions.length === 0 && !this.caseSearchLoading) {
        this.searchCases('')
      }
    },
    async ensureCsvDraftData() {
      if (this.apps.length === 0) {
        try {
          const res = await getApps({ limit: 100 })
          this.apps = res.items || []
        } catch (e) {
          console.error(e)
        }
      }
      if (this.availableCases.length === 0) {
        try {
          const res = await getTestCases({ limit: 500, status: 'active' })
          this.availableCases = res.items || []
        } catch (e) {
          console.error(e)
        }
      }
      if (this.csvDraft.app_id) {
        this.loadModuleTree(this.csvDraft.app_id)
      }
    },
    async loadModuleTree(appId) {
      if (!appId || this.moduleTrees[appId]) return
      try {
        const res = await getModuleTree(appId)
        this.$set(this.moduleTrees, appId, res || [])
      } catch (e) {
        console.error(e)
      }
    },
    getModuleTree(appId) {
      return this.moduleTrees[appId] || []
    },
    async handleCsvDraftAppChange(appId) {
      this.csvDraft.module_id = null
      if (appId) await this.loadModuleTree(appId)
    },
    handleCsvCaseChange(index) {
      this.createdCaseId = null
      this.applyCsvCase(index)
    },
    applyCsvCase(index) {
      const item = this.csvCases[index]
      if (!item) return
      this.csvDraft = {
        title: item.title || '',
        priority: item.priority || 'P2',
        app_id: item.app_id || null,
        module_id: item.module_id || null,
        preconditionList: this.parseConditionList(item.preconditions),
        postconditionList: this.parseConditionList(item.postconditions)
      }
      if (this.csvDraft.app_id) {
        this.loadModuleTree(this.csvDraft.app_id)
      }
    },
    parseConditionList(value) {
      if (!value) return []
      try {
        const data = JSON.parse(value)
        if (!Array.isArray(data)) return []
        return data.map(item => item.type === 'ref_case'
          ? { type: 'ref_case', case_id: item.case_id, title: item.title }
          : { type: 'action', content: item.action || item.content || '' })
      } catch (e) {
        return value.trim() ? [{ type: 'action', content: value }] : []
      }
    },
    serializeConditions(list) {
      if (!list || list.length === 0) return ''
      const items = list
        .filter(item => item.type === 'ref_case'
          ? !!item.case_id
          : !!(item.content && item.content.trim()))
        .map(item => item.type === 'ref_case'
          ? {
              type: 'ref_case',
              case_id: item.case_id,
              title: (this.availableCases.find(tc => tc.id === item.case_id) || {}).title
                || this.$t('testCase.caseIdFallback', { id: item.case_id })
            }
          : { type: 'action', action: item.content.trim() })
      return items.length ? JSON.stringify(items) : ''
    },
    buildCsvPayload() {
      const base = this.selectedCsvCase
      if (!base) return null
      return {
        title: this.csvDraft.title.trim(),
        description: base.description,
        app_id: this.csvDraft.app_id,
        module_id: this.csvDraft.module_id,
        priority: this.csvDraft.priority || 'P2',
        tags: base.tags || [],
        preconditions: this.serializeConditions(this.csvDraft.preconditionList),
        postconditions: this.serializeConditions(this.csvDraft.postconditionList),
        steps: base.steps
      }
    },
    handleCaseChange() {
      this.createdCaseId = null
    },
    async searchCases(query) {
      this.caseSearchLoading = true
      try {
        const res = await getTestCases({ search: query || undefined, limit: 20 })
        this.caseOptions = res.items || []
      } catch (e) {
        console.error(e)
      } finally {
        this.caseSearchLoading = false
      }
    },
    handleCsvChange(file) {
      if (!file || !file.raw) return
      if (!/\.csv$/i.test(file.name || '')) {
        this.$message.warning(this.$t('testCase.recordingOnlyCsv'))
        return
      }
      this.csvFile = file.raw
      this.csvName = file.name
      this.csvCases = []
      this.selectedCsvIndex = 0
      this.createdCaseId = null
      this.csvDraft = {
        title: '',
        priority: 'P2',
        app_id: null,
        module_id: null,
        preconditionList: [],
        postconditionList: []
      }
      // 上传后自动解析，避免“看不到解析结果”
      this.handleParseCsv()
    },
    async handleParseCsv() {
      if (!this.csvFile) return
      this.csvParsing = true
      try {
        const res = await parseRecordedCases(this.csvFile)
        this.csvCases = res.test_cases || []
        this.selectedCsvIndex = 0
        this.createdCaseId = null
        if (!this.csvCases.length) {
          this.$message.warning(this.$t('testCase.scriptCsvEmpty'))
          return
        }
        this.applyCsvCase(0)
        this.ensureCsvDraftData()
      } catch (e) {
        this.$message.error(e.response?.data?.detail || this.$t('testCase.parseFailed'))
      } finally {
        this.csvParsing = false
      }
    },
    async resolveTargetCaseId() {
      if (this.targetMode === 'existing') return this.targetCaseId
      if (this.createdCaseId) return this.createdCaseId
      const payload = this.buildCsvPayload()
      if (!payload) throw new Error('csv-case-required')
      const res = await submitRecordedCases([payload])
      const created = (res.created || [])[0]
      if (!created) throw new Error('csv-case-create-failed')
      this.createdCaseId = created.id
      return created.id
    },
    async handleSubmit() {
      if (!this.canSubmit) {
        if (this.targetMode === 'csv' && !this.csvDraft.title.trim()) {
          this.$message.warning(this.$t('testCase.scriptCsvTitleRequired'))
        } else if (!this.targetReady) {
          this.$message.warning(this.$t('testCase.scriptTargetRequired'))
        } else if (!this.language) {
          this.$message.warning(this.$t('testCase.scriptLanguageRequired'))
        }
        return
      }
      this.submitting = true
      let caseId = null
      try {
        caseId = await this.resolveTargetCaseId()
        await importAppiumScript(caseId, {
          platform: this.conversion.platform,
          language: this.language,
          case: this.conversion.caseData,
          filename: this.scriptName
        })
        this.$message.success(this.$t('testCase.scriptSubmitSuccess'))
        this.$router.push(`/test-cases/${caseId}/edit`)
      } catch (e) {
        const detail = e.response?.data?.detail
        const message = typeof detail === 'string' ? detail : (detail?.message || e.message || '')
        if (caseId) {
          this.$alert(
            this.$t('testCase.scriptCaseCreatedRetry', { id: caseId, message }),
            this.$t('testCase.scriptSubmitFailed'),
            { type: 'error' }
          )
        } else {
          this.$message.error(message || this.$t('testCase.scriptSubmitFailed'))
        }
      } finally {
        this.submitting = false
      }
    },
    async handleCancel() {
      if (!this.plan && !this.csvCases.length) {
        this.$router.push('/test-cases')
        return
      }
      try {
        await this.$confirm(this.$t('testCase.scriptDiscard'), this.$t('common.warning'), { type: 'warning' })
        this.$router.push('/test-cases')
      } catch (e) {
        // 取消
      }
    }
  }
}
</script>

<style lang="scss" scoped>
.script-import-wizard {
  .draft-hint {
    margin-bottom: 16px;
  }

  .page-card {
    margin-bottom: 16px;

    .section-title {
      font-size: 14px;
      font-weight: 600;
      color: var(--text-primary, #303133);
      margin-bottom: 12px;
    }
  }

  .upload-row {
    display: flex;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;

    .file-name {
      font-size: 13px;
      color: var(--text-secondary, #606266);
      max-width: 360px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
  }

  .upload-tip,
  .form-hint {
    font-size: 12px;
    color: var(--text-secondary, #909399);
    line-height: 18px;
    margin-top: 8px;
  }

  .form-row {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-top: 14px;
    flex-wrap: wrap;

    .form-label {
      font-size: 13px;
      color: var(--text-secondary, #606266);
    }

    .language-select {
      width: 160px;
    }
  }

  .target-block {
    margin-top: 14px;

    .case-select {
      width: 360px;
      max-width: 100%;
    }
  }

  .csv-cases {
    display: flex;
    flex-direction: column;
    gap: 6px;
    margin-top: 12px;

    .csv-case {
      margin-right: 0;
    }
  }

  .csv-draft {
    margin-top: 16px;
    padding-top: 14px;
    border-top: 1px dashed var(--border-color, #ebeef5);

    .csv-draft-title {
      margin-bottom: 10px;
    }

    .draft-title-input {
      width: 320px;
      max-width: 100%;
    }

    .draft-select {
      width: 160px;
    }

    .draft-module {
      width: 200px;
    }

    .draft-priority {
      width: 90px;
    }

    .section-subtitle {
      font-size: 13px;
      color: var(--text-secondary, #606266);
      margin: 12px 0 8px;
    }

    .csv-step-table {
      margin-bottom: 4px;
    }
  }

  .preview-summary {
    font-size: 13px;
    color: var(--text-secondary, #606266);
    margin-bottom: 10px;
  }

  .preview-alert {
    margin-bottom: 12px;

    div {
      line-height: 20px;
    }
  }

  .locator-text {
    font-size: 12px;
    color: var(--text-secondary, #606266);
    word-break: break-all;
  }
}
</style>
