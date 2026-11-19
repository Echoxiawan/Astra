import Vue from 'vue'
import VueRouter from 'vue-router'

Vue.use(VueRouter)

const routes = [
  {
    path: '/login',
    name: 'Login',
    component: () => import('@/views/Login.vue'),
    meta: { requiresAuth: false }
  },
  {
    path: '/',
    redirect: '/devices'
  },
  {
    path: '/devices',
    name: 'DeviceList',
    component: () => import('@/views/DeviceList.vue'),
    meta: { titleKey: 'pageTitle.deviceList', keepAlive: true, componentName: 'DeviceList' }
  },
  {
    path: '/device-groups',
    name: 'DeviceGroupList',
    component: () => import('@/views/DeviceGroupList.vue'),
    meta: { titleKey: 'pageTitle.deviceGroups', keepAlive: true, componentName: 'DeviceGroupList' }
  },
  {
    path: '/device-tags',
    name: 'DeviceTagList',
    component: () => import('@/views/DeviceTagList.vue'),
    meta: { titleKey: 'pageTitle.deviceTags', keepAlive: true, componentName: 'DeviceTagList' }
  },
  {
    path: '/appium-servers',
    name: 'AppiumServerList',
    component: () => import('@/views/AppiumServerList.vue'),
    meta: { titleKey: 'pageTitle.appiumServers', keepAlive: true, componentName: 'AppiumServerList' }
  },
  {
    path: '/apps',
    name: 'AppList',
    component: () => import('@/views/AppList.vue'),
    meta: { titleKey: 'pageTitle.appManage', keepAlive: true, componentName: 'AppList' }
  },
  {
    path: '/modules',
    name: 'ModuleList',
    component: () => import('@/views/ModuleList.vue'),
    meta: { titleKey: 'pageTitle.modules', keepAlive: true, componentName: 'ModuleList' }
  },
  {
    path: '/test-cases',
    name: 'TestCaseList',
    component: () => import('@/views/TestCaseList.vue'),
    meta: { titleKey: 'pageTitle.testCases', keepAlive: true, componentName: 'TestCaseList' }
  },
  {
    path: '/test-cases/new',
    name: 'TestCaseCreate',
    component: () => import('@/views/TestCaseEditor.vue'),
    meta: { titleKey: 'pageTitle.newTestCase', keepAlive: false, componentName: 'TestCaseEditor' }
  },
  {
    path: '/test-cases/recorded-draft',
    name: 'RecordedCaseDraft',
    component: () => import('@/views/RecordedCaseDraft.vue'),
    meta: { titleKey: 'pageTitle.recordedCaseDraft', keepAlive: false, componentName: 'RecordedCaseDraft' }
  },
  {
    path: '/test-cases/import-script',
    name: 'ScriptImportWizard',
    component: () => import('@/views/ScriptImportWizard.vue'),
    meta: { titleKey: 'pageTitle.importScript', keepAlive: false, componentName: 'ScriptImportWizard' }
  },
  {
    path: '/test-cases/:id/edit',
    name: 'TestCaseEdit',
    component: () => import('@/views/TestCaseEditor.vue'),
    meta: { titleKey: 'pageTitle.editTestCase', keepAlive: false, componentName: 'TestCaseEditor' }
  },
  {
    path: '/test-suites',
    name: 'TestSuiteList',
    component: () => import('@/views/TestSuiteList.vue'),
    meta: { titleKey: 'pageTitle.testSuites', keepAlive: true, componentName: 'TestSuiteList' }
  },
  {
    path: '/test-plans',
    name: 'TestPlanList',
    component: () => import('@/views/TestPlanList.vue'),
    meta: { titleKey: 'pageTitle.testPlans', keepAlive: true, componentName: 'TestPlanList' }
  },
  {
    path: '/plan-executions',
    name: 'PlanExecutionList',
    component: () => import('@/views/PlanExecutionList.vue'),
    meta: { titleKey: 'pageTitle.planExecutions', keepAlive: true, componentName: 'PlanExecutionList' }
  },
  {
    path: '/executions',
    name: 'ExecutionList',
    component: () => import('@/views/ExecutionConsole.vue'),
    meta: { titleKey: 'pageTitle.executions', keepAlive: true, componentName: 'ExecutionConsole' }
  },
  {
    path: '/executions/:id',
    name: 'ExecutionDetail',
    component: () => import('@/views/ExecutionDetail.vue'),
    meta: { titleKey: 'pageTitle.executionDetail', keepAlive: true, componentName: 'ExecutionDetail' }
  },
  {
    path: '/reports',
    name: 'ReportList',
    component: () => import('@/views/ReportMatrix.vue'),
    meta: { titleKey: 'pageTitle.reports', keepAlive: true, componentName: 'ReportMatrix' }
  },
  {
    path: '/reports/:id',
    name: 'ReportDetail',
    component: () => import('@/views/ReportMatrix.vue'),
    meta: { titleKey: 'pageTitle.reportDetail', keepAlive: true, componentName: 'ReportMatrix' }
  },
  {
    path: '/operation-logs',
    name: 'OperationLogList',
    component: () => import('@/views/OperationLogList.vue'),
    meta: { titleKey: 'pageTitle.operationLogs', keepAlive: true, componentName: 'OperationLogList' }
  },
  {
    path: '/draft-cases',
    name: 'DraftCaseList',
    component: () => import('@/views/DraftCaseList.vue'),
    meta: { titleKey: 'pageTitle.draftCases', keepAlive: true, componentName: 'DraftCaseList' }
  },
  {
    path: '/settings',
    name: 'SystemSettings',
    component: () => import('@/views/SystemSettings.vue'),
    meta: { titleKey: 'pageTitle.settings', keepAlive: true, componentName: 'SystemSettings' }
  },
  {
    path: '/monitor',
    name: 'WorkerMonitor',
    component: () => import('@/views/WorkerMonitor.vue'),
    meta: { titleKey: 'pageTitle.workerMonitor', keepAlive: true, componentName: 'WorkerMonitor' }
  },
  {
    // Tab 刷新中间路由：先跳到这里再跳回目标，触发 keep-alive 组件重建
    // 不设置 title/componentName，addTab() 会自动忽略，不会生成新 tab
    path: '/redirect',
    name: 'Redirect',
    component: {
      // 内联组件：created 时立即跳到 query.to 指向的页面
      created () {
        const to = this.$route.query.to || '/'
        this.$router.replace(to)
      },
      render: h => h('div')
    },
    meta: { requiresAuth: true }
  }
]

const router = new VueRouter({
  mode: 'history',
  base: process.env.BASE_URL,
  routes
})

// 路由守卫 - 检查登录状态
router.beforeEach((to, from, next) => {
  const token = localStorage.getItem('token')
  const tokenExpires = localStorage.getItem('tokenExpires')

  // 检查 Token 是否存在且未过期
  const isLoggedIn = token && tokenExpires && Date.now() < parseInt(tokenExpires)

  // 访问登录页
  if (to.path === '/login') {
    if (isLoggedIn) {
      // 已登录，跳转到首页
      next('/devices')
    } else {
      next()
    }
    return
  }

  // 访问其他页面，检查是否需要认证
  if (to.meta.requiresAuth === false) {
    next()
    return
  }

  // 需要认证
  if (isLoggedIn) {
    next()
  } else {
    // 未登录，跳转到登录页
    next({
      path: '/login',
      query: { redirect: to.fullPath }
    })
  }
})

export default router
