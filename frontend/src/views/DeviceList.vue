<template>
  <div class="modern-ui-page device-list">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <h1>{{ $t('device.management') }}</h1>
          <div class="status-badge" :class="{ online: wsConnected, offline: !wsConnected }">
            <div class="pulse-dot"></div>
            <span>{{ wsConnected ? $t('device.syncStatus.syncing') : $t('device.syncStatus.disconnected') }}</span>
          </div>
        </div>
        <div class="header-actions">
          <!-- 自动发现已屏蔽（由 WS 实时同步替代）
          <el-button icon="el-icon-refresh" size="small" @click="handleDiscover" :loading="discovering">{{ $t('device.autoDiscover') }}</el-button>
          -->
          <el-button type="warning" plain icon="el-icon-connection" size="small" @click="handleSync" :loading="syncing">{{ $t('device.forceSync') }}</el-button>
          <el-button type="primary" icon="el-icon-plus" size="small" @click="showDialog()" shadow>{{ $t('device.manualAdd') }}</el-button>
        </div>
      </div>

      <div class="page-card">
        <div class="filter-container">
          <div class="filter-left">
            <el-select v-model="filters.platform" :placeholder="$t('device.allPlatforms')" clearable size="small" class="filter-item" @change="loadData">
              <el-option :label="$t('device.ios')" value="ios">
                <i class="el-icon-apple"></i> {{ $t('device.ios') }}
              </el-option>
              <el-option :label="$t('device.android')" value="android">
                <i class="el-icon-mobile"></i> {{ $t('device.android') }}
              </el-option>
              <el-option :label="$t('device.web')" value="web">
                <i class="el-icon-monitor"></i> {{ $t('device.web') }}
              </el-option>
            </el-select>
            <el-select v-model="filters.status" :placeholder="$t('device.allStatus')" clearable size="small" class="filter-item" @change="loadData">
              <el-option :label="$t('device.online')" value="online" />
              <el-option :label="$t('device.offline')" value="offline" />
            </el-select>
            <el-select v-model="filters.group_id" :placeholder="$t('device.belongGroup')" clearable size="small" class="filter-item" @change="loadData">
              <el-option v-for="g in groups" :key="g.id" :label="g.name" :value="g.id" />
            </el-select>
            <el-select v-model="filters.tag_id" :placeholder="$t('device.tagFilter')" clearable size="small" class="filter-item" @change="loadData">
              <el-option v-for="t in tags" :key="t.id" :label="t.name" :value="t.id" />
            </el-select>
            <el-select v-model="filters.appium_server_id" :placeholder="$t('device.appiumServerFilter')" clearable size="small" class="filter-item" @change="loadData">
              <el-option :label="$t('device.allAppiumServers')" :value="null" />
              <el-option v-for="s in appiumServers" :key="s.id" :label="s.name" :value="s.id" />
            </el-select>
          </div>
          
          <div class="filter-right" v-if="selectedDevices.length > 0">
            <span class="selection-info">{{ $t('common.selected') }} {{ selectedDevices.length }} {{ $t('common.items') }}</span>
            <el-button size="small" @click="showBatchGroupDialog">{{ $t('device.setGroup') }}</el-button>
            <el-button size="small" @click="showBatchTagDialog">{{ $t('device.setTags') }}</el-button>
          </div>
        </div>

        <el-table :data="devices" v-loading="loading" style="width: 100%" @selection-change="handleSelectionChange">
          <el-table-column type="selection" width="50" align="center" />
          
          <el-table-column prop="name" :label="$t('device.deviceName')" show-overflow-tooltip min-width="140">
             <template slot-scope="scope">
                <div class="device-name-cell">
                  <i :class="platformIcon(scope.row.platform)" class="platform-icon"></i>
                  <span class="name-text">{{ scope.row.name }}</span>
                </div>
             </template>
          </el-table-column>

          <el-table-column prop="platform" :label="$t('device.platform')" width="110" align="center">
            <template slot-scope="scope">
              <el-tag :type="platformTagType(scope.row.platform)" size="mini">
                {{ platformLabel(scope.row.platform) }}
              </el-tag>
            </template>
          </el-table-column>
          
          <el-table-column prop="udid" :label="$t('device.udid')" width="180" show-overflow-tooltip>
             <template slot-scope="scope">
                <code class="tech-code tiny udid-cell">{{ scope.row.udid }}</code>
             </template>
          </el-table-column>
          
          <el-table-column prop="os_version" :label="$t('device.system')" width="100" />
          
          <el-table-column prop="appium_server_url" :label="$t('device.appiumNode')" show-overflow-tooltip min-width="180">
            <template slot-scope="scope">
               <span class="text-muted">{{ scope.row.appium_server_url }}</span>
            </template>
          </el-table-column>
          
          <el-table-column prop="status" :label="$t('common.status')" width="100" align="center">
            <template slot-scope="scope">
              <div class="status-badge-cell" :class="scope.row.status">
                <span class="dot"></span>
                <span>{{ scope.row.status === 'online' ? $t('device.online') : $t('device.offline') }}</span>
              </div>
            </template>
          </el-table-column>
          
          <el-table-column prop="busy" :label="$t('device.busy')" width="80" align="center">
            <template slot-scope="scope">
              <span v-if="scope.row.status === 'offline'" class="text-muted">-</span>
              <template v-else>
                <el-tag v-if="scope.row.busy" type="warning" effect="dark" size="mini">{{ $t('device.busy') }}</el-tag>
                <el-tag v-else type="success" effect="light" size="mini">{{ $t('device.idle') }}</el-tag>
              </template>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('device.wdaStatus.title')" width="160" align="center">
            <template slot-scope="scope">
              <span v-if="scope.row.platform !== 'ios'" class="text-muted">-</span>
              <template v-else>
                <el-tag v-if="wdaLoading[scope.row.id]" size="mini" type="info" effect="plain">
                  <i class="el-icon-loading"></i> {{ $t('device.wdaStatus.checking') }}
                </el-tag>
                <template v-else-if="wdaStatusMap[scope.row.id]">
                  <el-tooltip v-if="wdaStatusMap[scope.row.id].online === false" :content="$t('device.wdaStatus.offlineHint')" placement="top">
                    <el-tag size="mini" type="info" effect="plain">{{ $t('device.wdaStatus.unknown') }}</el-tag>
                  </el-tooltip>
                  <el-tag v-else-if="wdaStatusMap[scope.row.id].ready" size="mini" type="success" effect="dark">
                    <i class="el-icon-circle-check"></i> {{ $t('device.wdaStatus.ready') }}
                  </el-tag>
                  <el-tooltip v-else placement="top">
                    <div slot="content">
                      {{ $t('device.wdaStatus.installed') }}: {{ wdaStatusMap[scope.row.id].installed ? '✓' : '✗' }}<br>
                      {{ $t('device.wdaStatus.product') }}: {{ wdaStatusMap[scope.row.id].product_complete ? '✓' : '✗' }}
                      <template v-if="wdaStatusMap[scope.row.id].missing && wdaStatusMap[scope.row.id].missing.length">
                        <br>{{ $t('device.wdaStatus.missing') }}: {{ wdaStatusMap[scope.row.id].missing.join(', ') }}
                      </template>
                    </div>
                    <el-tag size="mini" type="danger" effect="dark">
                      <i class="el-icon-warning"></i> {{ $t('device.wdaStatus.notReady') }}
                    </el-tag>
                  </el-tooltip>
                </template>
                <el-tag v-else size="mini" type="info" effect="plain">{{ $t('device.wdaStatus.notChecked') }}</el-tag>
              </template>
            </template>
          </el-table-column>

          <el-table-column :label="$t('device.deviceGroup')" show-overflow-tooltip min-width="120">
            <template slot-scope="scope">
              <el-tag v-if="scope.row.group" size="mini" type="info" effect="plain">
                <i class="el-icon-folder"></i> {{ scope.row.group.name }}
              </el-tag>
              <span v-else class="text-muted">-</span>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('device.deviceTag')" show-overflow-tooltip min-width="180">
            <template slot-scope="scope">
              <div class="tags-list" v-if="scope.row.tags && scope.row.tags.length > 0">
                <el-tag 
                  v-for="tag in scope.row.tags" 
                  :key="tag.id" 
                  size="mini"
                  effect="plain"
                  :style="{ color: tag.color || '#409EFF', borderColor: tag.color || '#409EFF' }"
                >
                  {{ tag.name }}
                </el-tag>
              </div>
              <span v-else class="text-muted">-</span>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('common.actions')" width="210" align="center" fixed="right">
            <template slot-scope="scope">
              <div class="action-group">
                <template v-if="scope.row.platform === 'ios'">
                  <el-tooltip :content="$t('device.wdaStatus.check')" placement="top">
                    <el-button type="text" size="small" icon="el-icon-refresh"
                      :loading="wdaLoading[scope.row.id]"
                      @click="checkWda(scope.row)"></el-button>
                  </el-tooltip>
                  <el-tooltip :content="$t('device.wdaStatus.install')" placement="top">
                    <el-button type="text" size="small" icon="el-icon-download"
                      :disabled="scope.row.busy || scope.row.status === 'offline' || wdaBuilding[scope.row.id]"
                      :loading="wdaBuilding[scope.row.id]"
                      @click="installWda(scope.row)"></el-button>
                  </el-tooltip>
                  <el-divider direction="vertical"></el-divider>
                </template>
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

    <!-- 添加/编辑对话框 -->
    <el-dialog :title="dialogTitle" :visible.sync="dialogVisible" width="500px" custom-class="modern-dialog" append-to-body>
      <el-form :model="form" :rules="rules" ref="form" label-width="100px" size="small">
        <el-form-item :label="$t('device.deviceName')" prop="name">
          <el-input v-model="form.name" :placeholder="$t('device.pleaseInputDeviceName')" />
        </el-form-item>
          <el-form-item :label="$t('device.platform')" prop="platform">
            <el-select v-model="form.platform" :placeholder="$t('device.pleaseSelectPlatform')" style="width: 100%" @change="handlePlatformChange">
            <el-option :label="$t('device.ios')" value="ios" />
            <el-option :label="$t('device.android')" value="android" />
            <el-option :label="$t('device.web')" value="web" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('device.udid')" prop="udid" v-if="form.platform !== 'web'">
          <el-input v-model="form.udid" :placeholder="$t('device.pleaseInputUdid')" />
        </el-form-item>
        <el-form-item :label="$t('device.system')" prop="os_version" v-if="form.platform !== 'web'">
          <el-input v-model="form.os_version" :placeholder="$t('device.pleaseInputOsVersion')" />
        </el-form-item>
        <el-form-item
          :label="form.platform === 'web' ? $t('device.playwrightWsUrl') : $t('device.appiumUrl')"
          prop="appium_server_url"
        >
          <el-input
            v-model="form.appium_server_url"
            :placeholder="form.platform === 'web' ? $t('device.playwrightWsPlaceholder') : 'http://localhost:4723'"
          />
        </el-form-item>
        <template v-if="form.platform === 'web'">
          <el-form-item :label="$t('device.browserType')">
            <el-select v-model="webBrowserPreset.browser" style="width: 100%">
              <el-option label="Chromium" value="chromium" />
              <el-option label="Firefox" value="firefox" />
              <el-option label="WebKit" value="webkit" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('device.viewportPreset')">
            <el-radio-group v-model="webBrowserPreset.mode">
              <el-radio label="desktop">{{ $t('device.desktopViewport') }}</el-radio>
              <el-radio label="mobile_h5">{{ $t('device.mobileH5Viewport') }}</el-radio>
            </el-radio-group>
          </el-form-item>
        </template>
        <el-form-item :label="$t('device.deviceGroup')">
          <el-select v-model="form.group_id" :placeholder="$t('device.pleaseSelectGroup')" clearable style="width: 100%">
            <el-option
              v-for="group in groups"
              :key="group.id"
              :label="group.name"
              :value="group.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('device.deviceTag')">
          <el-select v-model="form.tag_ids" :placeholder="$t('device.pleaseSelectTags')" multiple clearable style="width: 100%">
            <el-option
              v-for="tag in tags"
              :key="tag.id"
              :label="tag.name"
              :value="tag.id"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <span slot="footer">
        <el-button @click="dialogVisible = false" size="small">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" @click="handleSubmit" :loading="submitting" size="small">{{ $t('common.confirm') }}</el-button>
      </span>
    </el-dialog>

    <!-- 批量设置分组 -->
    <el-dialog :title="$t('device.batchSetGroup')" :visible.sync="batchGroupDialogVisible" width="400px" custom-class="modern-dialog" append-to-body>
      <el-form label-width="80px" size="small">
        <el-form-item :label="$t('device.selectGroup')">
          <el-select v-model="batchGroupId" :placeholder="$t('device.pleaseSelectGroup')" clearable style="width: 100%">
            <el-option :label="$t('device.noGroup')" :value="null" />
            <el-option v-for="g in groups" :key="g.id" :label="g.name" :value="g.id" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <span class="text-muted">{{ $t('device.selectedDevices', { count: selectedDevices.length }) }}</span>
        </el-form-item>
      </el-form>
      <span slot="footer">
        <el-button @click="batchGroupDialogVisible = false" size="small">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" @click="handleBatchSetGroup" :loading="batchSubmitting" size="small">{{ $t('common.confirm') }}</el-button>
      </span>
    </el-dialog>

    <!-- 批量设置标签 -->
    <el-dialog :title="$t('device.batchSetTags')" :visible.sync="batchTagDialogVisible" width="400px" custom-class="modern-dialog" append-to-body>
      <el-form label-width="80px" size="small">
        <el-form-item :label="$t('device.operationMode')">
          <el-radio-group v-model="batchTagMode">
            <el-radio label="replace">{{ $t('device.replace') }}</el-radio>
            <el-radio label="add">{{ $t('device.append') }}</el-radio>
            <el-radio label="remove">{{ $t('device.remove') }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="$t('device.pleaseSelectTags')">
          <el-select v-model="batchTagIds" :placeholder="$t('device.pleaseSelectTags')" multiple style="width: 100%">
            <el-option v-for="t in tags" :key="t.id" :label="t.name" :value="t.id" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <span class="text-muted">{{ $t('device.selectedDevices', { count: selectedDevices.length }) }}</span>
        </el-form-item>
      </el-form>
      <span slot="footer">
        <el-button @click="batchTagDialogVisible = false" size="small">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" @click="handleBatchSetTags" :loading="batchSubmitting" size="small">{{ $t('common.confirm') }}</el-button>
      </span>
    </el-dialog>

    <!-- 自动发现弹框已屏蔽
    <el-dialog :title="$t('device.discoveredDevices')" :visible.sync="discoverDialogVisible" width="700px" custom-class="modern-dialog large-dialog" append-to-body>
      ...（已移除）
    </el-dialog>
    -->
  </div>
</template>

<script>
import { getDevices, createDevice, updateDevice, deleteDevice, getDeviceGroups, getDeviceTags, discoverDevices, syncDevices, batchSetGroup, batchSetTags, getAppiumServers, getDeviceWdaStatus, buildDeviceWda } from '@/api/devices'
import { getPlatformIcon, getPlatformLabel, getPlatformTagType } from '@/utils/platform'

export default {
  name: 'DeviceList',
  data() {
    return {
      loading: false,
      submitting: false,
      discovering: false,
      syncing: false,
      batchSubmitting: false,
      // WDA 状态独立存放（按设备 id），不塞进 devices 数组，
      // 这样 WS 整组替换 devices 时不会冲刷掉 WDA 状态
      wdaStatusMap: {},
      wdaLoading: {},
      wdaBuilding: {},
      devices: [],
      groups: [],
      tags: [],
      appiumServers: [],
      selectedDevices: [],
      total: 0,
      page: 1,
      pageSize: 20,
      filters: {
        platform: '',
        status: '',
        group_id: null,
        tag_id: null,
        appium_server_id: null
      },
      batchGroupDialogVisible: false,
      batchTagDialogVisible: false,
      batchGroupId: null,
      batchTagIds: [],
      batchTagMode: 'replace',
      dialogVisible: false,
      discoverDialogVisible: false,
      discoveredDevices: [],
      appiumPorts: [],
      scannedServers: [],

      websocket: null,
      wsConnected: false,
      lastSyncTime: null,
      editingId: null,
      form: {
        name: '',
        platform: '',
        udid: '',
        os_version: '',
        appium_server_url: 'http://localhost:4723',
        browser_config: null,
        group_id: null,
        tag_ids: []
      },
      webBrowserPreset: {
        browser: 'chromium',
        mode: 'desktop'
      },
      rules: {
        name: [{ required: true, message: this.$t('device.pleaseInputDeviceName'), trigger: 'blur' }],
        platform: [{ required: true, message: this.$t('device.pleaseSelectPlatform'), trigger: 'change' }],
        udid: [{
          validator: (rule, value, callback) => {
            if (this.form.platform === 'web' || (value && value.trim())) return callback()
            callback(new Error(this.$t('device.pleaseInputUdid')))
          },
          trigger: 'blur'
        }],
        appium_server_url: [{
          validator: (rule, value, callback) => {
            if (this.form.platform === 'web' || (value && value.trim())) return callback()
            callback(new Error(this.$t('device.pleaseInputAppiumUrl')))
          },
          trigger: 'blur'
        }]
      }
    }
  },
  computed: {
    dialogTitle() {
      return this.editingId ? this.$t('device.editDevice') : this.$t('device.addDevice')
    }
  },
  created() {
    this.loadData()
    this.loadGroups()
    this.loadTags()
    this.loadAppiumServers()
    this.connectWebSocket()
  },
  beforeDestroy() {
    this.disconnectWebSocket()
  },
  methods: {
    async loadData() {
      this.loading = true
      try {
        // 过滤掉值为 null / undefined / 空字符串的字段，避免 axios 将其序列化为空字符串传给后端
        const rawParams = {
          skip: (this.page - 1) * this.pageSize,
          limit: this.pageSize,
          ...this.filters
        }
        const params = Object.fromEntries(
          Object.entries(rawParams).filter(([, v]) => v !== null && v !== undefined && v !== '')
        )
        const res = await getDevices(params)
        this.devices = res.items
        this.total = res.total
        this.loadWdaStatuses()
      } finally {
        this.loading = false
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
        this.appiumServers = []
      }
    },
    // 批量拉取当前列表里 iOS 设备的 WDA 状态（读 device_agent 内存缓存，秒回；不重算）
    loadWdaStatuses() {
      const iosDevices = this.devices.filter(d => d.platform === 'ios')
      for (const dev of iosDevices) {
        this.fetchWdaStatus(dev.id, false)
      }
    },
    async fetchWdaStatus(deviceId, refresh) {
      this.$set(this.wdaLoading, deviceId, true)
      try {
        const res = await getDeviceWdaStatus(deviceId, refresh)
        this.$set(this.wdaStatusMap, deviceId, res)
      } catch (e) {
        console.error('获取 WDA 状态失败', e)
      } finally {
        this.$set(this.wdaLoading, deviceId, false)
      }
    },
    // 手动点"检测"：强制刷新
    checkWda(row) {
      this.fetchWdaStatus(row.id, true)
    },
    // 手动点"安装 WDA"：同步等待编译安装（2-5 分钟），完成后刷新状态
    async installWda(row) {
      if (row.busy) {
        this.$message.warning(this.$t('device.wdaStatus.busyReject'))
        return
      }
      try {
        await this.$confirm(
          this.$t('device.wdaStatus.installConfirm'),
          this.$t('common.warning'),
          { type: 'warning', dangerouslyUseHTMLString: true }
        )
      } catch {
        return
      }
      this.$set(this.wdaBuilding, row.id, true)
      const loadingMsg = this.$message({
        message: this.$t('device.wdaStatus.installing'),
        type: 'info',
        duration: 0,
        iconClass: 'el-icon-loading'
      })
      try {
        const res = await buildDeviceWda(row.id)
        loadingMsg.close()
        if (res.success) {
          this.$message.success(this.$t('device.wdaStatus.installSuccess'))
        } else {
          this.$message.error(res.message || this.$t('device.wdaStatus.installFailed'))
        }
        // 无论成败都刷新状态，反映最新产物完整性
        this.fetchWdaStatus(row.id, true)
      } catch (e) {
        loadingMsg.close()
        const detail = e?.response?.data?.detail || this.$t('device.wdaStatus.installFailed')
        this.$message.error(detail)
      } finally {
        this.$set(this.wdaBuilding, row.id, false)
      }
    },
    handleSelectionChange(selection) {
      this.selectedDevices = selection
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
        const cfg = row.browser_config || {}
        this.webBrowserPreset = {
          browser: cfg.browser || 'chromium',
          mode: cfg.is_mobile ? 'mobile_h5' : 'desktop'
        }
        this.form = {
          ...row,
          browser_config: row.browser_config || null,
          tag_ids: (row.tags || []).map(t => t.id)
        }
      } else {
        this.editingId = null
        this.webBrowserPreset = { browser: 'chromium', mode: 'desktop' }
        this.form = {
          name: '',
          platform: '',
          udid: '',
          os_version: '',
          appium_server_url: 'http://localhost:4723',
          browser_config: null,
          group_id: null,
          tag_ids: []
        }
      }
      this.dialogVisible = true
      this.$nextTick(() => {
        this.$refs.form?.clearValidate()
      })
    },
    platformIcon(platform) {
      return getPlatformIcon(platform)
    },
    platformTagType(platform) {
      return getPlatformTagType(platform)
    },
    platformLabel(platform) {
      return getPlatformLabel(platform, this.$t.bind(this))
    },
    handlePlatformChange(val) {
      if (val === 'web' && this.form.appium_server_url === 'http://localhost:4723') {
        this.form.appium_server_url = ''
      }
    },
    async handleSubmit() {
      try {
        await this.$refs.form.validate()
      } catch {
        return
      }

      const payload = { ...this.form }
      if (payload.platform === 'web') {
        const isMobile = this.webBrowserPreset.mode === 'mobile_h5'
        payload.browser_config = {
          browser: this.webBrowserPreset.browser || 'chromium',
          is_mobile: isMobile,
          has_touch: isMobile,
          headless: true,
          viewport: isMobile ? { width: 390, height: 844 } : { width: 1440, height: 900 },
          ws_endpoint: (payload.appium_server_url || '').startsWith('ws') ? payload.appium_server_url : ''
        }
        payload.os_version = `${this.webBrowserPreset.browser}${isMobile ? ' H5' : ''}`
      }

      this.submitting = true
      try {
        if (this.editingId) {
          await updateDevice(this.editingId, payload)
          this.$message.success(this.$t('device.updateSuccess'))
        } else {
          await createDevice(payload)
          this.$message.success(this.$t('device.createSuccess'))
        }
        this.dialogVisible = false
        this.loadData()
      } finally {
        this.submitting = false
      }
    },
    async handleDelete(row) {
      try {
        await this.$confirm(this.$t('device.confirmDelete'), this.$t('common.warning'), { type: 'warning' })
        await deleteDevice(row.id)
        this.$message.success(this.$t('device.deleteSuccess'))
        this.loadData()
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    // 自动发现方法已屏蔽（由 WS 实时同步替代）
    // handleDiscover / addDiscoveredDevice / addAllDiscoveredDevices
    async handleSync() {
      this.syncing = true
      try {
        const res = await syncDevices()
        const scanned = res.total_scanned || 0
        const servers = (res.synced_servers || []).length
        this.$message.success(
          `同步完成：扫描 ${servers} 个节点，发现 ${scanned} 台设备，新增 ${res.added}，更新 ${res.updated}，离线 ${res.offline}`
        )

        this.loadData()
      } catch (e) {
        this.$message.error(this.$t('device.syncFailed'))
      } finally {
        this.syncing = false
      }
    },
    showBatchGroupDialog() {

      this.batchGroupId = null
      this.batchGroupDialogVisible = true
    },
    showBatchTagDialog() {
      this.batchTagIds = []
      this.batchTagMode = 'replace'
      this.batchTagDialogVisible = true
    },
    async handleBatchSetGroup() {
      if (this.selectedDevices.length === 0) return
      this.batchSubmitting = true
      try {
        const deviceIds = this.selectedDevices.map(d => d.id)
        await batchSetGroup(deviceIds, this.batchGroupId)
        this.$message.success(this.$t('device.batchSetGroupSuccess'))
        this.batchGroupDialogVisible = false
        this.loadData()
      } catch (e) {
        this.$message.error(this.$t('device.operationFailed'))
      } finally {
        this.batchSubmitting = false
      }
    },
    async handleBatchSetTags() {
      if (this.selectedDevices.length === 0 || this.batchTagIds.length === 0) {
        this.$message.warning(this.$t('device.pleaseSelectTags'))
        return
      }
      this.batchSubmitting = true
      try {
        const deviceIds = this.selectedDevices.map(d => d.id)
        await batchSetTags(deviceIds, this.batchTagIds, this.batchTagMode)
        this.$message.success(this.$t('device.batchSetTagsSuccess'))
        this.batchTagDialogVisible = false
        this.loadData()
      } catch (e) {
        this.$message.error(this.$t('device.operationFailed'))
      } finally {
        this.batchSubmitting = false
      }
    },
    connectWebSocket() {
      const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
      const wsHost = window.location.hostname
      const wsPort = '8000'
      const wsUrl = `${wsProtocol}//${wsHost}:${wsPort}/ws/devices`
      
      try {
        this.websocket = new WebSocket(wsUrl)
        
        this.websocket.onopen = () => {
          this.wsConnected = true
        }
        
        this.websocket.onmessage = (event) => {
          try {
            const message = JSON.parse(event.data)
            if (message.type === 'device_sync') {
              this.handleDeviceSyncUpdate(message)
            }
          } catch (e) {
            console.error('WebSocket message parse error:', e)
          }
        }
        
        this.websocket.onclose = () => {
          this.wsConnected = false
          console.log('WebSocket disconnected, reconnecting in 5s...')
          setTimeout(() => this.connectWebSocket(), 5000)
        }
        
        this.websocket.onerror = (error) => {
          console.error('WebSocket error:', error)
        }
      } catch (e) {
        console.error('WebSocket connection failed:', e)
      }
    },
    disconnectWebSocket() {
      if (this.websocket) {
        this.websocket.close()
        this.websocket = null
      }
    },
    handleDeviceSyncUpdate(message) {
      this.lastSyncTime = message.timestamp
      const { all_devices, changed_devices } = message.data
      
      if (changed_devices && changed_devices.length > 0) {
        for (const changed of changed_devices) {
          const existingIdx = this.devices.findIndex(d => d.id === changed.id)
          if (existingIdx >= 0) {
            this.$set(this.devices, existingIdx, { ...this.devices[existingIdx], ...changed })
          } else {
            this.devices.push(changed)
          }
        }
        this.$message.info(this.$t('device.statusUpdated', { count: changed_devices.length }))
      }
      
      if (all_devices) {
        this.devices = all_devices
        this.total = all_devices.length
      }
    }
  }
}
</script>

<style lang="scss" scoped>
.action-group {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: nowrap;
  white-space: nowrap;

  .el-button {
    padding: 0 2px;
  }
  .el-button + .el-button {
    margin-left: 0;
  }
  .el-divider--vertical {
    margin: 0 4px;
  }
  .danger {
    color: #f56c6c;
  }
}
.header-left {
  display: flex;
  align-items: center;
  gap: 16px;
  
  .status-badge {
    display: flex;
    align-items: center;
    gap: 6px;
    background: #fdf6ec;
    color: #e6a23c;
    padding: 4px 10px;
    border-radius: 20px;
    font-size: 12px;
    transition: all 0.3s;
    
    .pulse-dot {
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: #e6a23c;
    }
    
    &.online {
      background: #f0f9eb;
      color: #67c23a;
      .pulse-dot {
        background: #67c23a;
        box-shadow: 0 0 0 0 rgba(103, 194, 58, 0.7);
        animation: pulse 2s infinite;
      }
    }
    
    &.offline {
       background: #fef0f0;
       color: #f56c6c;
       .pulse-dot { background: #f56c6c; }
    }
  }
}

@keyframes pulse {
	0% {
		transform: scale(0.95);
		box-shadow: 0 0 0 0 rgba(103, 194, 58, 0.7);
	}

	70% {
		transform: scale(1);
		box-shadow: 0 0 0 6px rgba(103, 194, 58, 0);
	}

	100% {
		transform: scale(0.95);
		box-shadow: 0 0 0 0 rgba(103, 194, 58, 0);
	}
}

.device-name-cell {
  display: flex;
  align-items: center;
  gap: 8px;
  .platform-icon {
    font-size: 16px;
    color: #909399;
  }
  .name-text {
    font-weight: 500;
    max-width: 120px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
}

.server-tags {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
  flex-wrap: wrap;

  .server-tag-list {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
}

.server-pill {
  max-width: 260px;
}

.status-badge-cell {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  font-size: 13px;
  
  .dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: #dcdfe6;
  }
  
  &.online {
    color: #67c23a;
    .dot { background: #67c23a; }
  }
  
  &.offline {
    color: #909399;
    .dot { background: #dcdfe6; }
  }
}

.tags-container {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  
  .tags-list {
    display: flex;
    gap: 4px;
  }
}

.udid-cell {
  display: block;
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.inner-table .udid-cell {
  max-width: 200px;
}

.tags-list {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
</style>
