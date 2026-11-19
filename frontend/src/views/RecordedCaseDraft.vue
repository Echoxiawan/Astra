<template>
  <div class="modern-ui-page recorded-case-draft">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <el-button icon="el-icon-arrow-left" size="small" plain @click="handleCancel">{{ $t('common.back') }}</el-button>
          <h1>{{ $t('testCase.recordedDraftTitle') }}</h1>
          <el-tag v-if="filename" type="info" size="small">{{ filename }}</el-tag>
        </div>
        <div class="header-actions">
          <el-button size="small" @click="handleCancel">{{ $t('common.cancel') }}</el-button>
          <el-button type="primary" size="small" icon="el-icon-check" :loading="submitting" @click="handleSubmit">
            {{ $t('testCase.submitToLibrary') }}
          </el-button>
        </div>
      </div>

      <el-alert class="draft-hint" type="info" :closable="false" show-icon :title="$t('testCase.recordedDraftHint')" />

      <div v-for="(item, idx) in cases" :key="idx" class="page-card case-card">
        <div class="case-header-row">
          <span class="index-badge">{{ idx + 1 }}</span>
          <el-input v-model="item.title" size="small" class="title-input" :placeholder="$t('testCase.caseTitle')" />
          <el-select v-model="item.priority" size="small" class="priority-select">
            <el-option v-for="p in priorities" :key="p" :label="p" :value="p" />
          </el-select>
          <el-select
            v-model="item.app_id"
            size="small"
            class="app-select"
            clearable
            :placeholder="$t('testCase.linkedApp')"
            @change="handleAppChange(item)"
          >
            <el-option v-for="app in apps" :key="app.id" :label="app.name" :value="app.id" />
          </el-select>
          <el-cascader
            v-model="item.module_id"
            :options="getModuleTree(item.app_id)"
            :props="{ value: 'id', label: 'name', checkStrictly: true, emitPath: false }"
            :placeholder="$t('testCase.belongModule')"
            clearable
            size="small"
            class="module-select"
          />
          <el-button type="text" icon="el-icon-delete" class="danger" @click="removeCase(idx)" />
        </div>

        <div class="section">
          <div class="section-title">{{ $t('testCase.testSteps') }} ({{ item.steps.length }})</div>
          <div v-if="item.steps.length" class="step-header">
            <span class="step-num"></span>
            <span class="step-action">{{ $t('testCase.recordedStepColumn') }}</span>
            <span class="step-expected">{{ $t('testCase.recordedAssertionColumn') }}</span>
            <span class="step-action-gap"></span>
          </div>
          <div v-for="(step, sIdx) in item.steps" :key="sIdx" class="step-row">
            <span class="step-num">{{ sIdx + 1 }}.</span>
            <el-input v-model="step.action" size="mini" class="step-action" :placeholder="$t('testCase.stepInstruction')" />
            <el-input v-model="step.expected_result" size="mini" class="step-expected" :placeholder="$t('testCase.expectedResult')" />
            <el-button type="text" icon="el-icon-delete" class="danger step-remove" @click="removeStep(item, sIdx)" />
          </div>
          <el-button type="text" icon="el-icon-plus" size="mini" @click="addStep(item)">{{ $t('testCase.addStep') }}</el-button>
        </div>

        <div class="section">
          <div class="section-title">{{ $t('testCase.preconditions') }}</div>
          <condition-list-editor
            v-model="item.preconditionList"
            :options="caseOptions(item)"
            :action-label="$t('testCase.preconditionAction')"
            :case-label="$t('testCase.preconditionRefCase')"
            :action-placeholder="$t('testCase.preconditionActionPlaceholder')"
            :case-placeholder="$t('testCase.preconditionCasePlaceholder')"
            :add-text="$t('testCase.addPrecondition')"
          />
        </div>

        <div class="section">
          <div class="section-title">{{ $t('executionDetail.postconditions') }}</div>
          <condition-list-editor
            v-model="item.postconditionList"
            :options="caseOptions(item)"
            :action-label="$t('executionDetail.actionInstruction')"
            :case-label="$t('executionDetail.referenceCase')"
            :action-placeholder="$t('executionDetail.postconditionActionPlaceholder')"
            :case-placeholder="$t('executionDetail.postconditionRefCasePlaceholder')"
            :add-text="$t('executionDetail.addPostcondition')"
          />
        </div>
      </div>

      <div v-if="cases.length === 0" class="page-card empty-tip">{{ $t('testCase.recordedDraftEmpty') }}</div>
    </div>
  </div>
</template>

<script>
import { getApps } from '@/api/apps'
import { getModuleTree } from '@/api/modules'
import { getTestCases, submitRecordedCases } from '@/api/testCases'
import ConditionListEditor from '@/components/ConditionListEditor.vue'

const DRAFT_STORAGE_KEY = 'recorded-case-draft'

export default {
  name: 'RecordedCaseDraft',
  components: { ConditionListEditor },
  data() {
    return {
      filename: '',
      cases: [],
      apps: [],
      moduleTrees: {},
      availableCases: [],
      submitting: false,
      priorities: ['P0', 'P1', 'P2', 'P3', 'P4']
    }
  },
  created() {
    if (!this.loadDraft()) {
      this.$message.warning(this.$t('testCase.recordedDraftEmpty'))
      this.$router.replace('/test-cases')
      return
    }
    this.loadApps()
    this.loadAvailableCases()
  },
  methods: {
    loadDraft() {
      let draft = null
      try {
        draft = JSON.parse(sessionStorage.getItem(DRAFT_STORAGE_KEY) || 'null')
      } catch (e) {
        draft = null
      }
      if (!draft || !Array.isArray(draft.cases) || draft.cases.length === 0) {
        return false
      }
      this.filename = draft.filename || ''
      this.cases = draft.cases.map(tc => ({
        title: tc.title || '',
        description: tc.description || '',
        app_id: tc.app_id || null,
        module_id: tc.module_id || null,
        priority: tc.priority || 'P2',
        tags: tc.tags || [],
        steps: (tc.steps || []).map(step => ({
          action: step.action || '',
          expected_result: step.expected_result || '',
          test_data: step.test_data || null
        })),
        preconditionList: [],
        postconditionList: []
      }))
      return true
    },
    async loadApps() {
      try {
        const res = await getApps({ limit: 100 })
        this.apps = res.items || []
      } catch (e) {
        console.error(e)
      }
    },
    async loadAvailableCases() {
      try {
        const res = await getTestCases({ limit: 500, status: 'active' })
        this.availableCases = res.items || []
      } catch (e) {
        console.error(e)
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
    async handleAppChange(item) {
      item.module_id = null
      await this.loadModuleTree(item.app_id)
    },
    caseOptions(item) {
      if (!item.app_id) return this.availableCases
      return this.availableCases.filter(tc => tc.app_id === item.app_id)
    },
    addStep(item) {
      item.steps.push({ action: '', expected_result: '', test_data: null })
    },
    removeStep(item, index) {
      item.steps.splice(index, 1)
    },
    async removeCase(index) {
      try {
        await this.$confirm(this.$t('testCase.confirmDelete'), this.$t('common.warning'), { type: 'warning' })
        this.cases.splice(index, 1)
      } catch (e) {
        // 取消
      }
    },
    serializeConditionList(list) {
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
    buildPayload() {
      return this.cases.map(item => ({
        title: (item.title || '').trim(),
        description: item.description,
        app_id: item.app_id,
        module_id: item.module_id,
        priority: item.priority || 'P2',
        tags: item.tags || [],
        preconditions: this.serializeConditionList(item.preconditionList),
        postconditions: this.serializeConditionList(item.postconditionList),
        steps: item.steps
          .filter(step => (step.action || '').trim())
          .map(step => ({
            action: step.action.trim(),
            expected_result: step.expected_result,
            test_data: step.test_data
          }))
      }))
    },
    validate(payload) {
      const errors = []
      payload.forEach((item, idx) => {
        const label = item.title || this.$t('testCase.recordedDraftItem', { index: idx + 1 })
        if (!item.title) errors.push(`${label}：${this.$t('testCase.caseTitleRequired')}`)
        if (!item.steps.length) errors.push(`${label}：${this.$t('testCase.needAtLeastOneStep')}`)
      })
      return errors
    },
    async handleSubmit() {
      const payload = this.buildPayload()
      const errors = this.validate(payload)
      if (errors.length > 0) {
        this.$alert(errors.join('\n'), this.$t('testCase.recordedDraftInvalid'), { type: 'warning' })
        return
      }

      this.submitting = true
      try {
        const res = await submitRecordedCases(payload)
        sessionStorage.removeItem(DRAFT_STORAGE_KEY)
        this.$message.success(res.message || this.$t('common.createSuccess'))
        this.$router.push('/test-cases')
      } catch (e) {
        const detail = e.response?.data?.detail
        if (detail && typeof detail === 'object' && Array.isArray(detail.errors)) {
          this.$alert(detail.errors.join('\n'), detail.message || this.$t('testCase.importFailed'), { type: 'error' })
        } else {
          this.$message.error(detail || this.$t('testCase.importFailed'))
        }
      } finally {
        this.submitting = false
      }
    },
    async handleCancel() {
      try {
        await this.$confirm(this.$t('testCase.recordedDraftDiscard'), this.$t('common.warning'), { type: 'warning' })
        sessionStorage.removeItem(DRAFT_STORAGE_KEY)
        this.$router.push('/test-cases')
      } catch (e) {
        // 取消
      }
    }
  }
}
</script>

<style lang="scss" scoped>
.recorded-case-draft {
  .draft-hint {
    margin-bottom: 16px;
  }

  .case-card {
    margin-bottom: 16px;
  }

  .case-header-row {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;

    .index-badge {
      flex-shrink: 0;
      width: 24px;
      height: 24px;
      line-height: 24px;
      text-align: center;
      border-radius: 12px;
      background: var(--bg-secondary, #f0f2f5);
      font-size: 12px;
      font-weight: 600;
      color: var(--text-secondary, #606266);
    }

    .title-input {
      flex: 1;
      min-width: 220px;
    }

    .priority-select {
      width: 90px;
    }

    .app-select {
      width: 160px;
    }

    .module-select {
      width: 180px;
    }
  }

  .section {
    margin-top: 14px;
    padding-top: 12px;
    border-top: 1px solid var(--border-color, #ebeef5);

    .section-title {
      font-size: 13px;
      color: var(--text-secondary, #606266);
      margin-bottom: 8px;
    }
  }

  .step-header {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 4px;
    font-size: 12px;
    color: var(--text-secondary, #909399);

    .step-num {
      flex-shrink: 0;
      width: 24px;
    }

    .step-action,
    .step-expected {
      flex: 1;
    }

    .step-action-gap {
      flex-shrink: 0;
      width: 24px;
    }
  }

  .step-row {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 6px;

    .step-num {
      flex-shrink: 0;
      width: 24px;
      text-align: right;
      color: var(--text-secondary, #909399);
    }

    .step-action,
    .step-expected {
      flex: 1;
    }

    .step-remove {
      flex-shrink: 0;
      width: 24px;
      padding: 0;
    }
  }

  .empty-tip {
    text-align: center;
    color: var(--text-secondary, #909399);
  }
}
</style>
