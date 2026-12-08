<template>
  <el-dialog 
    :title="editingId ? $t('testPlan.editPlan') : $t('testPlan.addPlan')" 
    :visible.sync="localVisible" 
    width="800px" 
    top="5vh"
    :before-close="handleClose"
  >
    <el-form :model="form" :rules="rules" ref="form" label-width="140px">
      <el-tabs v-model="activeTab">
        <!-- 基本信息 Tab -->
        <el-tab-pane :label="$t('testPlan.basicInfo')" name="basic">
          <el-form-item :label="$t('testPlan.planName')" prop="name">
            <el-input v-model="form.name" :placeholder="$t('testPlan.pleaseInputPlanName')" />
          </el-form-item>
          <el-form-item :label="$t('testPlan.linkedApp')" prop="app_id">
            <el-select v-model="form.app_id" :placeholder="$t('testPlan.pleaseSelectApp')" style="width: 100%" @change="handleAppChange">
              <el-option v-for="app in apps" :key="app.id" :label="app.name" :value="app.id" />
            </el-select>
          </el-form-item>
          <el-row :gutter="20">
            <el-col :span="8">
              <el-form-item :label="$t('execution.androidVersion')">
                <el-select v-model="form.android_version_id" :placeholder="$t('testPlan.selectVersion')" clearable style="width: 100%">
                  <el-option v-for="v in androidVersions" :key="v.id" :label="`${v.version_name} (${v.bundle_id})`" :value="v.id" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item :label="$t('execution.iosVersion')">
                <el-select v-model="form.ios_version_id" :placeholder="$t('testPlan.selectVersion')" clearable style="width: 100%">
                  <el-option v-for="v in iosVersions" :key="v.id" :label="`${v.version_name} (${v.bundle_id})`" :value="v.id" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item :label="$t('execution.webVersion')">
                <el-select v-model="form.web_version_id" :placeholder="$t('testPlan.selectVersion')" clearable style="width: 100%">
                  <el-option v-for="v in webVersions" :key="v.id" :label="`${v.version_name} (${v.bundle_id})`" :value="v.id" />
                </el-select>
              </el-form-item>
            </el-col>
          </el-row>
          <el-form-item :label="$t('common.description')">
            <el-input v-model="form.description" type="textarea" :rows="2" />
          </el-form-item>
          <el-row :gutter="20">
            <el-col :span="12">
              <el-form-item :label="$t('testPlan.timeout')">
                <el-input-number v-model="form.timeout_minutes" :min="600" style="width: 100%" /> {{ $t('testPlan.minutes') }}
              </el-form-item>
            </el-col>
          </el-row>
          
          <!-- 定时执行配置 -->
          <el-form-item :label="$t('testPlan.scheduleEnabled')" style="margin-bottom: 0;">
            <el-switch v-model="form.schedule_enabled" />
            <span style="margin-left: 10px; color: #606266;">{{ form.schedule_enabled ? $t('common.enable') : $t('common.disable') }}</span>
          </el-form-item>
          
          <div v-if="form.schedule_enabled" style="background: #f5f7fa; padding: 15px; border-radius: 4px; margin-bottom: 20px; border: 1px solid #ebeef5;">
            <el-form-item :label="$t('testPlan.scheduleFrequency')" label-width="80px" style="margin-bottom: 15px;">
              <el-radio-group v-model="scheduleType" @change="updateScheduleCron">
                <el-radio-button label="daily">{{ $t('testPlan.scheduleDaily') }}</el-radio-button>
                <el-radio-button label="weekly">{{ $t('testPlan.scheduleWeekly') }}</el-radio-button>
                <el-radio-button label="monthly">{{ $t('testPlan.scheduleMonthly') }}</el-radio-button>
                <el-radio-button label="custom">{{ $t('testPlan.scheduleCustom') }}</el-radio-button>
              </el-radio-group>
            </el-form-item>
            
            <el-form-item :label="$t('testPlan.scheduleTime')" label-width="80px" style="margin-bottom: 0;" v-if="scheduleType !== 'custom'">
              <el-row :gutter="10" style="width: 400px;">
                <el-col :span="10" v-if="scheduleType === 'weekly'">
                  <el-select v-model="scheduleWeekday" :placeholder="$t('testPlan.selectWeekday')" @change="updateScheduleCron" style="width: 100%">
                    <el-option :label="$t('testPlan.weekday.mon')" :value="1" />
                    <el-option :label="$t('testPlan.weekday.tue')" :value="2" />
                    <el-option :label="$t('testPlan.weekday.wed')" :value="3" />
                    <el-option :label="$t('testPlan.weekday.thu')" :value="4" />
                    <el-option :label="$t('testPlan.weekday.fri')" :value="5" />
                    <el-option :label="$t('testPlan.weekday.sat')" :value="6" />
                    <el-option :label="$t('testPlan.weekday.sun')" :value="0" />
                  </el-select>
                </el-col>
                
                <el-col :span="10" v-if="scheduleType === 'monthly'">
                  <el-input-number v-model="scheduleDay" :min="1" :max="28" :placeholder="$t('testPlan.day')" @change="updateScheduleCron" style="width: 100%" />
                  <span style="margin-left: 5px; color: #606266; font-size: 13px;">{{ $t('common.day') }}</span>
                </el-col>
                
                <el-col :span="12">
                   <el-time-picker v-model="scheduleTime" :placeholder="$t('testPlan.selectTime')" format="HH:mm" value-format="HH:mm" @change="updateScheduleCron" style="width: 100%" />
                </el-col>
              </el-row>
            </el-form-item>
            
            <el-form-item :label="$t('testPlan.cronExpression')" label-width="90px" style="margin-bottom: 0;" v-if="scheduleType === 'custom'">
               <el-input v-model="form.schedule_cron" :placeholder="$t('testPlan.cronPlaceholder')" style="width: 300px;">
                  <template slot="append">
                    <el-tooltip :content="$t('testPlan.cronHelp')" placement="top">
                      <i class="el-icon-question"></i>
                    </el-tooltip>
                  </template>
               </el-input>
            </el-form-item>
            
            <div v-if="form.schedule_cron && scheduleType !== 'custom'" style="margin-top: 10px; margin-left: 80px; color: #909399; font-size: 12px">
              {{ $t('testPlan.cronGenerated') }}: <code style="background: #e4e7ed; padding: 2px 4px; border-radius: 2px;">{{ form.schedule_cron }}</code>
            </div>
          </div>
        </el-tab-pane>
        
        <!-- 用例筛选 Tab -->
        <el-tab-pane :label="$t('testPlan.caseFilter')" name="cases">
          <el-divider>{{ $t('testPlan.selectSuites') }}</el-divider>

          <el-form-item :label="$t('testPlan.selectSuite')">
            <div>
              <el-button type="primary" size="small" icon="el-icon-plus" @click="openSuiteSelector">
                {{ $t('testPlan.chooseSuite') }}
              </el-button>
              <span style="margin-left: 10px; color: #606266" v-if="form.suite_ids.length > 0">
                {{ $t('testPlan.selectedSuites', { count: form.suite_ids.length }) }}
              </span>
            </div>
            
            <!-- 已选列表预览（可选） -->
            <div v-if="form.suite_ids.length > 0" style="margin-top: 10px; max-height: 100px; overflow-y: auto; border: 1px solid #EBEEF5; padding: 5px; border-radius: 4px;">
              <el-tag 
                v-for="(id, index) in form.suite_ids.slice(0, 20)" 
                :key="id" 
                size="mini" 
                closable 
                style="margin-right: 5px; margin-bottom: 5px;"
                @close="confirmRemoveSuiteTag(index)"
              >
                {{ formatSuiteLabel(id) }}
              </el-tag>
              <el-tag v-if="form.suite_ids.length > 20" type="info" size="mini">...</el-tag>
            </div>
          </el-form-item>
          
          <!-- 测试套选择弹窗 -->
          <el-dialog 
            :title="$t('testPlan.chooseSuite')" 
            :visible.sync="suiteSelector.visible" 
            width="800px" 
            append-to-body
            :close-on-click-modal="false"
          >
            <div class="filter-bar" style="margin-bottom: 15px;">
              <el-input 
                v-model="suiteSelector.query.keyword" 
                :placeholder="$t('testSuite.searchPlaceholder')" 
                size="small" 
                style="width: 200px; margin-right: 10px;" 
                clearable
                @keyup.enter.native="loadSuiteSelectorData"
              />
              <el-select 
                v-model="suiteSelector.query.type" 
                :placeholder="$t('testSuite.suiteType')" 
                size="small" 
                style="width: 150px; margin-right: 10px;" 
                clearable
                @change="loadSuiteSelectorData"
              >
                <el-option :label="$t('testSuite.typeRegression')" value="regression" />
                <el-option :label="$t('testSuite.typeSmoke')" value="smoke" />
                <el-option :label="$t('testSuite.typeSpecial')" value="special" />
              </el-select>
              <el-button type="primary" size="small" @click="loadSuiteSelectorData" :loading="suiteSelector.loading">{{ $t('common.search') }}</el-button>
            </div>
            
            <el-table
              ref="suiteTable"
              :data="suiteSelector.list"
              v-loading="suiteSelector.loading"
              height="400"
              row-key="id"
              @selection-change="handleSuiteSelectionChange"
              border
              stripe
            >
              <el-table-column type="selection" width="55" reserve-selection align="center" />
              <el-table-column prop="id" :label="$t('common.id')" width="80" align="center" />
              <el-table-column prop="name" :label="$t('testSuite.suiteName')" show-overflow-tooltip />
              <el-table-column :label="$t('testSuite.suiteType')" width="120" align="center">
                <template slot-scope="scope">
                  <el-tag size="mini" type="info">{{ suiteTypeMap[scope.row.type] || scope.row.type }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="case_count" :label="$t('testSuite.caseCount')" width="100" align="center" />
            </el-table>
            
            <div style="margin-top: 15px; display: flex; justify-content: space-between; align-items: center;">
              <span style="color: #606266">
                {{ $t('testPlan.currentSelected', { count: suiteSelector.selectedIds.length }) }}
              </span>
              <el-pagination
                background
                layout="total, sizes, prev, pager, next"
                :total="suiteSelector.total"
                :page-size="suiteSelector.pageSize"
                :page-sizes="[10, 20, 50, 100]"
                :current-page.sync="suiteSelector.page"
                @current-change="handleSuiteSelectorPageChange"
                @size-change="handleSuiteSelectorSizeChange"
              />
            </div>
            
            <span slot="footer">
              <el-button @click="suiteSelector.visible = false">{{ $t('common.cancel') }}</el-button>
              <el-button type="primary" @click="confirmSuiteSelection">{{ $t('common.confirm') }}</el-button>
            </span>
          </el-dialog>
        </el-tab-pane>
        
        <!-- 设备选择 Tab -->
        <el-tab-pane :label="$t('testPlan.deviceSelect')" name="devices">
          <el-form-item :label="$t('execution.selectMode')">
            <div class="mode-selector">
              <el-radio-group v-model="form.device_select_mode" @change="handleDeviceSelectModeChange">
                <el-radio-button label="specify">{{ $t('execution.specifyDevice') }}</el-radio-button>
                <el-radio-button label="platform">{{ $t('execution.byPlatform') }}</el-radio-button>
                <el-radio-button label="group">{{ $t('execution.byGroup') }}</el-radio-button>
                <el-radio-button label="tag">{{ $t('execution.byTag') }}</el-radio-button>
                <el-radio-button label="all">{{ $t('execution.allDevices') }}</el-radio-button>
              </el-radio-group>
            </div>
          </el-form-item>

          <!-- 按平台选择 -->
          <el-form-item :label="$t('execution.platformFilter')" v-if="form.device_select_mode === 'platform' || form.device_select_mode === 'all'">
            <el-radio-group v-model="form.platform_filter">
              <el-radio :label="null">{{ $t('common.all') }}</el-radio>
              <el-radio label="ios">{{ $t('device.ios') }}</el-radio>
              <el-radio label="android">{{ $t('device.android') }}</el-radio>
              <el-radio label="web">{{ $t('device.web') }}</el-radio>
            </el-radio-group>
          </el-form-item>

          <!-- 指定设备（按Appium服务器分组） -->
          <el-form-item :label="$t('execution.selectDevice')" v-if="form.device_select_mode === 'specify'">
            <el-alert v-if="devices.length === 0" type="warning" :closable="false" style="margin-bottom: 8px">
              {{ $t('execution.noAvailableDevice') }}
            </el-alert>
            <div v-for="(group, serverUrl) in groupedDevices" :key="serverUrl" class="device-group">
              <div class="device-group-header">
                <el-checkbox
                  :indeterminate="isGroupIndeterminate(serverUrl)"
                  :value="isGroupAllSelected(serverUrl)"
                  @change="toggleGroupSelection(serverUrl, $event)"
                >
                  <strong>{{ getServerDisplayName(serverUrl) }}</strong>
                  <span class="device-count">({{ $t('device.deviceCount', { count: group.length }) }})</span>
                </el-checkbox>
              </div>
              <div class="device-group-items">
                <el-checkbox-group v-model="form.device_ids">
                  <el-checkbox
                    v-for="device in group"
                    :key="device.id"
                    :label="device.id"
                  >
                    {{ device.name }} ({{ device.platform === 'ios' ? $t('device.ios') : (device.platform === 'web' ? $t('device.web') : $t('device.android')) }})
                  </el-checkbox>
                </el-checkbox-group>
              </div>
            </div>
          </el-form-item>

          <!-- 按分组选择 -->
          <el-form-item :label="$t('device.selectGroup')" v-if="form.device_select_mode === 'group'">
            <el-alert v-if="deviceGroups.length === 0" type="warning" :closable="false" style="margin-bottom: 8px">
              {{ $t('device.noGroupData') }}
            </el-alert>
            <el-checkbox-group v-model="form.group_ids">
              <el-checkbox v-for="group in deviceGroups" :key="group.id" :label="group.id">
                {{ group.name }}
              </el-checkbox>
            </el-checkbox-group>
          </el-form-item>

          <!-- 按标签选择 -->
          <el-form-item :label="$t('device.selectTags')" v-if="form.device_select_mode === 'tag'">
            <el-alert v-if="deviceTags.length === 0" type="warning" :closable="false" style="margin-bottom: 8px">
              {{ $t('device.noTagData') }}
            </el-alert>
            <el-checkbox-group v-model="form.tag_ids">
              <el-checkbox v-for="tag in deviceTags" :key="tag.id" :label="tag.id">
                <el-tag size="mini" :style="{ backgroundColor: tag.color, borderColor: tag.color, color: '#fff' }">{{ tag.name }}</el-tag>
              </el-checkbox>
            </el-checkbox-group>
          </el-form-item>

          <!-- 全部设备提示 -->
          <el-form-item v-if="form.device_select_mode === 'all'">
            <el-alert type="info" :closable="false">
              {{ $t('execution.selectAllHint') }}
            </el-alert>
          </el-form-item>

          <!-- 已选设备摘要 -->
          <el-alert 
            v-if="deviceSelectionSummary" 
            :title="deviceSelectionSummary" 
            type="success" 
            :closable="false" 
          />
        </el-tab-pane>
      </el-tabs>
    </el-form>
    <span slot="footer">
      <el-button @click="handleClose">{{ $t('common.cancel') }}</el-button>
      <el-button type="primary" @click="handleSubmit" :loading="submitting">{{ $t('common.confirm') }}</el-button>
    </span>
  </el-dialog>
</template>

<script>
import { getTestPlan, createTestPlan, updateTestPlan } from '@/api/testPlans'
import { getAppVersions } from '@/api/apps'
import { getTestSuites } from '@/api/testSuites'
import { getDevices } from '@/api/devices'

export default {
  name: 'TestPlanForm',
  props: {
    visible: {
      type: Boolean,
      default: false
    },
    editingId: {
      type: Number,
      default: null
    },
    copyingId: {
      type: Number,
      default: null
    },
    apps: {
      type: Array,
      default: () => []
    },
    deviceGroups: {
      type: Array,
      default: () => []
    },
    deviceTags: {
      type: Array,
      default: () => []
    },
    appiumServers: {
      type: Array,
      default: () => []
    }
  },
  data() {
    return {
      localVisible: false,
      submitting: false,
      activeTab: 'basic',
      form: {
        name: '',
        app_id: null,
        android_version_id: null,
        ios_version_id: null,
        web_version_id: null,
        description: '',
        timeout_minutes: 1440,
        schedule_cron: '',
        schedule_enabled: false,
        feishu_webhook: '',
        device_ids: [],
        device_select_mode: 'specify',
        group_ids: [],
        tag_ids: [],
        appium_server_id: null,
        platform_filter: null,
        suite_ids: []
      },
      // 辅助数据
      appVersions: [],
      devices: [],
      filteredDevices: [],
      suiteNameMap: {},
      
      // 定时配置辅助
      scheduleType: null,
      scheduleWeekday: 1,
      scheduleDay: 1,
      scheduleTime: '09:00',
      
      // 测试套选择器
      suiteSelector: {
        visible: false,
        loading: false,
        list: [],
        total: 0,
        page: 1,
        pageSize: 10,
        query: {
          keyword: '',
          type: null
        },
        selectedIds: []
      },
      
      rules: {
        name: [{ required: true, message: this.$t('testPlan.pleaseInputPlanName'), trigger: 'blur' }],
        app_id: [{ required: true, message: this.$t('testPlan.pleaseSelectApp'), trigger: 'change' }]
      }
    }
  },
  computed: {
    suiteTypeMap() {
      return {
        regression: this.$t('testSuite.typeRegression'),
        smoke: this.$t('testSuite.typeSmoke'),
        special: this.$t('testSuite.typeSpecial')
      }
    },
    androidVersions() {
      return this.appVersions.filter(v => v.platform === 'android')
    },
    iosVersions() {
      return this.appVersions.filter(v => v.platform === 'ios')
    },
    webVersions() {
      return this.appVersions.filter(v => v.platform === 'web')
    },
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
    deviceSelectionSummary() {
      const mode = this.form.device_select_mode
      if (mode === 'specify' && this.form.device_ids.length > 0) {
        return this.$t('testPlan.selectedDevices', { count: this.form.device_ids.length })
      } else if (mode === 'group' && this.form.group_ids.length > 0) {
        return this.$t('testPlan.selectedGroups', { count: this.form.group_ids.length })
      } else if (mode === 'tag' && this.form.tag_ids.length > 0) {
        return this.$t('testPlan.selectedTags', { count: this.form.tag_ids.length })
      } else if (mode === 'platform') {
        const platform = this.form.platform_filter
        const pLabel = platform === 'ios' ? this.$t('device.ios') : (platform === 'web' ? this.$t('device.web') : this.$t('device.android'))
        return platform
          ? this.$t('testPlan.platformSelection', { platform: pLabel })
          : this.$t('testPlan.platformSelectionEmpty')
      } else if (mode === 'all') {
        const platform = this.form.platform_filter
        const pLabel = platform === 'ios' ? this.$t('device.ios') : (platform === 'web' ? this.$t('device.web') : this.$t('device.android'))
        return platform
          ? this.$t('testPlan.allPlatformDevices', { platform: pLabel })
          : this.$t('execution.allDevices')
      }
      return ''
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
  mounted() {
    this.loadDevices()
  },
  methods: {
    handleClose() {
      this.localVisible = false
      this.$emit('update:visible', false)
      this.$emit('close')
    },
    async initForm() {
      this.activeTab = 'basic'
      // Reset form logic
      const targetId = this.editingId || this.copyingId
      if (targetId) {
        try {
          const detail = await getTestPlan(targetId)
          this.form = {
            name: this.copyingId ? detail.name + ' - Copy' : detail.name,
            app_id: detail.app_id,
            android_version_id: null,
            ios_version_id: null,
            web_version_id: null,
            description: detail.description || '',
            timeout_minutes: detail.timeout_minutes,
            schedule_cron: detail.schedule_cron || '',
            device_ids: detail.device_ids || [],
            device_select_mode: 'specify',
            group_ids: [],
            tag_ids: [],
            platform_filter: null,
            suite_ids: detail.suite_ids || []
          }

          this.parseScheduleCron(detail.schedule_cron)

          if (detail.app_id) {
            await this.handleAppChange(detail.app_id, { preserveSuites: true })
            this.form.android_version_id = detail.android_version_id
            this.form.ios_version_id = detail.ios_version_id
            this.form.web_version_id = detail.web_version_id || null
          }

          await this.ensureSuiteNames(this.form.suite_ids)
        } catch (e) {
          console.error(e)
          this.$message.error(this.$t('testPlan.loadDetailFailed'))
        }
      } else {
        this.form = {
          name: '',
          app_id: null,
          android_version_id: null,
          ios_version_id: null,
          web_version_id: null,
          description: '',
          timeout_minutes: 1440,
          schedule_cron: '',
          schedule_enabled: false,
          device_ids: [],
          device_select_mode: 'specify',
          group_ids: [],
          tag_ids: [],
          platform_filter: null,
          suite_ids: []
        }
        this.scheduleType = null
        this.scheduleWeekday = 1
        this.scheduleDay = 1
        this.scheduleTime = '09:00'
        this.appVersions = []
      }
      
      this.$nextTick(() => {
        this.$refs.form?.clearValidate()
      })
    },
    async loadDevices() {
      try {
        const res = await getDevices({ limit: 100, available_only: true })
        this.devices = res.items || []
      } catch (e) {
        console.error('加载设备失败', e)
      }
    },
    async handleAppChange(appId, options = {}) {
      this.form.android_version_id = null
      this.form.ios_version_id = null
      this.form.web_version_id = null
      this.appVersions = []
      if (!options.preserveSuites) {
        this.form.suite_ids = []
      }

      if (!appId) {
        return
      }
      
      try {
        const res = await getAppVersions(appId)
        this.appVersions = res.items || []
      } catch (e) {
        console.error(e)
      }
      
    },
    // Scheduling Logic
    updateScheduleCron() {
      if (!this.scheduleType) {
        this.form.schedule_cron = ''
        return
      }
      if (this.scheduleType === 'custom') return
      
      const time = this.scheduleTime || '09:00'
      const [hour, minute] = time.split(':').map(Number)
      
      switch (this.scheduleType) {
        case 'daily':
          this.form.schedule_cron = `${minute} ${hour} * * *`
          break
        case 'weekly':
          this.form.schedule_cron = `${minute} ${hour} * * ${this.scheduleWeekday}`
          break
        case 'monthly':
          this.form.schedule_cron = `${minute} ${hour} ${this.scheduleDay} * *`
          break
      }
    },
    parseScheduleCron(cron) {
      if (!cron) {
        this.scheduleType = null
        return
      }
      const parts = cron.trim().split(/\s+/)
      if (parts.length !== 5) {
        this.scheduleType = 'custom'
        return
      }
      const [minute, hour, day, month, weekday] = parts
      this.scheduleTime = `${hour.padStart(2, '0')}:${minute.padStart(2, '0')}`
      
      if (day === '*' && month === '*' && weekday === '*') {
        this.scheduleType = 'daily'
      } else if (day === '*' && month === '*' && weekday !== '*') {
        this.scheduleType = 'weekly'
        this.scheduleWeekday = parseInt(weekday)
      } else if (day !== '*' && month === '*' && weekday === '*') {
        this.scheduleType = 'monthly'
        this.scheduleDay = parseInt(day)
      } else {
        this.scheduleType = 'custom'
      }
    },
    // Device Selection Logic
    isGroupAllSelected(serverUrl) {
      const group = this.groupedDevices[serverUrl] || []
      if (group.length === 0) return false
      return group.every(device => this.form.device_ids.includes(device.id))
    },
    isGroupIndeterminate(serverUrl) {
      const group = this.groupedDevices[serverUrl] || []
      if (group.length === 0) return false
      const selectedCount = group.filter(device => this.form.device_ids.includes(device.id)).length
      return selectedCount > 0 && selectedCount < group.length
    },
    toggleGroupSelection(serverUrl, checked) {
      const group = this.groupedDevices[serverUrl] || []
      const groupIds = group.map(d => d.id)
      if (checked) {
        const newIds = [...this.form.device_ids]
        groupIds.forEach(id => {
          if (!newIds.includes(id)) newIds.push(id)
        })
        this.form.device_ids = newIds
      } else {
        this.form.device_ids = this.form.device_ids.filter(id => !groupIds.includes(id))
      }
    },
    getServerDisplayName(serverUrl) {
      const server = this.appiumServers.find(s => s.url === serverUrl || s.url === serverUrl + '/' || s.url + '/' === serverUrl)
      if (server) return `${server.name} (${serverUrl})`
      if (serverUrl === 'localhost' || serverUrl.includes('localhost')) {
        return `${this.$t('common.local')} (${serverUrl})`
      }
      return serverUrl
    },
    handleDeviceSelectModeChange() {
      this.form.device_ids = []
      this.form.group_ids = []
      this.form.tag_ids = []
      this.form.appium_server_id = null
      this.form.platform_filter = null
    },
    // Suite Selector Logic
    openSuiteSelector() {
      this.suiteSelector.visible = true
      this.suiteSelector.query.keyword = ''
      this.suiteSelector.query.type = null
      this.suiteSelector.page = 1
      this.suiteSelector.selectedIds = [...this.form.suite_ids]
      this.$nextTick(() => {
        this.$refs.suiteTable?.clearSelection()
      })
      this.loadSuiteSelectorData()
    },
    async loadSuiteSelectorData() {
      this.suiteSelector.loading = true
      try {
        if (!this.form.app_id) {
          this.suiteSelector.list = []
          this.suiteSelector.total = 0
          return
        }
        const params = {
          skip: (this.suiteSelector.page - 1) * this.suiteSelector.pageSize,
          limit: this.suiteSelector.pageSize,
          app_id: this.form.app_id,
          keyword: this.suiteSelector.query.keyword || undefined,
          type: this.suiteSelector.query.type || undefined
        }
        const res = await getTestSuites(params)
        this.suiteSelector.list = res.items || []
        this.suiteSelector.total = res.total
        this.updateSuiteNameMap(this.suiteSelector.list)
        
        this.$nextTick(() => {
          if (this.$refs.suiteTable) {
            this.$refs.suiteTable.clearSelection()
            this.suiteSelector.list.forEach(row => {
              if (this.form.suite_ids.includes(row.id)) {
                this.$refs.suiteTable.toggleRowSelection(row, true)
              }
            })
          }
        })
      } catch (e) {
        console.error(e)
        this.$message.error(this.$t('testPlan.loadSuitesFailed'))
      } finally {
        this.suiteSelector.loading = false
      }
    },
    handleSuiteSelectorPageChange(page) {
      this.suiteSelector.page = page
      this.loadSuiteSelectorData()
    },
    handleSuiteSelectorSizeChange(size) {
      this.suiteSelector.pageSize = size
      this.suiteSelector.page = 1
      this.loadSuiteSelectorData()
    },
    handleSuiteSelectionChange(selection) {
      this.suiteSelector.selectedIds = selection.map(v => v.id)
    },
    async confirmSuiteSelection() {
      this.form.suite_ids = this.suiteSelector.selectedIds
      this.suiteSelector.visible = false
      this.$message.success(this.$t('testPlan.selectedSuitesToast', { count: this.form.suite_ids.length }))
      this.$refs.suiteTable?.clearSelection()
      await this.ensureSuiteNames(this.form.suite_ids)
    },
    updateSuiteNameMap(suites) {
      suites.forEach(suite => {
        if (suite && suite.id != null) {
          this.$set(this.suiteNameMap, suite.id, suite.name || `${this.$t('common.id')} ${suite.id}`)
        }
      })
    },
    async ensureSuiteNames(ids) {
      const targetIds = (ids || []).filter(id => id != null)
      if (targetIds.length === 0) return

      const missing = new Set(targetIds.filter(id => !this.suiteNameMap[id]))
      if (missing.size === 0) return

      const limit = 100
      let skip = 0
      let hasMore = true

      try {
        while (hasMore && missing.size > 0) {
          const res = await getTestSuites({ limit, skip })
          const items = res.items || []
          this.updateSuiteNameMap(items)
          items.forEach(item => missing.delete(item.id))
          if (items.length < limit) {
            hasMore = false
          } else {
            skip += limit
          }
        }
      } catch (e) {
        console.error('加载测试套名称失败', e)
      }
    },
    formatSuiteLabel(id) {
      const name = this.suiteNameMap[id]
      return name ? `${this.$t('common.id')}: ${id} - ${name}` : `${this.$t('common.id')}: ${id}`
    },
    async confirmRemoveSuiteTag(index) {
      try {
        await this.$confirm(this.$t('testPlan.confirmRemoveSuite'), this.$t('common.warning'), { type: 'warning' })
        this.form.suite_ids.splice(index, 1)
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    // Submit
    async handleSubmit() {
      try {
        await this.$refs.form.validate()
      } catch {
        return
      }

      let finalDeviceIds = []
      const mode = this.form.device_select_mode
      
      if (mode === 'specify') {
        finalDeviceIds = this.form.device_ids
        if (finalDeviceIds.length === 0) {
          this.$message.warning(this.$t('execution.pleaseSelectDevice'))
          return
        }
      } else if (mode === 'group') {
        if (this.form.group_ids.length === 0) {
          this.$message.warning(this.$t('execution.pleaseSelectGroup'))
          return
        }
        const groupedDevices = this.devices.filter(d => 
          d.group_id && this.form.group_ids.includes(d.group_id)
        )
        finalDeviceIds = groupedDevices.map(d => d.id)
        if (finalDeviceIds.length === 0) {
          this.$message.warning(this.$t('execution.noAvailableDevicesInGroup'))
          return
        }
      } else if (mode === 'tag') {
        if (this.form.tag_ids.length === 0) {
          this.$message.warning(this.$t('execution.pleaseSelectTag'))
          return
        }
        const taggedDevices = this.devices.filter(d => 
          d.tags && d.tags.some(t => this.form.tag_ids.includes(t.id))
        )
        finalDeviceIds = taggedDevices.map(d => d.id)
        if (finalDeviceIds.length === 0) {
          this.$message.warning(this.$t('execution.noAvailableDevicesInTag'))
          return
        }
      } else if (mode === 'platform') {
        if (!this.form.platform_filter) {
          this.$message.warning(this.$t('execution.pleaseSelectPlatform'))
          return
        }
        const platformDevices = this.devices.filter(d => 
          d.platform === this.form.platform_filter
        )
        finalDeviceIds = platformDevices.map(d => d.id)
        if (finalDeviceIds.length === 0) {
          this.$message.warning(this.$t('execution.noAvailableDevicesInPlatform'))
          return
        }
      } else if (mode === 'all') {
        let allDevices = this.devices
        if (this.form.platform_filter) {
          allDevices = allDevices.filter(d => d.platform === this.form.platform_filter)
        }
        finalDeviceIds = allDevices.map(d => d.id)
        if (finalDeviceIds.length === 0) {
          this.$message.warning(this.$t('execution.noAvailableDevice'))
          return
        }
      }

      this.submitting = true
      try {
        const submitData = {
          ...this.form,
          device_ids: finalDeviceIds
        }
        submitData.filter_criteria = null
        delete submitData.device_select_mode
        delete submitData.group_ids
        delete submitData.tag_ids
        delete submitData.platform_filter
        
        if (this.editingId) {
          await updateTestPlan(this.editingId, submitData)
          this.$message.success(this.$t('common.updateSuccess'))
        } else {
          await createTestPlan(submitData)
          this.$message.success(this.$t('common.createSuccess'))
        }
        this.localVisible = false
        this.$emit('update:visible', false)
        this.$emit('submit')
        this.$emit('close')
      } finally {
        this.submitting = false
      }
    }
  }
}
</script>

<style lang="scss" scoped>
.mode-selector {
  display: flex;
  flex-wrap: wrap;
  .el-radio-group {
    display: flex;
    flex-wrap: wrap;
  }
  .el-radio-button {
    margin-right: 0;
    margin-bottom: 5px;
  }
}

/* 设备分组样式 */
.device-group {
  margin-bottom: 16px;
  border: 1px solid #EBEEF5;
  border-radius: 4px;
  overflow: hidden;
}
.device-group-header {
  background: #F5F7FA;
  padding: 10px 15px;
  border-bottom: 1px solid #EBEEF5;
  .device-count {
    color: #909399;
    font-weight: normal;
    margin-left: 8px;
  }
}
.device-group-items {
  padding: 10px 15px;
  .el-checkbox {
    display: block;
    margin: 8px 0;
  }
}
</style>
