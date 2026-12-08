<template>
  <div class="modern-ui-page app-list">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <h1>{{ $t('app.title') }}</h1>
        </div>
        <div class="header-actions">
          <el-button type="primary" icon="el-icon-plus" size="small" @click="showDialog()" shadow>{{ $t('app.addApp') }}</el-button>
        </div>
      </div>

      <div class="page-card">
        <el-table :data="apps" v-loading="loading" style="width: 100%">
          <el-table-column prop="id" :label="$t('common.id')" width="80" align="center">
            <template slot-scope="scope">
              <span class="text-muted">#{{ scope.row.id }}</span>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('app.appName')" show-overflow-tooltip min-width="180">
            <template slot-scope="scope">
              <div class="app-info">
                 <el-image 
                  v-if="scope.row.icon_url" 
                  :src="scope.row.icon_url" 
                  class="app-icon"
                  fit="cover" 
                >
                   <div slot="error" class="image-slot">
                    <i class="el-icon-picture-outline"></i>
                  </div>
                </el-image>
                <div v-else class="app-icon-placeholder">
                  <span class="icon-text">{{ scope.row.name.substring(0,1).toUpperCase() }}</span>
                </div>
                <span class="app-name">{{ scope.row.name }}</span>
              </div>
            </template>
          </el-table-column>

          <el-table-column prop="description" :label="$t('common.description')" show-overflow-tooltip min-width="200">
             <template slot-scope="scope">
                <span v-if="scope.row.description" style="color: #606266;">{{ scope.row.description }}</span>
                <span v-else class="text-muted">-</span>
             </template>
          </el-table-column>

        <el-table-column :label="$t('common.actions')" show-overflow-tooltip min-width="220" align="center" fixed="right">
            <template slot-scope="scope">
              <div class="action-group">
                <el-button type="text" size="small" icon="el-icon-s-operation" @click="showVersionDialog(scope.row)">{{ $t('app.versions') }}</el-button>
                <el-divider direction="vertical"></el-divider>
                <el-button type="text" size="small" icon="el-icon-edit" @click="showDialog(scope.row)">{{ $t('common.edit') }}</el-button>
                <el-divider direction="vertical"></el-divider>
                <el-button type="text" size="small" class="danger" icon="el-icon-delete" @click="handleDelete(scope.row)">{{ $t('common.delete') }}</el-button>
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
    </div>

    <!-- 产品编辑对话框 -->
    <el-dialog :title="dialogTitle" :visible.sync="dialogVisible" width="500px" custom-class="modern-dialog" append-to-body>
      <el-form :model="form" :rules="rules" ref="form" label-width="80px" size="small">
        <el-form-item :label="$t('app.appName')" prop="name">
          <el-input v-model="form.name" :placeholder="$t('app.pleaseInputAppName')" />
        </el-form-item>
        <el-form-item :label="$t('common.description')" prop="description">
          <el-input v-model="form.description" type="textarea" :rows="3" :placeholder="$t('common.description')" resize="none" />
        </el-form-item>
        <el-form-item :label="$t('app.productIcon')">
          <el-upload
            action=""
            :auto-upload="false"
            :show-file-list="false"
            :on-change="handleIconChange"
            accept=".jpg,.jpeg,.png,.gif"
          >
            <img v-if="form.icon_url" :src="form.icon_url" class="icon-uploader-preview" />
            <div v-else class="icon-uploader-placeholder">
              <i class="el-icon-plus"></i>
              <span>{{ $t('app.uploadIcon') }}</span>
            </div>
          </el-upload>
          <el-button v-if="form.icon_url" size="mini" plain @click.stop="selectNewIcon" style="margin-left: 8px">
            {{ form.icon_url ? $t('app.changeIcon') : $t('app.uploadIcon') }}
          </el-button>
        </el-form-item>
      </el-form>
      <span slot="footer">
        <el-button @click="dialogVisible = false" size="small">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" @click="handleSubmit" :loading="submitting" size="small">{{ $t('common.confirm') }}</el-button>
      </span>
    </el-dialog>

    <!-- 版本管理对话框 -->
    <el-dialog :title="$t('app.versionManagement')" :visible.sync="versionDialogVisible" width="900px" custom-class="modern-dialog large-dialog" append-to-body top="5vh">
      <div v-if="currentApp" class="version-manager">
        <div class="version-header">
           <h3>{{ currentApp.name }}</h3>
           <el-button type="primary" size="small" icon="el-icon-plus" @click="showAddVersionDialog()" v-if="activePlatform !== 'precondition'">
            {{ $t('app.addVersion') }}
          </el-button>
        </div>
        
        <el-tabs v-model="activePlatform" type="card" class="modern-tabs">
          <el-tab-pane :label="$t('app.androidVersion')" name="android">
            <el-table :data="androidVersions" style="width: 100%" class="inner-table">
              <el-table-column prop="version_name" :label="$t('app.versionName')" width="120">
                 <template slot-scope="scope">
                    <span style="font-weight: 500">{{ scope.row.version_name }}</span>
                 </template>
              </el-table-column>
              <el-table-column prop="version_code" :label="$t('app.versionCode')" width="100" />
              <el-table-column prop="bundle_id" :label="$t('app.packageName')" width="180" show-overflow-tooltip>
                 <template slot-scope="scope">
                    <code class="tech-code">{{ scope.row.bundle_id }}</code>
                 </template>
              </el-table-column>
              <el-table-column prop="install_url" :label="$t('app.installPackage')" show-overflow-tooltip min-width="200">
                <template slot-scope="scope">
                  <div v-if="scope.row.install_url" class="file-link-row" style="display: flex; align-items: center; gap: 4px;">
                    <i class="el-icon-document"></i>
                    <el-tooltip :content="getFileName(scope.row.install_url)" placement="top">
                      <span class="file-name" style="max-width: 120px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; display: inline-block;">{{ getFileName(scope.row.install_url) }}</span>
                    </el-tooltip>
                    <el-button type="text" icon="el-icon-download" size="mini" @click.stop="downloadFile(scope.row.install_url, getFileName(scope.row.install_url))"></el-button>
                  </div>
                  <span v-else class="text-muted">-</span>
                </template>
              </el-table-column>
              <el-table-column :label="$t('common.actions')" width="140" align="center" fixed="right">
                <template slot-scope="scope">
                   <div class="action-buttons" style="display: flex; justify-content: center; gap: 8px;">
                    <el-button type="text" size="small" @click="showAddVersionDialog(scope.row)">{{ $t('common.edit') }}</el-button>
                    <el-button type="text" size="small" class="danger" @click="deleteVersion(scope.row)">{{ $t('common.delete') }}</el-button>
                   </div>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>
          
          <el-tab-pane :label="$t('app.iosVersion')" name="ios">
             <el-table :data="iosVersions" style="width: 100%" class="inner-table">
              <el-table-column prop="version_name" :label="$t('app.versionName')" width="120">
                 <template slot-scope="scope">
                    <span style="font-weight: 500">{{ scope.row.version_name }}</span>
                 </template>
              </el-table-column>
              <el-table-column prop="version_code" :label="$t('app.versionCode')" width="100" />
              <el-table-column prop="bundle_id" :label="$t('app.bundleId')" show-overflow-tooltip min-width="180">
                 <template slot-scope="scope">
                    <code class="tech-code">{{ scope.row.bundle_id }}</code>
                 </template>
              </el-table-column>
              <el-table-column prop="install_url" :label="$t('app.installPackage')" show-overflow-tooltip min-width="200">
                <template slot-scope="scope">
                  <div v-if="scope.row.install_url" class="file-link-row" style="display: flex; align-items: center; gap: 4px;">
                    <i class="el-icon-document"></i>
                    <el-tooltip :content="getFileName(scope.row.install_url)" placement="top">
                      <span class="file-name" style="max-width: 120px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; display: inline-block;">{{ getFileName(scope.row.install_url) }}</span>
                    </el-tooltip>
                    <el-button type="text" icon="el-icon-download" size="mini" @click.stop="downloadFile(scope.row.install_url, getFileName(scope.row.install_url))"></el-button>
                  </div>
                  <span v-else class="text-muted">-</span>
                </template>
              </el-table-column>
               <el-table-column :label="$t('common.actions')" width="140" align="center" fixed="right">
                <template slot-scope="scope">
                   <div class="action-buttons" style="display: flex; justify-content: center; gap: 8px;">
                    <el-button type="text" size="small" @click="showAddVersionDialog(scope.row)">{{ $t('common.edit') }}</el-button>
                    <el-button type="text" size="small" class="danger" @click="deleteVersion(scope.row)">{{ $t('common.delete') }}</el-button>
                   </div>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <el-tab-pane :label="$t('app.webVersion')" name="web">
            <el-table :data="webVersions" style="width: 100%" class="inner-table">
              <el-table-column prop="version_name" :label="$t('app.versionName')" width="140">
                <template slot-scope="scope">
                  <span style="font-weight: 500">{{ scope.row.version_name }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="bundle_id" :label="$t('app.webEntryUrl')" show-overflow-tooltip min-width="260">
                <template slot-scope="scope">
                  <code class="tech-code">{{ scope.row.bundle_id }}</code>
                </template>
              </el-table-column>
              <el-table-column :label="$t('common.actions')" width="140" align="center" fixed="right">
                <template slot-scope="scope">
                  <div class="action-buttons" style="display: flex; justify-content: center; gap: 8px;">
                    <el-button type="text" size="small" @click="showAddVersionDialog(scope.row)">{{ $t('common.edit') }}</el-button>
                    <el-button type="text" size="small" class="danger" @click="deleteVersion(scope.row)">{{ $t('common.delete') }}</el-button>
                  </div>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>
          
          <!-- 前置条件配置 Tab -->
          <el-tab-pane :label="$t('app.preconditionConfig')" name="precondition">
            <div class="precondition-config">
              <el-alert :title="$t('app.configDescription')" type="info" :closable="false" show-icon style="margin-bottom: 20px">
                {{ $t('app.configDescriptionText') }}
              </el-alert>
              
              <el-row :gutter="24">
                <!-- Android 配置 -->
                <el-col :span="12">
                  <div class="platform-card">
                    <div class="card-header">
                      <i class="el-icon-mobile"></i> <span>{{ $t('app.androidPrecondition') }}</span>
                    </div>
                    <div class="step-list">
                      <div 
                        v-for="(step, index) in preconditionConfig.android.steps"
                        :key="'android-'+index" 
                        class="step-item"
                      >
                        <span class="step-num">{{ index + 1 }}</span>
                        <el-input 
                          v-model="preconditionConfig.android.steps[index]" 
                          size="small"
                          :placeholder="$t('app.inputStep')"
                        />
                         <div class="step-actions">
                          <i class="el-icon-top action-icon" :class="{disabled: index === 0}" @click="moveStep('android', index, 'up')"></i>
                          <i class="el-icon-bottom action-icon" :class="{disabled: index === preconditionConfig.android.steps.length - 1}" @click="moveStep('android', index, 'down')"></i>
                          <i class="el-icon-delete action-icon danger" @click="removeStep('android', index)"></i>
                         </div>
                      </div>
                      <el-button 
                        type="dashed" 
                        size="small"
                        icon="el-icon-plus" 
                        class="add-step-btn"
                        @click="addStep('android')"
                      >{{ $t('app.addStep') }}</el-button>
                    </div>
                  </div>
                </el-col>
                
                <!-- iOS 配置 -->
                <el-col :span="12">
                  <div class="platform-card">
                    <div class="card-header">
                      <i class="el-icon-map-location"></i> <span>{{ $t('app.iosPrecondition') }}</span>
                    </div>
                     <div class="step-list">
                      <div 
                        v-for="(step, index) in preconditionConfig.ios.steps"
                        :key="'ios-'+index" 
                        class="step-item"
                      >
                        <span class="step-num">{{ index + 1 }}</span>
                        <el-input 
                          v-model="preconditionConfig.ios.steps[index]" 
                          size="small"
                          :placeholder="$t('app.inputStep')"
                        />
                         <div class="step-actions">
                          <i class="el-icon-top action-icon" :class="{disabled: index === 0}" @click="moveStep('ios', index, 'up')"></i>
                          <i class="el-icon-bottom action-icon" :class="{disabled: index === preconditionConfig.ios.steps.length - 1}" @click="moveStep('ios', index, 'down')"></i>
                          <i class="el-icon-delete action-icon danger" @click="removeStep('ios', index)"></i>
                         </div>
                      </div>
                      <el-button 
                        type="dashed" 
                        size="small"
                        icon="el-icon-plus" 
                        class="add-step-btn"
                        @click="addStep('ios')"
                      >{{ $t('app.addStep') }}</el-button>
                    </div>
                  </div>
                </el-col>
              </el-row>
              
              <div class="dialog-footer-actions">
                <el-button size="small" @click="copyPreconditionConfig">{{ $t('app.copyToIos') }}</el-button>
                <el-button size="small" type="warning" plain @click="clearPreconditionCache">{{ $t('app.clearCache') }}</el-button>
                <el-button size="small" type="primary" @click="savePreconditionConfig" :loading="savingPrecondition">{{ $t('app.saveConfig') }}</el-button>
              </div>
            </div>
          </el-tab-pane>
        </el-tabs>
      </div>
    </el-dialog>

    <!-- 添加/编辑版本对话框 -->
    <el-dialog :title="versionFormTitle" :visible.sync="versionFormVisible" width="500px" custom-class="modern-dialog secondary" append-to-body>
      <el-form :model="versionForm" :rules="versionRules" ref="versionForm" label-width="100px" size="small">
        <el-form-item :label="$t('device.platform')" prop="platform">
          <el-radio-group v-model="versionForm.platform" :disabled="!!editingVersionId">
             <el-radio label="android">{{ $t('device.android') }}</el-radio>
             <el-radio label="ios">{{ $t('device.ios') }}</el-radio>
             <el-radio label="web">{{ $t('device.web') }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="$t('app.versionName')" prop="version_name">
          <el-input v-model="versionForm.version_name" :placeholder="$t('app.versionNamePlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('app.versionCode')" prop="version_code" v-if="versionForm.platform !== 'web'">
          <el-input v-model="versionForm.version_code" :placeholder="$t('app.versionCodePlaceholder')" />
        </el-form-item>
        <el-form-item :label="versionForm.platform === 'web' ? $t('app.webEntryUrl') : $t('app.bundleId')" prop="bundle_id">
          <el-input
            v-model="versionForm.bundle_id"
            :placeholder="versionForm.platform === 'web' ? $t('app.webEntryUrlPlaceholder') : $t('app.bundleIdPlaceholder')"
          />
        </el-form-item>
        <el-form-item :label="$t('app.installPackage')" v-if="versionForm.platform !== 'web'">
          <div class="upload-container">
            <el-upload
              action=""
              :auto-upload="false"
              :show-file-list="false"
              :on-change="handleVersionPackageChange"
              :accept="versionForm.platform === 'android' ? '.apk' : '.ipa,.app'"
            >
              <el-button size="small" plain icon="el-icon-folder-add" :loading="uploadingVersionPackage">
                {{ versionForm.install_url ? $t('app.changePackage') : $t('app.selectFile') }}
              </el-button>
            </el-upload>
            <span v-if="versionForm.install_url" class="file-name-preview">{{ getFileName(versionForm.install_url) }}</span>
          </div>
          <el-progress
            v-if="uploadingVersionPackage && packageUploadProgress > 0"
            :percentage="packageUploadProgress"
            :stroke-width="6"
            style="margin-top: 8px"
          />
        </el-form-item>
      </el-form>
      <span slot="footer">
        <el-button @click="versionFormVisible = false" size="small">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" @click="handleVersionSubmit" :loading="submittingVersion" size="small">{{ $t('common.confirm') }}</el-button>
      </span>
    </el-dialog>
  </div>
</template>

<script>
import { 
  getApps, createApp, updateApp, deleteApp, uploadAppIcon,
  getAppVersions, createAppVersion, updateAppVersion, deleteAppVersion,
  getPackageUploadUrl, deleteUploadedFile,
  getPreconditionConfig, savePreconditionConfig, clearPreconditionCache
} from '@/api/apps'
import request from '@/api/index'

export default {
  name: 'AppList',
  data() {
    return {
      loading: false,
      submitting: false,
      uploadingIcon: false,
      apps: [],
      total: 0,
      page: 1,
      pageSize: 20,
      dialogVisible: false,
      editingId: null,
      form: {
        name: '',
        description: '',
        icon_url: ''
      },
      rules: {
        name: [{ required: true, message: this.$t('app.pleaseInputAppName'), trigger: 'blur' }]
      },
      // 版本管理
      versionDialogVisible: false,
      currentApp: null,
      versions: [],
      activePlatform: 'android',
      versionFormVisible: false,
      editingVersionId: null,
      submittingVersion: false,
      uploadingVersionPackage: false,
      packageUploadProgress: 0,
      versionPackageFile: null, // 存储待上传的包文件
      versionForm: {
        platform: '',
        version_name: '',
        version_code: '',
        bundle_id: '',
        install_url: ''
      },
      versionRules: {
        platform: [{ required: true, message: this.$t('device.pleaseSelectPlatform'), trigger: 'change' }],
        version_name: [{ required: true, message: this.$t('app.pleaseInputVersionName'), trigger: 'blur' }],
        bundle_id: [{ required: true, message: this.$t('app.pleaseInputBundleId'), trigger: 'blur' }]
      },
      // 前置条件配置
      preconditionConfig: {
        android: { steps: [] },
        ios: { steps: [] }
      },
      savingPrecondition: false
    }
  },
  computed: {
    dialogTitle() {
      return this.editingId ? this.$t('app.editApp') : this.$t('app.addApp')
    },
    versionFormTitle() {
      return this.editingVersionId ? this.$t('app.editVersion') : this.$t('app.addVersion')
    },
    androidVersions() {
      return this.versions.filter(v => v.platform === 'android')
    },
    iosVersions() {
      return this.versions.filter(v => v.platform === 'ios')
    },
    webVersions() {
      return this.versions.filter(v => v.platform === 'web')
    }
  },
  created() {
    this.loadData()
  },
  methods: {
    async loadData() {
      this.loading = true
      try {
        const params = {
          skip: (this.page - 1) * this.pageSize,
          limit: this.pageSize
        }
        const res = await getApps(params)
        this.apps = res.items
        this.total = res.total
      } finally {
        this.loading = false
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
    showDialog(row) {
      if (row) {
        this.editingId = row.id
        this.form = { ...row }
      } else {
        this.editingId = null
        this.form = {
          name: '',
          description: '',
          icon_url: ''
        }
      }
      this.dialogVisible = true
      this.$nextTick(() => {
        this.$refs.form?.clearValidate()
      })
    },
    async handleIconChange(file) {
      this.uploadingIcon = true
      try {
        const res = await uploadAppIcon(file.raw, this.editingId)
        this.form.icon_url = res.url
        this.$message.success(this.$t('app.iconUploadSuccess'))
      } catch (e) {
        this.$message.error(this.$t('app.iconUploadFailed'))
      } finally {
        this.uploadingIcon = false
      }
    },
    async handleSubmit() {
      try {
        await this.$refs.form.validate()
      } catch {
        return
      }

      this.submitting = true
      try {
        if (this.editingId) {
          await updateApp(this.editingId, this.form)
          this.$message.success(this.$t('common.updateSuccess'))
        } else {
          await createApp(this.form)
          this.$message.success(this.$t('common.createSuccess'))
        }
        this.dialogVisible = false
        this.loadData()
      } finally {
        this.submitting = false
      }
    },
    async handleDelete(row) {
      try {
        await this.$confirm(this.$t('app.confirmDelete'), this.$t('common.warning'), { type: 'warning' })
        await deleteApp(row.id)
        this.$message.success(this.$t('common.deleteSuccess'))
        this.loadData()
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    // 版本管理
    async showVersionDialog(app) {
      this.currentApp = app
      this.versionDialogVisible = true
      await this.loadVersions()
      await this.loadPreconditionConfig()
    },
    async loadVersions() {
      if (!this.currentApp) return
      try {
        const res = await getAppVersions(this.currentApp.id)
        this.versions = res.items || []
      } catch (e) {
        console.error(e)
      }
    },
    showAddVersionDialog(version) {
      if (version) {
        this.editingVersionId = version.id
        this.versionForm = { ...version }
      } else {
        this.editingVersionId = null
        this.versionForm = {
          platform: this.activePlatform,
          version_name: '',
          version_code: '',
          bundle_id: '',
          install_url: ''
        }
      }
      this.versionFormVisible = true
      this.$nextTick(() => {
        this.$refs.versionForm?.clearValidate()
      })
    },
    async handleVersionPackageChange(file) {
      // 只保存文件引用，不立即上传
      this.versionPackageFile = file.raw
      this.packageUploadProgress = 0
      this.versionForm.install_url = file.name // 显示文件名
    },
    uploadFileToUrl(uploadUrl, file, contentType) {
      return new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest()
        xhr.open('PUT', uploadUrl, true)
        xhr.timeout = 1800000
        // OSS V4 签名把 Content-Type 纳入计算，必须与后端预签名时使用的值
        // 完全一致。这里显式设置，避免浏览器按扩展名自行推断（例如 .apk 会
        // 被识别成 application/vnd.android.package-archive）导致签名不匹配。
        xhr.setRequestHeader('Content-Type', contentType)
        xhr.upload.onprogress = event => {
          if (event.lengthComputable) {
            this.packageUploadProgress = Math.max(1, Math.round((event.loaded / event.total) * 100))
          }
        }
        xhr.onload = () => {
          if (xhr.status >= 200 && xhr.status < 300) {
            this.packageUploadProgress = 100
            resolve()
            return
          }
          reject(new Error(`OSS直传失败: HTTP ${xhr.status}`))
        }
        xhr.onerror = () => reject(new Error('OSS直传网络失败'))
        xhr.ontimeout = () => reject(new Error('OSS直传超时'))
        // 用与请求头一致的类型包装，保证浏览器不会覆写 Content-Type
        xhr.send(file.slice(0, file.size, contentType))
      })
    },
    async uploadPackageDirectly(file) {
      // 安装包统一按二进制流上传，行为不随浏览器/系统的 MIME 映射而变化
      const contentType = 'application/octet-stream'
      const uploadInfo = await getPackageUploadUrl(file.name, contentType)
      // 以后端实际用于签名的值为准，避免两端不一致
      await this.uploadFileToUrl(uploadInfo.upload_url, file, uploadInfo.content_type || contentType)
      return uploadInfo
    },
    async handleVersionSubmit() {
      try {
        await this.$refs.versionForm.validate()
      } catch {
        return
      }

      this.submittingVersion = true
      this.uploadingVersionPackage = !!this.versionPackageFile
      let uploadedObjectKey = null
      try {
        const data = { ...this.versionForm, app_id: this.currentApp.id }
        let fallbackToBackendUpload = false

        if (this.versionPackageFile) {
          try {
            const uploadInfo = await this.uploadPackageDirectly(this.versionPackageFile)
            data.install_url = uploadInfo.file_url
            uploadedObjectKey = uploadInfo.object_key
          } catch (uploadError) {
            // 直传失败会退化成经后端中转的慢路径，这里必须让使用者可见，
            // 否则只能翻控制台才知道走了哪条链路
            console.warn('OSS直传失败，回退到后端中转上传:', uploadError)
            this.$message.warning(this.$t('app.directUploadFallback'))
            fallbackToBackendUpload = true
            this.packageUploadProgress = 0
          }
        }

        // 回退路径同样上报进度，避免出现「只有转圈、没有进度条」
        const onUploadProgress = percent => {
          this.packageUploadProgress = percent
        }

        if (this.editingVersionId) {
          await updateAppVersion(
            this.editingVersionId,
            data,
            fallbackToBackendUpload ? this.versionPackageFile : null,
            fallbackToBackendUpload ? onUploadProgress : null
          )
          this.$message.success(this.$t('common.updateSuccess'))
        } else {
          await createAppVersion(
            this.currentApp.id,
            data,
            fallbackToBackendUpload ? this.versionPackageFile : null,
            fallbackToBackendUpload ? onUploadProgress : null
          )
          this.$message.success(this.$t('common.createSuccess'))
        }
        this.versionFormVisible = false
        this.versionPackageFile = null
        this.packageUploadProgress = 0
        await this.loadVersions()
      } catch (error) {
        if (uploadedObjectKey) {
          try {
            await deleteUploadedFile(uploadedObjectKey)
          } catch (deleteError) {
            console.warn('清理直传安装包失败:', deleteError)
          }
        }
        console.error("提交版本失败:", error)
        // 错误提示由 axios 拦截器统一处理
      } finally {
        this.submittingVersion = false
        this.uploadingVersionPackage = false
      }
    },
    async deleteVersion(version) {
      try {
        await this.$confirm(this.$t('app.confirmDeleteVersion'), this.$t('common.warning'), { type: 'warning' })
        await deleteAppVersion(version.id)
        this.$message.success(this.$t('common.deleteSuccess'))
        await this.loadVersions()
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    async downloadFile(url, filename) {
      const loadingInstance = this.$loading({
        lock: true,
        text: this.$t('app.downloading'),
        spinner: 'el-icon-loading',
        background: 'rgba(0, 0, 0, 0.7)'
      })
      try {
        const resData = await request.get('/files/download', {
          params: { url, filename },
          responseType: 'blob'
        })
        // 由于 api/index.js 拦截器直接返回了 response.data
        // 这里 resData 就是 blob 本身
        const blob = new Blob([resData])
        const downloadUrl = window.URL.createObjectURL(blob)
        const link = document.createElement('a')
        link.href = downloadUrl
        link.download = filename
        document.body.appendChild(link)
        link.click()
        document.body.removeChild(link)
        window.URL.revokeObjectURL(downloadUrl)
        this.$message.success(this.$t('app.downloadComplete'))
      } catch (error) {
        const detail = error.response?.data?.detail || error.message
        const baseMessage = this.$t('app.downloadFailed')
        this.$message.error(detail ? `${baseMessage}: ${detail}` : baseMessage)
      } finally {
        loadingInstance.close()
      }
    },
    getFileName(url) {
      if (!url) return ''
      return url.split('/').pop()
    },
    // 前置条件配置相关方法
    async loadPreconditionConfig() {
      if (!this.currentApp) return
      try {
        const res = await getPreconditionConfig(this.currentApp.id)
        this.preconditionConfig = res.precondition_config || {
          android: { steps: [] },
          ios: { steps: [] }
        }
      } catch (e) {
        console.error('加载前置条件配置失败', e)
      }
    },
    addStep(platform) {
      this.preconditionConfig[platform].steps.push('')
    },
    async removeStep(platform, index) {
      try {
        await this.$confirm(this.$t('app.confirmDeleteStep'), this.$t('common.warning'), { type: 'warning' })
        this.preconditionConfig[platform].steps.splice(index, 1)
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    moveStep(platform, index, direction) {
      const steps = this.preconditionConfig[platform].steps
      if (direction === 'up' && index > 0) {
        const temp = steps[index - 1]
        this.$set(steps, index - 1, steps[index])
        this.$set(steps, index, temp)
      } else if (direction === 'down' && index < steps.length - 1) {
        const temp = steps[index + 1]
        this.$set(steps, index + 1, steps[index])
        this.$set(steps, index, temp)
      }
    },
    copyPreconditionConfig() {
      this.preconditionConfig.ios.steps = [...this.preconditionConfig.android.steps]
      this.$message.success(this.$t('app.copiedToIos'))
    },
    async savePreconditionConfig() {
      this.savingPrecondition = true
      try {
        await savePreconditionConfig(this.currentApp.id, this.preconditionConfig)
        this.$message.success(this.$t('app.configSaved'))
        this.versionDialogVisible = false
      } catch (e) {
        this.$message.error(this.$t('common.saveFailed'))
      } finally {
        this.savingPrecondition = false
      }
    },
    async clearPreconditionCache() {
      try {
        await this.$confirm(this.$t('app.confirmClearCache'), this.$t('common.warning'), { type: 'warning' })
        await clearPreconditionCache(this.currentApp.id)
        this.$message.success(this.$t('app.cacheClearedSuccess'))
      } catch (e) {
        if (e !== 'cancel') {
          this.$message.error(this.$t('common.operationFailed'))
        }
      }
    }
  }
}
</script>

<style lang="scss" scoped>
/* App Item Styles */
.app-info {
  display: flex;
  align-items: center;
  gap: 12px;
  
  .app-icon {
    width: 36px;
    height: 36px;
    border-radius: 8px;
    overflow: hidden;
    background: #f4f4f5;
    border: 1px solid #e4e7ed;
    flex-shrink: 0;
  }
  
  .app-icon-placeholder {
    width: 36px;
    height: 36px;
    border-radius: 8px;
    background: linear-gradient(135deg, #e0e9fb 0%, #f4f6f9 100%);
    color: #409EFF;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: bold;
    flex-shrink: 0;
    
    .icon-text {
      font-size: 16px;
    }
  }
  
  .app-name {
    font-weight: 600;
    color: #303133;
    font-size: 14px;
  }
}

/* Dialog & Version Styles */
.upload-container {
  display: flex;
  align-items: center;
  gap: 12px;
  
  .preview-icon {
    width: 48px;
    height: 48px;
    border-radius: 8px;
    border: 1px solid #dcdfe6;
  }
  
  .file-name-preview {
    font-size: 13px;
    color: #606266;
  }
}

.version-manager {
  .version-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 20px;
    
    h3 { margin: 0; color: #303133; font-size: 18px; }
  }
  
  .file-link {
    display: flex;
    align-items: center;
    color: #606266;
    gap: 6px;
    
    .clickable {
      cursor: pointer;
      color: #409EFF;
      &:hover { color: #66b1ff; }
    }
  }
}

/* Precondition Config Styles */
.precondition-config {
  .platform-card {
    background: #f8f9fb;
    border-radius: 8px;
    border: 1px solid #ebeef5;
    height: 360px;
    display: flex;
    flex-direction: column;
    
    .card-header {
      padding: 12px 16px;
      border-bottom: 1px solid #ebeef5;
      font-weight: 600;
      color: #303133;
      display: flex;
      align-items: center;
      gap: 6px;
    }
    
    .step-list {
      flex: 1;
      overflow-y: auto;
      padding: 12px;
      
      .step-item {
        display: flex;
        align-items: center;
        gap: 8px;
        margin-bottom: 10px;
        background: #fff;
        padding: 8px;
        border-radius: 6px;
        box-shadow: 0 1px 3px rgba(0,0,0,0.05);
        
        .step-num {
          background: #e0e9fb;
          color: #409EFF;
          width: 20px;
          height: 20px;
          border-radius: 50%;
          display: flex;
          align-items: center;
          justify-content: center;
          font-size: 12px;
          font-weight: bold;
          flex-shrink: 0;
        }
        
        .step-actions {
          display: flex;
          gap: 4px;
          .action-icon {
             cursor: pointer;
             color: #909399;
             padding: 4px;
             font-size: 14px;
             transition: all 0.2s;
             
             &:hover { color: #409EFF; }
             &.danger:hover { color: #F56C6C; }
             &.disabled { cursor: not-allowed; opacity: 0.3; }
          }
        }
      }
      
      .add-step-btn {
        width: 100%;
        border-style: dashed;
        color: #606266;
      }
    }
  }
  
  .dialog-footer-actions {
    margin-top: 20px;
    border-top: 1px solid #ebeef5;
    padding-top: 20px;
    text-align: right;
  }
  
  .file-link-row {
    display: flex;
    align-items: center;
    gap: 6px;
    
    .el-icon-document {
      color: #409EFF;
      flex-shrink: 0;
    }
    
    .file-name {
      flex: 1;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      max-width: 120px;
      font-size: 13px;
    }
    
    .el-button {
      flex-shrink: 0;
      padding: 2px 4px;
    }
  }
}
</style>
```
