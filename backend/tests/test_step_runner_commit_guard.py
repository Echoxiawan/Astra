"""提交类动作的幂等边界测试。

提交/支付/删除等动作一旦执行就无法回滚。步骤级重试必须区分
“第一次根本没执行动作”和“已经执行但断言失败”，后者不允许重放。
"""

from types import SimpleNamespace

from app.core.execution.step_runner import StepRunner


class _Logger:
    def info(self, *args, **kwargs):
        pass

    def debug(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass


class _DB:
    def __init__(self):
        self.commits = 0

    def commit(self):
        self.commits += 1

    def refresh(self, value):
        pass


def _runner():
    runner = StepRunner.__new__(StepRunner)
    runner.ctx = SimpleNamespace(
        db=_DB(),
        logger=_Logger(),
        execution_device_id=1,
        action_trace=[],
    )
    runner._last_executed_actions = []
    return runner


def _step(action="点击确认提交订单"):
    return SimpleNamespace(
        id=1,
        step_order=1,
        action=action,
        expected_result="提交成功",
        expected_image_url=None,
    )


def _step_result():
    return SimpleNamespace(
        id=10,
        status="pending",
        error_message=None,
        finished_at=None,
        duration_ms=None,
    )


class TestCommitIntent:
    def test_submit_is_commit(self):
        assert StepRunner._is_commit_step("点击确认提交订单") is True

    def test_payment_is_commit(self):
        assert StepRunner._is_commit_step("输入金额后点击支付") is True

    def test_plain_login_is_not_commit(self):
        assert StepRunner._is_commit_step("点击登录按钮") is False

    def test_navigation_is_not_commit(self):
        assert StepRunner._is_commit_step("滑动到列表底部") is False


class TestCommitSideEffect:
    def test_input_only_does_not_block_retry(self):
        assert StepRunner._has_commit_side_effect(
            [{"action": "input", "text": "100"}]
        ) is False

    def test_click_is_treated_as_potential_commit(self):
        assert StepRunner._has_commit_side_effect([{"action": "click"}]) is True

    def test_explicit_mutation_class_commit_blocks_retry(self):
        assert StepRunner._has_commit_side_effect(
            [{"action": "wait", "mutation_class": "commit"}]
        ) is True

    def test_swipe_does_not_block_retry(self):
        assert StepRunner._has_commit_side_effect(
            [{"action": "swipe", "swipe_direction": "up"}]
        ) is False


class TestRetryGuard:
    def test_commit_step_does_not_retry_after_action_executed(self):
        runner = _runner()
        attempts = []

        def fake_once(step, step_result, attempt, previous_failure_feedback=None):
            attempts.append(attempt)
            runner._last_executed_actions = [
                {"action": "click", "locator": {"strategy": "id", "value": "submit"}}
            ]
            step_result.error_message = "[action] 断言失败"
            return False

        runner._execute_step_once = fake_once
        result = _step_result()

        assert runner._execute_step(_step(), result) is False
        assert attempts == [1]
        assert result.status == "failed"
        assert "commit_guard" in result.error_message

    def test_non_commit_step_still_retries(self):
        runner = _runner()
        attempts = []

        def fake_once(step, step_result, attempt, previous_failure_feedback=None):
            attempts.append(attempt)
            step_result.error_message = "[locator] 元素不存在"
            return False

        runner._execute_step_once = fake_once
        result = _step_result()

        assert runner._execute_step(_step("点击登录按钮"), result) is False
        assert attempts == [1, 2, 3]

    def test_commit_step_retries_when_no_action_was_executed(self):
        runner = _runner()
        attempts = []

        def fake_once(step, step_result, attempt, previous_failure_feedback=None):
            attempts.append(attempt)
            if attempt == 1:
                runner._last_executed_actions = []
                step_result.error_message = "[locator] 元素不存在"
                return False
            runner._last_executed_actions = [
                {"action": "click", "locator": {"strategy": "id", "value": "submit"}}
            ]
            return True

        runner._execute_step_once = fake_once
        result = _step_result()

        assert runner._execute_step(_step(), result) is True
        assert attempts == [1, 2]

    def test_commit_step_retries_after_only_input_executed(self):
        runner = _runner()
        attempts = []

        def fake_once(step, step_result, attempt, previous_failure_feedback=None):
            attempts.append(attempt)
            if attempt == 1:
                runner._last_executed_actions = [
                    {"action": "input", "text": "100"}
                ]
                step_result.error_message = "[action] 断言失败"
                return False
            runner._last_executed_actions = [
                {"action": "click", "locator": {"strategy": "id", "value": "submit"}}
            ]
            return True

        runner._execute_step_once = fake_once
        result = _step_result()

        assert runner._execute_step(_step(), result) is True
        assert attempts == [1, 2]
