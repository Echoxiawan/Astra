<template>
  <div class="modern-ui-page appium-server-list">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <h1>{{ $t('appiumServer.title') }}</h1>
          <div class="status-badge" :class="{ online: wsConnected, offline: !wsConnected }">
            <div class="pulse-dot"></div>
            <span>{{ wsConnected ? $t('device.syncStatus.syncing') : $t('device.syncStatus.disconnected') }}</span>
          </div>
        </div>
        <div class="header-actions">
          <el-button icon="el-icon-refresh" size="small" @click="checkAllHeartbeat" :loading="checkingAll">{{ $t('appiumServer.testConnection') }}</el-button>
          <el-button type="primary" icon="el-icon-plus" size="small" @click="showDialog()" shadow>{{ $t('appiumServer.addServer') }}</el-button>
        </div>
      </div>

      <div class="page-card">
        <el-table class="server-table" :data="servers" v-loading="loading" style="width: 100%">
          <el-table-column prop="name" :label="$t('common.name')" min-width="150" show-overflow-tooltip>
             <template slot-scope="scope">
                <span class="server-name">{{ scope.row.name }}</span>
             </template>
          </el-table-column>

          <el-table-column prop="url" :label="$t('appiumServer.serverUrl')" min-width="230" show-overflow-tooltip>
            <template slot-scope="scope">
              <div class="url-box">
                <i class="el-icon-connection"></i>
                <a :href="scope.row.url + '/status'" target="_blank" class="tech-link">{{ scope.row.url }}</a>
              </div>
            </template>
          </el-table-column>

          <el-table-column prop="xcode_configured" :label="$t('appiumServer.xcodeConfig')" min-width="120" align="center">
            <template slot-scope="scope">
              <span class="status-indicator" :class="scope.row.xcode_configured && scope.row.keychain_password_configured ? 'online' : 'unknown'">
                <i class="dot"></i>
                {{ scope.row.xcode_configured && scope.row.keychain_password_configured ? $t('appiumServer.xcodeConfigured') : $t('appiumServer.xcodeFallback') }}
              </span>
            </template>
          </el-table-column>

          <el-table-column prop="status" :label="$t('common.status')" min-width="90" align="center">
            <template slot-scope="scope">
              <span class="status-indicator" :class="scope.row.status">
                <i class="dot"></i> {{ getStatusText(scope.row.status) }}
              </span>
            </template>
          </el-table-column>

          <el-table-column prop="last_heartbeat" :label="$t('common.updateTime')" min-width="165">
            <template slot-scope="scope">
              <span class="text-muted">{{ formatTime(scope.row.last_heartbeat) }}</span>
            </template>
          </el-table-column>

          <el-table-column prop="description" :label="$t('common.description')" show-overflow-tooltip min-width="140">
             <template slot-scope="scope">
                <span v-if="scope.row.description" style="color: #909399;">{{ scope.row.description }}</span>
                <span v-else class="text-muted">-</span>
             </template>
          </el-table-column>

          <el-table-column :label="$t('common.actions')" min-width="210" align="center">
            <template slot-scope="scope">
              <div class="action-group">
                <el-button size="small" type="text" icon="el-icon-monitor" @click="checkHeartbeat(scope.row)" :loading="scope.row.checking">{{ $t('appiumServer.testConnection') }}</el-button>
                <el-divider direction="vertical"></el-divider>
                <el-button size="small" type="text" icon="el-icon-edit" @click="showDialog(scope.row)">{{ $t('common.edit') }}</el-button>
                <el-divider direction="vertical"></el-divider>
                <el-button size="small" type="text" class="danger" icon="el-icon-delete" @click="deleteServer(scope.row)">{{ $t('common.delete') }}</el-button>
              </div>
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-if="servers.length === 0 && !loading" :description="$t('common.noData')" :image-size="100" />
      </div>
    </div>

    <!-- 添加/编辑对话框 -->
    <el-dialog :title="dialogTitle" :visible.sync="dialogVisible" width="680px" custom-class="modern-dialog" append-to-body>
      <el-alert
        :title="$t('appiumServer.deviceHostRequirementTitle')"
        :description="$t('appiumServer.deviceHostRequirementDescription')"
        type="warning"
        :closable="false"
        show-icon
        class="device-host-alert"
      />
      <el-form class="server-config-form" :model="form" :rules="rules" ref="form" label-width="150px" size="small">
        <el-form-item :label="$t('common.name')" prop="name">
          <el-input v-model="form.name" :placeholder="$t('appiumServer.pleaseInputName')" />
        </el-form-item>
        <el-form-item :label="$t('common.url')" prop="url">
          <el-input v-model="form.url" :placeholder="$t('appiumServer.pleaseInputUrl')" />
          <div class="url-help">{{ $t('appiumServer.deviceAgentUrlHelp') }}</div>
        </el-form-item>
        <el-form-item prop="xcode_org_id">
          <span slot="label" class="form-label-with-help">
            {{ $t('appiumServer.xcodeOrgId') }}
            <el-tooltip placement="top-start" effect="light">
              <div slot="content" style="max-width: 640px;">
                <pre style="white-space: pre-wrap; margin: 0; line-height: 1.5; font-size: 12px;">{{ $t('appiumServer.xcodeOrgIdHelp') }}</pre>
              </div>
              <i class="el-icon-question help-icon"></i>
            </el-tooltip>
          </span>
          <el-input v-model="form.xcode_org_id" :placeholder="$t('appiumServer.pleaseInputXcodeOrgId')" />
        </el-form-item>
        <el-form-item :label="$t('appiumServer.xcodeSigningId')" prop="xcode_signing_id">
          <el-input v-model="form.xcode_signing_id" :placeholder="$t('appiumServer.pleaseInputXcodeSigningId')" />
        </el-form-item>
        <el-form-item :label="$t('appiumServer.keychainPassword')" prop="keychain_password">
          <el-input
            v-model="form.keychain_password"
            type="password"
            show-password
            autocomplete="new-password"
            :disabled="form.clear_keychain_password"
            :placeholder="editingHasKeychainPassword ? $t('appiumServer.keychainPasswordEditTip') : $t('appiumServer.keychainPasswordTip')"
          />
          <el-checkbox
            v-if="editingHasKeychainPassword"
            v-model="form.clear_keychain_password"
            class="clear-keychain"
            @change="handleClearKeychainChange"
          >{{ $t('appiumServer.clearKeychainPassword') }}</el-checkbox>
        </el-form-item>
        <el-form-item :label="$t('common.description')">
          <el-input v-model="form.description" type="textarea" :rows="3" resize="none" :placeholder="$t('common.description')" />
        </el-form-item>
      </el-form>
      <span slot="footer">
        <el-button @click="dialogVisible = false" size="small">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" @click="handleSubmit" :loading="submitting" size="small">{{ $t('common.save') }}</el-button>
      </span>
    </el-dialog>
  </div>
</template>

<script>
import request from '@/api'

export default {
  name: 'AppiumServerList',
  data() {
    return {
      loading: false,
      submitting: false,
      checkingAll: false,
      servers: [],
      dialogVisible: false,
      editingId: null,
      editingHasKeychainPassword: false,
      websocket: null,
      wsConnected: false,
      form: {
        name: '',
        url: '',
        xcode_org_id: '',
        xcode_signing_id: 'Apple Development',
        keychain_password: '',
        clear_keychain_password: false,
        description: ''
      },
      rules: {
        name: [{ required: true, whitespace: true, message: this.$t('appiumServer.pleaseInputName'), trigger: 'blur' }],
        url: [{ required: true, whitespace: true, message: this.$t('appiumServer.pleaseInputUrl'), trigger: 'blur' }],
        xcode_org_id: [{ required: true, whitespace: true, message: this.$t('appiumServer.pleaseInputXcodeOrgId'), trigger: 'blur' }],
        xcode_signing_id: [{ required: true, whitespace: true, message: this.$t('appiumServer.pleaseInputXcodeSigningId'), trigger: 'blur' }],
        keychain_password: [{ validator: this.validateKeychainPassword, trigger: 'blur' }]
      }
    }
  },
  computed: {
    dialogTitle() {
      return this.editingId ? this.$t('appiumServer.editServer') : this.$t('appiumServer.addServer')
    }
  },
  created() {
    this.loadServers()
    this.connectWebSocket()
  },
  beforeDestroy() {
    this.disconnectWebSocket()
  },
  methods: {
    async loadServers() {
      this.loading = true
      try {
        const res = await request.get('/appium-servers')
        this.servers = res.map(s => ({ ...s, checking: false }))
      } catch (error) {
        this.$message.error(this.$t('common.failed'))
      } finally {
        this.loading = false
      }
    },
    showDialog(row) {
      if (row) {
        this.editingId = row.id
        this.editingHasKeychainPassword = Boolean(row.keychain_password_configured)
        this.form = {
          name: row.name,
          url: row.url,
          xcode_org_id: row.xcode_org_id || '',
          xcode_signing_id: row.xcode_signing_id || 'Apple Development',
          // 后端不回传密文，编辑时留空表示保留原密码。
          keychain_password: '',
          clear_keychain_password: false,
          description: row.description || ''
        }
      } else {
        this.editingId = null
        this.editingHasKeychainPassword = false
        this.form = {
          name: '',
          url: '',
          xcode_org_id: '',
          xcode_signing_id: 'Apple Development',
          keychain_password: '',
          clear_keychain_password: false,
          description: ''
        }
      }
      this.dialogVisible = true
      this.$nextTick(() => {
        this.$refs.form?.clearValidate()
      })
    },
    validateKeychainPassword(rule, value, callback) {
      if (this.editingHasKeychainPassword && !this.form.clear_keychain_password) {
        callback()
        return
      }
      if (this.form.clear_keychain_password || (value && value.trim())) {
        callback()
        return
      }
      callback(new Error(this.$t('appiumServer.pleaseInputKeychainPassword')))
    },
    handleClearKeychainChange(checked) {
      if (checked) {
        this.form.keychain_password = ''
      }
      this.$nextTick(() => {
        this.$refs.form?.clearValidate('keychain_password')
      })
    },
    async handleSubmit() {
      try {
        await this.$refs.form.validate()
      } catch {
        return
      }
      
      this.submitting = true
      try {
        const payload = { ...this.form }
        if (this.editingId) {
          await request.put(`/appium-servers/${this.editingId}`, payload)
          this.$message.success(this.$t('common.updateSuccess'))
        } else {
          await request.post('/appium-servers', payload)
          this.$message.success(this.$t('common.createSuccess'))
        }
        this.dialogVisible = false
        this.loadServers()
      } catch (error) {
        this.$message.error(error.response?.data?.detail || this.$t('common.failed'))
      } finally {
        this.submitting = false
      }
    },
    async deleteServer(row) {
      try {
        await this.$confirm(this.$t('appiumServer.confirmDelete'), this.$t('common.warning'), { type: 'warning' })
        await request.delete(`/appium-servers/${row.id}`)
        this.$message.success(this.$t('common.deleteSuccess'))
        this.loadServers()
      } catch (error) {
        if (error !== 'cancel') {
          this.$message.error(error.response?.data?.detail || this.$t('common.failed'))
        }
      }
    },
    async checkHeartbeat(row) {
      row.checking = true
      try {
        const res = await request.post(`/appium-servers/${row.id}/heartbeat`)
        if (res.status === 'online') {
          this.$message.success(this.$t('appiumServer.connectionSuccess'))
          row.status = 'online'
        } else {
          this.$message.warning(res.message || this.$t('appiumServer.connectionFailed'))
          row.status = 'offline'
        }
        this.loadServers()
      } catch (error) {
        this.$message.error(
          error.response?.data?.message ||
          error.response?.data?.detail ||
          this.$t('appiumServer.connectionFailed')
        )
      } finally {
        row.checking = false
      }
    },
    async checkAllHeartbeat() {
      this.checkingAll = true
      try {
        const res = await request.post('/appium-servers/heartbeat-all')
        const online = res.results.filter(r => r.status === 'online').length
        const offline = res.results.filter(r => r.status === 'offline').length
        this.$message.success(`${online} ${this.$t('device.online')}, ${offline} ${this.$t('device.offline')}`)
        this.loadServers()
      } catch (error) {
        this.$message.error(this.$t('appiumServer.connectionFailed'))
      } finally {
        this.checkingAll = false
      }
    },
    getStatusType(status) {
      const map = {
        online: 'success',
        offline: 'danger',
        unknown: 'info'
      }
      return map[status] || 'info'
    },
    getStatusText(status) {
      if (status === 'online') return this.$t('device.online')
      if (status === 'offline') return this.$t('device.offline')
      return '-'
    },
    formatTime(time) {
      if (!time) return '-'
      const localTimeStr = String(time).replace(/Z$/, '').replace(/\+00:00$/, '')
      const date = new Date(localTimeStr)
      if (isNaN(date.getTime())) return String(time)
      
      const locale = this.$i18n.locale === 'zh' ? 'zh-CN' : 'en-US'
      return date.toLocaleString(locale)
    },
    connectWebSocket() {
      const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
      const wsHost = window.location.hostname
      const wsPort = '8000'
      const wsUrl = `${wsProtocol}//${wsHost}:${wsPort}/ws/appium-servers`
      try {
        this.websocket = new WebSocket(wsUrl)
        this.websocket.onopen = () => {
          this.wsConnected = true
        }
        this.websocket.onmessage = (event) => {
          try {
            const message = JSON.parse(event.data)
            if (message.type === 'appium_server_sync') {
              this.handleServerSyncUpdate(message)
            }
          } catch (e) {
            console.error('WebSocket message parse error:', e)
          }
        }
        this.websocket.onclose = () => {
          this.wsConnected = false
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
    handleServerSyncUpdate(message) {
      const latest = message.data
      if (!Array.isArray(latest)) return
      // 直接用推送数据覆盖列表，保留 checking 字段
      this.servers = latest.map(s => ({
        ...s,
        checking: (this.servers.find(old => old.id === s.id) || {}).checking || false
      }))
    }
  }
}
</script>

<style lang="scss" scoped>
/* Modern UI handled globally. Local specifics: */

.form-label-with-help {
  display: inline-flex;
  align-items: center;
  gap: 4px;

  .help-icon {
    color: #909399;
    cursor: help;
    font-size: 14px;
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
  0% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(103, 194, 58, 0.7); }
  70% { transform: scale(1); box-shadow: 0 0 0 6px rgba(103, 194, 58, 0); }
  100% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(103, 194, 58, 0); }
}

.server-table {
  :deep(.cell) {
    white-space: nowrap;
  }
}

.device-host-alert {
  margin-bottom: 18px;
}

.url-help {
  margin-top: 6px;
  color: #909399;
  font-size: 12px;
  line-height: 1.5;
}

.clear-keychain {
  margin-top: 8px;
}

.server-name {
  display: block;
  max-width: 125px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 500;
  color: #303133;
}

.url-box {
  display: flex;
  align-items: center;
  min-width: 0;
  color: #909399;
  
  i { flex: 0 0 auto; margin-right: 6px; }
  
  .tech-link {
    display: block;
    min-width: 0;
    max-width: 175px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-family: 'SF Mono', monospace;
    color: #606266;
    text-decoration: none;
    background: #f4f4f5;
    padding: 2px 6px;
    border-radius: 4px;
    font-size: 12px;
    transition: all 0.2s;
    
    &:hover {
      background: #ecf5ff;
      color: #409EFF;
    }
  }
}

.status-indicator {
  display: inline-flex;
  align-items: center;
  white-space: nowrap;
  font-size: 13px;
  
  .dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    margin-right: 6px;
    background-color: #dcdfe6;
  }
  
  &.online {
    color: #67C23A;
    .dot { background-color: #67C23A; box-shadow: 0 0 4px #67C23A; }
  }
  
  &.offline {
    color: #F56C6C;
    .dot { background-color: #F56C6C; }
  }
  
  &.unknown {
    color: #909399;
  }
}

</style>
