<template>
  <div class="modern-ui-page test-case-list">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <h1>{{ $t('testCase.title') }}</h1>
        </div>
        <div class="header-actions">
           <el-button icon="el-icon-download" @click="handleExport" :loading="exporting" size="small">{{ $t('common.export') }}</el-button>
           <el-button icon="el-icon-upload2" @click="showImportDialog" size="small">{{ $t('common.import') }}</el-button>
           <el-button icon="el-icon-video-camera" @click="showRecordingImportDialog" size="small">{{ $t('testCase.importRecordedCases') }}</el-button>
           <el-button
             icon="el-icon-document-add"
             size="small"
             @mouseenter.native="prefetchScriptWizard"
             @click="openScriptImport"
           >{{ $t('testCase.importScriptEntry') }}</el-button>
           <el-button type="primary" icon="el-icon-plus" @click="handleCreateCase" shadow size="small">{{ $t('testCase.addCase') }}</el-button>
        </div>
      </div>

      <div class="page-card">
        <div class="filter-container">
          <div class="filter-left">
             <el-input
               v-model="filters.search"
               :placeholder="$t('testCase.searchCase')"
               prefix-icon="el-icon-search"
               clearable
               size="small"
               class="filter-item filter-search"
               @input="handleSearchInput"
               @clear="applySearch"
               @keyup.enter.native="applySearch"
             />
             <el-select v-model="filters.app_id" :placeholder="$t('testCase.selectProduct')" size="small" class="filter-item" @change="handleAppFilterChange">
               <el-option v-for="app in apps" :key="app.id" :label="app.name" :value="app.id" />
             </el-select>
             <el-cascader
                v-model="filters.module_id"
                :options="moduleTree"
                :props="{ value: 'id', label: 'name', checkStrictly: true, emitPath: false }"
                :placeholder="$t('testCase.filterModule')"
                clearable
                class="filter-item"
                size="small"
                @change="loadData"
              />
              <el-select v-model="filters.priority" :placeholder="$t('testCase.priority')" clearable class="filter-item" size="small" @change="loadData">
                <el-option :label="$t('testCase.priorityP0')" value="P0" />
                <el-option :label="$t('testCase.priorityP1')" value="P1" />
                <el-option :label="$t('testCase.priorityP2')" value="P2" />
                <el-option :label="$t('testCase.priorityP3')" value="P3" />
                <el-option :label="$t('testCase.priorityP4')" value="P4" />
              </el-select>
              <el-select v-model="filters.status" :placeholder="$t('common.status')" clearable class="filter-item" size="small" @change="loadData">
                <el-option :label="$t('testCase.statusDraft')" value="draft" />
                <el-option :label="$t('testCase.statusActive')" value="active" />
                <el-option :label="$t('testCase.statusSkipped')" value="skipped" />
                <el-option :label="$t('testCase.statusDeprecated')" value="deprecated" />
                <el-option :label="$t('testCase.statusArchived')" value="archived" />
              </el-select>
              <el-select v-model="sortValue" size="small" class="filter-item filter-sort" @change="handleSortChange">
                <el-option :label="$t('testCase.sortDefault')" value="" />
                <el-option :label="$t('testCase.sortCreatedDesc')" value="created_at:desc" />
                <el-option :label="$t('testCase.sortCreatedAsc')" value="created_at:asc" />
                <el-option :label="$t('testCase.sortUpdatedDesc')" value="updated_at:desc" />
                <el-option :label="$t('testCase.sortTitleAsc')" value="title:asc" />
                <el-option :label="$t('testCase.sortPriorityAsc')" value="priority:asc" />
              </el-select>
          </div>
          
           <div class="filter-right" v-if="selectedRows.length > 0">
              <span class="selection-info">{{ $t('common.selected') }} {{ selectedRows.length }} {{ $t('common.items') }}</span>
              <el-button type="primary" plain size="small" @click="showBatchEditDialog">{{ $t('testCase.batchEdit') }}</el-button>
              <el-button type="danger" plain size="small" @click="handleBatchDelete">{{ $t('testCase.batchDelete') }}</el-button>
           </div>
        </div>

        <el-table :data="testCases" v-loading="loading" style="width: 100%" @selection-change="handleSelectionChange">
          <el-table-column type="selection" width="50" align="center" />
          <el-table-column prop="id" :label="$t('common.id')" width="80" align="center">
             <template slot-scope="scope">
               <span class="text-muted">#{{ scope.row.id }}</span>
             </template>
          </el-table-column>
          
          <el-table-column prop="title" :label="$t('testCase.caseTitle')" show-overflow-tooltip min-width="250">
             <template slot-scope="scope">
                <span class="case-title">{{ scope.row.title }}</span>
             </template>
          </el-table-column>
          
          <el-table-column :label="$t('testCase.belongModule')" show-overflow-tooltip min-width="150">
            <template slot-scope="scope">
              <el-tag size="mini" type="info" effect="light" v-if="scope.row.module">
                 {{ getModuleFullPath(scope.row.module) }}
              </el-tag>
              <span v-else class="text-muted">-</span>
            </template>
          </el-table-column>
          
          <el-table-column prop="priority" :label="$t('testCase.priority')" width="100" align="center">
            <template slot-scope="scope">
              <span :class="['priority-badge', scope.row.priority]">{{ scope.row.priority }}</span>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('testCase.steps')" width="70" align="center">
            <template slot-scope="scope">
              <span class="step-count">{{ scope.row.steps ? scope.row.steps.length : 0 }}</span>
            </template>
          </el-table-column>

          <!-- 脚本矩阵：iOS/Android × 英语/阿语 四个固定维度，有脚本给下载入口，无则显示 - -->
          <el-table-column :label="$t('testCase.scriptMatrix')" width="172" align="center">
            <template slot-scope="scope">
              <div class="script-matrix">
                <el-tooltip
                  v-for="cell in scriptMatrix(scope.row)"
                  :key="cell.variantKey"
                  :content="cell.tooltip"
                  placement="top"
                >
                  <el-button
                    v-if="cell.available"
                    type="text"
                    class="script-cell script-cell--ready"
                    :loading="downloadingScriptKey === cell.downloadKey"
                    @click="downloadCaseScript(scope.row, cell)"
                  >
                    <span class="script-cell-label">{{ cell.label }}</span>
                    <i class="el-icon-download"></i>
                  </el-button>
                  <span v-else class="script-cell script-cell--missing">
                    <span class="script-cell-label">{{ cell.label }}</span>
                    <span class="script-cell-dash">-</span>
                  </span>
                </el-tooltip>
              </div>
            </template>
          </el-table-column>
          
          <el-table-column prop="status" :label="$t('common.status')" width="100" align="center">
            <template slot-scope="scope">
              <span class="status-dot-text">
                 <i class="status-dot" :class="scope.row.status"></i>
                 {{ getStatusText(scope.row.status) }}
              </span>
            </template>
          </el-table-column>
          
          <el-table-column prop="created_by" :label="$t('testCase.createdBy')" width="100" align="center">
            <template slot-scope="scope">
              <span class="text-muted small">{{ scope.row.created_by || '-' }}</span>
            </template>
          </el-table-column>
          
          <el-table-column prop="updated_at" :label="$t('common.updateTime')" width="160" align="right">
            <template slot-scope="scope">
              <span class="text-muted small">{{ formatDate(scope.row.updated_at) }}</span>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('common.actions')" min-width="310" fixed="right" align="center">
            <template slot-scope="scope">
              <div class="action-group">
                <el-button type="text" size="small" @click="handleRun(scope.row, 'ai')">{{ $t('execution.aiRun') }}</el-button>
                <el-divider direction="vertical"></el-divider>
                <template v-if="hasExecutableScript(scope.row)">
                  <el-button type="text" size="small" @click="handleRun(scope.row, 'script')">{{ $t('execution.scriptRun') }}</el-button>
                  <el-divider direction="vertical"></el-divider>
                </template>
                <el-button type="text" size="small" @click="$router.push(`/test-cases/${scope.row.id}/edit`)">{{ $t('common.edit') }}</el-button>
                <el-divider direction="vertical"></el-divider>
                <el-button type="text" size="small" @click="handleCopy(scope.row)">{{ $t('common.copy') }}</el-button>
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

      <!-- 执行测试对话框 -->
      <el-dialog :title="runExecutionMode === 'script' ? $t('execution.scriptRun') : $t('execution.title')" :visible.sync="runDialogVisible" width="720px" top="2vh" custom-class="modern-dialog run-dialog" append-to-body>
        <el-form :model="runForm" label-width="100px" class="run-form">
          <el-alert
            v-if="runExecutionMode === 'script'"
            :title="$t('execution.scriptRunHint')"
            type="info"
            show-icon
            :closable="false"
            style="margin-bottom: 12px"
          />
          <!-- 调试模式开关 -->
          <div v-if="runExecutionMode === 'ai'" class="config-section debug-section">
            <el-checkbox v-model="runForm.is_debug_mode" border class="debug-mode-checkbox">
              <i class="el-icon-magic-stick"></i> {{ $t('execution.debugModeLabel') }}
              <el-tooltip :content="$t('execution.debugModeDesc')" placement="top" effect="dark">
                <i class="el-icon-question title-icon"></i>
              </el-tooltip>
            </el-checkbox>
          </div>
          
          <!-- 选择模式卡片 -->
          <div class="config-section">
            <div class="section-header">
              <i class="el-icon-s-operation"></i>
              <span>{{ $t('execution.selectMode') }}</span>
            </div>
            <div class="mode-selector">
              <el-radio-group v-model="runForm.selectMode" @change="handleSelectModeChange" size="small">
                <el-radio-button label="specify">
                  <i class="el-icon-aim"></i> {{ $t('execution.specifyDevice') }}
                </el-radio-button>
                <el-radio-button label="platform">
                  <i class="el-icon-mobile"></i> {{ $t('execution.byPlatform') }}
                </el-radio-button>
                <el-radio-button label="group">
                  <i class="el-icon-folder"></i> {{ $t('execution.byGroup') }}
                </el-radio-button>
                <el-radio-button label="tag">
                  <i class="el-icon-price-tag"></i> {{ $t('execution.byTag') }}
                </el-radio-button>
                <el-radio-button label="all">
                  <i class="el-icon-s-grid"></i> {{ $t('execution.allDevices') }}
                </el-radio-button>
              </el-radio-group>
            </div>
          </div>

          <!-- APP版本选择卡片 -->
          <div class="config-section">
            <div class="section-header">
              <i class="el-icon-box"></i>
              <span>{{ $t('execution.appVersion') }}</span>
            </div>
            <div class="version-row">
              <div class="version-col">
                <label><i class="el-icon-mobile-phone"></i> {{ $t('execution.androidVersion') }}</label>
                <el-select
                  v-model="runForm.android_version_id"
                  :placeholder="$t('execution.optionalDefault')"
                  clearable
                  filterable
                  style="width: 100%"
                  size="small"
                >
                  <el-option
                    v-for="version in androidVersions"
                    :key="version.id"
                    :label="`${version.version_name} (${version.version_code})`"
                    :value="version.id"
                  />
                </el-select>
              </div>
              <div class="version-col">
                <label><i class="el-icon-apple"></i> {{ $t('execution.iosVersion') }}</label>
                <el-select
                  v-model="runForm.ios_version_id"
                  :placeholder="$t('execution.optionalDefault')"
                  clearable
                  filterable
                  style="width: 100%"
                  size="small"
                >
                  <el-option
                    v-for="version in iosVersions"
                    :key="version.id"
                    :label="`${version.version_name} (${version.version_code})`"
                    :value="version.id"
                  />
                </el-select>
              </div>
            </div>
          </div>

          <!-- 按平台选择 -->
          <div class="config-section" v-if="runForm.selectMode === 'platform' || runForm.selectMode === 'all'">
            <div class="section-header">
              <i class="el-icon-monitor"></i>
              <span>{{ $t('execution.platformFilter') }}</span>
            </div>
            <el-radio-group v-model="runForm.platform_filter" size="small">
              <el-radio-button :label="null">{{ $t('common.all') }}</el-radio-button>
              <el-radio-button label="ios"><i class="el-icon-apple"></i> {{ $t('device.ios') }}</el-radio-button>
              <el-radio-button label="android"><i class="el-icon-mobile-phone"></i> {{ $t('device.android') }}</el-radio-button>
            </el-radio-group>
          </div>

          <!-- 指定设备（按Appium服务器分组） -->
          <div class="config-section" v-if="runForm.selectMode === 'specify'">
            <div class="section-header">
              <i class="el-icon-cpu"></i>
              <span>{{ $t('execution.selectDevice') }}</span>
            </div>
            <div class="device-selection-area">
              <el-alert v-if="devices.length === 0" type="warning" :closable="false" show-icon :title="$t('execution.noAvailableDevice')" style="margin-bottom: 8px"></el-alert>
              <div v-for="(group, serverUrl) in groupedDevices" :key="serverUrl" class="device-group-block">
                <div class="group-header">
                  <el-checkbox
                    :indeterminate="isGroupIndeterminate(serverUrl)"
                    :value="isGroupAllSelected(serverUrl)"
                    @change="toggleGroupSelection(serverUrl, $event)"
                  >
                    <span class="server-name"><i class="el-icon-connection"></i> {{ getServerDisplayName(serverUrl) }}</span>
                  </el-checkbox>
                  <span class="device-count-badge">{{ group.length }}</span>
                </div>
                <div class="group-items">
                  <el-checkbox-group v-model="runForm.device_ids">
                    <el-checkbox
                      v-for="device in group"
                      :key="device.id"
                      :label="device.id"
                      class="device-checkbox"
                    >
                      <i :class="device.platform === 'android' ? 'el-icon-mobile-phone' : 'el-icon-apple'" :style="{color: device.platform === 'android' ? '#67C23A' : '#909399'}"></i>
                      {{ device.name }}
                    </el-checkbox>
                  </el-checkbox-group>
                </div>
              </div>
            </div>
          </div>

          <!-- 按分组/标签选择 -->
          <div class="config-section" v-if="['group', 'tag'].includes(runForm.selectMode)">
            <div class="section-header">
              <i :class="runForm.selectMode === 'group' ? 'el-icon-folder' : 'el-icon-price-tag'"></i>
              <span>{{ $t('execution.selectRange') }}</span>
            </div>
            <div class="selection-tags-area">
              <template v-if="runForm.selectMode === 'group'">
                <el-checkbox-group v-model="runForm.group_ids">
                  <el-checkbox v-for="group in groups" :key="group.id" :label="group.id" border size="small">
                    <i class="el-icon-folder"></i> {{ group.name }}
                  </el-checkbox>
                </el-checkbox-group>
              </template>
              <template v-if="runForm.selectMode === 'tag'">
                <el-checkbox-group v-model="runForm.tag_ids">
                  <el-checkbox v-for="tag in tags" :key="tag.id" :label="tag.id" border size="small">
                    <span class="color-dot" :style="{background: tag.color}"></span> {{ tag.name }}
                  </el-checkbox>
                </el-checkbox-group>
              </template>
            </div>
          </div>

          <!-- 语言配置卡片 -->
          <div class="config-section language-section">
            <div class="section-header">
              <i class="el-icon-s-flag"></i>
              <span>{{ $t('execution.languageConfig') }}</span>
            </div>
            <div class="language-grid">
              <div v-if="runExecutionMode !== 'script'" class="language-col">
                <label>{{ $t('execution.appDefaultLanguage') }}</label>
                <el-radio-group v-model="runForm.app_default_language" size="small">
                  <el-radio-button label="chinese">🇨🇳 {{ $t('execution.chinese') }}</el-radio-button>
                  <el-radio-button label="english">🇺🇸 {{ $t('execution.english') }}</el-radio-button>
                  <el-radio-button label="arabic">🇸🇦 {{ $t('execution.arabic') }}</el-radio-button>
                </el-radio-group>
              </div>
              <div class="language-col">
                <label>{{ runExecutionMode === 'script' ? $t('execution.scriptLanguage') : $t('execution.testTargetLanguage') }}</label>
                <el-radio-group v-model="runForm.app_language" size="small">
                  <el-radio-button label="chinese" :disabled="isScriptLanguageDisabled('chinese')">🇨🇳 {{ $t('execution.chinese') }}</el-radio-button>
                  <el-radio-button label="english" :disabled="isScriptLanguageDisabled('english')">🇺🇸 {{ $t('execution.english') }}</el-radio-button>
                  <el-radio-button label="arabic" :disabled="isScriptLanguageDisabled('arabic')">🇸🇦 {{ $t('execution.arabic') }}</el-radio-button>
                </el-radio-group>
                <div v-if="runExecutionMode === 'script' && scriptAvailableLanguages.length === 0" class="form-tip error-tip">
                  {{ $t('execution.noMatchingLanguageScript') }}
                </div>
              </div>
            </div>
          </div>
        </el-form>
        <span slot="footer">
          <el-button @click="runDialogVisible = false" size="small">{{ $t('common.cancel') }}</el-button>
          <el-button type="primary" @click="submitRun" :loading="running" size="small" icon="el-icon-video-play">{{ $t('execution.startExecution') }}</el-button>
        </span>
      </el-dialog>

      <!-- 导入测试用例对话框 -->
      <el-dialog :title="$t('testCase.importTestCases')" :visible.sync="importDialogVisible" width="800px" custom-class="modern-dialog">
        <div v-if="importStep === 'upload'" class="import-upload-step">
          <div class="upload-area">
             <el-upload
                drag
                action="#"
                :auto-upload="false"
                :on-change="handleFileChange"
                :file-list="importFileList"
                :limit="1"
                accept=".xlsx,.xls"
                class="full-width-upload"
              >
                <i class="el-icon-upload"></i>
                <div class="el-upload__text">{{ $t('testCase.dragExcel') }}<em>{{ $t('testCase.clickUpload') }}</em></div>
                <div class="el-upload__tip" slot="tip">{{ $t('testCase.supportFormats') }}</div>
              </el-upload>
          </div>
          
          <div class="import-options">
             <el-alert type="info" :closable="false" show-icon>
                <i class="el-icon-magic-stick"></i> {{ $t('testCase.aiParse') }}：{{ $t('testCase.aiParseDesc') }}
             </el-alert>
             <el-button type="text" icon="el-icon-download" @click="downloadTemplate" style="margin-top: 10px">{{ $t('testCase.downloadTemplate') }}</el-button>
          </div>
        </div>

        <div v-else-if="importStep === 'preview'" class="import-preview-step">
          <div class="preview-header">
             <el-alert type="success" :closable="false" show-icon>
               {{ $t('testCase.parseSuccess', { count: parsedTestCases.length }) }}
             </el-alert>
          </div>
          <div class="parsed-cases-list">
             <div v-for="(tc, idx) in parsedTestCases" :key="idx" class="parsed-case-card">
                <div class="case-header">
                   <span class="index-badge">{{ idx + 1 }}</span>
                   <el-input v-model="tc.name" size="small" :placeholder="$t('testCase.caseName')"></el-input>
                   <el-button type="text" icon="el-icon-delete" class="delete-btn" @click="confirmRemoveParsedCase(idx)"></el-button>
                </div>
                <div class="case-steps">
                   <div v-for="(step, sIdx) in tc.steps" :key="sIdx" class="step-row">
                      <span class="step-num">{{ sIdx + 1 }}.</span>
                      <el-input v-model="step.nl_instruction" size="mini" :placeholder="$t('testCase.stepInstruction')" />
                      <el-input v-model="step.expected_result" size="mini" :placeholder="$t('testCase.expectedResult')" style="width: 150px" />
                      <i class="el-icon-close remove-step" @click="confirmRemoveParsedStep(idx, sIdx)"></i>
                   </div>
                   <el-button type="text" icon="el-icon-plus" size="mini" @click="tc.steps.push({ nl_instruction: '', expected_result: '' })">{{ $t('testCase.addStep') }}</el-button>
                </div>
             </div>
          </div>
        </div>

        <span slot="footer">
          <el-button @click="importDialogVisible = false" size="small">{{ $t('common.cancel') }}</el-button>
          <el-button v-if="importStep === 'upload'" type="primary" @click="handleImportPreview" :loading="importing" size="small">{{ $t('testCase.parseFile') }}</el-button>
          <template v-else>
            <el-button @click="importStep = 'upload'" size="small">{{ $t('common.previous') }}</el-button>
            <el-button type="primary" @click="handleImportConfirm" :loading="importing" size="small">{{ $t('testCase.confirmImport') }}</el-button>
          </template>
        </span>
      </el-dialog>

      <!-- 应用操作录制 CSV 导入对话框（与 Excel 导入分开） -->
      <el-dialog :title="$t('testCase.recordingImportTitle')" :visible.sync="recordingDialogVisible" width="560px" custom-class="modern-dialog">
        <div class="import-upload-step">
          <el-alert type="info" :closable="false" show-icon :title="$t('testCase.recordingFormatHint')" />
          <div class="upload-area" style="margin-top: 16px">
             <el-upload
                drag
                action="#"
                :auto-upload="false"
                :on-change="handleRecordingFileChange"
                :file-list="recordingFileList"
                :limit="1"
                accept=".csv"
                class="full-width-upload"
              >
                <i class="el-icon-upload"></i>
                <div class="el-upload__text">{{ $t('testCase.recordingDragCsv') }}<em>{{ $t('testCase.clickUpload') }}</em></div>
                <div class="el-upload__tip" slot="tip">{{ $t('testCase.recordingSupportFormats') }}</div>
              </el-upload>
          </div>
        </div>
        <span slot="footer">
          <el-button @click="recordingDialogVisible = false" size="small">{{ $t('common.cancel') }}</el-button>
          <el-button type="primary" @click="handleRecordingImport" :loading="recordingImporting" size="small">{{ $t('testCase.parseFile') }}</el-button>
        </span>
      </el-dialog>

      <el-dialog :title="$t('testCase.batchEditTitle')" :visible.sync="batchEditDialogVisible" width="500px" custom-class="modern-dialog">
        <el-form :model="batchEditForm" label-width="80px" class="compact-form">
          <el-alert type="info" :closable="false" style="margin-bottom: 20px" show-icon>
             {{ $t('testCase.batchEditHint', { count: selectedRows.length }) }}
          </el-alert>
          <el-form-item :label="$t('testCase.priority')">
            <el-select v-model="batchEditForm.priority" :placeholder="$t('testCase.noEdit')" clearable style="width: 100%" size="small">
              <el-option :label="$t('testCase.priorityP0')" value="P0" />
              <el-option :label="$t('testCase.priorityP1')" value="P1" />
              <el-option :label="$t('testCase.priorityP2')" value="P2" />
              <el-option :label="$t('testCase.priorityP3')" value="P3" />
              <el-option :label="$t('testCase.priorityP4')" value="P4" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('common.status')">
            <el-select v-model="batchEditForm.status" :placeholder="$t('testCase.noEdit')" clearable style="width: 100%" size="small">
              <el-option :label="$t('testCase.statusDraft')" value="draft" />
              <el-option :label="$t('testCase.statusActive')" value="active" />
              <el-option :label="$t('testCase.statusSkipped')" value="skipped" />
              <el-option :label="$t('testCase.statusDeprecated')" value="deprecated" />
              <el-option :label="$t('testCase.statusArchived')" value="archived" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('module.module')">
            <el-cascader
              v-model="batchEditForm.module_id"
              :options="moduleTree"
              :props="{ value: 'id', label: 'name', checkStrictly: true, emitPath: false }"
              :placeholder="$t('testCase.noEdit')"
              clearable
              style="width: 100%"
              size="small"
            />
          </el-form-item>
          <el-form-item :label="$t('app.appLabel')">
            <el-select v-model="batchEditForm.app_id" :placeholder="$t('testCase.noEdit')" clearable style="width: 100%" size="small">
              <el-option
                v-for="app in apps"
                :key="app.id"
                :label="app.name"
                :value="app.id"
              />
            </el-select>
          </el-form-item>
        </el-form>
        <span slot="footer">
          <el-button @click="batchEditDialogVisible = false" size="small">{{ $t('common.cancel') }}</el-button>
          <el-button type="primary" @click="handleBatchEditConfirm" :loading="loading" size="small">{{ $t('testCase.confirmModify') }}</el-button>
        </span>
      </el-dialog>
    </div>
  </div>
</template>

<script>
import { getTestCases, deleteTestCase, importPreview, importConfirm, executeTestCaseScript, getAppiumScriptDownload, parseRecordedCases } from '@/api/testCases'
import { getDevices, getDeviceGroups, getDeviceTags, getAppiumServers } from '@/api/devices'
import { getModuleTree } from '@/api/modules'
import { createExecution } from '@/api/executions'
import { availableScriptLanguages, scriptVariants } from '@/utils/appiumScripts'

// 列表里固定展示的四个脚本维度，顺序即渲染顺序（2x2 网格：上 iOS、下 Android）
// label 用 EN/AR 缩写而非翻译文案，保证列宽稳定、不随语言切换撑开
const SCRIPT_MATRIX_DIMENSIONS = [
  { platform: 'ios', language: 'english', label: 'iOS·EN' },
  { platform: 'ios', language: 'arabic', label: 'iOS·AR' },
  { platform: 'android', language: 'english', label: 'And·EN' },
  { platform: 'android', language: 'arabic', label: 'And·AR' }
]

export default {
  name: 'TestCaseList',
  data() {
    return {
      loading: false,
      running: false,
      importing: false,
      exporting: false,
      testCases: [],
      devices: [],
      androidVersions: [],
      iosVersions: [],
      groups: [],
      tags: [],
      appiumServers: [],  // Appium服务器列表
      filteredDevices: [],  // 按条件筛选后的设备
      apps: [],  // APP列表
      moduleTree: [],
      moduleMap: {},  // 模块ID到完整路径的映射
      total: 0,
      page: 1,
      pageSize: 20,
      filters: {
        app_id: null,
        status: '',
        priority: '',
        module_id: null,
        search: ''
      },
      // 排序：形如 created_at:desc，空串表示按后端默认顺序
      sortValue: '',
      searchTimer: null,
      // 正在下载的脚本标识，形如 `${caseId}:${platform}:${language}`
      downloadingScriptKey: '',
      // 多选
      selectedRows: [],
      // 批量编辑
      batchEditDialogVisible: false,
      batchEditForm: {
        priority: null,
        status: null,
        module_id: null,
        app_id: null
      },
      runDialogVisible: false,
      runExecutionMode: 'ai',
      currentTestCase: null,
      runForm: {
        selectMode: 'specify',
        device_ids: [],
        group_ids: [],
        tag_ids: [],
        select_all: false,
        platform_filter: null,
        appium_server_id: null,
        android_version_id: null,
        ios_version_id: null,
        app_language: null,
        app_default_language: null,
        is_debug_mode: false
      },
      importDialogVisible: false,
      importStep: 'upload',
      importFileList: [],
      importFile: null,
      useAiParse: false,
      parsedTestCases: [],
      // 应用操作录制 CSV 导入（独立入口）
      recordingDialogVisible: false,
      recordingFileList: [],
      recordingFile: null,
      recordingImporting: false
    }
  },
  computed: {
    // 按 Appium 服务器 URL 分组设备
    groupedDevices() {
      const groups = {}
      for (const device of this.devices) {
        const url = device.appium_server_url || 'localhost'
        if (!groups[url]) {
          groups[url] = []
        }
        groups[url].push(device)
      }
      return groups
    },
    scriptSelectedPlatforms() {
      if (this.runExecutionMode !== 'script') return []
      const mode = this.runForm.selectMode
      if (mode === 'platform') return this.runForm.platform_filter ? [this.runForm.platform_filter] : []
      if (mode === 'specify') {
        return [...new Set(this.devices
          .filter(device => this.runForm.device_ids.includes(device.id))
          .map(device => String(device.platform || '').toLowerCase())
          .filter(Boolean))]
      }
      if (mode === 'appium') {
        return [...new Set(this.filteredDevices.map(device => String(device.platform || '').toLowerCase()).filter(Boolean))]
      }
      if (mode === 'all') {
        return [...new Set(this.devices.map(device => String(device.platform || '').toLowerCase()).filter(Boolean))]
      }
      let selectedDevices = this.devices
      if (mode === 'group') {
        selectedDevices = selectedDevices.filter(device => this.runForm.group_ids.includes(device.group_id))
      } else if (mode === 'tag') {
        selectedDevices = selectedDevices.filter(device =>
          (device.tags || []).some(tag => this.runForm.tag_ids.includes(tag.id))
        )
      }
      return [...new Set(selectedDevices.map(device => String(device.platform || '').toLowerCase()).filter(Boolean))]
    },
    scriptAvailableLanguages() {
      if (this.runExecutionMode !== 'script' || !this.currentTestCase) return []
      return availableScriptLanguages(this.currentTestCase.appium_scripts, this.scriptSelectedPlatforms)
    }
  },
  created() {
    this.loadData()
    this.loadDevices()
    this.loadGroups()
    this.loadTags()
    this.loadAppiumServers()
    this.loadApps()
  },
  beforeDestroy() {
    if (this.searchTimer) {
      clearTimeout(this.searchTimer)
      this.searchTimer = null
    }
  },
  watch: {
    scriptAvailableLanguages(languages) {
      if (this.runExecutionMode === 'script' && !languages.includes(this.runForm.app_language)) {
        this.runForm.app_language = languages.includes('english') ? 'english' : null
      }
    }
  },
  methods: {
    // ========== 分组设备全选相关方法 ==========
    isGroupAllSelected(serverUrl) {
      const group = this.groupedDevices[serverUrl] || []
      if (group.length === 0) return false
      return group.every(device => this.runForm.device_ids.includes(device.id))
    },
    isGroupIndeterminate(serverUrl) {
      const group = this.groupedDevices[serverUrl] || []
      if (group.length === 0) return false
      const selectedCount = group.filter(device => this.runForm.device_ids.includes(device.id)).length
      return selectedCount > 0 && selectedCount < group.length
    },
    toggleGroupSelection(serverUrl, checked) {
      const group = this.groupedDevices[serverUrl] || []
      const groupIds = group.map(d => d.id)
      if (checked) {
        // 添加该分组所有设备
        const newIds = [...this.runForm.device_ids]
        groupIds.forEach(id => {
          if (!newIds.includes(id)) newIds.push(id)
        })
        this.runForm.device_ids = newIds
      } else {
        // 移除该分组所有设备
        this.runForm.device_ids = this.runForm.device_ids.filter(id => !groupIds.includes(id))
      }
    },
    getServerDisplayName(serverUrl) {
      // 尝试从 appiumServers 列表匹配名称
      const server = this.appiumServers.find(s => s.url === serverUrl || s.url === serverUrl + '/' || s.url + '/' === serverUrl)
      if (server) return `${server.name}`
      // 默认显示 URL
      if (serverUrl === 'localhost' || serverUrl.includes('localhost')) {
        return this.$t('common.localhost')
      }
      return serverUrl
    },
    // ========== 标题模糊搜索 ==========
    // 输入时防抖，避免每敲一个字符都打一次接口
    handleSearchInput() {
      if (this.searchTimer) clearTimeout(this.searchTimer)
      this.searchTimer = setTimeout(this.applySearch, 400)
    },
    // 回车/清空时立即生效；搜索条件变化必须回到第一页，否则停在后面的页码会查不到结果
    applySearch() {
      if (this.searchTimer) {
        clearTimeout(this.searchTimer)
        this.searchTimer = null
      }
      this.page = 1
      this.loadData()
    },
    // ========== 原有方法 ==========
    handleSortChange() {
      this.page = 1
      this.loadData()
    },
    // hover 时预取脚本导入页 chunk，减少首次点击的等待
    prefetchScriptWizard() {
      if (this._scriptWizardChunk) return
      this._scriptWizardChunk = import('@/views/ScriptImportWizard.vue').catch(() => {})
    },
    openScriptImport() {
      this.prefetchScriptWizard()
      this.$router.push('/test-cases/import-script')
    },
    async loadData() {
      this.loading = true
      try {
        const params = {
          skip: (this.page - 1) * this.pageSize,
          limit: this.pageSize,
          ...this.filters
        }
        // 纯空白的关键词不应该参与 ilike 匹配（'%  %' 会命中所有含空格的标题）
        const keyword = (this.filters.search || '').trim()
        if (keyword) {
          params.search = keyword
        } else {
          delete params.search
        }
        if (this.sortValue) {
          const [sortBy, sortOrder] = this.sortValue.split(':')
          params.sort_by = sortBy
          params.sort_order = sortOrder || 'desc'
        }
        const res = await getTestCases(params)
        this.testCases = res.items
        this.total = res.total
      } finally {
        this.loading = false
      }
    },
    async loadDevices() {
      try {
        const res = await getDevices({ limit: 100, available_only: true })
        this.devices = res.items
      } catch (e) {
        console.error(e)
      }
    },
    async loadGroups() {
      try {
        const res = await getDeviceGroups({ limit: 100 })
        this.groups = res.items
      } catch (e) {
        console.error(e)
      }
    },
    async loadTags() {
      try {
        const res = await getDeviceTags({ limit: 100 })
        this.tags = res.items
      } catch (e) {
        console.error(e)
      }
    },
    async loadAppiumServers() {
      try {
        const res = await getAppiumServers()
        this.appiumServers = res || []
      } catch (e) {
        console.error(e)
      }
    },
    async loadDevicesByAppium() {
      if (!this.runForm.appium_server_id) {
        this.filteredDevices = []
        return
      }
      try {
        const res = await getDevices({ 
          limit: 100, 
          available_only: true,
          appium_server_id: this.runForm.appium_server_id
        })
        this.filteredDevices = res.items || []
        // 清空之前选择的设备
        this.runForm.device_ids = []
      } catch (e) {
        console.error(e)
        this.filteredDevices = []
      }
    },
    async loadModules() {
      try {
        if (!this.filters.app_id) {
          this.moduleTree = []
          this.moduleMap = {}
          return
        }
        const res = await getModuleTree(this.filters.app_id)
        this.moduleTree = res || []
        // 构建模块ID到完整路径的映射
        this.moduleMap = {}
        this.buildModuleMap(this.moduleTree, [])
      } catch (e) {
        console.error(e)
      }
    },
    handleAppFilterChange() {
      this.page = 1
      this.filters.module_id = null
      this.loadModules()
      this.loadData()
    },
    async loadApps() {
      try {
        const { getApps } = await import('@/api/apps')
        const res = await getApps({ limit: 100 })
        this.apps = res.items || []
        if (!this.filters.app_id && this.apps.length > 0) {
          this.filters.app_id = this.apps[0].id
          this.handleAppFilterChange()
        }
      } catch (e) {
        console.error(e)
      }
    },
    handleCreateCase() {
      if (!this.filters.app_id) {
        this.$message.warning(this.$t('testCase.pleaseSelectApp'))
        return
      }
      this.$router.push({ path: '/test-cases/new', query: { app_id: this.filters.app_id } })
    },
    handleCopy(row) {
      this.$router.push({ path: '/test-cases/new', query: { app_id: row.app_id, copy_from: row.id } })
    },
    buildModuleMap(nodes, parentPath) {
      for (const node of nodes) {
        const currentPath = [...parentPath, node.name]
        this.moduleMap[node.id] = currentPath.join(' / ')
        if (node.children && node.children.length > 0) {
          this.buildModuleMap(node.children, currentPath)
        }
      }
    },
    getModuleFullPath(module) {
      if (!module) return '-'
      // 优先使用映射，否则只显示名称
      return this.moduleMap[module.id] || module.name || '-'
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
    async loadVersions(appId) {
      if (!appId) return
      try {
        const { getAppVersions } = await import('@/api/apps')
        const res = await getAppVersions(appId)
        const versions = res.items || res || []
        this.androidVersions = versions.filter(v => v.platform === 'android')
        this.iosVersions = versions.filter(v => v.platform === 'ios')
      } catch (error) {
        console.error('加载版本失败:', error)
        this.androidVersions = []
        this.iosVersions = []
      }
    },
    async handleRun(row, executionMode = 'ai') {
      this.currentTestCase = row
      this.runExecutionMode = executionMode
      this.runDialogVisible = true
      
      // 加载APP版本
      if (row.app_id) {
        await this.loadVersions(row.app_id)
      }
      
      // 重置表单
      this.runForm = {
        selectMode: 'specify',
        device_ids: [],
        group_ids: [],
        tag_ids: [],
        select_all: false,
        platform_filter: null,
        android_version_id: null,
        ios_version_id: null,
        app_language: null,
        app_default_language: null,
        is_debug_mode: false
      }
      if (executionMode === 'script') {
        const languages = availableScriptLanguages(row.appium_scripts)
        this.runForm.app_language = languages.includes('english') ? 'english' : null
      } else {
        this.runForm.app_language = 'english'
      }
    },
    handleSelectModeChange(mode) {
      // 切换模式时清空其他选项
      this.runForm.device_ids = []
      this.runForm.group_ids = []
      this.runForm.tag_ids = []
      this.runForm.platform_filter = null
      this.runForm.appium_server_id = null
      this.filteredDevices = []
      this.runForm.select_all = (mode === 'all')
    },
    async submitRun() {
      const mode = this.runForm.selectMode
      
      // 根据模式验证
      if (mode === 'specify' && this.runForm.device_ids.length === 0) {
        this.$message.warning(this.$t('execution.pleaseSelectDevice'))
        return
      }
      if (mode === 'group' && this.runForm.group_ids.length === 0) {
        this.$message.warning(this.$t('execution.pleaseSelectGroup'))
        return
      }
      if (mode === 'tag' && this.runForm.tag_ids.length === 0) {
        this.$message.warning(this.$t('execution.pleaseSelectTag'))
        return
      }
      if (mode === 'platform' && !this.runForm.platform_filter) {
        this.$message.warning(this.$t('execution.pleaseSelectPlatform'))
        return
      }
      if (this.runExecutionMode === 'script' && !this.scriptAvailableLanguages.includes(this.runForm.app_language)) {
        this.$message.warning(this.$t('execution.pleaseSelectScriptLanguage'))
        return
      }

      this.running = true
      try {
        const params = {
          test_case_id: this.currentTestCase.id,
          device_ids: mode === 'specify' ? this.runForm.device_ids : (mode === 'appium' ? this.filteredDevices.map(d => d.id) : []),
          group_ids: mode === 'group' ? this.runForm.group_ids : [],
          tag_ids: mode === 'tag' ? this.runForm.tag_ids : [],
          select_all: mode === 'all' || mode === 'platform',
          platform_filter: (mode === 'platform' || mode === 'all') ? this.runForm.platform_filter : null,
          android_version_id: this.runForm.android_version_id,
          ios_version_id: this.runForm.ios_version_id,
          app_language: this.runForm.app_language,
          app_default_language: this.runForm.app_default_language,
          is_debug_mode: this.runForm.is_debug_mode
        }
        const scriptParams = { ...params }
        delete scriptParams.is_debug_mode
        const res = this.runExecutionMode === 'script'
          ? await executeTestCaseScript(this.currentTestCase.id, scriptParams)
          : await createExecution(params)
        this.$message.success(this.$t('execution.executionCreated'))
        this.runDialogVisible = false
        this.$router.push(`/executions/${res.id}`)
      } catch (error) {
        this.showScriptExecutionError(error)
      } finally {
        this.running = false
      }
    },
    hasExecutableScript(testCase) {
      return scriptVariants(testCase.appium_scripts).some(item => item.language !== 'default')
    },
    // ========== 脚本矩阵（iOS/Android × 英语/阿语） ==========
    // 固定输出 4 个格子，缺失的也占位，便于在列表里横向对比各用例的脚本覆盖情况
    scriptMatrix(testCase) {
      const available = new Set(
        scriptVariants(testCase.appium_scripts).map(item => item.variantKey)
      )
      return SCRIPT_MATRIX_DIMENSIONS.map(dimension => {
        const variantKey = `${dimension.platform}:${dimension.language}`
        const isAvailable = available.has(variantKey)
        return {
          ...dimension,
          variantKey,
          available: isAvailable,
          downloadKey: `${testCase.id}:${variantKey}`,
          tooltip: isAvailable
            ? this.$t('testCase.downloadPlatformScript', { platform: this.scriptCellTooltipName(dimension) })
            : this.$t('testCase.scriptNotGenerated', { platform: this.scriptCellTooltipName(dimension) })
        }
      })
    },
    scriptCellTooltipName(dimension) {
      const platform = dimension.platform === 'ios' ? 'iOS' : this.$t('device.android')
      const languages = {
        english: this.$t('execution.english'),
        arabic: this.$t('execution.arabic')
      }
      return `${platform} / ${languages[dimension.language] || dimension.language}`
    },
    async downloadCaseScript(testCase, cell) {
      this.downloadingScriptKey = cell.downloadKey
      let downloadUrl = null
      try {
        const content = await getAppiumScriptDownload(testCase.id, cell.platform, cell.language)
        const blob = content instanceof Blob
          ? content
          : new Blob([content], { type: 'text/x-python;charset=utf-8' })
        downloadUrl = window.URL.createObjectURL(blob)
        const link = document.createElement('a')
        link.href = downloadUrl
        link.download = `test_case_${testCase.id}_${cell.platform}_${cell.language}_appium.py`
        document.body.appendChild(link)
        link.click()
        document.body.removeChild(link)
      } catch (error) {
        console.error('下载脚本失败:', error)
        // 错误提示由 axios 拦截器统一处理
      } finally {
        if (downloadUrl) window.URL.revokeObjectURL(downloadUrl)
        this.downloadingScriptKey = ''
      }
    },
    isScriptLanguageDisabled(language) {
      return this.runExecutionMode === 'script' && !this.scriptAvailableLanguages.includes(language)
    },
    showScriptExecutionError(error) {
      const detail = error.response?.data?.detail
      if (!detail || typeof detail !== 'object') {
        this.$message.error(detail || error.message || this.$t('testPlan.executeFailed'))
        return
      }
      const missing = detail.missing_scripts || []
      const lines = missing.map(item => `#${item.case_id} ${item.case_title}: ${item.platforms.join(', ')}`)
      this.$alert(
        [detail.message, ...lines].join('\n'),
        this.$t('execution.scriptValidationFailed'),
        { type: 'error', customClass: 'script-validation-dialog' }
      )
    },
    async handleDelete(row) {
      try {
        await this.$confirm(this.$t('testCase.confirmDelete'), this.$t('common.warning'), { type: 'warning' })
        await deleteTestCase(row.id)
        this.$message.success(this.$t('common.deleteSuccess'))
        this.loadData()
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    async handleExport() {
      // 导出测试用例为 Excel
      this.exporting = true
      try {
        const baseUrl = process.env.VUE_APP_API_BASE_URL || ''
        const params = new URLSearchParams()
        if (this.filters.app_id) params.append('app_id', this.filters.app_id)
        if (this.filters.module_id) params.append('module_id', this.filters.module_id)
        if (this.filters.priority) params.append('priority', this.filters.priority)
        if (this.filters.status) params.append('status', this.filters.status)
        
        const url = `${baseUrl}/api/test-cases/export?${params.toString()}`
        
        // 使用 fetch 下载文件，设置较长超时
        const token = localStorage.getItem('token')
        const response = await fetch(url, {
          headers: { 'Authorization': `Bearer ${token}` }
        })
        
        if (!response.ok) {
          throw new Error('导出失败')
        }
        
        const blob = await response.blob()
        const downloadUrl = window.URL.createObjectURL(blob)
        const link = document.createElement('a')
        link.href = downloadUrl
        link.download = `test_cases_${new Date().toISOString().slice(0, 10)}.xlsx`
        document.body.appendChild(link)
        link.click()
        document.body.removeChild(link)
        window.URL.revokeObjectURL(downloadUrl)
        
        this.$message.success(this.$t('testCase.exportSuccess'))
      } catch (e) {
        this.$message.error(e.message || this.$t('testCase.exportFailed'))
      } finally {
        this.exporting = false
      }
    },
    showImportDialog() {
       this.importDialogVisible = true
       this.importStep = 'upload'
       this.importFileList = []
       this.importFile = null
       this.parsedTestCases = []
       this.useAiParse = false
    },
    handleFileChange(file) {
      if (file) {
        this.importFile = file.raw
        this.importFileList = [file]
      }
    },
    showRecordingImportDialog() {
      this.recordingDialogVisible = true
      this.recordingFileList = []
      this.recordingFile = null
    },
    handleRecordingFileChange(file) {
      if (!file) return
      if (!/\.csv$/i.test(file.name || '')) {
        this.$message.warning(this.$t('testCase.recordingOnlyCsv'))
        this.recordingFileList = []
        this.recordingFile = null
        return
      }
      this.recordingFile = file.raw
      this.recordingFileList = [file]
    },
    async handleRecordingImport() {
      if (!this.recordingFile) {
        this.$message.warning(this.$t('testCase.pleaseUploadFile'))
        return
      }
      this.recordingImporting = true
      try {
        // 只解析不落库：草稿数据由前端保存，用户编辑后再次提交才写入正式用例
        const res = await parseRecordedCases(this.recordingFile)
        const cases = res.test_cases || []
        if (cases.length === 0) {
          this.$message.warning(this.$t('testCase.noTestCaseParsed'))
          return
        }
        sessionStorage.setItem('recorded-case-draft', JSON.stringify({
          filename: res.filename || this.recordingFile.name,
          cases
        }))
        this.$message.success(this.$t('testCase.parseSuccess', { count: cases.length }))
        this.recordingDialogVisible = false
        this.$router.push('/test-cases/recorded-draft')
      } catch (e) {
        this.$message.error(e.response?.data?.detail || this.$t('testCase.parseFailed'))
      } finally {
        this.recordingImporting = false
      }
    },
    downloadTemplate() {
        // 下载导入模板
        const baseUrl = process.env.VUE_APP_API_BASE_URL || ''
        const url = `${baseUrl}/api/test-cases/import/template`
        const link = document.createElement('a')
        link.href = url
        link.download = 'test_case_import_template.xlsx'
        document.body.appendChild(link)
        link.click()
        document.body.removeChild(link)
    },
    async handleImportPreview() {
       if (!this.importFile) {
          this.$message.warning(this.$t('testCase.pleaseUploadFile'))
          return
       }
       this.importing = true
       try {
           // 上传并 AI 解析，自动创建草稿（强制使用 AI 解析）
           const res = await importPreview(this.importFile, true)
           
           if (res.success && res.session_id) {
               // 解析成功，跳转到草稿管理页面
               this.$message.success(this.$t('testCase.parseSuccess', { count: res.total }))
               this.importDialogVisible = false
               this.$router.push(`/draft-cases?session_id=${res.session_id}`)
           } else {
               // 兼容旧版返回格式（直接返回 test_cases）
               this.parsedTestCases = res.test_cases || []
               if (this.parsedTestCases.length === 0) {
                   this.$message.warning(this.$t('testCase.noTestCaseParsed'))
                   return
               }
               this.importStep = 'preview'
           }
       } catch (e) {
           this.$message.error(e.response?.data?.detail || this.$t('testCase.parseFailed'))
       } finally {
           this.importing = false
       }
    },
    async handleImportConfirm() {
      const validCases = this.parsedTestCases.filter(tc => 
        tc.name && tc.steps && tc.steps.length > 0 && 
        tc.steps.some(s => s.nl_instruction)
      )
      if (validCases.length === 0) {
        this.$message.warning(this.$t('testCase.noValidTestCases'))
        return
      }
      this.importing = true
      try {
        const res = await importConfirm(validCases, this.filters.app_id || null)
        this.$message.success(res.message)
        this.importDialogVisible = false
        this.loadData()
      } catch (e) {
        this.$message.error(this.$t('testCase.importFailed'))
      } finally {
        this.importing = false
      }
    },
    async confirmRemoveParsedCase(index) {
      try {
        await this.$confirm(this.$t('testCase.confirmDelete'), this.$t('common.warning'), { type: 'warning' })
        this.parsedTestCases.splice(index, 1)
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    async confirmRemoveParsedStep(caseIndex, stepIndex) {
      try {
        await this.$confirm(this.$t('testCase.confirmDeleteStep'), this.$t('common.warning'), { type: 'warning' })
        const steps = this.parsedTestCases[caseIndex]?.steps || []
        steps.splice(stepIndex, 1)
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    showBatchEditDialog() {
      this.batchEditForm = { priority: null, status: null, module_id: null, app_id: null }
      this.batchEditDialogVisible = true
    },
    async handleBatchEditConfirm() {
      const { priority, status, module_id, app_id } = this.batchEditForm
      if (!priority && !status && !module_id && !app_id) {
        this.$message.warning(this.$t('testCase.batchEditSelectField'))
        return
      }
      this.loading = true
      try {
        const ids = this.selectedRows.map(r => r.id)
        const updateData = {}
        if (priority) updateData.priority = priority
        if (status) updateData.status = status
        if (module_id) updateData.module_id = module_id
        if (app_id) updateData.app_id = app_id
        
        const { batchUpdateTestCases } = await import('@/api/testCases')
        await batchUpdateTestCases({ ids, ...updateData })
        this.$message.success(this.$t('testCase.batchEditSuccess', { count: ids.length }))
        this.batchEditDialogVisible = false
        this.selectedRows = []
        this.loadData()
      } catch (e) {
        this.$message.error(e.response?.data?.detail || this.$t('testCase.batchEditFailed'))
      } finally {
        this.loading = false
      }
    },
    async handleBatchDelete() {
      try {
        await this.$confirm(this.$t('testCase.batchDeleteConfirm', { count: this.selectedRows.length }), this.$t('testCase.batchDeleteTitle'), { type: 'warning' })
        this.loading = true
        const ids = this.selectedRows.map(r => r.id)
        const { batchDeleteTestCases } = await import('@/api/testCases')
        await batchDeleteTestCases({ ids })
        this.$message.success(this.$t('testCase.batchDeleteSuccess', { count: ids.length }))
        this.selectedRows = []
        this.loadData()
      } catch (e) {
        if (e !== 'cancel') {
          this.$message.error(e.response?.data?.detail || this.$t('testCase.batchDeleteFailed'))
        }
      } finally {
        this.loading = false
      }
    },
    getStatusType(status) {
      const map = { draft: 'info', active: 'success', skipped: 'warning', deprecated: 'danger', archived: 'info' }
      return map[status] || 'info'
    },
    getStatusText(status) {
      const map = {
        draft: this.$t('testCase.statusDraft'),
        active: this.$t('testCase.statusActive'),
        skipped: this.$t('testCase.statusSkipped'),
        deprecated: this.$t('testCase.statusDeprecated'),
        archived: this.$t('testCase.statusArchived')
      }
      return map[status] || status
    },
    getPriorityType(priority) {
      const map = { P0: 'danger', P1: 'warning', P2: '', P3: 'info', P4: 'info' }
      return map[priority] || ''
    },
    formatDate(date) {
      if (!date) return '-'
      const locale = this.$i18n.locale === 'zh' ? 'zh-CN' : 'en-US'
      return new Date(date).toLocaleString(locale, { hour12: false })
    }
  }
}
</script>

<style lang="scss" scoped>
.case-title {
  font-weight: 500;
  color: #303133;
}

// 搜索框比其它下拉筛选项宽一些，便于看清完整关键词
.filter-search {
  width: 220px;
}

// 脚本矩阵：2x2 网格，上排 iOS、下排 Android，左列英语、右列阿语
.script-matrix {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 2px 6px;
  justify-items: start;
}

.script-cell {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 0;
  font-size: 12px;
  line-height: 18px;
  white-space: nowrap;

  .script-cell-label {
    font-variant-numeric: tabular-nums;
  }

  &.script-cell--ready {
    color: #409eff;
    i {
      font-size: 12px;
    }
  }

  &.script-cell--missing {
    color: #c0c4cc;
    cursor: default;

    .script-cell-dash {
      color: #dcdfe6;
    }
  }
}

.priority-badge {
    font-weight: 600;
    &.P0 { color: #F56C6C; }
    &.P1 { color: #E6A23C; }
    &.P2 { color: #409EFF; }
    &.P3, &.P4 { color: #909399; }
}

.step-count {
    background: #f4f4f5;
    padding: 2px 8px;
    border-radius: 12px;
    font-size: 12px;
    color: #909399;
}

.status-dot-text {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    
    .status-dot {
        width: 6px;
        height: 6px;
        border-radius: 50%;
        background-color: #dcdfe6;
        
        &.active { background-color: #67C23A; }
        &.draft { background-color: #909399; }
        &.skipped { background-color: #E6A23C; }
        &.deprecated { background-color: #F56C6C; }
    }
}

.device-selection-area {
    border: 1px solid #dcdfe6;
    border-radius: 4px;
    padding: 12px;
    max-height: 250px;
    overflow-y: auto;
    background: #fafafa;
    
    .device-group-block {
        margin-bottom: 12px;
        background: #fff;
        border: 1px solid #ebeef5;
        border-radius: 4px;
        &:last-child { margin-bottom: 0; }
        
        .group-header {
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 8px 12px;
            background: #f5f7fa;
            border-bottom: 1px solid #ebeef5;
            .server-name { font-weight: 600; font-size: 12px; margin-left: 8px; }
            .device-count-badge {
                background: #fff;
                color: #909399;
                font-size: 12px;
                padding: 0 6px;
                border-radius: 10px;
                border: 1px solid #dcdfe6;
            }
        }
        
        .group-items {
            padding: 10px 12px;
            .device-checkbox { display: block; margin: 0 0 8px 0; &:last-child { margin-bottom: 0; } }
        }
    }
}

.selection-tags-area {
    padding: 10px;
    border: 1px solid #ebeef5;
    border-radius: 4px;
    max-height: 200px;
    overflow-y: auto;
    .color-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 4px; }
}

.language-config-box {
    background: #f8f9fa;
    border: 1px solid #ebeef5;
    border-radius: 4px;
    padding: 12px;
    margin-top: 10px;
    h4 { margin: 0 0 10px 0; font-size: 13px; color: #606266; }
    
    .config-cols {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 20px;
        .col {
            label { display: block; font-size: 12px; color: #909399; margin-bottom: 6px; }
        }
    }
}

// 执行测试对话框美化样式
.run-dialog {
  .run-form {
    max-height: 80vh;
    overflow-y: auto;
    padding-right: 6px;
  }
  
  .config-section {
    background: #fafbfc;
    border: 1px solid #ebeef5;
    border-radius: 4px;
    padding: 10px 12px;
    margin-bottom: 8px;
    
    .section-header {
      display: flex;
      align-items: center;
      gap: 5px;
      margin-bottom: 6px;
      font-weight: 600;
      font-size: 12px;
      color: #303133;
      
      i {
        color: #409EFF;
        font-size: 13px;
      }
    }
    
    &.language-section {
      background: linear-gradient(135deg, #f0f7ff 0%, #f5f0ff 100%);
      border-color: #d4e5ff;
    }
  }
  
  .mode-selector {
    .el-radio-button__inner {
      padding: 6px 10px;
      font-size: 12px;
      i { margin-right: 3px; }
    }
  }
  
  .version-row {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
    
    .version-col {
      label {
        display: block;
        font-size: 11px;
        color: #606266;
        margin-bottom: 4px;
        i { margin-right: 3px; }
      }
    }
  }
  
  .device-selection-area {
    max-height: 160px;
    overflow-y: auto;
    
    .device-group-block {
      background: #fff;
      border: 1px solid #ebeef5;
      border-radius: 4px;
      margin-bottom: 6px;
      overflow: hidden;
      
      .group-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding: 6px 10px;
        background: #f5f7fa;
        border-bottom: 1px solid #ebeef5;
        
        .server-name {
          font-weight: 500;
          font-size: 12px;
          color: #303133;
          i { color: #409EFF; margin-right: 4px; }
        }
        
        .device-count-badge {
          background: #409EFF;
          color: #fff;
          padding: 1px 6px;
          border-radius: 8px;
          font-size: 11px;
          font-weight: 500;
        }
      }
      
      .group-items {
        padding: 8px 10px;
        
        .device-checkbox {
          display: block;
          margin: 4px 0;
          font-size: 12px;
          i { margin-right: 4px; }
        }
      }
    }
  }
  
  .selection-tags-area {
    .el-checkbox {
      margin-right: 8px;
      margin-bottom: 6px;
      font-size: 12px;
      i { margin-right: 3px; color: #909399; }
    }
    .color-dot {
      display: inline-block;
      width: 8px;
      height: 8px;
      border-radius: 50%;
      margin-right: 3px;
    }
  }
  
  .language-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 16px;
    
    .language-col {
      label {
        display: block;
        font-size: 11px;
        color: #606266;
        margin-bottom: 6px;
        font-weight: 500;
      }
      
      .el-radio-button__inner {
        padding: 5px 8px;
        font-size: 12px;
      }
    }
  }
}

.import-upload-step {
    .upload-area {
        margin-bottom: 20px;
        ::v-deep .el-upload { width: 100%; }
        ::v-deep .el-upload-dragger { width: 100%; }
    }
    
    .import-options {
        display: flex;
        justify-content: space-between;
        align-items: center;
        background: #f9fafc;
        padding: 10px 16px;
        border-radius: 4px;
        border: 1px solid #ebeef5;
        
        .ai-label { font-weight: 500; color: #409EFF; }
        .ai-desc { font-size: 12px; color: #909399; }
    }
}

.import-preview-step {
    .preview-header { margin-bottom: 16px; }
    .parsed-cases-list {
        max-height: 400px;
        overflow-y: auto;
        
        .parsed-case-card {
            border: 1px solid #ebeef5;
            border-radius: 4px;
            margin-bottom: 12px;
            background: #fff;
            
            .case-header {
                display: flex;
                align-items: center;
                gap: 12px;
                padding: 10px;
                background: #f5f7fa;
                border-bottom: 1px solid #ebeef5;
                
                .index-badge {
                    background: #409EFF;
                    color: #fff;
                    width: 20px;
                    height: 20px;
                    border-radius: 50%;
                    text-align: center;
                    font-size: 12px;
                    line-height: 20px;
                }
                .delete-btn { color: #F56C6C; margin-left: auto; }
            }
            
            .case-steps {
                padding: 10px;
                .step-row {
                    display: flex;
                    align-items: center;
                    gap: 8px;
                    margin-bottom: 8px;
                    .step-num { font-size: 12px; color: #909399; width: 20px; }
                    .remove-step { cursor: pointer; color: #C0C4CC; &:hover { color: #F56C6C; } }
                }
            }
        }
    }
}
</style>
