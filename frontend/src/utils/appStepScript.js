/**
 * App Step Studio 导出脚本（PLAN）→ 平台 CASE 转换。
 *
 * 只在前端做“结构化映射与告警”，最终脚本由后端用当前模板渲染：
 * - 平台 CASE 是稳定契约，模板（数千行）由后端维护，前端不复制
 * - 这里产出的 CASE 会在提交时被后端再次校验，前端告警不代替后端裁决
 *
 * 兼容两代导出格式：
 * - 新格式：step.locator（单个定位器）+ 可选 assertion
 * - 旧格式：step.locators（多候选）+ coordinate 兜底
 */

export const IMPORTED_ELEMENT_ACTIONS = ['tap', 'click', 'input', 'type', 'long_press', 'swipe', 'scroll']

const SUPPORTED_STRATEGIES = new Set([
  'id',
  'accessibility id',
  'accessibility_id',
  'xpath',
  '-android uiautomator',
  '-ios predicate string',
  '-ios class chain',
  'class name',
  'class_name',
  'name',
  'resource-id',
  'content-desc',
  'android_uiautomator'
])

const COORDINATE_STRATEGIES = new Set(['coordinate', 'coordinates', 'point', 'bounds'])

const ACTION_LABEL = {
  tap: 'click',
  click: 'click',
  input: 'input',
  type: 'input',
  long_press: 'long_press',
  swipe: 'swipe',
  scroll: 'swipe',
  wait: 'wait',
  back: 'back',
  doubleTap: 'doubleTap',
  pinch: 'pinch'
}

function validatePlan(plan) {
  if (!plan || typeof plan !== 'object' || Array.isArray(plan)) {
    throw new Error('plan-invalid')
  }
  const platform = String(plan.platform || '').toLowerCase()
  if (!['android', 'ios'].includes(platform)) {
    throw new Error('platform-invalid')
  }
  if (!Array.isArray(plan.steps) || plan.steps.length === 0) {
    throw new Error('steps-empty')
  }
  return plan
}

/**
 * 从 .json（PLAN 本体）或 .py（App Step Studio 导出）中取出 PLAN。
 * .py 只做字符串常量提取，不执行任何代码。
 */
export function parsePlanFromText(text) {
  const raw = String(text || '').trim()
  if (!raw) throw new Error('plan-empty')

  if (raw.startsWith('{')) {
    try {
      return validatePlan(JSON.parse(raw))
    } catch (e) {
      if (e.message && e.message.startsWith('plan-')) throw e
      throw new Error('plan-parse-failed')
    }
  }

  const match = raw.match(/PLAN\s*=\s*json\.loads\(\s*("(?:[^"\\]|\\.)*")\s*\)/)
  if (!match) throw new Error('plan-not-found')

  let planText
  try {
    // 先按 JSON 字符串字面量解出内层 JSON 文本，再解析成对象
    planText = JSON.parse(match[1])
  } catch (e) {
    throw new Error('plan-parse-failed')
  }
  try {
    return validatePlan(JSON.parse(planText))
  } catch (e) {
    if (e.message && e.message.startsWith('plan-')) throw e
    throw new Error('plan-parse-failed')
  }
}

function normalizeLocator(locator) {
  if (!locator || typeof locator !== 'object') return null
  const strategy = String(locator.strategy || '').trim()
  const value = String(locator.value || '').trim()
  if (!strategy || !value) return null
  if (COORDINATE_STRATEGIES.has(strategy.toLowerCase())) return null
  if (!SUPPORTED_STRATEGIES.has(strategy.toLowerCase())) return null
  return { strategy, value }
}

function collectCandidates(rawStep) {
  const rawLocators = Array.isArray(rawStep.locators)
    ? rawStep.locators
    : (rawStep.locator ? [rawStep.locator] : [])
  return rawLocators
    .map((locator, originalIndex) => {
      const normalized = normalizeLocator(locator)
      return normalized ? { ...normalized, originalIndex } : null
    })
    .filter(Boolean)
}

function buildExplicitAssertion(raw, locator, value) {
  if (raw && typeof raw === 'object') {
    const condition = String(raw.condition || '').trim()
    const assertionLocator = normalizeLocator(raw.locator)
    if (condition && assertionLocator) {
      const assertion = { locator: assertionLocator, condition }
      if (raw.expected_value !== undefined && raw.expected_value !== null) {
        assertion.expected_value = raw.expected_value
      }
      if (raw.attribute) assertion.attribute = raw.attribute
      return assertion
    }
  }
  if (!locator || value === undefined || value === null || String(value) === '') {
    return null
  }
  return {
    locator,
    condition: 'text_contains',
    expected_value: String(value)
  }
}

/**
 * PLAN → CASE。`locatorSelections` 形如 { [stepIndex]: candidateIndex }，
 * 仅旧格式多候选时需要；新格式单定位器会忽略选择。
 * 返回值里 rows 供预览渲染，caseData 是提交给后端的 CASE。
 */
export function convertPlanToCase(plan, { locatorSelections = {} } = {}) {
  const platform = String(plan.platform || '').toLowerCase()
  const warningCounts = {
    multiLocator: 0,
    coordinateDropped: 0,
    noAssertion: 0,
    weakAssertion: 0,
    waitDegraded: 0,
    clearFirstIgnored: 0,
    swipeCoordinate: 0
  }

  const steps = Array.isArray(plan.steps) ? plan.steps : []
  const prepared = steps.map((rawStep, index) => {
    const kind = String(rawStep.action || '').trim().toLowerCase()
    const candidates = collectCandidates(rawStep)
    let selected = Number(locatorSelections[index] || 0)
    if (!Number.isInteger(selected) || selected < 0 || selected >= candidates.length) {
      selected = 0
    }
    return {
      rawStep,
      index,
      kind,
      candidates,
      selected,
      locator: candidates[selected]
        ? { strategy: candidates[selected].strategy, value: candidates[selected].value }
        : null
    }
  })

  // 默认断言优先使用“下一步骤的首个定位器”：点击/滑动后应能看到下一步目标。
  const nextLocatorAfter = startIndex => {
    for (let i = startIndex + 1; i < prepared.length; i += 1) {
      if (prepared[i].locator) return prepared[i].locator
    }
    return null
  }

  const rows = []
  const blockingIssues = []
  const caseSteps = []

  prepared.forEach(item => {
    const { rawStep, index, kind, candidates, selected, locator } = item
    const description = String(rawStep.description || '').trim() || `Step ${index + 1}`
    const warnings = []
    const stepBlocking = []
    const rawLocators = Array.isArray(rawStep.locators)
      ? rawStep.locators
      : (rawStep.locator ? [rawStep.locator] : [])

    if (
      rawStep.coordinate ||
      rawLocators.some(entry => entry && COORDINATE_STRATEGIES.has(String(entry.strategy || '').toLowerCase()))
    ) {
      warningCounts.coordinateDropped += 1
      warnings.push('coordinateDropped')
    }
    if (candidates.length > 1) {
      warningCounts.multiLocator += 1
      warnings.push('multiLocator')
    }

    const actions = []
    const hasExplicitAssertion = Boolean(
      rawStep.assertion && typeof rawStep.assertion === 'object' && rawStep.assertion.condition
    )
    let assertion = buildExplicitAssertion(rawStep.assertion, locator, rawStep.value)
    let assertionDefault = Boolean(assertion && !hasExplicitAssertion)
    let assertionWeak = false

    if (['tap', 'click', 'input', 'type', 'long_press', 'swipe', 'scroll'].includes(kind) && !locator) {
      stepBlocking.push({ code: kind === 'swipe' || kind === 'scroll' ? 'swipeNoLocator' : 'noLocator' })
    } else if (['tap', 'click'].includes(kind)) {
      actions.push({ action: 'click', locator })
    } else if (['input', 'type'].includes(kind)) {
      actions.push({ action: 'input', locator, text: String(rawStep.value === undefined ? '' : rawStep.value) })
      if (rawStep.clearFirst === false) {
        warningCounts.clearFirstIgnored += 1
        warnings.push('clearFirstIgnored')
      }
    } else if (kind === 'long_press') {
      actions.push({
        action: 'long_press',
        locator,
        duration_ms: Number(rawStep.duration || 800)
      })
    } else if (kind === 'swipe' || kind === 'scroll') {
      const direction = String(rawStep.direction || 'up').toLowerCase()
      actions.push({
        action: 'swipe',
        locator,
        swipe_direction: ['up', 'down', 'left', 'right'].includes(direction) ? direction : 'up'
      })
      if (rawStep.start && rawStep.end) {
        warningCounts.swipeCoordinate += 1
        warnings.push('swipeCoordinate')
      }
    } else if (kind === 'wait') {
      const duration = Number(rawStep.timeout || 1000)
      actions.push({ action: 'wait', duration_ms: duration > 0 ? duration : 1000 })
      warningCounts.waitDegraded += 1
      warnings.push('waitDegraded')
    } else {
      stepBlocking.push({ code: 'unsupportedAction', action: ACTION_LABEL[kind] || kind || '-' })
    }

    // 没有显式断言时补“默认断言”，避免步骤完全没有判定
    if (!assertion && actions.length) {
      if (['input', 'type'].includes(kind) && locator && rawStep.value !== undefined && String(rawStep.value) !== '') {
        assertion = { locator, condition: 'text_contains', expected_value: String(rawStep.value) }
        assertionDefault = true
      } else if (['tap', 'click', 'long_press', 'swipe', 'scroll'].includes(kind)) {
        const following = nextLocatorAfter(index)
        if (following) {
          assertion = { locator: following, condition: 'visible' }
          assertionDefault = true
        } else if (locator) {
          // 最后一步没有下一步目标：退回当前元素可见，判定力较弱
          assertion = { locator, condition: 'visible' }
          assertionDefault = true
          assertionWeak = true
          warningCounts.weakAssertion += 1
          warnings.push('weakAssertion')
        }
      }
    }

    if (!assertion) {
      warningCounts.noAssertion += 1
      warnings.push('noAssertion')
    }

    if (stepBlocking.length) {
      stepBlocking.forEach(entry => {
        blockingIssues.push({ index: index + 1, description, ...entry })
      })
    } else {
      caseSteps.push({
        phase: 'main',
        step_order: caseSteps.length + 1,
        description,
        actions,
        assertion
      })
    }

    rows.push({
      index,
      description,
      action: ACTION_LABEL[kind] || kind || '-',
      candidates,
      selected,
      assertion,
      assertionDefault,
      assertionWeak,
      warnings,
      blocking: stepBlocking
    })
  })

  return {
    platform,
    caseData: {
      platform,
      steps: caseSteps,
      runtime: {
        reinstall_app: Boolean(plan.settings && plan.settings.reinstallApp),
        handle_permissions: false,
        wait_seconds: 10,
        launch_arguments: []
      }
    },
    rows,
    blockingIssues,
    warningCounts
  }
}
