<template>
  <div class="modern-ui-page system-settings-page">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <h1>{{ $t('pageTitle.settings') }}</h1>
        </div>
      </div>

      <div class="page-card" v-loading="loading">
        <!-- 飞书通知配置 -->
        <div class="settings-section">
          <div class="section-header">
            <i class="el-icon-bell"></i>
            <h3>{{ $t('settings.feishuNotify') }}</h3>
          </div>
          <div class="section-tip">{{ $t('settings.feishuTip') }}</div>

          <el-form :model="form" label-width="140px" class="settings-form">
            <el-form-item :label="$t('settings.feishuNotifyEnabled')">
              <el-switch
                v-model="form.feishu_notify_enabled"
                :active-text="$t('common.enable')"
                :inactive-text="$t('common.disable')"
              ></el-switch>
            </el-form-item>

            <el-form-item :label="$t('settings.feishuWebhook')">
              <el-input
                v-model="form.feishu_webhook"
                :placeholder="$t('settings.feishuWebhookPlaceholder')"
                :disabled="!form.feishu_notify_enabled"
                clearable
                style="max-width: 560px"
              >
                <template slot="prepend">Webhook</template>
              </el-input>
            </el-form-item>
          </el-form>

          <div class="section-footer">
            <el-button
              type="primary"
              icon="el-icon-check"
              :loading="saving"
              @click="handleSave"
            >
              {{ $t('common.save') }}
            </el-button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { getSettings, updateSettings } from '@/api/settings'

export default {
  name: 'SystemSettings',
  data() {
    return {
      loading: false,
      saving: false,
      form: {
        feishu_notify_enabled: false,
        feishu_webhook: ''
      }
    }
  },
  created() {
    this.loadSettings()
  },
  methods: {
    async loadSettings() {
      this.loading = true
      try {
        const data = await getSettings()
        this.form.feishu_notify_enabled = data.feishu_notify_enabled === '1'
        this.form.feishu_webhook = data.feishu_webhook || ''
      } catch (e) {
        this.$message.error(this.$t('common.loadFailed'))
      } finally {
        this.loading = false
      }
    },
    async handleSave() {
      this.saving = true
      try {
        await updateSettings({
          feishu_notify_enabled: this.form.feishu_notify_enabled ? '1' : '0',
          feishu_webhook: this.form.feishu_webhook || ''
        })
        this.$message.success(this.$t('common.saveSuccess'))
      } catch (e) {
        this.$message.error(this.$t('common.saveFailed'))
      } finally {
        this.saving = false
      }
    }
  }
}
</script>

<style lang="scss" scoped>
.system-settings-page {
  .settings-section {
    padding: 8px 4px;

    .section-header {
      display: flex;
      align-items: center;
      gap: 10px;
      margin-bottom: 6px;

      i {
        font-size: 20px;
        color: var(--primary-color, #409EFF);
      }

      h3 {
        margin: 0;
        font-size: 16px;
        font-weight: 600;
        color: var(--text-primary, #303133);
      }
    }

    .section-tip {
      color: var(--text-secondary, #909399);
      font-size: 13px;
      margin-bottom: 20px;
      padding-left: 30px;
    }

    .settings-form {
      padding-left: 30px;
    }

    .section-footer {
      padding-left: 170px;
      margin-top: 8px;
    }
  }
}
</style>
