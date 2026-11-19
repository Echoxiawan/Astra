<template>
  <div class="modern-ui-page draft-case-list">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <el-button icon="el-icon-arrow-left" @click="$router.push('/test-cases')" size="small" plain>{{ $t('common.back') }}</el-button>
          <h1>{{ $t('draftCase.title') }}</h1>
          <el-tag type="info" size="small">{{ $t('draftCase.sessionHint') }}</el-tag>
        </div>
        <div class="header-actions">
          <el-button type="primary" icon="el-icon-check" @click="handleSubmitAll" :loading="submitting" :disabled="!hasValidDrafts" size="small" shadow>
            {{ $t('draftCase.submitAll') }}
          </el-button>
        </div>
      </div>

      <!-- 统计信息 -->
      <div class="stats-bar" v-if="drafts.length > 0">
        <div class="stat-item">
          <span class="stat-label">{{ $t('common.total') }}:</span>
          <span class="stat-value">{{ total }}</span>
        </div>
        <div class="stat-item valid">
          <i class="el-icon-success"></i>
          <span class="stat-label">{{ $t('draftCase.validCount') }}:</span>
          <span class="stat-value">{{ validCount }}</span>
        </div>
        <div class="stat-item invalid" v-if="invalidCount > 0">
          <i class="el-icon-warning"></i>
          <span class="stat-label">{{ $t('draftCase.invalidCount') }}:</span>
          <span class="stat-value">{{ invalidCount }}</span>
        </div>
        <div class="stat-item expires">
          <i class="el-icon-timer"></i>
          <span class="stat-label">{{ $t('draftCase.expiresIn') }}:</span>
          <span class="stat-value">{{ expiresInText }}</span>
        </div>
      </div>

      <div class="page-card">
        <el-alert
          v-if="drafts.length > 0"
          class="import-guide"
          type="info"
          :closable="false"
          show-icon
          :title="$t('draftCase.importGuide')"
        />
        <!-- 筛选和批量操作 -->
        <div class="filter-container">
          <div class="filter-left">
            <el-select v-model="filters.app_id" :placeholder="$t('draftCase.filterByApp')" clearable size="small" class="filter-item" @change="handleAppFilterChange">
              <el-option v-for="app in apps" :key="app.id" :label="app.name" :value="app.id" />
            </el-select>
            <el-select v-model="filters.is_valid" :placeholder="$t('draftCase.filterByStatus')" clearable size="small" class="filter-item" @change="loadData">
              <el-option :label="$t('draftCase.valid')" :value="true" />
              <el-option :label="$t('draftCase.invalid')" :value="false" />
            </el-select>
          </div>

          <div class="filter-right" v-if="selectedRows.length > 0">
            <span class="selection-info">{{ $t('common.selected') }} {{ selectedRows.length }} {{ $t('common.items') }}</span>
            <el-button type="primary" plain size="small" @click="showBatchEditDialog">{{ $t('draftCase.batchEdit') }}</el-button>
            <el-button type="danger" plain size="small" @click="handleBatchDelete">{{ $t('draftCase.batchDelete') }}</el-button>
          </div>
        </div>

        <!-- 草稿列表 -->
        <el-table 
          :data="drafts" 
          v-loading="loading" 
          style="width: 100%" 
          @selection-change="handleSelectionChange"
          :row-class-name="getRowClassName"
        >
          <el-table-column type="selection" width="50" align="center" />
          <el-table-column type="expand">
            <template slot-scope="scope">
              <div class="expand-content">
                <div class="steps-section">
                  <h4>{{ $t('testCase.steps') }} ({{ scope.row.steps ? scope.row.steps.length : 0 }})</h4>
                  <div class="step-list">
                    <div v-for="(step, idx) in scope.row.steps" :key="idx" class="step-item">
                      <span class="step-num">{{ idx + 1 }}.</span>
                      <div class="step-content">
                        <el-input v-model="step.action" size="mini" :placeholder="$t('testCase.stepInstruction')" @change="updateDraft(scope.row)" />
                        <el-input v-model="step.expected_result" size="mini" :placeholder="$t('testCase.expectedResult')" style="margin-top: 4px" @change="updateDraft(scope.row)" />
                      </div>
                      <el-button type="text" icon="el-icon-delete" class="danger" @click="removeStep(scope.row, idx)"></el-button>
                    </div>
                    <el-button type="text" icon="el-icon-plus" size="mini" @click="addStep(scope.row)">{{ $t('testCase.addStep') }}</el-button>
                  </div>
                </div>
                <div class="extra-fields">
                  <el-form label-width="90px" size="mini">
                    <el-form-item :label="$t('testCase.description')">
                      <el-input v-model="scope.row.description" type="textarea" :rows="2" @change="updateDraft(scope.row)" />
                    </el-form-item>
                    <el-form-item :label="$t('testCase.preconditions')">
                      <div class="condition-hint">{{ $t('draftCase.conditionHint') }}</div>
                      <div class="condition-list">
                        <div v-for="(item, idx) in scope.row.preconditionList" :key="`pre-${idx}`" class="condition-item">
                          <el-select v-model="item.type" size="mini" class="condition-type" @change="handleConditionTypeChange(scope.row, 'pre', idx)">
                            <el-option :label="$t('testCase.preconditionAction')" value="action" />
                            <el-option :label="$t('testCase.preconditionRefCase')" value="ref_case" />
                          </el-select>
                          <el-input
                            v-if="item.type === 'action'"
                            v-model="item.content"
                            size="mini"
                            class="condition-value"
                            :placeholder="$t('testCase.preconditionActionPlaceholder')"
                            @change="syncConditions(scope.row, 'pre')"
                          />
                          <el-select
                            v-else
                            v-model="item.case_id"
                            size="mini"
                            filterable
                            class="condition-value"
                            :placeholder="$t('testCase.preconditionCasePlaceholder')"
                            @change="syncConditions(scope.row, 'pre')"
                          >
                            <el-option v-for="tc in caseOptions(scope.row)" :key="tc.id" :label="tc.title" :value="tc.id" />
                          </el-select>
                          <el-button type="text" icon="el-icon-delete" class="danger" @click="removeCondition(scope.row, 'pre', idx)" />
                        </div>
                        <el-button type="text" icon="el-icon-plus" size="mini" @click="addCondition(scope.row, 'pre')">{{ $t('testCase.addPrecondition') }}</el-button>
                      </div>
                    </el-form-item>
                    <el-form-item :label="$t('executionDetail.postconditions')">
                      <div class="condition-hint">{{ $t('draftCase.conditionHint') }}</div>
                      <div class="condition-list">
                        <div v-for="(item, idx) in scope.row.postconditionList" :key="`post-${idx}`" class="condition-item">
                          <el-select v-model="item.type" size="mini" class="condition-type" @change="handleConditionTypeChange(scope.row, 'post', idx)">
                            <el-option :label="$t('executionDetail.actionInstruction')" value="action" />
                            <el-option :label="$t('executionDetail.referenceCase')" value="ref_case" />
                          </el-select>
                          <el-input
                            v-if="item.type === 'action'"
                            v-model="item.content"
                            size="mini"
                            class="condition-value"
                            :placeholder="$t('executionDetail.postconditionActionPlaceholder')"
                            @change="syncConditions(scope.row, 'post')"
                          />
                          <el-select
                            v-else
                            v-model="item.case_id"
                            size="mini"
                            filterable
                            class="condition-value"
                            :placeholder="$t('executionDetail.postconditionRefCasePlaceholder')"
                            @change="syncConditions(scope.row, 'post')"
                          >
                            <el-option v-for="tc in caseOptions(scope.row)" :key="tc.id" :label="tc.title" :value="tc.id" />
                          </el-select>
                          <el-button type="text" icon="el-icon-delete" class="danger" @click="removeCondition(scope.row, 'post', idx)" />
                        </div>
                        <el-button type="text" icon="el-icon-plus" size="mini" @click="addCondition(scope.row, 'post')">{{ $t('executionDetail.addPostcondition') }}</el-button>
                      </div>
                    </el-form-item>
                    <el-form-item :label="$t('testCase.tags')">
                      <el-select v-model="scope.row.tags" multiple filterable allow-create size="mini" style="width: 100%" @change="updateDraft(scope.row)">
                      </el-select>
                    </el-form-item>
                  </el-form>
                </div>
              </div>
            </template>
          </el-table-column>
          
          <el-table-column prop="source_row" label="#" width="60" align="center">
            <template slot-scope="scope">
              <span class="text-muted">{{ scope.row.source_row }}</span>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('testCase.caseTitle')" show-overflow-tooltip min-width="250">
            <template slot-scope="scope">
              <el-input v-model="scope.row.title" size="small" :placeholder="$t('testCase.caseTitle')" @change="updateDraft(scope.row)" :class="{ 'is-error': !scope.row.title }" />
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('testCase.priority')" width="100" align="center">
            <template slot-scope="scope">
              <el-select v-model="scope.row.priority" size="mini" @change="updateDraft(scope.row)">
                <el-option label="P0" value="P0" />
                <el-option label="P1" value="P1" />
                <el-option label="P2" value="P2" />
                <el-option label="P3" value="P3" />
                <el-option label="P4" value="P4" />
              </el-select>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('app.appLabel')" width="150">
            <template slot-scope="scope">
              <el-select v-model="scope.row.app_id" size="mini" :placeholder="$t('draftCase.selectApp')" clearable @change="handleDraftAppChange(scope.row)">
                <el-option v-for="app in apps" :key="app.id" :label="app.name" :value="app.id" />
              </el-select>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('module.module')" width="150">
            <template slot-scope="scope">
              <el-cascader
                v-model="scope.row.module_id"
                :options="getModuleTree(scope.row.app_id)"
                :props="{ value: 'id', label: 'name', checkStrictly: true, emitPath: false }"
                :placeholder="$t('draftCase.selectModule')"
                clearable
                size="mini"
                @change="updateDraft(scope.row)"
              />
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('testCase.steps')" width="80" align="center">
            <template slot-scope="scope">
              <span class="step-count" :class="{ 'is-error': !scope.row.steps || scope.row.steps.length === 0 }">
                {{ scope.row.steps ? scope.row.steps.length : 0 }}
              </span>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('common.status')" width="100" align="center">
            <template slot-scope="scope">
              <el-tooltip v-if="!scope.row.is_valid" :content="(scope.row.validation_errors || []).join(', ')" placement="top">
                <el-tag type="warning" size="mini">{{ $t('draftCase.invalid') }}</el-tag>
              </el-tooltip>
              <el-tag v-else type="success" size="mini">{{ $t('draftCase.valid') }}</el-tag>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('common.actions')" width="80" fixed="right" align="center">
            <template slot-scope="scope">
              <el-button type="text" size="small" class="danger" @click="handleDelete(scope.row)">{{ $t('common.delete') }}</el-button>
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

      <!-- 批量编辑对话框 -->
      <el-dialog :title="$t('draftCase.batchEditTitle')" :visible.sync="batchEditDialogVisible" width="500px" custom-class="modern-dialog">
        <el-form :model="batchEditForm" label-width="100px" class="compact-form">
          <el-alert type="info" :closable="false" style="margin-bottom: 20px" show-icon>
            {{ $t('draftCase.batchEditHint', { count: selectedRows.length }) }}
          </el-alert>
          <el-form-item :label="$t('testCase.priority')">
            <el-select v-model="batchEditForm.priority" :placeholder="$t('draftCase.noEdit')" clearable style="width: 100%" size="small">
              <el-option label="P0" value="P0" />
              <el-option label="P1" value="P1" />
              <el-option label="P2" value="P2" />
              <el-option label="P3" value="P3" />
              <el-option label="P4" value="P4" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('app.appLabel')">
            <el-select v-model="batchEditForm.app_id" :placeholder="$t('draftCase.noEdit')" clearable style="width: 100%" size="small" @change="handleBatchAppChange">
              <el-option v-for="app in apps" :key="app.id" :label="app.name" :value="app.id" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('module.module')">
            <el-cascader
              v-model="batchEditForm.module_id"
              :options="batchModuleTree"
              :props="{ value: 'id', label: 'name', checkStrictly: true, emitPath: false }"
              :placeholder="$t('draftCase.noEdit')"
              :disabled="!batchEditForm.app_id"
              clearable
              style="width: 100%"
              size="small"
            />
          </el-form-item>
        </el-form>
        <span slot="footer">
          <el-button @click="batchEditDialogVisible = false" size="small">{{ $t('common.cancel') }}</el-button>
          <el-button type="primary" @click="handleBatchEditConfirm" :loading="loading" size="small">{{ $t('common.confirm') }}</el-button>
        </span>
      </el-dialog>
    </div>
  </div>
</template>

<script>
import { getDraftCases, updateDraftCase, deleteDraftCase, batchDeleteDrafts, batchUpdateDrafts, submitDrafts } from '@/api/draftCases'
import { getApps } from '@/api/apps'
import { getModuleTree } from '@/api/modules'
import { getTestCases } from '@/api/testCases'

export default {
  name: 'DraftCaseList',
  data() {
    return {
      loading: false,
      submitting: false,
      drafts: [],
      total: 0,
      page: 1,
      pageSize: 20,
      sessionId: null,
      expiresAt: null,
      filters: {
        app_id: null,
        is_valid: null
      },
      selectedRows: [],
      apps: [],
      availableCases: [], // 可供前后置条件引用的正式用例
      moduleTrees: {}, // 按 app_id 缓存模块树
      // 批量编辑
      batchEditDialogVisible: false,
      batchEditForm: {
        priority: null,
        app_id: null,
        module_id: null
      },
      batchModuleTree: []
    }
  },
  computed: {
    validCount() {
      return this.drafts.filter(d => d.is_valid).length
    },
    invalidCount() {
      return this.drafts.filter(d => !d.is_valid).length
    },
    hasValidDrafts() {
      return this.validCount > 0
    },
    expiresInText() {
      if (!this.expiresAt) return '-'
      const now = new Date()
      const expires = new Date(this.expiresAt)
      const diff = expires - now
      if (diff <= 0) return this.$t('draftCase.expired')
      const hours = Math.floor(diff / 1000 / 60 / 60)
      const minutes = Math.floor((diff / 1000 / 60) % 60)
      return `${hours}h ${minutes}m`
    }
  },
  created() {
    this.sessionId = this.$route.query.session_id
    if (!this.sessionId) {
      this.$message.warning(this.$t('draftCase.noSession'))
      this.$router.push('/test-cases')
      return
    }
    this.loadApps()
    this.loadAvailableCases()
    this.loadData()
  },
  methods: {
    async loadData() {
      this.loading = true
      try {
        const params = {
          session_id: this.sessionId,
          skip: (this.page - 1) * this.pageSize,
          limit: this.pageSize,
          ...this.filters
        }
        const res = await getDraftCases(params)
        this.drafts = (res.items || []).map(draft => ({
          ...draft,
          preconditionList: this.parseConditionList(draft.preconditions),
          postconditionList: this.parseConditionList(draft.postconditions)
        }))
        this.total = res.total || 0
        
        // 获取过期时间
        if (this.drafts.length > 0 && this.drafts[0].expires_at) {
          this.expiresAt = this.drafts[0].expires_at
        }
        
        // 预加载模块树
        for (const draft of this.drafts) {
          if (draft.app_id && !this.moduleTrees[draft.app_id]) {
            this.loadModuleTree(draft.app_id)
          }
        }
      } finally {
        this.loading = false
      }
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
    caseOptions(row) {
      const options = row.app_id
        ? this.availableCases.filter(tc => tc.app_id === row.app_id)
        : this.availableCases
      // 已引用但不在当前列表（例如已归档）的用例仍需展示标题，避免下拉框回显用例 ID
      const knownIds = new Set(options.map(tc => tc.id))
      const extraOptions = [...row.preconditionList, ...row.postconditionList]
        .filter(item => item.type === 'ref_case' && item.case_id && !knownIds.has(item.case_id))
        .map(item => ({
          id: item.case_id,
          title: item.title || this.$t('testCase.caseIdFallback', { id: item.case_id })
        }))
      return extraOptions.length ? [...options, ...extraOptions] : options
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
        // 早期草稿可能存的是纯文本，按单条操作指令展示
        return value.trim() ? [{ type: 'action', content: value }] : []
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
    conditionListKey(kind) {
      return kind === 'pre' ? 'preconditionList' : 'postconditionList'
    },
    addCondition(row, kind) {
      row[this.conditionListKey(kind)].push({ type: 'action', content: '' })
    },
    removeCondition(row, kind, index) {
      row[this.conditionListKey(kind)].splice(index, 1)
      this.syncConditions(row, kind)
    },
    handleConditionTypeChange(row, kind, index) {
      const item = row[this.conditionListKey(kind)][index]
      if (item.type === 'ref_case') {
        this.$set(item, 'case_id', null)
      } else {
        this.$set(item, 'content', '')
      }
      this.syncConditions(row, kind)
    },
    syncConditions(row, kind) {
      if (kind === 'pre') {
        row.preconditions = this.serializeConditionList(row.preconditionList)
      } else {
        row.postconditions = this.serializeConditionList(row.postconditionList)
      }
      this.updateDraft(row)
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
    getRowClassName({ row }) {
      return row.is_valid ? '' : 'warning-row'
    },
    handleSelectionChange(selection) {
      this.selectedRows = selection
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
    handleAppFilterChange() {
      this.page = 1
      this.loadData()
    },
    async handleDraftAppChange(row) {
      // 清空模块选择
      row.module_id = null
      // 加载模块树
      if (row.app_id) {
        await this.loadModuleTree(row.app_id)
      }
      this.updateDraft(row)
    },
    async updateDraft(row) {
      try {
        // 重新校验
        const errors = []
        if (!row.title || !row.title.trim()) {
          errors.push('缺少用例标题')
        }
        if (!row.steps || row.steps.length === 0) {
          errors.push('缺少测试步骤')
        } else {
          row.steps.forEach((step, idx) => {
            if (!step.action || !step.action.trim()) {
              errors.push(`步骤 ${idx + 1} 缺少操作描述`)
            }
          })
        }
        row.validation_errors = errors.length > 0 ? errors : null
        row.is_valid = errors.length === 0
        
        await updateDraftCase(row.id, {
          title: row.title,
          description: row.description,
          app_id: row.app_id,
          module_id: row.module_id,
          priority: row.priority,
          preconditions: row.preconditions,
          postconditions: row.postconditions,
          tags: row.tags,
          steps: row.steps
        })
      } catch (e) {
        console.error(e)
      }
    },
    addStep(row) {
      if (!row.steps) {
        row.steps = []
      }
      row.steps.push({ step_order: row.steps.length + 1, action: '', expected_result: '' })
      this.updateDraft(row)
    },
    async removeStep(row, idx) {
      try {
        await this.$confirm(this.$t('testCase.confirmDeleteStep'), this.$t('common.warning'), { type: 'warning' })
        row.steps.splice(idx, 1)
        // 重新编号
        row.steps.forEach((step, i) => {
          step.step_order = i + 1
        })
        this.updateDraft(row)
      } catch (e) {
        // 取消
      }
    },
    async handleDelete(row) {
      try {
        await this.$confirm(this.$t('draftCase.confirmDelete'), this.$t('common.warning'), { type: 'warning' })
        await deleteDraftCase(row.id)
        this.$message.success(this.$t('common.deleteSuccess'))
        this.loadData()
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    async handleBatchDelete() {
      try {
        await this.$confirm(this.$t('draftCase.confirmBatchDelete', { count: this.selectedRows.length }), this.$t('common.warning'), { type: 'warning' })
        const ids = this.selectedRows.map(r => r.id)
        await batchDeleteDrafts(ids)
        this.$message.success(this.$t('common.deleteSuccess'))
        this.selectedRows = []
        this.loadData()
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    showBatchEditDialog() {
      this.batchEditForm = { priority: null, app_id: null, module_id: null }
      this.batchModuleTree = []
      this.batchEditDialogVisible = true
    },
    async handleBatchAppChange(appId) {
      this.batchEditForm.module_id = null
      if (appId) {
        await this.loadModuleTree(appId)
        this.batchModuleTree = this.moduleTrees[appId] || []
      } else {
        this.batchModuleTree = []
      }
    },
    async handleBatchEditConfirm() {
      const { priority, app_id, module_id } = this.batchEditForm
      if (!priority && !app_id && !module_id) {
        this.$message.warning(this.$t('draftCase.batchEditSelectField'))
        return
      }
      this.loading = true
      try {
        const ids = this.selectedRows.map(r => r.id)
        const data = { ids }
        if (priority) data.priority = priority
        if (app_id) data.app_id = app_id
        if (module_id) data.module_id = module_id
        
        await batchUpdateDrafts(data)
        this.$message.success(this.$t('common.saveSuccess'))
        this.batchEditDialogVisible = false
        this.selectedRows = []
        this.loadData()
      } finally {
        this.loading = false
      }
    },
    async handleSubmitAll() {
      // 先检查是否有无效草稿
      if (this.invalidCount > 0) {
        try {
          await this.$confirm(
            this.$t('draftCase.submitWithInvalid', { valid: this.validCount, invalid: this.invalidCount }),
            this.$t('common.warning'),
            { type: 'warning', confirmButtonText: this.$t('draftCase.submitValidOnly') }
          )
        } catch (e) {
          return
        }
      }
      
      this.submitting = true
      try {
        const res = await submitDrafts({ session_id: this.sessionId })
        if (res.success) {
          this.$message.success(res.message)
          this.$router.push('/test-cases')
        } else {
          this.$message.error(res.message)
          // 刷新列表显示错误
          this.loadData()
        }
      } catch (e) {
        this.$message.error(e.response?.data?.detail || this.$t('draftCase.submitFailed'))
      } finally {
        this.submitting = false
      }
    }
  }
}
</script>

<style lang="scss" scoped>
.draft-case-list {
  .import-guide {
    margin-bottom: 12px;
  }

  .stats-bar {
    display: flex;
    gap: 24px;
    padding: 12px 20px;
    background: var(--bg-secondary, #f5f7fa);
    border-radius: 8px;
    margin-bottom: 16px;
    
    .stat-item {
      display: flex;
      align-items: center;
      gap: 6px;
      
      .stat-label {
        color: var(--text-secondary, #606266);
        font-size: 13px;
      }
      
      .stat-value {
        font-weight: 600;
        color: var(--text-primary, #303133);
      }
      
      &.valid {
        i { color: #67C23A; }
        .stat-value { color: #67C23A; }
      }
      
      &.invalid {
        i { color: #E6A23C; }
        .stat-value { color: #E6A23C; }
      }
      
      &.expires {
        i { color: #909399; }
      }
    }
  }
  
  .expand-content {
    padding: 16px 20px;
    background: var(--bg-secondary, #fafafa);
    
    .steps-section {
      margin-bottom: 16px;
      
      h4 {
        margin: 0 0 12px 0;
        font-size: 13px;
        color: var(--text-secondary, #606266);
      }
      
      .step-list {
        .step-item {
          display: flex;
          align-items: flex-start;
          gap: 8px;
          margin-bottom: 8px;
          
          .step-num {
            flex-shrink: 0;
            width: 24px;
            text-align: right;
            font-weight: 500;
            color: var(--text-secondary, #909399);
            padding-top: 6px;
          }
          
          .step-content {
            flex: 1;
          }
        }
      }
    }
    
    .extra-fields {
      border-top: 1px solid var(--border-color, #ebeef5);
      padding-top: 16px;

      .condition-hint {
        font-size: 12px;
        color: var(--text-secondary, #909399);
        line-height: 18px;
        margin-bottom: 6px;
      }

      .condition-list {
        .condition-item {
          display: flex;
          align-items: center;
          gap: 8px;
          margin-bottom: 6px;
        }

        .condition-type {
          flex-shrink: 0;
          width: 110px;
        }

        .condition-value {
          flex: 1;
        }
      }
    }
  }
  
  .warning-row {
    background-color: #fef0f0 !important;
    
    &:hover > td {
      background-color: #fde2e2 !important;
    }
  }
  
  .is-error {
    :deep(.el-input__inner) {
      border-color: #F56C6C;
    }
  }
  
  .step-count {
    display: inline-block;
    min-width: 24px;
    height: 24px;
    line-height: 24px;
    text-align: center;
    background: var(--bg-secondary, #f0f2f5);
    border-radius: 12px;
    font-size: 12px;
    font-weight: 500;
    
    &.is-error {
      background: #fef0f0;
      color: #F56C6C;
    }
  }
}
</style>
