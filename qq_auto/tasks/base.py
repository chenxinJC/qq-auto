"""任务基类与结果语义。

状态取值刻意做得比「成功/失败」更细，因为真实世界里这几种情况必须分开报：
  ok         服务端明确返回成功
  already    今天已经做过了（等同于完成，但不算「新完成」）
  fail       服务端明确拒绝（登录态失效、参数错误、活动下线）
  unverified 接口拿不到可判定结果（404 / 非 JSON / 结构不符）—— 需要人工复核，不能算完成
  skip       只能在 QQ App 内完成，HTTP 通道不做
  error      网络或运行时异常
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from ..client import Client
from ..config import Config

STATUS_OK = "ok"
STATUS_ALREADY = "already"
STATUS_FAIL = "fail"
STATUS_UNVERIFIED = "unverified"
STATUS_SKIP = "skip"
STATUS_ERROR = "error"

DONE_STATUSES = (STATUS_OK, STATUS_ALREADY)
BAD_STATUSES = (STATUS_FAIL, STATUS_UNVERIFIED, STATUS_ERROR)

STATUS_ICON = {
    STATUS_OK: "✅",
    STATUS_ALREADY: "🟡",
    STATUS_FAIL: "❌",
    STATUS_UNVERIFIED: "⚠️",
    STATUS_SKIP: "⏭️",
    STATUS_ERROR: "💥",
}

STATUS_TEXT = {
    STATUS_OK: "完成",
    STATUS_ALREADY: "今日已完成",
    STATUS_FAIL: "失败",
    STATUS_UNVERIFIED: "待复核",
    STATUS_SKIP: "需 App 内操作",
    STATUS_ERROR: "异常",
}


@dataclass
class TaskResult:
    key: str
    name: str
    reward: str = ""
    status: str = STATUS_SKIP
    detail: str = ""
    evidence: List[str] = field(default_factory=list)

    @property
    def icon(self) -> str:
        return STATUS_ICON.get(self.status, "•")

    @property
    def text(self) -> str:
        return STATUS_TEXT.get(self.status, self.status)

    @property
    def done(self) -> bool:
        return self.status in DONE_STATUSES


@dataclass
class Context:
    config: Config
    client: Client
    # 探测出来的、被服务端接受的那套打卡 Cookie（跨任务复用，避免重复试探）
    attendance_cookie: Optional[str] = None
    attendance_bkn: Optional[str] = None
    attendance_uin: Optional[str] = None

    def log(self, message: str = "") -> None:
        print(message, flush=True)

    def detail(self, message: str) -> None:
        print(f"    {message}", flush=True)

    @property
    def cookie(self) -> str:
        return self.config.cookie_raw

    @property
    def uin(self) -> Optional[str]:
        return self.config.uin


class Task:
    """一个可执行任务。

    子类必须覆盖 key/name/reward/channel，并实现 run()。
    channel 说明任务的真实可达通道：
      http  —— 已确认或高度可能通过 Web 接口完成
      app   —— 只能在 QQ App 内点击，HTTP 通道不做
      vip   —— 需要付费会员身份
      event —— 活动性任务，随时可能下线
    """

    key: str = ""
    name: str = ""
    reward: str = ""
    channel: str = "http"
    order: int = 999
    requires_identity: bool = True

    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx

    # 子类实现
    def run(self) -> TaskResult:  # pragma: no cover - 抽象
        raise NotImplementedError

    # 便捷输出
    def detail(self, message: str) -> None:
        self.ctx.detail(message)

    def log(self, message: str = "") -> None:
        self.ctx.log(message)

    # 便捷构造
    def result(self, status: str, detail: str = "", evidence: Optional[List[str]] = None) -> TaskResult:
        return TaskResult(
            key=self.key,
            name=self.name,
            reward=self.reward,
            status=status,
            detail=detail,
            evidence=evidence or [],
        )

    def skipped(self, why: str) -> TaskResult:
        return self.result(STATUS_SKIP, why)

    def need_identity(self) -> Optional[TaskResult]:
        """身份缺失时统一返回未验证结果，避免发出必然失败的请求。"""
        if self.requires_identity and not self.ctx.config.has_identity:
            return self.result(
                STATUS_UNVERIFIED,
                f"缺少可用登录态：{self.ctx.config.identity_report()}",
            )
        return None
