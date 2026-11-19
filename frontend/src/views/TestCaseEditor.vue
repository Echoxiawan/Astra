<template>
  <div class="modern-ui-page test-case-editor">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
           <el-button icon="el-icon-arrow-left" size="small" circle @click="handleCancel" style="margin-right: 12px"></el-button>
           <h1>{{ isEdit ? $t('testCase.editCase') : $t('testCase.addCase') }}</h1>
        </div>
        <div class="header-actions">
           <el-button
             v-for="variant in scriptVariants"
             :key="variant.variantKey"
             icon="el-icon-download"
             size="small"
             :loading="downloadingPlatform === variant.variantKey"
             @click="downloadAppiumScript(variant)"
           >{{ $t('testCase.downloadPlatformScript', { platform: variantLabel(variant) }) }}</el-button>
           <el-button @click="handleCancel" size="small">{{ $t('common.cancel') }}</el-button>
           <el-button type="primary" @click="handleSave" :loading="saving" size="small" shadow>{{ $t('common.save') }}</el-button>
        </div>
      </div>

      <div v-if="isEdit && scriptVariants.length" class="page-card script-card">
        <div class="card-header-row">
          <div class="title-area">
            <h3>{{ $t('testCase.generatedScript') }}</h3>
          </div>
          <span class="sub-text">{{ $t('testCase.platformScriptHint') }}</span>
        </div>
        <div v-for="variant in scriptVariants" :key="variant.variantKey" class="platform-script">
          <div class="platform-script-header">
            <div>
              <el-tag :type="variant.platform === 'android' ? 'success' : 'primary'" size="small">
                {{ variantLabel(variant) }}
              </el-tag>
              <el-tooltip
                v-if="scriptVersion(variant).scriptVersion"
                placement="top"
                :content="scriptVersionTip(variant)"
              >
                <el-tag
                  :type="scriptVersion(variant).outdated ? 'warning' : 'info'"
                  size="small"
                  class="script-version-tag"
                >
                  {{ $t('testCase.scriptVersion', { version: scriptVersion(variant).scriptVersion }) }}
                  <template v-if="scriptVersion(variant).outdated">
                    / {{ $t('testCase.templateVersion', { version: scriptVersion(variant).templateVersion }) }}
                  </template>
                </el-tag>
              </el-tooltip>
              <span class="platform-source">
                {{ variant.source === 'imported'
                  ? $t('testCase.importedScript')
                  : $t('testCase.generatedFromExecution', { id: variant.execution_id }) }}
              </span>
            </div>
            <div class="platform-actions">
              <span class="generated-at">{{ scriptGeneratedAt(variant) }}</span>
              <el-button
                type="text"
                icon="el-icon-download"
                :loading="downloadingPlatform === variant.variantKey"
                @click="downloadAppiumScript(variant)"
              >{{ $t('common.download') }}</el-button>
            </div>
          </div>
          <div class="system-preconditions">
            <div v-for="item in systemPreconditionItems(variant)" :key="item.label" class="condition-cell">
              <span class="condition-label">{{ item.label }}</span>
              <span class="condition-value">{{ item.value || '-' }}</span>
            </div>
          </div>
        </div>
      </div>

      <div class="page-card">
        <el-form :model="form" :rules="rules" ref="form" label-width="100px" class="modern-form">
          <div class="section-title">{{ $t('testCase.basicInfo') }}</div>
          <el-row :gutter="40">
            <el-col :span="16">
               <el-form-item :label="$t('testCase.caseTitle')" prop="title">
                <el-input v-model="form.title" :placeholder="$t('testCase.caseTitlePlaceholder')" />
              </el-form-item>
              
              <el-row :gutter="20">
                 <el-col :span="12">
                     <el-form-item :label="$t('testCase.linkedApp')" prop="app_id">
                      <el-select v-model="form.app_id" :placeholder="$t('testCase.linkedAppPlaceholder')" clearable style="width: 100%" @change="handleAppChange">
                        <el-option
                          v-for="app in apps"
                          :key="app.id"
                          :label="app.name"
                          :value="app.id"
                        />
                      </el-select>
                    </el-form-item>
                 </el-col>
                 <el-col :span="12">
                     <el-form-item :label="$t('testCase.belongModule')" prop="module_id">
                      <el-cascader
                        v-model="form.module_id"
                        :options="moduleTree"
                        :props="{ value: 'id', label: 'name', checkStrictly: true, emitPath: false }"
                        :placeholder="$t('testCase.selectModule')"
                        clearable
                        style="width: 100%"
                      />
                    </el-form-item>
                 </el-col>
              </el-row>
              
              <el-form-item :label="$t('testCase.caseDescription')" prop="description">
                <el-input v-model="form.description" type="textarea" :rows="3" :placeholder="$t('testCase.caseDescriptionPlaceholder')" />
              </el-form-item>
            </el-col>
            
            <el-col :span="8" class="side-settings">
                 <div class="setting-card">
                     <h4>{{ $t('testCase.settings') }}</h4>
                     <el-form-item :label="$t('testCase.priority')" prop="priority">
                        <el-select v-model="form.priority" style="width: 100%" size="small">
                          <el-option :label="$t('testCase.priorityP0')" value="P0">
                              <span style="color: #F56C6C; font-weight: bold">{{ $t('testCase.priorityP0') }}</span>
                          </el-option>
                          <el-option :label="$t('testCase.priorityP1')" value="P1">
                              <span style="color: #E6A23C; font-weight: bold">{{ $t('testCase.priorityP1') }}</span>
                          </el-option>
                          <el-option :label="$t('testCase.priorityP2')" value="P2" />
                          <el-option :label="$t('testCase.priorityP3')" value="P3" />
                          <el-option :label="$t('testCase.priorityP4')" value="P4" />
                        </el-select>
                      </el-form-item>
                      <el-form-item :label="$t('common.status')" prop="status">
                        <el-select v-model="form.status" style="width: 100%" size="small">
                          <el-option :label="$t('testCase.statusDraft')" value="draft" />
                          <el-option :label="$t('testCase.statusActive')" value="active" />
                          <el-option :label="$t('testCase.statusSkipped')" value="skipped" />
                          <el-option :label="$t('testCase.statusDeprecated')" value="deprecated" />
                          <el-option :label="$t('testCase.statusArchived')" value="archived" />
                        </el-select>
                      </el-form-item>
                      <el-form-item :label="$t('testCase.tags')">
                        <el-select v-model="form.tags" multiple filterable allow-create default-first-option :placeholder="$t('testCase.tagPlaceholder')" style="width: 100%" size="small">
                        </el-select>
                      </el-form-item>
                 </div>
            </el-col>
          </el-row>

          <el-divider></el-divider>

          <el-form-item :label="$t('testCase.preconditions')" prop="preconditions">
            <div class="preconditions-container">
               <transition-group name="list">
                  <div v-for="(item, index) in preconditionList" :key="index" class="precondition-item">
                     <div class="item-type">
                        <el-select v-model="item.type" size="mini" @change="handlePreconditionTypeChange(index)" style="width: 100px">
                          <el-option :label="$t('testCase.preconditionAction')" value="action" />
                          <el-option :label="$t('testCase.preconditionRefCase')" value="ref_case" />
                        </el-select>
                     </div>
                     <div class="item-content">
                        <!-- 操作指令类型 -->
                        <el-input
                          v-if="item.type === 'action'"
                          v-model="item.content"
                          size="mini"
                          :placeholder="$t('testCase.preconditionActionPlaceholder')"
                        />
                        <!-- 引用用例类型 -->
                        <el-select
                          v-else
                          v-model="item.case_id"
                          size="mini"
                          filterable
                          :placeholder="$t('testCase.preconditionCasePlaceholder')"
                          style="width: 100%"
                          @change="(val) => handleRefCaseChange(index, val)"
                        >
                          <el-option
                            v-for="tc in availableTestCases"
                            :key="tc.id"
                            :label="tc.title"
                            :value="tc.id"
                          >
                             <span style="float: left">{{ tc.title }}</span>
                             <span style="float: right; color: #8492a6; font-size: 12px">#{{ tc.id }}</span>
                          </el-option>
                        </el-select>
                     </div>
                     <el-button type="text" icon="el-icon-delete" class="remove-btn" @click="confirmRemovePrecondition(index)" />
                  </div>
              </transition-group>
              <el-button type="dashed" size="small" icon="el-icon-plus" @click="addPrecondition" class="add-btn">{{ $t('testCase.addPrecondition') }}</el-button>
            </div>
          </el-form-item>

          <!-- 后置条件（非必填，结构与前置条件一致） -->
          <el-form-item :label="$t('executionDetail.postconditions')" prop="postconditions">
            <div class="postconditions-hint">{{ $t('executionDetail.postconditionsHint') }}</div>
            <div class="preconditions-container">
               <transition-group name="list">
                  <div v-for="(item, index) in postconditionList" :key="index" class="precondition-item">
                     <div class="item-type">
                        <el-select v-model="item.type" size="mini" @change="handlePostconditionTypeChange(index)" style="width: 100px">
                          <el-option :label="$t('executionDetail.actionInstruction')" value="action" />
                          <el-option :label="$t('executionDetail.referenceCase')" value="ref_case" />
                        </el-select>
                     </div>
                     <div class="item-content">
                        <el-input
                          v-if="item.type === 'action'"
                          v-model="item.content"
                          size="mini"
                          :placeholder="$t('executionDetail.postconditionActionPlaceholder')"
                        />
                        <el-select
                          v-else
                          v-model="item.case_id"
                          size="mini"
                          filterable
                          :placeholder="$t('executionDetail.postconditionRefCasePlaceholder')"
                          style="width: 100%"
                          @change="(val) => handlePostRefCaseChange(index, val)"
                        >
                          <el-option
                            v-for="tc in availableTestCases"
                            :key="tc.id"
                            :label="tc.title"
                            :value="tc.id"
                          >
                             <span style="float: left">{{ tc.title }}</span>
                             <span style="float: right; color: #8492a6; font-size: 12px">#{{ tc.id }}</span>
                          </el-option>
                        </el-select>
                     </div>
                     <el-button type="text" icon="el-icon-delete" class="remove-btn" @click="postconditionList.splice(index, 1)" />
                  </div>
              </transition-group>
              <el-button type="dashed" size="small" icon="el-icon-plus" @click="postconditionList.push({ type: 'action', content: '' })" class="add-btn">{{ $t('executionDetail.addPostcondition') }}</el-button>
            </div>
          </el-form-item>
        </el-form>
      </div>

      <div class="page-card no-padding" style="margin-top: 24px">
        <div class="card-header-row">
            <div class="title-area">
                <h3>{{ $t('testCase.testSteps') }}</h3>
                <span class="sub-text">({{ $t('testCase.stepCount', { count: form.steps.length }) }})</span>
            </div>
            <el-button type="primary" size="small" icon="el-icon-plus" @click="addStep" plain>{{ $t('testCase.addStep') }}</el-button>
        </div>

        <el-table :data="form.steps" style="width: 100%" row-class-name="step-row">
          <el-table-column :label="$t('common.index')" width="60" align="center">
            <template slot-scope="scope">
              <span class="step-index">{{ scope.$index + 1 }}</span>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('testCase.stepInstruction')" min-width="280">
            <template slot-scope="scope">
              <el-input
                v-model="scope.row.action"
                type="textarea"
                :rows="2"
                :placeholder="$t('testCase.stepInstructionPlaceholder')"
                class="step-input"
              />
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('testCase.expectedResult')" min-width="200">
            <template slot-scope="scope">
              <el-input
                v-model="scope.row.expected_result"
                type="textarea"
                :rows="2"
                :placeholder="$t('testCase.expectedResultPlaceholder')"
                class="step-input"
              />
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('testCase.expectedScreenshot')" width="160" align="center">
            <template slot-scope="scope">
              <div v-if="scope.row.expected_image_url" class="image-preview">
                <el-image
                  :src="scope.row.expected_image_url"
                  fit="contain"
                  style="width: 80px; height: 60px; border-radius: 4px; border: 1px solid #ebeef5"
                  :preview-src-list="[scope.row.expected_image_url]"
                />
                <div class="img-actions">
                    <i class="el-icon-delete danger-icon" @click="confirmClearExpectedImage(scope.$index)"></i>
                </div>
              </div>
              <el-upload
                v-else
                action="#"
                :auto-upload="false"
                :show-file-list="false"
                :on-change="(file) => handleImageUpload(file, scope.$index)"
                accept="image/*"
                class="compact-uploader"
              >
                <el-button size="mini" icon="el-icon-picture-outline">{{ $t('testCase.uploadScreenshot') }}</el-button>
              </el-upload>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('common.actions')" width="120" align="center">
            <template slot-scope="scope">
               <div class="row-actions">
                  <el-button-group>
                      <el-button
                        size="mini"
                        icon="el-icon-top"
                        :disabled="scope.$index === 0"
                        @click="moveStep(scope.$index, -1)"
                      ></el-button>
                      <el-button
                        size="mini"
                        icon="el-icon-bottom"
                        :disabled="scope.$index === form.steps.length - 1"
                        @click="moveStep(scope.$index, 1)"
                      ></el-button>
                  </el-button-group>
                  <el-button
                    type="text"
                    size="small"
                    class="danger"
                    icon="el-icon-delete"
                    @click="confirmRemoveStep(scope.$index)"
                  ></el-button>
               </div>
            </template>
          </el-table-column>
        </el-table>

        <div v-if="form.steps.length === 0" class="empty-steps">
           <i class="el-icon-edit-outline"></i>
           <p>{{ $t('testCase.noSteps') }}</p>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { getTestCase, getAppiumScriptDownload, createTestCase, updateTestCase, uploadExpectedImage, getTestCases } from '@/api/testCases'
import { getApps } from '@/api/apps'
import { getModuleTree } from '@/api/modules'
import { scriptVariants as parseScriptVariants, scriptVersionInfo } from '@/utils/appiumScripts'

export default {
  name: 'TestCaseEditor',
  data() {
    return {
      saving: false,
      downloadingPlatform: '',
      scriptMeta: {
        scripts: {}
      },
      apps: [],
      moduleTree: [],
      availableTestCases: [],  // 可引用的用例列表
      preconditionList: [],    // 前置条件列表
      postconditionList: [],   // 后置条件列表
      form: {
        title: '',
        description: '',
        app_id: null,
        module_id: null,
        priority: 'P2',
        status: 'active',
        preconditions: '',
        postconditions: '',
        tags: [],
        steps: []
      },
      rules: {
        title: [{ required: true, message: this.$t('testCase.caseTitleRequired'), trigger: 'blur' }]
      }
    }
  },
  computed: {
    isEdit() {
      return !!this.$route.params.id
    },
    testCaseId() {
      return this.$route.params.id
    },
    queryAppId() {
      const appId = this.$route.query.app_id
      return appId ? parseInt(appId, 10) : null
    },
    copyFromId() {
      return this.$route.query.copy_from
    },
    scriptVariants() {
      return parseScriptVariants(this.scriptMeta.scripts)
    }
  },
  created() {
    this.loadApps()
    if (this.isEdit) {
      this.loadTestCase()
    } else if (this.copyFromId) {
      this.loadTestCaseForCopy()
    } else if (this.queryAppId) {
      this.form.app_id = this.queryAppId
      this.loadModules(this.queryAppId)
    }
    this.loadAvailableTestCases()
  },
  methods: {
    async loadApps() {
      try {
        const res = await getApps({ limit: 100 })
        this.apps = res.items
      } catch (e) {
        console.error(e)
      }
    },
    async loadModules(appId) {
      if (!appId) {
        this.moduleTree = []
        return
      }
      try {
        const res = await getModuleTree(appId)
        this.moduleTree = res || []
      } catch (e) {
        console.error(e)
      }
    },
    handleAppChange(appId) {
      this.form.module_id = null
      this.loadModules(appId)
      this.loadAvailableTestCases(appId)
    },
    async loadTestCase() {
      try {
        const res = await getTestCase(this.testCaseId)
        this.scriptMeta = {
          scripts: res.appium_scripts || {}
        }
        this.form = {
          title: res.title,
          description: res.description,
          app_id: res.app_id,
          module_id: res.module_id,
          priority: res.priority || 'P2',
          status: res.status,
          preconditions: res.preconditions || '',
          tags: res.tags || [],
          steps: res.steps.map(s => ({
            step_order: s.step_order,
            action: s.action,
            expected_result: s.expected_result,
            expected_image_url: s.expected_image_url || ''
          }))
        }
        // 解析前置条件和后置条件
        this.parsePreconditions(res.preconditions)
        this.parseConditions(res.postconditions, 'postconditionList')
        if (res.app_id) {
          this.loadModules(res.app_id)
          this.loadAvailableTestCases(res.app_id)
        }
      } catch (e) {
        this.$message.error(this.$t('testCase.loadFailed'))
        this.$router.back()
      }
    },
    async loadTestCaseForCopy() {
      try {
        const res = await getTestCase(this.copyFromId)
        this.form = {
          title: res.title + ' - Copy',
          description: res.description,
          app_id: res.app_id,
          module_id: res.module_id,
          priority: res.priority || 'P2',
          status: res.status,
          preconditions: res.preconditions || '',
          tags: res.tags || [],
          steps: res.steps.map(s => ({
            step_order: s.step_order,
            action: s.action,
            expected_result: s.expected_result,
            expected_image_url: s.expected_image_url || ''
          }))
        }
        // 解析前置条件和后置条件
        this.parsePreconditions(res.preconditions)
        this.parseConditions(res.postconditions, 'postconditionList')
        if (res.app_id) {
          this.loadModules(res.app_id)
          this.loadAvailableTestCases(res.app_id)
        }
      } catch (e) {
        this.$message.error(this.$t('testCase.loadFailed'))
        this.$router.back()
      }
    },
    async loadAvailableTestCases(appId = null) {
      try {
        const finalAppId = appId || this.form.app_id
        if (!finalAppId) {
          this.availableTestCases = []
          return
        }
        const params = { limit: 500, status: 'active', app_id: finalAppId }
        const res = await getTestCases(params)
        // 过滤掉当前编辑的用例（避免自引用）
        this.availableTestCases = res.items.filter(tc => tc.id !== parseInt(this.testCaseId))
      } catch (e) {
        console.error('加载用例列表失败', e)
      }
    },
    platformLabel(platform) {
      return platform === 'ios' ? 'iOS' : 'Android'
    },
    languageLabel(language) {
      const labels = { chinese: this.$t('execution.chinese'), english: this.$t('execution.english'), arabic: this.$t('execution.arabic') }
      return labels[language] || language
    },
    variantLabel(variant) {
      return this.platformLabel(variant.platform) + ' / ' + this.languageLabel(variant.language)
    },
    scriptGeneratedAt(variant) {
      const generatedAt = variant.generated_at
      return generatedAt ? new Date(generatedAt).toLocaleString() : '-'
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
    systemPreconditionItems(variant) {
      const data = variant.system_preconditions || {}
      return [
        { label: this.$t('testCase.platform'), value: this.platformLabel(variant.platform) },
        { label: this.$t('testCase.device'), value: data.device_name },
        { label: this.$t('testCase.osVersion'), value: data.os_version },
        { label: this.$t('testCase.appVersion'), value: data.app_version },
        { label: this.$t('testCase.bundleId'), value: data.bundle_id },
        { label: this.$t('testCase.appLanguage'), value: data.app_language }
      ]
    },
    async downloadAppiumScript(variant) {
      this.downloadingPlatform = variant.variantKey
      try {
        const content = await getAppiumScriptDownload(this.testCaseId, variant.platform, variant.language)
        const blob = content instanceof Blob ? content : new Blob([content], { type: 'text/x-python;charset=utf-8' })
        const downloadUrl = window.URL.createObjectURL(blob)
        const link = document.createElement('a')
        link.href = downloadUrl
        link.download = 'test_case_' + this.testCaseId + '_' + variant.platform + '_' + variant.language + '_appium.py'
        document.body.appendChild(link)
        link.click()
        document.body.removeChild(link)
        window.URL.revokeObjectURL(downloadUrl)
      } finally {
        this.downloadingPlatform = ''
      }
    },
    parsePreconditions(preconditions) {
      if (!preconditions) {
        this.preconditionList = []
        return
      }
      try {
        const data = JSON.parse(preconditions)
        if (Array.isArray(data)) {
          this.preconditionList = data.map(item => {
            if (item.type === 'ref_case') {
              return { type: 'ref_case', case_id: item.case_id, title: item.title }
            } else {
              return { type: 'action', content: item.action || item.content || '' }
            }
          })
        } else {
          this.preconditionList = [{ type: 'action', content: preconditions }]
        }
      } catch {
        // 非 JSON，当作纯文本
        if (preconditions.trim()) {
          this.preconditionList = [{ type: 'action', content: preconditions }]
        }
      }
    },
    serializePreconditions() {
      if (this.preconditionList.length === 0) {
        return ''
      }
      const result = this.preconditionList.map(item => {
        if (item.type === 'ref_case') {
          const tc = this.availableTestCases.find(c => c.id === item.case_id)
          return { type: 'ref_case', case_id: item.case_id, title: tc ? tc.title : this.$t('testCase.caseIdFallback', { id: item.case_id }) }
        } else {
          return { type: 'action', action: item.content }
        }
      })
      return JSON.stringify(result)
    },
    addPrecondition() {
      this.preconditionList.push({ type: 'action', content: '' })
    },
    async confirmRemovePrecondition(index) {
      try {
        await this.$confirm(this.$t('testCase.confirmDeletePrecondition'), this.$t('common.warning'), { type: 'warning' })
        this.preconditionList.splice(index, 1)
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    handlePreconditionTypeChange(index) {
      const item = this.preconditionList[index]
      if (item.type === 'ref_case') {
        this.$set(item, 'case_id', null)
        this.$delete(item, 'content')
      } else {
        this.$set(item, 'content', '')
        this.$delete(item, 'case_id')
      }
    },
    handleRefCaseChange(index, caseId) {
      const tc = this.availableTestCases.find(c => c.id === caseId)
      if (tc) {
        this.$set(this.preconditionList[index], 'title', tc.title)
      }
    },
    handlePostconditionTypeChange(index) {
      const item = this.postconditionList[index]
      if (item.type === 'ref_case') {
        this.$set(item, 'case_id', null)
        this.$delete(item, 'content')
      } else {
        this.$set(item, 'content', '')
        this.$delete(item, 'case_id')
      }
    },
    handlePostRefCaseChange(index, caseId) {
      const tc = this.availableTestCases.find(c => c.id === caseId)
      if (tc) {
        this.$set(this.postconditionList[index], 'title', tc.title)
      }
    },
    // 通用条件解析（前置/后置共用）
    parseConditions(jsonStr, listField) {
      if (!jsonStr) {
        this[listField] = []
        return
      }
      try {
        const data = JSON.parse(jsonStr)
        if (Array.isArray(data)) {
          this[listField] = data.map(item => {
            if (item.type === 'ref_case') {
              return { type: 'ref_case', case_id: item.case_id, title: item.title }
            } else {
              return { type: 'action', content: item.action || item.content || '' }
            }
          })
        } else {
          this[listField] = []
        }
      } catch {
        this[listField] = []
      }
    },
    // 通用条件序列化
    serializeConditions(list) {
      if (!list || list.length === 0) return ''
      const result = list.map(item => {
        if (item.type === 'ref_case') {
          const tc = this.availableTestCases.find(c => c.id === item.case_id)
          return { type: 'ref_case', case_id: item.case_id, title: tc ? tc.title : `用例#${item.case_id}` }
        } else {
          return { type: 'action', action: item.content }
        }
      })
      return JSON.stringify(result)
    },
    addStep() {
      this.form.steps.push({
        step_order: this.form.steps.length + 1,
        action: '',
        expected_result: '',
        expected_image_url: ''
      })
    },
    async handleImageUpload(file, stepIndex) {
      try {
        const res = await uploadExpectedImage(file.raw)
        this.$set(this.form.steps[stepIndex], 'expected_image_url', res.url)
        this.$message.success(this.$t('testCase.imageUploadSuccess'))
      } catch (e) {
        this.$message.error(this.$t('testCase.imageUploadFailed'))
      }
    },
    async confirmRemoveStep(index) {
      try {
        await this.$confirm(this.$t('testCase.confirmDeleteStep'), this.$t('common.warning'), { type: 'warning' })
        this.form.steps.splice(index, 1)
        this.reorderSteps()
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    async confirmClearExpectedImage(stepIndex) {
      try {
        await this.$confirm(this.$t('testCase.confirmDeleteScreenshot'), this.$t('common.warning'), { type: 'warning' })
        this.$set(this.form.steps[stepIndex], 'expected_image_url', '')
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    moveStep(index, direction) {
      const newIndex = index + direction
      if (newIndex < 0 || newIndex >= this.form.steps.length) return

      const temp = this.form.steps[index]
      this.$set(this.form.steps, index, this.form.steps[newIndex])
      this.$set(this.form.steps, newIndex, temp)
      this.reorderSteps()
    },
    reorderSteps() {
      this.form.steps.forEach((step, index) => {
        step.step_order = index + 1
      })
    },
    async handleCancel() {
      try {
        await this.$confirm(this.$t('testCase.confirmCancel'), this.$t('common.warning'), { type: 'warning' })
        this.$router.back()
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    async handleSave() {
      try {
        await this.$refs.form.validate()
      } catch {
        return
      }

      if (this.form.steps.length === 0) {
        this.$message.warning(this.$t('testCase.needAtLeastOneStep'))
        return
      }

      const emptySteps = this.form.steps.filter(s => !s.action.trim())
      if (emptySteps.length > 0) {
        this.$message.warning(this.$t('testCase.fillAllStepActions'))
        return
      }

      this.reorderSteps()
      
      // 序列化前置条件和后置条件
      this.form.preconditions = this.serializePreconditions()
      this.form.postconditions = this.serializeConditions(this.postconditionList)

      this.saving = true
      try {
        if (this.isEdit) {
          await updateTestCase(this.testCaseId, this.form)
          this.$message.success(this.$t('common.updateSuccess'))
        } else {
          await createTestCase(this.form)
          this.$message.success(this.$t('common.createSuccess'))
        }
        this.$router.push('/test-cases')
      } finally {
        this.saving = false
      }
    }
  }
}
</script>

<style lang="scss" scoped>
.modern-form {
    padding: 10px;
    .section-title {
        font-size: 15px;
        font-weight: 500;
        color: #303133;
        margin-bottom: 20px;
        &:before {
            content: '';
            display: inline-block;
            width: 4px;
            height: 14px;
            background: #409EFF;
            margin-right: 8px;
            vertical-align: middle;
            border-radius: 2px;
        }
    }
}

.setting-card {
    background: #f8f9fa;
    border: 1px solid #ebeef5;
    border-radius: 8px;
    padding: 16px;
    h4 { margin: 0 0 16px 0; font-size: 14px; color: #606266; }
    
    ::v-deep .el-form-item {
        margin-bottom: 16px;
        &:last-child { margin-bottom: 0; }
        label { color: #909399; }
    }
}

.script-card {
    margin-bottom: 24px;
    padding: 0;
    overflow: hidden;
}

.platform-script + .platform-script { border-top: 1px solid #ebeef5; }

.platform-script-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 12px 20px;
    background: #fafafa;
    .script-version-tag { margin-left: 8px; }
    .platform-source { margin-left: 10px; color: #909399; font-size: 12px; }
    .platform-actions { display: flex; align-items: center; gap: 16px; }
    .generated-at { color: #909399; font-size: 12px; }
}

.system-preconditions {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 1px;
    padding: 1px;
    background: #ebeef5;

    .condition-cell {
        display: flex;
        flex-direction: column;
        gap: 6px;
        min-width: 0;
        padding: 14px 16px;
        background: #fff;
    }

    .condition-label { color: #909399; font-size: 12px; }
    .condition-value { color: #303133; font-size: 13px; word-break: break-all; }
}

.preconditions-container {
    background: #f9f9f9;
    padding: 12px;
    border-radius: 4px;
    border: 1px dashed #dcdfe6;
    
    .precondition-item {
        display: flex;
        align-items: center;
        gap: 12px;
        background: #fff;
        padding: 8px 12px;
        border: 1px solid #ebeef5;
        border-radius: 4px;
        margin-bottom: 8px;
        box-shadow: 0 1px 2px rgba(0,0,0,0.05);
        
        .item-content { flex: 1; }
        .remove-btn { color: #C0C4CC; &:hover { color: #F56C6C; } }
    }
    
    .add-btn { width: 100%; border-style: dashed; }
}

.card-header-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 16px 20px;
    border-bottom: 1px solid #ebeef5;
    background: #fff;
    
    .title-area {
        h3 { display: inline; margin: 0; font-size: 16px; }
        .sub-text { margin-left: 8px; color: #909399; font-size: 13px; }
    }
}

.step-index {
    font-weight: bold;
    color: #909399;
}

.step-input ::v-deep textarea {
    border: none;
    background: transparent;
    padding: 0;
    resize: none;
    &:focus { box-shadow: none; background: #fff; }
}

.image-preview {
    position: relative;
    display: inline-block;
    cursor: pointer;
    
    .img-actions {
        position: absolute;
        top: 0;
        right: 0;
        bottom: 0;
        left: 0;
        background: rgba(0,0,0,0.5);
        display: flex;
        align-items: center;
        justify-content: center;
        opacity: 0;
        transition: opacity 0.2s;
        border-radius: 4px;
        i { color: #fff; font-size: 16px; &:hover { color: #F56C6C; } }
    }
    
    &:hover .img-actions { opacity: 1; }
}

.row-actions {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    .danger { color: #F56C6C; }
}

.empty-steps {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    padding: 40px;
    color: #C0C4CC;
    i { font-size: 48px; margin-bottom: 12px; }
    p { margin: 0; font-size: 14px; }
}
</style>
