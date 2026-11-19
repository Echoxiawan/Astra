<template>
  <div class="script-result">
    <el-alert
      v-if="!result"
      :title="executionDevice.status === 'skipped' ? $t('executionDetail.scriptExecutionSkipped') : $t('executionDetail.scriptResultPending')"
      :description="executionDevice.status === 'skipped' ? executionDevice.last_error : ''"
      :type="executionDevice.status === 'skipped' ? 'warning' : 'info'"
      show-icon
      :closable="false"
    />
    <template v-else>
      <el-descriptions :column="3" border size="small">
        <el-descriptions-item :label="$t('executionDetail.scriptPlatform')">
          {{ String(result.platform || '-').toUpperCase() }}
        </el-descriptions-item>
        <el-descriptions-item :label="$t('executionDetail.scriptSourceExecution')">
          #{{ result.script_source_execution_id }}
        </el-descriptions-item>
        <el-descriptions-item :label="$t('executionDetail.scriptFormatVersion')">
          v{{ result.script_format_version }}
        </el-descriptions-item>
        <el-descriptions-item :label="$t('executionDetail.pytestExitCode')">
          <el-tag v-if="result.pytest_exit_code === 0" type="success" size="mini">0</el-tag>
          <el-tag v-else-if="result.pytest_exit_code !== null && result.pytest_exit_code !== undefined" type="danger" size="mini">
            {{ result.pytest_exit_code }}
          </el-tag>
          <span v-else>-</span>
        </el-descriptions-item>
        <el-descriptions-item :label="$t('executionRecord.startTime')">{{ formatDate(result.started_at) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('executionRecord.endTime')">{{ formatDate(result.finished_at) }}</el-descriptions-item>
      </el-descriptions>

      <el-alert
        v-if="executionDevice.last_error"
        :title="$t('executionDetail.scriptExecutionFailed')"
        :description="executionDevice.last_error"
        type="error"
        show-icon
        :closable="false"
        class="result-block"
      />
      <el-alert
        v-if="result.output_truncated"
        :title="$t('executionDetail.outputTruncated')"
        type="warning"
        show-icon
        :closable="false"
        class="result-block"
      />

      <section class="result-block">
        <h4>{{ $t('executionDetail.runtimeParameters') }}</h4>
        <pre>{{ formatJson(result.runtime_overrides) }}</pre>
      </section>
      <section class="result-block">
        <h4>{{ $t('executionDetail.standardOutput') }}</h4>
        <pre>{{ result.stdout || $t('executionDetail.noOutput') }}</pre>
      </section>
      <section v-if="result.stderr" class="result-block">
        <h4>{{ $t('executionDetail.standardError') }}</h4>
        <pre class="error-output">{{ result.stderr }}</pre>
      </section>
    </template>
  </div>
</template>

<script>
export default {
  name: 'ScriptExecutionResult',
  props: {
    executionDevice: {
      type: Object,
      required: true
    }
  },
  computed: {
    result() {
      return this.executionDevice.script_result || null
    }
  },
  methods: {
    formatJson(value) {
      return value ? JSON.stringify(value, null, 2) : this.$t('executionDetail.noOutput')
    },
    formatDate(value) {
      if (!value) return '-'
      const locale = this.$i18n.locale === 'zh' ? 'zh-CN' : 'en-US'
      return new Date(value).toLocaleString(locale)
    }
  }
}
</script>

<style lang="scss" scoped>
.script-result {
  padding: 4px 0 12px;
}

.result-block {
  margin-top: 14px;

  h4 {
    margin: 0 0 8px;
    color: #303133;
    font-size: 14px;
  }

  pre {
    box-sizing: border-box;
    max-height: 360px;
    margin: 0;
    padding: 12px 14px;
    overflow: auto;
    border: 1px solid #dcdfe6;
    border-radius: 4px;
    background: #f7f8fa;
    color: #303133;
    font: 12px/1.6 Menlo, Monaco, Consolas, monospace;
    white-space: pre-wrap;
    word-break: break-word;
  }

  .error-output {
    border-color: #fbc4c4;
    background: #fef0f0;
    color: #c45656;
  }
}
</style>
