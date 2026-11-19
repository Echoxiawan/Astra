<template>
  <div class="page-card case-content-card">
    <h3>{{ $t('executionDetail.caseContent') }}</h3>
    <div class="case-description">
      <span class="content-label">{{ $t('executionDetail.caseDescription') }}</span>
      <span>{{ execution.test_case_name || execution.test_case_title_snapshot || '-' }}</span>
    </div>
    <div class="case-field">
      <span class="content-label">{{ $t('executionDetail.casePreconditions') }}</span>
      <span class="condition-content">{{ conditionText(execution.test_case_preconditions) }}</span>
    </div>
    <div class="case-field">
      <span class="content-label">{{ $t('executionDetail.postconditions') }}</span>
      <span class="condition-content">{{ conditionText(execution.test_case_postconditions) }}</span>
    </div>
    <div v-for="section in sections" :key="section.phase" class="content-section">
      <div class="section-title">{{ section.title }}</div>
      <el-table v-if="section.steps.length" :data="section.steps" border size="small">
        <el-table-column prop="step_order" label="#" width="56" align="center" />
        <el-table-column :label="$t('executionDetail.instruction')" min-width="240">
          <template slot-scope="scope">{{ scope.row.step_action || scope.row.action || '-' }}</template>
        </el-table-column>
        <el-table-column :label="$t('executionDetail.expectedResult')" min-width="200">
          <template slot-scope="scope">{{ scope.row.step_expected || scope.row.expected_result || '-' }}</template>
        </el-table-column>
      </el-table>
      <div v-else class="empty-content">{{ $t('executionDetail.noCaseContent') }}</div>
    </div>
  </div>
</template>

<script>
export default {
  name: 'ExecutionCaseContent',
  props: { execution: { type: Object, required: true } },
  computed: {
    sections() {
      const groups = this.execution.planned_step_groups || {}
      return [
        { phase: 'main', title: this.$t('executionDetail.testStepsAndAssertions'), steps: groups.main || [] }
      ]
    }
  },
  methods: {
    conditionText(value) {
      if (!value || !String(value).trim()) return '-'
      try {
        const conditions = JSON.parse(value)
        if (!Array.isArray(conditions)) return String(value)
        const labels = conditions.map(condition => {
          if (!condition || typeof condition !== 'object') return ''
          if (condition.type === 'ref_case') {
            return condition.title || `${this.$t('executionDetail.testCase')} #${condition.case_id}`
          }
          return condition.action || condition.content || ''
        }).filter(Boolean)
        return labels.length ? labels.join('；') : '-'
      } catch (error) {
        return String(value)
      }
    }
  }
}
</script>

<style lang="scss" scoped>
.case-content-card { margin-top: 20px; }
.case-content-card h3 { margin: 0 0 16px; font-size: 16px; }
.case-field, .case-description { display: flex; gap: 12px; padding: 12px 14px; background: #f5f7fa; border-radius: 4px; line-height: 1.6; }
.case-field + .case-field, .case-field + .case-description, .case-description + .case-field { margin-top: 8px; }
.content-label { color: #909399; flex: 0 0 auto; }
.condition-content { white-space: pre-wrap; word-break: break-word; }
.content-section { margin-top: 16px; }
.section-title { margin-bottom: 8px; color: #303133; font-weight: 600; }
.empty-content { padding: 12px; color: #909399; background: #fafafa; border: 1px solid #ebeef5; }
</style>
