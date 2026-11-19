"""前置系统步骤与意图覆盖的回归测试。

覆盖旧实现的两个明确缺陷：
1. 系统步骤按 dict 首个命中返回，导致“打开链接”被 launch 抢占、
   “安装并启动”只执行安装；
2. 意图匹配只检查动作类型是否存在，导致“点击 A 然后点击 B”执行一半
   就被判定完成并写入缓存。
"""

from app.core.app_precondition_executor import AppPreconditionExecutor


def _executor() -> AppPreconditionExecutor:
    return AppPreconditionExecutor.__new__(AppPreconditionExecutor)


class TestSystemStepDetection:
    def test_open_url_is_scheme_not_launch(self):
        assert _executor()._detect_system_steps("打开链接 myapp://home") == ["scheme"]

    def test_install_and_launch_runs_both(self):
        assert _executor()._detect_system_steps("安装并启动 APP") == [
            "install",
            "launch",
        ]

    def test_restart_does_not_also_launch(self):
        assert _executor()._detect_system_steps("重新启动应用") == ["restart"]

    def test_wait_ready_takes_precedence_over_fixed_wait(self):
        assert _executor()._detect_system_steps("等待 5 秒后等待开屏") == ["wait_ready"]

    def test_detect_system_step_keeps_backward_compatible_order(self):
        assert _executor()._detect_system_step("卸载并重新安装应用") == "uninstall"


class TestIntentCoverage:
    def test_two_click_clauses_require_two_actions(self):
        assert (
            AppPreconditionExecutor._required_action_count("点击登录然后点击确认")
            == 2
        )

    def test_wait_clause_does_not_count_as_business_action(self):
        assert (
            AppPreconditionExecutor._required_action_count("点击登录，等待 3 秒")
            == 1
        )

    def test_single_click_step_requires_one_action(self):
        assert (
            AppPreconditionExecutor._required_action_count("找到Log in按钮点击")
            == 1
        )

    def test_partial_action_covers_kind_but_not_full_intent(self):
        step = "点击登录然后点击确认"
        partial = {"action": "click", "locator": {"strategy": "id", "value": "login"}}
        assert AppPreconditionExecutor._action_covers_required_kinds(step, partial)
        assert not AppPreconditionExecutor._action_matches_step_intent(step, partial)
        assert not AppPreconditionExecutor._intent_satisfied(step, [partial])

    def test_two_clicks_satisfy_intent(self):
        step = "点击登录然后点击确认"
        first = {"action": "click", "locator": {"strategy": "id", "value": "login"}}
        second = {"action": "click", "locator": {"strategy": "id", "value": "confirm"}}
        assert AppPreconditionExecutor._intent_satisfied(step, [first, second])

    def test_partial_feedback_lists_completed_actions(self):
        step = "点击登录然后点击确认"
        first = {"action": "click", "locator": {"strategy": "id", "value": "login"}}
        feedback = AppPreconditionExecutor._partial_intent_feedback(step, [first])
        assert "login" in feedback
        assert "禁止重复已完成动作" in feedback
