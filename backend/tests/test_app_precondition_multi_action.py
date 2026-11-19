"""前置条件“一个步骤多个操作”的兼容性测试。

旧用例允许在一个前置步骤里写“点击登录、输入账号、输入密码、提交”。
闭环修复必须保证这类步骤能在一次执行中完成，而不是被 3 次尝试卡在
第 3 个动作。
"""

from types import SimpleNamespace

from app.core.app_precondition_executor import (
    AppPreconditionExecutor,
    PreconditionContext,
)


class _Logger:
    def info(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass


def _build_executor(monkeypatch, responses):
    executed = []
    saved = []
    cache = SimpleNamespace(
        get_cache=lambda **kwargs: None,
        save_cache=lambda **kwargs: saved.append(kwargs),
        delete_cache=lambda *args: None,
    )
    context = PreconditionContext(
        db=SimpleNamespace(),
        driver=SimpleNamespace(),
        executor=SimpleNamespace(),
        ai_service=SimpleNamespace(),
        app=SimpleNamespace(id=1, name="测试应用"),
        app_version=SimpleNamespace(),
        device=SimpleNamespace(id=2),
        platform="android",
        bundle_id="com.example.app",
        logger=_Logger(),
    )
    executor = AppPreconditionExecutor(context)
    executor.cache_service = cache
    iterator = iter(responses)
    monkeypatch.setattr(executor, "_call_ai", lambda step: next(iterator))
    monkeypatch.setattr(
        executor,
        "_execute_action",
        lambda action: executed.append(action) or True,
    )
    monkeypatch.setattr(executor, "_wait_for_page_stable", lambda **kwargs: "")
    return executor, executed, saved


def test_four_actions_complete_in_one_attempt(monkeypatch):
    actions = [
        {"action": "click", "locator": {"strategy": "id", "value": "login"}},
        {
            "action": "input",
            "text": "user",
            "locator": {"strategy": "id", "value": "username"},
        },
        {
            "action": "input",
            "text": "pass",
            "locator": {"strategy": "id", "value": "password"},
        },
        {"action": "click", "locator": {"strategy": "id", "value": "submit"}},
    ]
    executor, executed, saved = _build_executor(monkeypatch, actions)

    assert (
        executor._execute_step("点击登录、输入账号、输入密码、提交") is True
    )
    assert executed == actions
    assert len(saved) == 1
    assert saved[0]["action_data"] == actions


def test_multi_action_step_accepts_array_response(monkeypatch):
    first = {"action": "click", "locator": {"strategy": "id", "value": "menu"}}
    rest = [
        {"action": "click", "locator": {"strategy": "id", "value": "trading"}},
        {"action": "input", "text": "100", "locator": {"strategy": "id", "value": "amount"}},
        {"action": "click", "locator": {"strategy": "id", "value": "submit"}},
    ]
    executor, executed, saved = _build_executor(
        monkeypatch, [first, rest]
    )

    assert (
        executor._execute_step("点击菜单、点击交易、输入数量、提交") is True
    )
    assert executed == [first, rest]
    # 缓存必须是扁平动作列表，回放时才能逐个执行；嵌套数组会被执行器
    # 当成一个动作对象。
    assert saved[0]["action_data"] == [first] + rest


def test_required_action_count_counts_submit_as_action(monkeypatch):
    assert (
        AppPreconditionExecutor._required_action_count(
            "点击登录、输入账号、输入密码、提交"
        )
        == 4
    )
