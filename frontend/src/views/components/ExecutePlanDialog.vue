<template>
  <el-dialog
    :title="executionMode === 'script' ? $t('execution.scriptPlanRun') : $t('testPlan.executePlan')"
    :visible.sync="localVisible"
    width="720px"
    class="execute-dialog"
    :before-close="handleClose"
    top="2vh"
    append-to-body
  >
    <div class="execute-content" v-loading="loadingDefaults">
      <!-- 计划信息 -->
      <div class="plan-info">
        <div class="plan-label">{{ $t('testPlan.title') }}</div>
        <div class="plan-name">{{ plan?.name }}</div>
      </div>
      <el-alert
        v-if="executionMode === 'script'"
        :title="$t('execution.scriptRunHint')"
        type="info"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />

      <!-- 选择模式卡片（与单用例一致） -->
      <div class="config-section">
        <div class="section-header">
          <i class="el-icon-s-operation"></i>
          <span>{{ $t('execution.selectMode') }}</span>
        </div>
        <div class="mode-selector">
          <el-radio-group v-model="deviceMode" @change="onDeviceModeChange" size="small">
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

      <!-- 平台过滤（platform 模式）-->
      <div class="config-section" v-if="deviceMode === 'platform'">
        <div class="section-header">
          <i class="el-icon-mobile-phone"></i>
          <span>平台过滤</span>
        </div>
        <el-radio-group v-model="form.platform_filter" size="small">
          <el-radio-button :label="null">全部</el-radio-button>
          <el-radio-button label="ios"><i class="el-icon-apple"></i> iOS</el-radio-button>
          <el-radio-button label="android"><i class="el-icon-mobile-phone"></i> Android</el-radio-button>
          <el-radio-button label="web"><i class="el-icon-monitor"></i> Web</el-radio-button>
        </el-radio-group>
      </div>

      <!-- 指定设备（按 Appium 服务器分组，与单用例一致）-->
      <div class="config-section" v-if="deviceMode === 'specify'">
        <div class="section-header">
          <i class="el-icon-cpu"></i>
          <span>{{ $t('execution.selectDevice') }}</span>
        </div>
        <div class="device-selection-area" v-loading="loadingDevices">
          <el-alert
            v-if="!loadingDevices && deviceList.length === 0"
            type="warning"
            :closable="false"
            show-icon
            :title="$t('execution.noAvailableDevice')"
            style="margin-bottom: 8px"
          />
          <el-alert
            v-if="unavailablePlanDeviceIds.length > 0"
            type="info"
            :closable="false"
            show-icon
            :title="$t('execution.planDeviceExcluded', { count: unavailablePlanDeviceIds.length })"
            style="margin-bottom: 8px"
          />
          <div
            v-for="(group, serverUrl) in groupedDevices"
            :key="serverUrl"
            class="device-group-block"
          >
            <div class="group-header">
              <el-checkbox
                :indeterminate="isGroupIndeterminate(serverUrl)"
                :value="isGroupAllSelected(serverUrl)"
                @change="toggleGroupSelection(serverUrl, $event)"
              >
                <span class="server-name"><i class="el-icon-connection"></i> {{ serverUrl }}</span>
              </el-checkbox>
              <span class="device-count-badge">{{ group.length }}</span>
            </div>
            <div class="group-items">
              <el-checkbox-group v-model="form.device_ids">
                <el-checkbox
                  v-for="device in group"
                  :key="device.id"
                  :label="device.id"
                  class="device-checkbox"
                >
                  <i
                    :class="device.platform === 'android' ? 'el-icon-mobile-phone' : (device.platform === 'web' ? 'el-icon-monitor' : 'el-icon-apple')"
                    :style="{ color: device.platform === 'android' ? '#67C23A' : (device.platform === 'web' ? '#E6A23C' : '#909399') }"
                  ></i>
                  {{ device.name }}
                </el-checkbox>
              </el-checkbox-group>
            </div>
          </div>
        </div>
      </div>

      <!-- 按分组 / 按标签 -->
      <div class="config-section" v-if="['group', 'tag'].includes(deviceMode)">
        <div class="section-header">
          <i :class="deviceMode === 'group' ? 'el-icon-folder' : 'el-icon-price-tag'"></i>
          <span>{{ $t('execution.selectRange') }}</span>
        </div>
        <div class="selection-tags-area">
          <template v-if="deviceMode === 'group'">
            <el-checkbox-group v-model="form.group_ids">
              <el-checkbox
                v-for="g in groupList"
                :key="g.id"
                :label="g.id"
                border
                size="small"
              >
                <i class="el-icon-folder"></i> {{ g.name }}
              </el-checkbox>
            </el-checkbox-group>
          </template>
          <template v-if="deviceMode === 'tag'">
            <el-checkbox-group v-model="form.tag_ids">
              <el-checkbox
                v-for="t in tagList"
                :key="t.id"
                :label="t.id"
                border
                size="small"
              >
                <span class="color-dot" :style="{ background: t.color }"></span> {{ t.name }}
              </el-checkbox>
            </el-checkbox-group>
          </template>
        </div>
      </div>

      <!-- APP版本 -->
      <div class="config-section" v-if="plan && plan.app_id">
        <div class="section-header">
          <i class="el-icon-box"></i>
          <span>APP 版本</span>
        </div>
        <div class="version-row">
          <div class="version-col">
            <label><i class="el-icon-mobile-phone"></i> Android 版本</label>
            <el-select
              v-model="form.android_version_id"
              placeholder="使用计划默认版本"
              clearable
              filterable
              style="width: 100%"
              size="small"
              :loading="loadingVersions"
            >
              <el-option
                v-for="v in androidVersions"
                :key="v.id"
                :label="`${v.version_name} (${v.version_code || ''})`"
                :value="v.id"
              />
            </el-select>
            <div class="version-hint" v-if="defaultAndroidVersion">
              计划默认：{{ defaultAndroidVersion.version_name }}
            </div>
          </div>
          <div class="version-col">
            <label><i class="el-icon-apple"></i> iOS 版本</label>
            <el-select
              v-model="form.ios_version_id"
              placeholder="使用计划默认版本"
              clearable
              filterable
              style="width: 100%"
              size="small"
              :loading="loadingVersions"
            >
              <el-option
                v-for="v in iosVersions"
                :key="v.id"
                :label="`${v.version_name} (${v.version_code || ''})`"
                :value="v.id"
              />
            </el-select>
            <div class="version-hint" v-if="defaultIosVersion">
              计划默认：{{ defaultIosVersion.version_name }}
            </div>
          </div>
          <div class="version-col">
            <label><i class="el-icon-monitor"></i> Web 站点环境</label>
            <el-select
              v-model="form.web_version_id"
              placeholder="使用计划默认环境"
              clearable
              filterable
              style="width: 100%"
              size="small"
              :loading="loadingVersions"
            >
              <el-option
                v-for="v in webVersions"
                :key="v.id"
                :label="`${v.version_name} (${v.bundle_id || ''})`"
                :value="v.id"
              />
            </el-select>
            <div class="version-hint" v-if="defaultWebVersion">
              计划默认：{{ defaultWebVersion.version_name }}
            </div>
          </div>
        </div>
      </div>

      <!-- 语言选择 -->
      <div class="config-section">
        <div class="section-header">
          <i class="el-icon-s-flag"></i>
          <span>{{ $t('execution.languageConfig') }}</span>
        </div>
        <div class="language-grid">
          <div v-if="executionMode !== 'script'" class="language-col">
            <label>{{ $t('execution.appDefaultLanguage') }}</label>
            <el-radio-group v-model="form.app_default_language" size="small">
              <el-radio-button label="chinese">🇨🇳 {{ $t('execution.chinese') }}</el-radio-button>
              <el-radio-button label="english">🇺🇸 {{ $t('execution.english') }}</el-radio-button>
              <el-radio-button label="arabic">🇸🇦 {{ $t('execution.arabic') }}</el-radio-button>
            </el-radio-group>
          </div>
          <div class="language-col">
            <label>{{ executionMode === 'script' ? $t('execution.scriptLanguage') : $t('execution.testTargetLanguage') }}</label>
            <el-radio-group v-model="form.app_language" size="small">
              <el-radio-button label="chinese">🇨🇳 {{ $t('execution.chinese') }}</el-radio-button>
              <el-radio-button label="english">🇺🇸 {{ $t('execution.english') }}</el-radio-button>
              <el-radio-button label="arabic">🇸🇦 {{ $t('execution.arabic') }}</el-radio-button>
            </el-radio-group>
            <div v-if="executionMode === 'script'" class="version-hint">
              {{ $t('execution.missingScriptsWillSkip') }}
            </div>
            <div
              v-if="executionMode === 'script' && scriptLanguageDetails.length > 0"
              class="script-missing-details"
            >
              <div v-for="item in scriptLanguageDetails" :key="item.case_id" class="script-missing-item">
                <strong>#{{ item.case_id }} {{ item.case_title }}</strong>
                <span>{{ formatCaseScriptLanguages(item) }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <span slot="footer" class="dialog-footer">
      <el-button @click="handleClose">{{ $t('common.cancel') }}</el-button>
      <el-button type="primary" @click="confirmExecute" :loading="executing">
        <i class="el-icon-video-play" v-if="!executing"></i>
        {{ $t('execution.startExecution') }}
      </el-button>
    </span>
  </el-dialog>
</template>

<script>
import { executeTestPlan, executeTestPlanScript, getTestPlan, getTestPlanScriptOptions, updateTestPlan } from '@/api/testPlans'
import { getDevices, getDeviceGroups, getDeviceTags } from '@/api/devices'
import { getAppVersions } from '@/api/apps'

export default {
  name: 'ExecutePlanDialog',
  props: {
    visible: {
      type: Boolean,
      default: false
    },
    plan: {
      type: Object,
      default: () => ({})
    },
    executionMode: {
      type: String,
      default: 'ai'
    }
  },
  data() {
    return {
      localVisible: false,
      executing: false,
      loadingDefaults: false,
      loadingDevices: false,
      loadingGroups: false,
      loadingTags: false,
      loadingVersions: false,

      deviceMode: 'specify',   // 'specify' | 'platform' | 'group' | 'tag' | 'all'
      deviceList: [],           // 可用设备列表（available_only=true）
      groupList: [],
      tagList: [],
      androidVersions: [],
      iosVersions: [],
      webVersions: [],
      defaultAndroidVersion: null,
      defaultIosVersion: null,
      defaultWebVersion: null,
      planDetail: null,
      scriptOptions: { platform_languages: { android: [], ios: [], web: [] }, cases: [] },
      // 计划里离线/繁忙的设备：不渲染、不勾选、不提交，但回写计划时原样保留
      unavailablePlanDeviceIds: [],

      form: {
        app_language: null,
        app_default_language: null,
        // 设备
        device_ids: [],
        group_ids: [],
        tag_ids: [],
        platform_filter: null,
        // 版本（null = 使用计划默认值）
        android_version_id: null,
        ios_version_id: null,
        web_version_id: null,
      }
    }
  },
  computed: {
    // 按 Appium 服务器 URL 分组可用设备（与单用例弹窗一致）
    groupedDevices() {
      const groups = {}
      for (const device of this.deviceList) {
        const url = device.appium_server_url || 'localhost'
        if (!groups[url]) groups[url] = []
        groups[url].push(device)
      }
      return groups
    },
    scriptSelectedPlatforms() {
      if (this.executionMode !== 'script') return []
      if (this.deviceMode === 'platform') {
        return this.form.platform_filter ? [this.form.platform_filter] : []
      }
      let devices = this.deviceList
      if (this.deviceMode === 'specify') {
        devices = devices.filter(device => this.form.device_ids.includes(device.id))
      } else if (this.deviceMode === 'group') {
        devices = devices.filter(device => this.form.group_ids.includes(device.group_id))
      } else if (this.deviceMode === 'tag') {
        devices = devices.filter(device => (device.tags || []).some(tag => this.form.tag_ids.includes(tag.id)))
      }
      return [...new Set(devices.map(device => String(device.platform || '').toLowerCase()).filter(Boolean))]
    },
    scriptLanguageDetails() {
      if (this.executionMode !== 'script' || this.scriptSelectedPlatforms.length === 0) return []
      return this.scriptOptions.cases || []
    }
  },
  watch: {
    visible(val) {
      this.localVisible = val
      if (val) {
        this.initForm()
      }
    }
  },
  methods: {
    // ========== 分组全选辅助方法 ==========
    isGroupAllSelected(serverUrl) {
      const group = this.groupedDevices[serverUrl] || []
      if (group.length === 0) return false
      return group.every(d => this.form.device_ids.includes(d.id))
    },
    isGroupIndeterminate(serverUrl) {
      const group = this.groupedDevices[serverUrl] || []
      if (group.length === 0) return false
      const count = group.filter(d => this.form.device_ids.includes(d.id)).length
      return count > 0 && count < group.length
    },
    toggleGroupSelection(serverUrl, checked) {
      const group = this.groupedDevices[serverUrl] || []
      const groupIds = group.map(d => d.id)
      if (checked) {
        const newIds = [...this.form.device_ids]
        groupIds.forEach(id => { if (!newIds.includes(id)) newIds.push(id) })
        this.form.device_ids = newIds
      } else {
        this.form.device_ids = this.form.device_ids.filter(id => !groupIds.includes(id))
      }
    },

    // ========== 初始化 ==========
    async initForm() {
      if (!this.plan || !this.plan.id) return
      this.loadingDefaults = true
      try {
        const detail = await getTestPlan(this.plan.id)

        this.form.app_language = detail.app_language || null
        this.form.app_default_language = detail.app_default_language || null
        this.form.android_version_id = null
        this.form.ios_version_id = null
        this.form.web_version_id = null
        this.form.device_ids = []
        this.unavailablePlanDeviceIds = []
        this.form.group_ids = []
        this.form.tag_ids = []
        this.form.platform_filter = null
        this.deviceMode = 'specify'
        this.planDetail = detail

        // 并行加载设备列表（仅可用设备）+ 分组 + 标签 + 版本
        const tasks = [
          this.loadDevices(),
          this.loadDeviceGroups(),
          this.loadDeviceTags(),
        ]
        if (this.executionMode === 'script') {
          tasks.push(this.loadScriptOptions())
        }
        if (detail.app_id) {
          tasks.push(this.loadVersions(detail))
        }
        await Promise.all(tasks)
        this.applyPlanDevicePreselection(detail.device_ids || [])
        if (this.executionMode === 'script') {
          this.form.app_language = 'english'
          this.form.app_default_language = null
        } else if (!this.form.app_language) {
          this.form.app_language = 'english'
        }
      } finally {
        this.loadingDefaults = false
      }
    },

    async loadDevices() {
      this.loadingDevices = true
      try {
        // available_only=true：只拉在线且非忙碌的设备，与单用例弹窗保持一致
        const res = await getDevices({ limit: 200, available_only: true })
        this.deviceList = res.items || (Array.isArray(res) ? res : [])
      } catch (e) {
        console.warn('加载设备列表失败', e)
      } finally {
        this.loadingDevices = false
      }
    },

    async loadDeviceGroups() {
      if (this.groupList.length > 0) return
      this.loadingGroups = true
      try {
        const res = await getDeviceGroups({ limit: 100 })
        this.groupList = res.items || (Array.isArray(res) ? res : [])
      } catch (e) {
        console.warn('加载设备分组失败', e)
      } finally {
        this.loadingGroups = false
      }
    },

    async loadDeviceTags() {
      if (this.tagList.length > 0) return
      this.loadingTags = true
      try {
        const res = await getDeviceTags({ limit: 100 })
        this.tagList = res.items || (Array.isArray(res) ? res : [])
      } catch (e) {
        console.warn('加载设备标签失败', e)
      } finally {
        this.loadingTags = false
      }
    },

    async loadVersions(detail) {
      const planDetail = detail || this.planDetail || this.plan
      if (!planDetail?.app_id) return
      this.loadingVersions = true
      try {
        const res = await getAppVersions(planDetail.app_id)
        const versions = res.items || []
        this.androidVersions = versions.filter(v => v.platform === 'android')
        this.iosVersions = versions.filter(v => v.platform === 'ios')
        this.webVersions = versions.filter(v => v.platform === 'web')
        this.defaultAndroidVersion = this.androidVersions.find(v => v.id === planDetail.android_version_id) || null
        this.defaultIosVersion = this.iosVersions.find(v => v.id === planDetail.ios_version_id) || null
        this.defaultWebVersion = this.webVersions.find(v => v.id === planDetail.web_version_id) || null
      } catch (e) {
        console.warn('加载版本列表失败', e)
      } finally {
        this.loadingVersions = false
      }
    },

    async loadScriptOptions() {
      this.scriptOptions = await getTestPlanScriptOptions(this.plan.id)
    },

    // 只预勾选界面上真实可见的设备。deviceList 走 available_only=true，
    // 计划里离线/繁忙的设备渲染不出 checkbox，若仍留在 form.device_ids 里
    // 用户就无法取消，会被当成"已勾选"提交给后端。
    applyPlanDevicePreselection(planDeviceIds) {
      const availableIds = new Set(this.deviceList.map(device => device.id))
      this.form.device_ids = planDeviceIds.filter(id => availableIds.has(id))
      this.unavailablePlanDeviceIds = planDeviceIds.filter(id => !availableIds.has(id))
    },

    onDeviceModeChange() {
      this.form.device_ids = []
      this.form.group_ids = []
      this.form.tag_ids = []
      this.form.platform_filter = null
    },

    formatCaseScriptLanguages(item) {
      const labels = { android: 'Android', ios: 'iOS' }
      const languages = {
        chinese: this.$t('execution.chinese'),
        english: this.$t('execution.english'),
        arabic: this.$t('execution.arabic')
      }
      return this.scriptSelectedPlatforms.map(platform => {
        const available = item.platform_languages?.[platform] || []
        const value = available.length > 0
          ? available.map(language => languages[language] || language).join('/')
          : this.$t('execution.noGeneratedScript')
        return `${labels[platform] || platform}: ${value}`
      }).join('；')
    },

    handleClose() {
      this.localVisible = false
      this.$emit('update:visible', false)
      this.$emit('close')
    },

    async confirmExecute() {
      if (!this.plan || !this.plan.id) return

      // 校验设备选择
      const hasDeviceSelection =
        this.deviceMode === 'all' ||
        (this.deviceMode === 'platform' && !!this.form.platform_filter) ||
        (this.deviceMode === 'specify' && this.form.device_ids.length > 0) ||
        (this.deviceMode === 'group' && this.form.group_ids.length > 0) ||
        (this.deviceMode === 'tag' && this.form.tag_ids.length > 0)

      if (!hasDeviceSelection) {
        const tips = {
          specify: '请至少选择一台设备',
          platform: '请选择平台（iOS 或 Android）',
          group: '请至少选择一个设备分组',
          tag: '请至少选择一个设备标签',
          all: ''
        }
        this.$message.warning(tips[this.deviceMode] || '请选择执行设备')
        return
      }
      if (this.executionMode === 'script' && !this.form.app_language) return

      this.executing = true
      try {
        // 1. 将当前弹窗选择覆盖保存回计划（版本、指定设备模式下的设备列表）
        // 语言是运行时参数，不存储在计划模型里，不保存
        // 版本留空表示"使用计划默认版本"。不能提交 null：后端 update 用
        // exclude_unset=True，显式传的 null 属于"已设置"，会把计划默认版本清空。
        const savePayload = {}
        if (this.form.android_version_id) {
          savePayload.android_version_id = this.form.android_version_id
        }
        if (this.form.ios_version_id) {
          savePayload.ios_version_id = this.form.ios_version_id
        }
        if (this.form.web_version_id) {
          savePayload.web_version_id = this.form.web_version_id
        }
        // 仅指定设备模式时保存设备列表（其他模式是动态条件，不适合持久化到计划）
        // 合并回离线/繁忙设备：它们没渲染出来，用户无从取消，保存时不能当成"已取消"删掉
        if (this.deviceMode === 'specify') {
          savePayload.device_ids = [
            ...new Set([...this.form.device_ids, ...this.unavailablePlanDeviceIds])
          ]
        }
        if (Object.keys(savePayload).length > 0) {
          await updateTestPlan(this.plan.id, savePayload)
        }

        // 2. 执行计划
        const payload = {
          trigger_type: 'manual',
          app_language: this.form.app_language,
          app_default_language: this.form.app_default_language,
          // 设备相关
          device_ids: this.deviceMode === 'specify' ? this.form.device_ids : [],
          group_ids: this.deviceMode === 'group' ? this.form.group_ids : [],
          tag_ids: this.deviceMode === 'tag' ? this.form.tag_ids : [],
          select_all: this.deviceMode === 'all' || this.deviceMode === 'platform',
          platform_filter: this.deviceMode === 'platform' ? this.form.platform_filter : null,
          // 版本：null 由后端回退到计划默认
          android_version_id: this.form.android_version_id || null,
          ios_version_id: this.form.ios_version_id || null,
          web_version_id: this.form.web_version_id || null,
        }

        const res = this.executionMode === 'script'
          ? await executeTestPlanScript(this.plan.id, payload)
          : await executeTestPlan(this.plan.id, payload)
        this.$message.success(this.$t('testPlan.executeStarted'))
        this.handleClose()
        this.$emit('success', res)
      } catch (e) {
        const detail = e.response?.data?.detail
        if (detail && typeof detail === 'object') {
          const lines = (detail.missing_scripts || []).map(
            item => `#${item.case_id} ${item.case_title}: ${item.platforms.join(', ')}`
          )
          this.$alert(
            [detail.message, ...lines].join('\n'),
            this.$t('execution.scriptValidationFailed'),
            { type: 'error', customClass: 'script-validation-dialog' }
          )
        } else {
          this.$message.error(detail || this.$t('testPlan.executeFailed'))
        }
      } finally {
        this.executing = false
      }
    }
  }
}
</script>

<style lang="scss" scoped>
.execute-content {
  padding: 0 4px;
  max-height: 72vh;
  overflow-y: auto;
}

.script-missing-details {
  margin-top: 8px;
  padding: 8px 10px;
  color: #606266;
  background: #fdf6ec;
  border: 1px solid #faecd8;
  border-radius: 4px;
}

.script-missing-item {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 3px 0;
  font-size: 12px;
}

.script-missing-item span {
  color: #e6a23c;
  text-align: right;
}

.plan-info {
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  border-radius: 8px;
  padding: 16px 20px;
  margin-bottom: 16px;

  .plan-label {
    color: rgba(255, 255, 255, 0.8);
    font-size: 12px;
    margin-bottom: 6px;
  }

  .plan-name {
    color: #fff;
    font-size: 18px;
    font-weight: 600;
  }
}

/* ---- 与单用例弹窗保持相同 config-section 样式 ---- */
.config-section {
  background: #fff;
  border: 1px solid #EBEEF5;
  border-radius: 8px;
  padding: 14px 16px;
  margin-bottom: 12px;

  .section-header {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 13px;
    font-weight: 600;
    color: #303133;
    margin-bottom: 12px;

    i {
      color: #409EFF;
      font-size: 15px;
    }
  }
}

.mode-selector {
  .el-radio-group {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
}

/* ---- 设备分组展示 ---- */
.device-selection-area {
  min-height: 40px;

  .device-group-block {
    border: 1px solid #EBEEF5;
    border-radius: 6px;
    margin-bottom: 8px;
    overflow: hidden;

    .group-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 8px 12px;
      background: #f5f7fa;
      border-bottom: 1px solid #EBEEF5;

      .server-name {
        font-size: 12px;
        color: #606266;

        i {
          margin-right: 4px;
          color: #909399;
        }
      }

      .device-count-badge {
        background: #409EFF;
        color: #fff;
        border-radius: 10px;
        padding: 1px 8px;
        font-size: 11px;
      }
    }

    .group-items {
      padding: 10px 12px;

      .device-checkbox {
        display: block;
        margin-bottom: 6px;
        margin-right: 0;

        &:last-child {
          margin-bottom: 0;
        }
      }
    }
  }
}

/* ---- 分组/标签 checkbox 区域 ---- */
.selection-tags-area {
  .el-checkbox-group {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
}

.color-dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  margin-right: 4px;
}

/* ---- APP版本 ---- */
.version-row {
  display: flex;
  gap: 16px;

  .version-col {
    flex: 1;

    label {
      display: block;
      font-size: 12px;
      color: #606266;
      margin-bottom: 6px;

      i {
        margin-right: 4px;
      }
    }

    .version-hint {
      font-size: 11px;
      color: #909399;
      margin-top: 4px;
    }
  }
}

/* ---- 语言 ---- */
.language-grid {
  display: flex;
  gap: 24px;

  .language-col {
    flex: 1;

    label {
      display: block;
      font-size: 12px;
      color: #606266;
      margin-bottom: 8px;
    }
  }
}

.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
}
</style>
