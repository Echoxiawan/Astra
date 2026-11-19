"""
飞书Webhook通知服务
"""
import httpx
from typing import Optional, Dict, Any

from app.core.logger import get_logger

logger = get_logger()


class FeishuService:
    """飞书消息推送服务"""
    
    def __init__(self, webhook_url: str):
        self.webhook_url = webhook_url
    
    async def send_test_report(
        self,
        plan_name: str,
        execution_id: int,
        total_cases: int,
        passed_cases: int,
        failed_cases: int,
        skipped_cases: int,
        total_devices: int,
        skipped_devices: Optional[list] = None,
        report_url: Optional[str] = None,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        triggered_by: Optional[str] = None,
    ) -> bool:
        """发送测试报告到飞书"""
        
        # 跳过表示用例未执行，不应稀释实际执行用例的通过率。全跳过时没有
        # 可评价样本，通过率按 0 展示，并由“全部跳过”状态明确说明。
        executed_cases = passed_cases + failed_cases
        pass_rate = (
            round(passed_cases / executed_cases * 100, 2)
            if executed_cases > 0
            else 0
        )
        
        # 状态标签
        if total_cases == 0:
            status_text = "⚪ 无可统计用例"
            status_color = "orange"
        elif failed_cases == 0 and passed_cases == 0 and skipped_cases > 0:
            status_text = "⏭️ 全部跳过"
            status_color = "orange"
        elif failed_cases == 0:
            status_text = "✅ 全部通过"
            status_color = "green"
        elif passed_cases == 0:
            status_text = "❌ 全部失败"
            status_color = "red"
        else:
            status_text = "⚠️ 部分通过"
            status_color = "orange"
        
        # 构建消息内容
        elements = [
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": f"**测试计划**: {plan_name}\n**执行ID**: {execution_id}" + (
                        f"\n**执行者**: {triggered_by}" if triggered_by else ""
                    )
                }
            },
            {
                "tag": "hr"
            },
            {
                "tag": "div",
                "fields": [
                    {
                        "is_short": True,
                        "text": {
                            "tag": "lark_md",
                            "content": f"**总用例数**: {total_cases}"
                        }
                    },
                    {
                        "is_short": True,
                        "text": {
                            "tag": "lark_md",
                            "content": f"**通过率**: {pass_rate}%"
                        }
                    },
                    {
                        "is_short": True,
                        "text": {
                            "tag": "lark_md",
                            "content": f"**✅ 通过**: {passed_cases}"
                        }
                    },
                    {
                        "is_short": True,
                        "text": {
                            "tag": "lark_md",
                            "content": f"**❌ 失败**: {failed_cases}"
                        }
                    },
                    {
                        "is_short": True,
                        "text": {
                            "tag": "lark_md",
                            "content": f"**⏭️ 跳过**: {skipped_cases}"
                        }
                    },
                    {
                        "is_short": True,
                        "text": {
                            "tag": "lark_md",
                            "content": f"**📱 设备数**: {total_devices}"
                        }
                    }
                ]
            }
        ]

        # 添加时间信息
        time_fields = []
        if start_time:
            time_fields.append({
                "is_short": False,
                "text": {
                    "tag": "lark_md",
                    "content": f"**🕒 开始时间**: {start_time}"
                }
            })
        if end_time:
            time_fields.append({
                "is_short": False,
                "text": {
                    "tag": "lark_md",
                    "content": f"**🕒 结束时间**: {end_time}"
                }
            })
        
        if time_fields:
            elements.append({
                "tag": "div",
                "fields": time_fields
            })
        
        # 添加跳过设备信息
        if skipped_devices:
            skipped_text = "\n".join([
                f"- {d.get('device_name', '未知设备')} ({d.get('platform', 'unknown')}): {self._get_reason_text(d.get('reason', 'unknown'))}"
                for d in skipped_devices
            ])
            elements.append({
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": f"**⚠️ 未执行设备**:\n{skipped_text}"
                }
            })
        
        # 添加报告链接
        if report_url:
            elements.append({
                "tag": "action",
                "actions": [
                    {
                        "tag": "button",
                        "text": {
                            "tag": "plain_text",
                            "content": "查看详细报告"
                        },
                        "type": "primary",
                        "url": report_url
                    }
                ]
            })
        
        # 飞书卡片消息
        message = {
            "msg_type": "interactive",
            "card": {
                "header": {
                    "title": {
                        "tag": "plain_text",
                        "content": f"🧪 测试执行完成 - {status_text}"
                    },
                    "template": status_color
                },
                "elements": elements
            }
        }
        
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    self.webhook_url,
                    json=message,
                    timeout=10.0
                )
                
                if response.status_code == 200:
                    result = response.json()
                    if result.get("code") == 0 or result.get("StatusCode") == 0:
                        logger.info(f"飞书通知发送成功: 执行ID {execution_id}")
                        return True
                    else:
                        logger.warning(f"飞书通知发送失败: {result}")
                        return False
                else:
                    logger.warning(f"飞书通知HTTP错误: {response.status_code}")
                    return False
                    
        except Exception as e:
            logger.error(f"飞书通知发送异常: {e}")
            return False
    
    def _get_reason_text(self, reason: str) -> str:
        """获取原因的中文描述"""
        reason_map = {
            "offline": "设备离线",
            "busy": "设备繁忙",
            "not_found": "设备不存在"
        }
        return reason_map.get(reason, reason)


def send_test_report_sync(
    webhook_url: str,
    plan_name: str,
    execution_id: int,
    total_cases: int,
    passed_cases: int,
    failed_cases: int,
    skipped_cases: int,
    total_devices: int,
    skipped_devices: Optional[list] = None,
    report_url: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    triggered_by: Optional[str] = None,
) -> bool:
    """同步方式发送飞书消息（用于 Celery 任务）"""
    import asyncio
    
    async def _send():
        service = FeishuService(webhook_url)
        return await service.send_test_report(
            plan_name=plan_name,
            execution_id=execution_id,
            total_cases=total_cases,
            passed_cases=passed_cases,
            failed_cases=failed_cases,
            skipped_cases=skipped_cases,
            total_devices=total_devices,
            skipped_devices=skipped_devices,
            report_url=report_url,
            start_time=start_time,
            end_time=end_time,
            triggered_by=triggered_by,
        )
    
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    
    if loop and loop.is_running():
        logger.warning("飞书通知在运行中的事件循环中触发，已改为后台任务发送")
        loop.create_task(_send())
        return True
    
    return asyncio.run(_send())
