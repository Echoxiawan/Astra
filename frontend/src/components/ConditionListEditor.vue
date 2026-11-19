<template>
  <div class="condition-list-editor">
    <div v-for="(item, idx) in value" :key="idx" class="condition-item">
      <el-select :value="item.type" size="mini" class="condition-type" @change="handleTypeChange(idx, $event)">
        <el-option :label="actionLabel" value="action" />
        <el-option :label="caseLabel" value="ref_case" />
      </el-select>
      <el-input
        v-if="item.type === 'action'"
        :value="item.content"
        size="mini"
        class="condition-value"
        :placeholder="actionPlaceholder"
        @input="updateItem(idx, 'content', $event)"
      />
      <el-select
        v-else
        :value="item.case_id"
        size="mini"
        filterable
        class="condition-value"
        :placeholder="casePlaceholder"
        @change="updateItem(idx, 'case_id', $event)"
      >
        <el-option v-for="tc in options" :key="tc.id" :label="tc.title" :value="tc.id" />
      </el-select>
      <el-button type="text" icon="el-icon-delete" class="danger" @click="removeItem(idx)" />
    </div>
    <el-button type="text" icon="el-icon-plus" size="mini" @click="addItem">{{ addText }}</el-button>
  </div>
</template>

<script>
export default {
  name: 'ConditionListEditor',
  props: {
    value: { type: Array, default: () => [] },
    options: { type: Array, default: () => [] },
    actionLabel: { type: String, default: '' },
    caseLabel: { type: String, default: '' },
    actionPlaceholder: { type: String, default: '' },
    casePlaceholder: { type: String, default: '' },
    addText: { type: String, default: '' }
  },
  methods: {
    emit(items) {
      this.$emit('input', items)
    },
    addItem() {
      this.emit([...this.value, { type: 'action', content: '' }])
    },
    removeItem(index) {
      const next = this.value.slice()
      next.splice(index, 1)
      this.emit(next)
    },
    handleTypeChange(index, type) {
      const next = this.value.slice()
      next[index] = type === 'ref_case'
        ? { type: 'ref_case', case_id: null }
        : { type: 'action', content: '' }
      this.emit(next)
    },
    updateItem(index, key, val) {
      const next = this.value.slice()
      next[index] = { ...next[index], [key]: val }
      this.emit(next)
    }
  }
}
</script>

<style lang="scss" scoped>
.condition-list-editor {
  .condition-item {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 6px;
  }

  .condition-type {
    flex-shrink: 0;
    width: 110px;
  }

  .condition-value {
    flex: 1;
  }
}
</style>
