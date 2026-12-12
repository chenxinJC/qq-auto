"""任务注册表：把目录与执行器接起来。

目录（catalog）负责“有哪些任务、能不能做”，注册表负责“用哪个执行器去做”。
没有执行器的条目会生成一个 SkipTask，按 channel 输出对应的真实原因，
而不是像原项目那样造一个假请求然后报成功。
"""

from __future__ import annotations

from typing import Dict, List, Type

from ..catalog import CATALOG, TaskSpec
from ..config import Config
from .base import Context, STATUS_SKIP, Task, TaskResult
from .daily_sign_in import DailySignInTask, NightCardTask
from .level_info import LevelInfoTask
from .qzone import QzoneFeedTask, QzonePostTask

IMPLEMENTED: Dict[str, Type[Task]] = {
    "level_info": LevelInfoTask,
    "daily_sign_in": DailySignInTask,
    "night_card": NightCardTask,
    "browse_qzone_feeds": QzoneFeedTask,
    "publish_qzone_post": QzonePostTask,
}

SKIP_REASON = {
    "app": "需在 QQ App 内操作，HTTP 通道无法完成",
    "vip": "需要付费会员身份，脚本无法获得",
    "event": "限时活动，接口随时可能下线，未纳入每日流程",
    "auto": "登录行为自动累计，无需单独执行",
    "http": "接口尚未确认可用，需抓包更新后再启用",
}


class SkipTask(Task):
    """目录里有、但没有执行器的任务。"""

    def __init__(self, ctx: Context, spec: TaskSpec) -> None:
        super().__init__(ctx)
        self.spec = spec
        self.key = spec.key
        self.name = spec.name
        self.reward = spec.reward
        self.channel = spec.channel
        self.order = spec.order

    def run(self) -> TaskResult:
        reason = SKIP_REASON.get(self.spec.channel, "未实现")
        if self.spec.note:
            reason = f"{reason}（{self.spec.note}）"
        return self.result(STATUS_SKIP, reason)


def build_tasks(config: Config, ctx: Context) -> List[Task]:
    """按目录顺序生成任务列表，并应用 QQ_ONLY / QQ_SKIP 过滤。"""
    tasks: List[Task] = []
    for spec in CATALOG:
        if config.only and spec.key not in config.only:
            continue
        if spec.key in config.skip:
            continue
        executor = IMPLEMENTED.get(spec.key)
        if executor is not None:
            task = executor(ctx)
            # 目录是唯一事实来源，覆盖类里可能过期的文案
            task.name = spec.name
            task.reward = spec.reward
            task.order = spec.order
            tasks.append(task)
        else:
            tasks.append(SkipTask(ctx, spec))
    tasks.sort(key=lambda t: t.order)
    return tasks
