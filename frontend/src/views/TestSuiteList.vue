<template>
  <div class="modern-ui-page test-suite-list">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <h1>{{ $t('testSuite.title') }}</h1>
        </div>
        <div class="header-actions">
           <el-button type="primary" icon="el-icon-plus" @click="handleCreate" shadow size="small">{{ $t('testSuite.addSuite') }}</el-button>
        </div>
      </div>

      <div class="page-card">
        <div class="filter-container">
          <div class="filter-left">
              <el-select v-model="filters.app_id" :placeholder="$t('testCase.selectProduct')" size="small" style="width: 180px" @change="handleAppChange">
                <el-option v-for="app in apps" :key="app.id" :label="app.name" :value="app.id" />
              </el-select>
              <el-input v-model="filters.keyword" :placeholder="$t('testSuite.searchPlaceholder')" prefix-icon="el-icon-search" clearable size="small" style="width: 240px"></el-input>
              <el-select v-model="filters.type" :placeholder="$t('testSuite.suiteType')" clearable size="small" style="width: 140px">
                <el-option :label="$t('testSuite.typeRegression')" value="regression" />
                <el-option :label="$t('testSuite.typeSmoke')" value="smoke" />
                <el-option :label="$t('testSuite.typeSpecial')" value="special" />
              </el-select>
          </div>
          <div class="filter-right">
             <el-button icon="el-icon-refresh" circle size="small" @click="loadData"></el-button>
          </div>
        </div>

        <el-table :data="testSuites" v-loading="loading" style="width: 100%">
          <el-table-column prop="id" :label="$t('common.id')" width="80" align="center">
             <template slot-scope="scope">
               <span class="text-muted">#{{ scope.row.id }}</span>
             </template>
          </el-table-column>
          
          <el-table-column prop="name" :label="$t('testSuite.suiteName')" show-overflow-tooltip min-width="200">
             <template slot-scope="scope">
                <span class="suite-title">{{ scope.row.name }}</span>
             </template>
          </el-table-column>
          
          <el-table-column prop="type" :label="$t('testSuite.suiteType')" width="120" align="center">
            <template slot-scope="scope">
               <el-tag size="small" v-if="scope.row.type === 'regression'" type="primary">{{ $t('testSuite.typeRegression') }}</el-tag>
               <el-tag size="small" v-else-if="scope.row.type === 'smoke'" type="warning">{{ $t('testSuite.typeSmoke') }}</el-tag>
               <el-tag size="small" v-else type="info">{{ $t('testSuite.typeSpecial') }}</el-tag>
            </template>
          </el-table-column>
          
          <el-table-column prop="case_count" :label="$t('testSuite.caseCount')" width="100" align="center">
             <template slot-scope="scope">
               <el-badge :value="scope.row.case_count" class="item" type="primary" />
             </template>
          </el-table-column>
          
          <el-table-column prop="description" :label="$t('common.description')" show-overflow-tooltip min-width="200">
             <template slot-scope="scope">
               <span class="text-muted">{{ scope.row.description || '-' }}</span>
             </template>
          </el-table-column>
          
          <el-table-column prop="updated_at" :label="$t('common.updateTime')" width="160" align="right">
            <template slot-scope="scope">
              <span class="text-muted small">{{ formatDate(scope.row.updated_at) }}</span>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('common.actions')" show-overflow-tooltip min-width="260" fixed="right" align="center">
            <template slot-scope="scope">
              <div class="action-group">
                <el-button type="text" size="small" @click="handleEdit(scope.row)">{{ $t('common.edit') }}</el-button>
                <el-divider direction="vertical"></el-divider>
                <el-button type="text" size="small" @click="handleCopy(scope.row)">{{ $t('common.copy') }}</el-button>
                <el-divider direction="vertical"></el-divider>
                <el-button type="text" size="small" @click="handleManageCases(scope.row)">{{ $t('testSuite.manageCases') }}</el-button>
                <el-divider direction="vertical"></el-divider>
                <el-button type="text" size="small" class="danger" @click="handleDelete(scope.row)">{{ $t('common.delete') }}</el-button>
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

      <!-- 创建/编辑对话框 -->
      <el-dialog :title="isEdit ? $t('testSuite.editSuite') : $t('testSuite.addSuite')" :visible.sync="dialogVisible" width="500px" custom-class="modern-dialog">
        <el-form :model="form" :rules="rules" ref="form" label-width="80px" class="compact-form">
          <el-form-item :label="$t('app.appLabel')" prop="app_id">
            <el-select v-model="form.app_id" style="width: 100%" disabled>
              <el-option v-for="app in apps" :key="app.id" :label="app.name" :value="app.id" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('common.name')" prop="name">
            <el-input v-model="form.name" :placeholder="$t('testSuite.pleaseInputSuiteName')" />
          </el-form-item>
          <el-form-item :label="$t('testSuite.suiteType')" prop="type">
            <el-select v-model="form.type" style="width: 100%">
               <el-option :label="$t('testSuite.typeRegression')" value="regression" />
               <el-option :label="$t('testSuite.typeSmoke')" value="smoke" />
               <el-option :label="$t('testSuite.typeSpecial')" value="special" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('testSuite.precondition')" prop="precondition_case_id">
            <el-select v-model="form.precondition_case_id" :placeholder="$t('testSuite.preconditionPlaceholder')" clearable filterable :loading="loadingPreconditionCases" style="width: 100%">
              <el-option v-for="c in preconditionCases" :key="c.id" :label="`#${c.id} - ${c.title}`" :value="c.id" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('testSuite.skipModules')" prop="skip_precondition_module_ids">
            <el-select v-model="form.skip_precondition_module_ids" :placeholder="$t('testSuite.skipModulesPlaceholder')" clearable multiple filterable :loading="loadingFormModules" style="width: 100%">
              <el-option v-for="m in formModules" :key="m.id" :label="m.name" :value="m.id" />
            </el-select>
            <span class="el-form-item__helper" style="font-size: 12px; color: #909399;">{{ $t('testSuite.skipModulesHelp') }}</span>
          </el-form-item>
          <el-form-item :label="$t('common.description')" prop="description">
            <el-input v-model="form.description" type="textarea" :rows="3" :placeholder="$t('common.description')" />
          </el-form-item>
        </el-form>
        <span slot="footer">
          <el-button @click="dialogVisible = false" size="small">{{ $t('common.cancel') }}</el-button>
          <el-button type="primary" @click="handleSubmit" :loading="submitting" size="small" shadow>{{ $t('common.confirm') }}</el-button>
        </span>
      </el-dialog>
      
      <!-- 用例管理抽屉 -->
      <el-drawer
        :title="$t('testSuite.associateCases')"
        :visible.sync="drawerVisible"
        size="900px"
        direction="rtl"
        custom-class="modern-drawer"
      >
         <div class="drawer-content">
             <!-- 过滤栏 -->
             <div class="drawer-filter-bar">
               <el-input v-model="drawerFilter.keyword" :placeholder="$t('testCase.searchCase')" prefix-icon="el-icon-search" size="small" style="width: 160px" @input="handleDrawerSearch" clearable></el-input>
               <el-cascader
                 v-model="drawerFilter.moduleId"
                 :options="moduleTree"
                 :props="{ value: 'id', label: 'name', checkStrictly: true, emitPath: false }"
                 :placeholder="$t('module.title')"
                 clearable
                 size="small"
                 style="width: 150px"
                 @change="handleDrawerFilterChange"
               ></el-cascader>
               <el-select v-model="drawerFilter.priority" :placeholder="$t('testCase.priority')" clearable size="small" style="width: 100px" @change="handleDrawerFilterChange">
                 <el-option label="P0" value="P0"></el-option>
                 <el-option label="P1" value="P1"></el-option>
                 <el-option label="P2" value="P2"></el-option>
                 <el-option label="P3" value="P3"></el-option>
               </el-select>
               <el-select v-model="drawerFilter.status" :placeholder="$t('common.status')" clearable size="small" style="width: 100px" @change="handleDrawerFilterChange">
                 <el-option :label="$t('testCase.statusActive')" value="active"></el-option>
                 <el-option :label="$t('testCase.statusDraft')" value="draft"></el-option>
               </el-select>
               <el-select v-model="drawerFilter.hasScript" :placeholder="$t('testSuite.scriptStatus')" clearable size="small" style="width: 120px" @change="handleDrawerFilterChange">
                 <el-option :label="$t('testSuite.hasScript')" value="true"></el-option>
                 <el-option :label="$t('testSuite.noScript')" value="false"></el-option>
               </el-select>
               <!-- 批量移除按钮 -->
               <el-button 
                 v-if="selectedDrawerCases.length > 0" 
                 type="danger" 
                 plain 
                 size="small" 
                 icon="el-icon-delete" 
                 @click="batchRemoveCases"
                 :loading="batchRemoving"
               >
                 {{ $t('testSuite.removeCases') }} ({{ selectedDrawerCases.length }})
               </el-button>
               <el-button type="primary" size="small" icon="el-icon-plus" @click="showSelectCaseDialog" style="margin-left: auto">{{ $t('testSuite.addCases') }}</el-button>
             </div>
             <!-- 用例表格 -->
             <el-table :data="currentSuiteCases" style="width: 100%; margin-top: 10px" v-loading="loadingCases" max-height="500" @selection-change="handleDrawerSelectionChange">
                <el-table-column type="selection" width="45" align="center"></el-table-column>
                <el-table-column prop="id" :label="$t('common.id')" width="60" align="center"></el-table-column>
                <el-table-column prop="title" :label="$t('testCase.caseName')" min-width="160" show-overflow-tooltip></el-table-column>
                <el-table-column :label="$t('module.title')" width="140" show-overflow-tooltip>
                  <template slot-scope="scope">
                    <span class="text-muted">{{ getModuleFullPath(scope.row.module) }}</span>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('testCase.priority')" width="65" align="center">
                  <template slot-scope="scope">
                    <el-tag size="mini" :type="getPriorityType(scope.row.priority)">{{ scope.row.priority || 'P2' }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('testCase.tags')" width="130">
                  <template slot-scope="scope">
                    <template v-if="scope.row.tags && scope.row.tags.length">
                      <el-tag v-for="tag in scope.row.tags.slice(0, 2)" :key="tag" size="mini" type="info" style="margin-right: 4px">{{ tag }}</el-tag>
                      <span v-if="scope.row.tags.length > 2" class="text-muted">+{{ scope.row.tags.length - 2 }}</span>
                    </template>
                    <span v-else class="text-muted">-</span>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('common.status')" width="65" align="center">
                  <template slot-scope="scope">
                    <el-tag size="mini" :type="scope.row.status === 'active' ? 'success' : 'info'" effect="light">{{ scope.row.status === 'active' ? $t('testCase.statusActive') : $t('testCase.statusDraft') }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('testSuite.scriptStatus')" width="90" align="center">
                  <template slot-scope="scope">
                    <el-tag size="mini" :type="scope.row.has_script ? 'success' : 'info'" effect="plain">
                      {{ scope.row.has_script ? $t('testSuite.hasScript') : $t('testSuite.noScript') }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('common.actions')" show-overflow-tooltip min-width="70" align="center">
                    <template slot-scope="scope">
                        <el-button type="text" class="danger" icon="el-icon-delete" @click="removeCaseFromSuite(scope.row)">{{ $t('common.remove') }}</el-button>
                    </template>
                </el-table-column>
             </el-table>
             <!-- 分页 -->
             <div class="pagination-wrapper" v-if="drawerCasesTotal > 0">
               <el-pagination
                 @current-change="handleDrawerPageChange"
                 @size-change="handleDrawerSizeChange"
                 :current-page="drawerPage"
                 :page-size="drawerPageSize"
                 :page-sizes="[10, 20, 50, 100]"
                 :total="drawerCasesTotal"
                 layout="total, sizes, prev, pager, next"
                 background
                 size="small"
               />
             </div>
             <el-empty v-if="currentSuiteCases.length === 0 && !loadingCases" :description="$t('testSuite.noCasesAssociated')" :image-size="80"></el-empty>
         </div>
      </el-drawer>
      
      <!-- 选择用例对话框 -->
      <el-dialog :title="$t('testSuite.selectCases')" :visible.sync="selectCaseDialogVisible" width="1000px" custom-class="modern-dialog" append-to-body>
        <div class="select-case-filter">
          <el-input v-model="caseSearchKeyword" :placeholder="$t('testCase.searchCase')" prefix-icon="el-icon-search" size="small" style="width: 180px" @input="searchCases" clearable></el-input>
          <el-cascader
            v-model="caseFilterModule"
            :options="moduleTree"
            :props="{ value: 'id', label: 'name', checkStrictly: true, emitPath: false }"
            :placeholder="$t('module.title')"
            clearable
            size="small"
            style="width: 160px; margin-left: 10px"
            @change="loadAvailableCases"
          ></el-cascader>
          <el-select v-model="caseFilterPriority" :placeholder="$t('testCase.priority')" clearable size="small" style="width: 110px; margin-left: 10px" @change="loadAvailableCases">
            <el-option label="P0" value="P0"></el-option>
            <el-option label="P1" value="P1"></el-option>
            <el-option label="P2" value="P2"></el-option>
            <el-option label="P3" value="P3"></el-option>
          </el-select>
          <el-select v-model="caseFilterStatus" :placeholder="$t('common.status')" clearable size="small" style="width: 100px; margin-left: 10px" @change="loadAvailableCases">
            <el-option :label="$t('testCase.statusActive')" value="active"></el-option>
            <el-option :label="$t('testCase.statusDraft')" value="draft"></el-option>
          </el-select>
          <el-input v-model="caseFilterTag" :placeholder="$t('testCase.tags')" size="small" style="width: 100px; margin-left: 10px" @input="searchCases" clearable></el-input>
        </div>
        <el-table :data="availableCases" v-loading="loadingAvailableCases" style="width: 100%; margin-top: 12px" max-height="400" @selection-change="handleCaseSelectionChange">
          <el-table-column type="selection" width="45"></el-table-column>
          <el-table-column prop="id" :label="$t('common.id')" width="60"></el-table-column>
          <el-table-column prop="title" :label="$t('testCase.caseName')" show-overflow-tooltip min-width="160"></el-table-column>
          <el-table-column :label="$t('module.title')" width="140" show-overflow-tooltip>
            <template slot-scope="scope">
              <span class="text-muted">{{ getModuleFullPath(scope.row.module) }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="priority" :label="$t('testCase.priority')" width="65" align="center">
            <template slot-scope="scope">
              <el-tag size="mini" :type="getPriorityType(scope.row.priority)">{{ scope.row.priority || 'P2' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('testCase.tags')" width="130">
            <template slot-scope="scope">
              <template v-if="scope.row.tags && scope.row.tags.length">
                <el-tag v-for="tag in scope.row.tags.slice(0, 2)" :key="tag" size="mini" type="info" style="margin-right: 4px">{{ tag }}</el-tag>
                <span v-if="scope.row.tags.length > 2" class="text-muted">+{{ scope.row.tags.length - 2 }}</span>
              </template>
              <span v-else class="text-muted">-</span>
            </template>
          </el-table-column>
          <el-table-column prop="status" :label="$t('common.status')" width="65" align="center">
            <template slot-scope="scope">
              <el-tag size="mini" :type="scope.row.status === 'active' ? 'success' : 'info'" effect="light">{{ scope.row.status === 'active' ? $t('testCase.statusActive') : $t('testCase.statusDraft') }}</el-tag>
            </template>
          </el-table-column>
        </el-table>
        <!-- 分页 -->
        <div class="pagination-wrapper" style="margin-top: 12px; display: flex; justify-content: space-between; align-items: center;">
          <span class="text-muted" style="font-size: 12px">{{ $t('testSuite.selectedCount', { count: selectedCases.length }) }}</span>
          <el-pagination
            @current-change="handleSelectCasePageChange"
            @size-change="handleSelectCaseSizeChange"
            :current-page="selectCasePage"
            :page-size="selectCasePageSize"
            :page-sizes="[10, 20, 50, 100]"
            :total="selectCaseTotal"
            layout="total, sizes, prev, pager, next"
            background
            size="small"
          />
        </div>
        <span slot="footer">
          <el-button @click="selectCaseDialogVisible = false" size="small">{{ $t('common.cancel') }}</el-button>
          <el-button type="primary" @click="confirmAddCases" size="small" :loading="addingCases" :disabled="selectedCases.length === 0">{{ $t('testSuite.addSelected') }} ({{ selectedCases.length }})</el-button>
        </span>
      </el-dialog>

    </div>
  </div>
</template>

<script>
import { getTestSuites, createTestSuite, updateTestSuite, deleteTestSuite, getSuiteCases, removeCaseFromSuite as apiRemoveCaseFromSuite } from '@/api/testSuites'

export default {
  name: 'TestSuiteList',
  data() {
    return {
      loading: false,
      submitting: false,
      testSuites: [],
      apps: [],
      total: 0,
      page: 1,
      pageSize: 20,
      filters: {
        app_id: null,
        keyword: '',
        type: ''
      },
      dialogVisible: false,
      drawerVisible: false,
      isEdit: false,
      form: {
        id: null,
        app_id: null,
        name: '',
        type: 'regression',
        description: '',
        precondition_case_id: null,
        skip_precondition_module_ids: []
      },
      preconditionCases: [],
      loadingPreconditionCases: false,
      formModules: [],
      loadingFormModules: false,
      rules: {
        app_id: [{ required: true, message: this.$t('app.pleaseSelectApp'), trigger: 'change' }],
        name: [{ required: true, message: this.$t('testSuite.pleaseInputSuiteName'), trigger: 'blur' }]
      },
      currentSuite: null,
      currentSuiteCases: [],
      loadingCases: false,
      // 关联用例抖屉过滤和分页
      drawerFilter: {
        keyword: '',
        moduleId: null,
        priority: '',
        status: '',
        hasScript: ''
      },
      drawerPage: 1,
      drawerPageSize: 20,
      drawerCasesTotal: 0,
      selectedDrawerCases: [],
      batchRemoving: false,
      drawerSearchTimeout: null,
      // 选择用例对话框
      selectCaseDialogVisible: false,
      availableCases: [],
      loadingAvailableCases: false,
      caseSearchKeyword: '',
      caseFilterModule: null,
      caseFilterPriority: '',
      caseFilterStatus: '',
      caseFilterTag: '',
      moduleOptions: [],
      moduleTree: [], // 模块树用于级联选择器
      moduleMap: {}, // 模块ID到完整路径的映射
      selectedCases: [],
      addingCases: false,
      // 选择用例分页
      selectCasePage: 1,
      selectCasePageSize: 20,
      selectCaseTotal: 0
    }
  },
  computed: {},
  created() {
    this.loadApps()
    this.loadData()
  },
  methods: {
    async loadData() {
      this.loading = true
      try {
        const params = {
          skip: (this.page - 1) * this.pageSize,
          limit: this.pageSize,
          app_id: this.filters.app_id,
          keyword: this.filters.keyword || undefined,
          type: this.filters.type || undefined
        }
        const res = await getTestSuites(params)
        this.testSuites = res.items
        this.total = res.total
      } catch (e) {
        this.$message.error(this.$t('common.loadFailed'))
      } finally {
        this.loading = false
      }
    },
    handleCreate() {
      if (!this.filters.app_id) {
        this.$message.warning(this.$t('app.pleaseSelectApp'))
        return
      }
      this.isEdit = false
      this.form = { 
        id: null, 
        app_id: this.filters.app_id, 
        name: '', 
        type: 'regression', 
        description: '',
        precondition_case_id: null,
        skip_precondition_module_ids: []
      }
      this.dialogVisible = true
      this.loadPreconditionCases()
      this.loadFormModules()
    },
    handleEdit(row) {
      this.isEdit = true
      this.form = { 
        ...row, 
        app_id: row.app_id || this.filters.app_id,
        skip_precondition_module_ids: row.skip_precondition_module_ids || []
      }
      this.dialogVisible = true
      this.loadPreconditionCases()
      this.loadFormModules()
    },
    handleCopy(row) {
      this.isEdit = false
      this.form = {
        id: null,
        app_id: row.app_id || this.filters.app_id,
        name: row.name + ' - Copy',
        type: row.type || 'regression',
        description: row.description || '',
        precondition_case_id: row.precondition_case_id || null,
        skip_precondition_module_ids: row.skip_precondition_module_ids || []
      }
      this.dialogVisible = true
      this.loadPreconditionCases()
      this.loadFormModules()
    },
    async handleManageCases(row) {
      this.currentSuite = row
      this.drawerVisible = true
      // 重置抽屉状态
      this.drawerFilter = { keyword: '', moduleId: null, priority: '', status: '', hasScript: '' }
      this.drawerPage = 1
      this.selectedDrawerCases = []
      await this.loadModuleTree()
      await this.loadSuiteCases()
    },
    async loadSuiteCases() {
      if (!this.currentSuite) return
      this.loadingCases = true
      try {
        const params = {
          skip: (this.drawerPage - 1) * this.drawerPageSize,
          limit: this.drawerPageSize,
          search: this.drawerFilter.keyword || undefined,
          module_id: this.drawerFilter.moduleId || undefined,
          priority: this.drawerFilter.priority || undefined,
          status: this.drawerFilter.status || undefined,
          has_script: this.drawerFilter.hasScript || undefined
        }
        const res = await getSuiteCases(this.currentSuite.id, params)
        this.currentSuiteCases = res.items || []
        this.drawerCasesTotal = res.total || 0
      } catch (e) {
        this.currentSuiteCases = []
        this.drawerCasesTotal = 0
        this.$message.error(this.$t('testSuite.loadCasesFailed'))
      } finally {
        this.loadingCases = false
      }
    },
    async handleSubmit() {
      this.$refs.form.validate(async valid => {
        if (valid) {
          this.submitting = true
          try {
            if (this.isEdit) {
              await updateTestSuite(this.form.id, this.form)
              this.$message.success(this.$t('common.updateSuccess'))
            } else {
              await createTestSuite(this.form)
              this.$message.success(this.$t('common.createSuccess'))
            }
            this.dialogVisible = false
            this.loadData()
          } catch (e) {
            this.$message.error(this.$t('common.operationFailed'))
          } finally {
            this.submitting = false
          }
        }
      })
    },
    async handleDelete(row) {
      try {
        await this.$confirm(this.$t('testSuite.confirmDelete'), this.$t('common.info'), { type: 'warning' })
        await deleteTestSuite(row.id)
        this.$message.success(this.$t('common.deleteSuccess'))
        this.loadData()
      } catch(e) { 
        if (e !== 'cancel') console.warn(e)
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
    // 抽屉搜索防抖
    handleDrawerSearch() {
      if (this.drawerSearchTimeout) clearTimeout(this.drawerSearchTimeout)
      this.drawerSearchTimeout = setTimeout(() => {
        this.drawerPage = 1
        this.loadSuiteCases()
      }, 300)
    },
    handleDrawerFilterChange() {
      this.drawerPage = 1
      this.loadSuiteCases()
    },
    // 抽屉多选变化
    handleDrawerSelectionChange(selection) {
      this.selectedDrawerCases = selection
    },
    // 抽屉分页
    handleDrawerPageChange(page) {
      this.drawerPage = page
      this.loadSuiteCases()
    },
    handleDrawerSizeChange(size) {
      this.drawerPageSize = size
      this.drawerPage = 1
      this.loadSuiteCases()
    },
    // 批量移除用例
    async batchRemoveCases() {
      if (this.selectedDrawerCases.length === 0) return
      try {
        await this.$confirm(this.$t('testSuite.batchRemoveConfirm', { count: this.selectedDrawerCases.length }), this.$t('common.warning'), { type: 'warning' })
        this.batchRemoving = true
        const caseIds = this.selectedDrawerCases.map(c => c.id)
        const { batchRemoveCasesFromSuite } = await import('@/api/testSuites')
        await batchRemoveCasesFromSuite(this.currentSuite.id, caseIds)
        this.$message.success(this.$t('testSuite.batchRemoveSuccess', { count: caseIds.length }))
        this.selectedDrawerCases = []
        this.loadSuiteCases()
      } catch(e) {
        if (e !== 'cancel') {
          console.warn(e)
          this.$message.error(this.$t('testSuite.removeFailed'))
        }
      } finally {
        this.batchRemoving = false
      }
    },
    // 选择用例对话框分页
    handleSelectCasePageChange(page) {
      this.selectCasePage = page
      this.loadAvailableCases()
    },
    handleSelectCaseSizeChange(size) {
      this.selectCasePageSize = size
      this.selectCasePage = 1
      this.loadAvailableCases()
    },
    async showSelectCaseDialog() {
      this.selectCaseDialogVisible = true
      this.selectedCases = []
      this.caseSearchKeyword = ''
      this.caseFilterModule = null
      this.caseFilterPriority = ''
      this.caseFilterStatus = ''
      this.caseFilterTag = ''
      this.selectCasePage = 1
      this.loadModuleOptions()
      this.loadModuleTree()
      this.loadAvailableCases()
    },
    async loadModuleOptions() {
      try {
        const { getModules } = await import('@/api/modules')
        if (!this.currentSuite?.app_id) {
          this.moduleOptions = []
          return
        }
        const res = await getModules({ limit: 200, app_id: this.currentSuite.app_id })
        this.moduleOptions = res.items || []
      } catch (e) {
        this.moduleOptions = []
      }
    },
    async loadModuleTree() {
      try {
        const { getModuleTree } = await import('@/api/modules')
        if (!this.currentSuite?.app_id) {
          this.moduleTree = []
          this.moduleMap = {}
          return
        }
        const tree = await getModuleTree(this.currentSuite.app_id)
        this.moduleTree = tree || []
        this.moduleMap = {}
        this.buildModuleMap(this.moduleTree, [])
      } catch (e) {
        // 使用平铺模块列表作为备用
        this.moduleTree = this.moduleOptions.map(m => ({ id: m.id, name: m.name, children: [] }))
        this.moduleMap = {}
        for (const m of this.moduleOptions) {
          this.moduleMap[m.id] = m.name
        }
      }
    },
    async loadAvailableCases() {
      this.loadingAvailableCases = true
      try {
        const { getTestCases } = await import('@/api/testCases')
        if (!this.currentSuite?.app_id) {
          this.availableCases = []
          this.selectCaseTotal = 0
          return
        }
        const params = {
          skip: (this.selectCasePage - 1) * this.selectCasePageSize,
          limit: this.selectCasePageSize,
          app_id: this.currentSuite.app_id,
          search: this.caseSearchKeyword || undefined,
          module_id: this.caseFilterModule || undefined,
          priority: this.caseFilterPriority || undefined,
          status: this.caseFilterStatus || undefined,
          tag: this.caseFilterTag || undefined
        }
        const res = await getTestCases(params)
        // 过滤掉已经在套件中的用例
        const existingIds = this.currentSuiteCases.map(c => c.id)
        this.availableCases = res.items.filter(c => !existingIds.includes(c.id))
        this.selectCaseTotal = res.total
      } catch (e) {
        this.$message.error(this.$t('testSuite.loadCasesFailed'))
      } finally {
        this.loadingAvailableCases = false
      }
    },
    searchCases() {
      // 防抖处理
      if (this.searchTimeout) clearTimeout(this.searchTimeout)
      this.searchTimeout = setTimeout(() => {
        this.loadAvailableCases()
      }, 300)
    },
    handleCaseSelectionChange(selection) {
      this.selectedCases = selection
    },
    async confirmAddCases() {
      if (this.selectedCases.length === 0) return
      this.addingCases = true
      try {
        const { addCaseToSuite } = await import('@/api/testSuites')
        for (const c of this.selectedCases) {
          await addCaseToSuite(this.currentSuite.id, c.id)
        }
        this.$message.success(this.$t('testSuite.addCasesSuccess', { count: this.selectedCases.length }))
        this.selectCaseDialogVisible = false
        // 刷新套件用例列表
        await this.loadSuiteCases()
      } catch (e) {
        this.$message.error(this.$t('testSuite.addCasesFailed'))
      } finally {
        this.addingCases = false
      }
    },
    async removeCaseFromSuite(row) {
      try {
        await this.$confirm(this.$t('testSuite.confirmRemoveCase'), this.$t('common.warning'), { type: 'warning' })
        await apiRemoveCaseFromSuite(this.currentSuite.id, row.id)
        this.$message.success(this.$t('testSuite.removeCaseSuccess'))
        // 刷新套件用例列表
        await this.loadSuiteCases()
      } catch(e) {
        if (e !== 'cancel') console.warn(e)
      }
    },
    async loadApps() {
      try {
        const { getApps } = await import('@/api/apps')
        const res = await getApps({ limit: 100 })
        this.apps = res.items || []
        if (!this.filters.app_id && this.apps.length > 0) {
          this.filters.app_id = this.apps[0].id
          this.handleAppChange()
        }
      } catch (e) {
        this.apps = []
      }
    },
    handleAppChange() {
      this.page = 1
      this.loadData()
    },
    formatDate(date) {
      if (!date) return '-'
      const localTimeStr = String(date).replace(/Z$/, '').replace(/\+00:00$/, '')
      const d = new Date(localTimeStr)
      if (isNaN(d.getTime())) return String(date)
      const y = d.getFullYear()
      const m = String(d.getMonth() + 1).padStart(2, '0')
      const day = String(d.getDate()).padStart(2, '0')
      const h = String(d.getHours()).padStart(2, '0')
      const min = String(d.getMinutes()).padStart(2, '0')
      const s = String(d.getSeconds()).padStart(2, '0')
      return `${y}/${m}/${day} ${h}:${min}:${s}`
    },
    getPriorityType(priority) {
      const map = {
        'P0': 'danger',
        'P1': 'warning',
        'P2': '',
        'P3': 'info'
      }
      return map[priority] || ''
    },
    buildModuleMap(nodes, parentPath = []) {
      // 递归构建模块ID到完整路径的映射
      for (const node of nodes) {
        const currentPath = [...parentPath, node.name]
        this.moduleMap[node.id] = currentPath.join(' / ')
        if (node.children && node.children.length) {
          this.buildModuleMap(node.children, currentPath)
        }
      }
    },
    getModuleFullPath(module) {
      if (!module) return '-'
      // 优先从 moduleMap 获取完整路径
      return this.moduleMap[module.id] || module.name || '-'
    },
    async loadPreconditionCases() {
      // 加载可用的前置条件用例列表（该App下的所有用例）
      if (!this.form.app_id) return
      this.loadingPreconditionCases = true
      try {
        const { getTestCases } = await import('@/api/testCases')
        const res = await getTestCases({ app_id: this.form.app_id, limit: 500, status: 'active' })
        this.preconditionCases = res.items || []
      } catch (e) {
        this.preconditionCases = []
      } finally {
        this.loadingPreconditionCases = false
      }
    },
    async loadFormModules() {
      // 加载模块列表用于跳过配置
      if (!this.form.app_id) return
      this.loadingFormModules = true
      try {
        const { getModules } = await import('@/api/modules')
        const res = await getModules({ app_id: this.form.app_id, limit: 500 })
        this.formModules = res.items || []
      } catch (e) {
        this.formModules = []
      } finally {
        this.loadingFormModules = false
      }
    }
  }
}
</script>

<style lang="scss" scoped>
.suite-title {
    font-weight: 500;
    color: #303133;
}

.drawer-content {
    padding: 20px;
}
.drawer-filter-bar {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 10px;
    margin-bottom: 12px;
}

.select-case-filter {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
}

.pagination-wrapper {
    margin-top: 16px;
    text-align: right;
}
</style>
