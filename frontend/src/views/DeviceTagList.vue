<template>
  <div class="modern-ui-page device-tag-list">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <h1>{{ $t('deviceTag.title') }}</h1>
        </div>
        <div class="header-actions">
          <el-button type="primary" icon="el-icon-plus" size="small" @click="showDialog()" shadow>{{ $t('deviceTag.addTag') }}</el-button>
        </div>
      </div>

      <div class="page-card">
        <el-table :data="tags" v-loading="loading" style="width: 100%" class="start-table">
          <el-table-column prop="id" :label="$t('common.id')" width="80" align="center">
             <template slot-scope="scope">
                <span class="text-muted">#{{ scope.row.id }}</span>
             </template>
          </el-table-column>
          
          <el-table-column prop="name" :label="$t('deviceTag.tagName')" show-overflow-tooltip min-width="150">
            <template slot-scope="scope">
              <div style="display: flex; align-items: center;">
                <span 
                  class="color-dot" 
                  :style="{ backgroundColor: scope.row.color || '#409EFF' }"
                ></span>
                <span style="font-weight: 500;">{{ scope.row.name }}</span>
              </div>
            </template>
          </el-table-column>
          
          <el-table-column prop="description" :label="$t('common.description')" show-overflow-tooltip min-width="200">
             <template slot-scope="scope">
               <span v-if="scope.row.description" style="color: #606266;">{{ scope.row.description }}</span>
               <span v-else class="text-muted">-</span>
             </template>
          </el-table-column>
          
          <el-table-column prop="device_count" :label="$t('deviceGroup.deviceCount')" width="120" align="center">
            <template slot-scope="scope">
              <el-tag size="small" type="info" effect="plain" style="border: none; background: #f4f4f5;">
                {{ scope.row.device_count || 0 }}
              </el-tag>
            </template>
          </el-table-column>
          
          <el-table-column prop="created_at" :label="$t('common.createTime')" width="180">
            <template slot-scope="scope">
              <span class="text-muted">{{ formatDate(scope.row.created_at) }}</span>
            </template>
          </el-table-column>
          
          <el-table-column :label="$t('common.actions')" width="180" align="center" fixed="right">
            <template slot-scope="scope">
              <div class="action-group">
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

    <el-dialog :title="dialogTitle" :visible.sync="dialogVisible" width="500px" custom-class="modern-dialog" append-to-body>
      <el-form :model="form" :rules="rules" ref="form" label-width="80px" size="small">
        <el-form-item :label="$t('common.name')" prop="name">
          <el-input v-model="form.name" :placeholder="$t('deviceTag.pleaseInputTagName')" />
        </el-form-item>
        <el-form-item :label="$t('deviceTag.tagColor')" prop="color">
          <div style="display: flex; align-items: center;">
             <el-color-picker v-model="form.color" show-alpha size="small" />
             <span style="margin-left: 12px; font-family: monospace; color: #909399;">{{ form.color || '#409EFF' }}</span>
          </div>
        </el-form-item>
        <el-form-item :label="$t('common.description')" prop="description">
          <el-input v-model="form.description" type="textarea" :rows="3" :placeholder="$t('common.description')" resize="none" />
        </el-form-item>
      </el-form>
      <span slot="footer">
        <el-button @click="dialogVisible = false" size="small">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" @click="handleSubmit" :loading="submitting" size="small">{{ $t('common.confirm') }}</el-button>
      </span>
    </el-dialog>
  </div>
</template>

<script>
import { getDeviceTags, createDeviceTag, updateDeviceTag, deleteDeviceTag } from '@/api/devices'

export default {
  name: 'DeviceTagList',
  data() {
    return {
      loading: false,
      submitting: false,
      tags: [],
      total: 0,
      page: 1,
      pageSize: 20,
      dialogVisible: false,
      editingId: null,
      form: {
        name: '',
        color: '#409EFF',
        description: ''
      },
      rules: {
        name: [{ required: true, message: this.$t('deviceTag.pleaseInputTagName'), trigger: 'blur' }]
      }
    }
  },
  computed: {
    dialogTitle() {
      return this.editingId ? this.$t('deviceTag.editTag') : this.$t('deviceTag.addTag')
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
        const res = await getDeviceTags(params)
        this.tags = res.items || []
        this.total = res.total || 0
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
        this.form = { 
          name: row.name, 
          color: row.color || '#409EFF',
          description: row.description || ''
        }
      } else {
        this.editingId = null
        this.form = { name: '', color: '#409EFF', description: '' }
      }
      this.dialogVisible = true
      this.$nextTick(() => {
        this.$refs.form?.clearValidate()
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
        if (this.editingId) {
          await updateDeviceTag(this.editingId, this.form)
          this.$message.success(this.$t('device.updateSuccess'))
        } else {
          await createDeviceTag(this.form)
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
        await this.$confirm(this.$t('deviceTag.confirmDelete'), this.$t('common.warning'), { type: 'warning' })
        await deleteDeviceTag(row.id)
        this.$message.success(this.$t('device.deleteSuccess'))
        this.loadData()
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    },
    formatDate(date) {
      if (!date) return '-'
      const locale = this.$i18n.locale === 'zh' ? 'zh-CN' : 'en-US'
      return new Date(date).toLocaleString(locale)
    }
  }
}
</script>

<style lang="scss" scoped>
/* Most styles handled by modern-ui.scss */

.color-dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  margin-right: 8px;
  display: inline-block;
  box-shadow: 0 0 4px rgba(0,0,0,0.1);
}

</style>
