from unittest.mock import AsyncMock, Mock

import pytest

from app.services.feishu_service import FeishuService


class _AsyncClientContext:
    def __init__(self, response):
        self.client = AsyncMock()
        self.client.post.return_value = response

    async def __aenter__(self):
        return self.client

    async def __aexit__(self, exc_type, exc, traceback):
        return False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("passed", "failed", "skipped", "expected_rate"),
    [
        (8, 2, 5, "80.0%"),
        (3, 0, 7, "100.0%"),
        (0, 0, 10, "0%"),
    ],
)
async def test_report_pass_rate_excludes_skipped_cases(
    monkeypatch, passed, failed, skipped, expected_rate
):
    response = Mock()
    response.status_code = 200
    response.json.return_value = {"code": 0}
    context = _AsyncClientContext(response)
    monkeypatch.setattr(
        "app.services.feishu_service.httpx.AsyncClient",
        lambda: context,
    )

    sent = await FeishuService("https://example.invalid/webhook").send_test_report(
        plan_name="统计口径测试",
        execution_id=1,
        total_cases=passed + failed + skipped,
        passed_cases=passed,
        failed_cases=failed,
        skipped_cases=skipped,
        total_devices=1,
    )

    assert sent is True
    message = context.client.post.await_args.kwargs["json"]
    fields = message["card"]["elements"][2]["fields"]
    pass_rate_field = next(
        field["text"]["content"]
        for field in fields
        if "通过率" in field["text"]["content"]
    )
    assert pass_rate_field == f"**通过率**: {expected_rate}"
