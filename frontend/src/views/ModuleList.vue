<template>
  <div class="modern-ui-page module-list">
    <div class="main-container">
      <div class="page-header">
        <div class="header-left">
          <h1>{{ $t('module.title') }}</h1>
          <el-input 
            v-model="filterText" 
            :placeholder="$t('module.searchPlaceholder')" 
            prefix-icon="el-icon-search"
            clearable
            class="tech-input"
            style="width: 280px;"
            size="small"
          />
        </div>
        <div class="header-actions">
          <el-select 
            v-model="selectedAppId" 
            :placeholder="$t('module.selectApp')" 
            clearable 
            @change="loadData" 
            size="small"
            style="width: 200px; margin-right: 16px;"
          >
            <el-option v-for="app in apps" :key="app.id" :label="app.name" :value="app.id" />
          </el-select>
          <el-button type="primary" icon="el-icon-plus" size="small" @click="showDialog()" :disabled="!selectedAppId" shadow>{{ $t('module.addModule') }}</el-button>
        </div>
      </div>

      <div class="page-card" v-loading="loading">
        <el-alert v-if="!selectedAppId" :title="$t('module.pleaseSelectApp')" type="info" center :closable="false" show-icon style="margin-bottom: 20px;" />
        
        <div v-else>
          <el-table
            :data="filterData"
            row-key="id"
            :tree-props="{children: 'children', hasChildren: 'hasChildren'}"
            default-expand-all
            size="medium"
            style="width: 100%"
            class="start-table"
          >
            <el-table-column prop="name" :label="$t('module.moduleName')" show-overflow-tooltip min-width="240">
              <template slot-scope="scope">
                <i class="el-icon-folder-opened" style="color: #409EFF; margin-right: 8px; font-size: 16px;" v-if="scope.row.children && scope.row.children.length"></i>
                <i class="el-icon-document" style="color: #C0C4CC; margin-right: 8px; font-size: 16px;" v-else></i>
                <span style="font-weight: 500; color: #303133;">{{ scope.row.name }}</span>
              </template>
            </el-table-column>
            
            <el-table-column prop="code" :label="$t('module.code')" width="180">
              <template slot-scope="scope">
                <span v-if="scope.row.code" class="tech-tag">{{ scope.row.code }}</span>
                <span v-else class="text-muted">-</span>
              </template>
            </el-table-column>
            
            <el-table-column prop="sort_order" :label="$t('module.sortOrder')" width="100" align="center">
              <template slot-scope="scope">
                <span class="order-badge">{{ scope.row.sort_order }}</span>
              </template>
            </el-table-column>
            
            <el-table-column prop="description" :label="$t('common.description')" show-overflow-tooltip min-width="220">
              <template slot-scope="scope">
                <span v-if="scope.row.description" style="color: #909399;">{{ scope.row.description }}</span>
                <span v-else class="text-muted">-</span>
              </template>
            </el-table-column>
            
            <el-table-column :label="$t('common.actions')" show-overflow-tooltip min-width="240" align="center" fixed="right">
              <template slot-scope="scope">
                <div class="action-group">
                  <el-button type="text" size="small" icon="el-icon-edit" @click="showDialog(scope.row)">{{ $t('common.edit') }}</el-button>
                  <el-divider direction="vertical"></el-divider>
                  <el-button type="text" size="small" icon="el-icon-plus" @click="showDialog(null, scope.row.id)">{{ $t('module.childModule') }}</el-button>
                  <el-divider direction="vertical"></el-divider>
                  <el-button type="text" size="small" class="danger" icon="el-icon-delete" @click="handleDelete(scope.row)">{{ $t('common.delete') }}</el-button>
                </div>
              </template>
            </el-table-column>
          </el-table>
          
          <el-empty v-if="filterData.length === 0 && !loading" :description="$t('common.noData')" :image-size="120" />
        </div>
      </div>
    </div>

    <el-dialog :title="dialogTitle" :visible.sync="dialogVisible" width="500px" append-to-body custom-class="modern-dialog">
      <el-form :model="form" :rules="rules" ref="form" label-width="100px" size="small">
        <el-form-item :label="$t('module.moduleName')" prop="name">
          <el-input v-model="form.name" :placeholder="$t('module.pleaseInputModuleName')" />
        </el-form-item>
        <el-form-item :label="$t('module.code')" prop="code">
          <el-input v-model="form.code" :placeholder="$t('module.codeOptional')" />
        </el-form-item>
        <el-form-item :label="$t('module.parentModule')">
          <el-cascader
            v-model="form.parent_path"
            :options="parentOptions"
            :props="{ checkStrictly: true, value: 'id', label: 'name', children: 'children' }"
            clearable
            :placeholder="$t('module.selectParent')"
            style="width: 100%;"
          />
        </el-form-item>
        <el-form-item :label="$t('module.sortOrder')" prop="sort_order">
          <el-input-number v-model="form.sort_order" :min="0" :max="999" controls-position="right" style="width: 100%;" />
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
import { getApps } from '@/api/apps'
import { getModuleTree, createModule, updateModule, deleteModule } from '@/api/modules'

export default {
  name: 'ModuleList',
  data() {
    return {
      loading: false,
      submitting: false,
      apps: [],
      selectedAppId: null,
      treeData: [],
      filterText: '',
      dialogVisible: false,
      editingId: null,
      form: {
        name: '',
        code: '',
        description: '',
        parent_path: [],
        sort_order: 0
      },
      rules: {
        name: [{ required: true, message: this.$t('module.pleaseInputModuleName'), trigger: 'blur' }]
      }
    }
  },
  computed: {
    dialogTitle() {
      return this.editingId ? this.$t('module.editModule') : this.$t('module.addModule')
    },
    parentOptions() {
      if (!this.editingId) return this.treeData
      return this.filterTree(this.treeData, this.editingId)
    },
    filterData() {
      if (!this.filterText) return this.treeData
      
      const filter = (nodes) => {
        const result = []
        for (const node of nodes) {
          const match = node.name.toLowerCase().includes(this.filterText.toLowerCase()) || 
                       (node.code && node.code.toLowerCase().includes(this.filterText.toLowerCase()))
          
          if (match) {
            result.push(node)
          } else if (node.children && node.children.length) {
            const children = filter(node.children)
            if (children.length) {
              result.push({ ...node, children })
            }
          }
        }
        return result
      }
      
      return filter(this.treeData)
    }
  },
  created() {
    this.loadApps()
  },
  methods: {
    async loadApps() {
      try {
        const res = await getApps({ limit: 100 })
        this.apps = res.items || []
        if (this.apps.length > 0) {
          this.selectedAppId = this.apps[0].id
          this.loadData()
        }
      } catch (e) {
        console.error('加载应用列表失败', e)
      }
    },
    async loadData() {
      if (!this.selectedAppId) {
        this.treeData = []
        return
      }
      this.loading = true
      try {
        const res = await getModuleTree(this.selectedAppId)
        this.treeData = res || []
      } catch (e) {
        console.error('加载模块树失败', e)
        this.treeData = []
      } finally {
        this.loading = false
      }
    },
    showDialog(row, parentId = null) {
      if (row) {
        this.editingId = row.id
        this.form = {
          name: row.name,
          code: row.code || '',
          description: row.description || '',
          parent_path: row.parent_id ? this.findParentPath(this.treeData, row.parent_id) : [],
          sort_order: row.sort_order || 0
        }
      } else {
        this.editingId = null
        this.form = {
          name: '',
          code: '',
          description: '',
          parent_path: parentId ? this.findParentPath(this.treeData, parentId) : [],
          sort_order: 0
        }
      }
      this.dialogVisible = true
      this.$nextTick(() => {
        this.$refs.form?.clearValidate()
      })
    },
    findParentPath(tree, targetId, path = []) {
      for (const node of tree) {
        const newPath = [...path, node.id]
        if (node.id === targetId) {
          return newPath
        }
        if (node.children && node.children.length) {
          const found = this.findParentPath(node.children, targetId, newPath)
          if (found.length) return found
        }
      }
      return []
    },
    filterTree(tree, excludeId) {
      return tree
        .filter(node => node.id !== excludeId)
        .map(node => ({
          ...node,
          children: node.children ? this.filterTree(node.children, excludeId) : []
        }))
    },
    async handleSubmit() {
      try {
        await this.$refs.form.validate()
      } catch {
        return
      }

      this.submitting = true
      try {
        const parentId = this.form.parent_path.length > 0 
          ? this.form.parent_path[this.form.parent_path.length - 1] 
          : null
        
        const payload = {
          name: this.form.name,
          code: this.form.code || null,
          description: this.form.description || null,
          parent_id: parentId,
          sort_order: this.form.sort_order,
          app_id: this.selectedAppId
        }

        if (this.editingId) {
          await updateModule(this.editingId, payload)
          this.$message.success(this.$t('common.updateSuccess'))
        } else {
          await createModule(payload)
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
        const hasChildren = row.children && row.children.length > 0
        const msg = hasChildren 
          ? this.$t('module.hasChildrenWarning')
          : this.$t('module.confirmDelete')
        await this.$confirm(msg, this.$t('common.warning'), { type: 'warning' })
        await deleteModule(row.id)
        this.$message.success(this.$t('common.deleteSuccess'))
        this.loadData()
      } catch (e) {
        if (e !== 'cancel') {
          console.error(e)
        }
      }
    }
  }
}
</script>

<style lang="scss" scoped>
/* Most styles are handled by .modern-ui-page in modern-ui.scss */
/* We only add file-specific adjustments here */

</style>
