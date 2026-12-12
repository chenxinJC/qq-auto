"""结果汇总与输出。

统计口径（这是本项目和原项目最大的区别）：
    done        服务端确认完成（ok + already）
    failed      服务端明确拒绝
    unverified  拿不到可判定结果，需要人工复核
    skipped     通道不可达（App 内任务 / 付费任务 / 活动）

只有 done 才计入「今日完成」，unverified 既不算完成也不算失败，单独列出。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import List

import requests

from .config import Config
from .tasks.base import (
    DONE_STATUSES,
    STATUS_ERROR,
    STATUS_FAIL,
    STATUS_OK,
    STATUS_SKIP,
    STATUS_UNVERIFIED,
    TaskResult,
)


@dataclass
class Summary:
    results: List[TaskResult]

    @property
    def done(self) -> List[TaskResult]:
        return [r for r in self.results if r.status in DONE_STATUSES]

    @property
    def fresh(self) -> List[TaskResult]:
        return [r for r in self.results if r.status == STATUS_OK]

    @property
    def failed(self) -> List[TaskResult]:
        return [r for r in self.results if r.status in (STATUS_FAIL, STATUS_ERROR)]

    @property
    def unverified(self) -> List[TaskResult]:
        return [r for r in self.results if r.status == STATUS_UNVERIFIED]

    @property
    def skipped(self) -> List[TaskResult]:
        return [r for r in self.results if r.status == STATUS_SKIP]

    def counts(self) -> str:
        return (
            f"完成 {len(self.done)}（本次新完成 {len(self.fresh)}）"
            f" / 失败 {len(self.failed)}"
            f" / 待复核 {len(self.unverified)}"
            f" / 跳过 {len(self.skipped)}"
        )

    def exit_code(self, lenient: bool) -> int:
        if lenient:
            return 0
        # 只有明确的失败（异常、HTTP 错误、解析崩溃）才让 CI 变红。
        # 「待复核」是通道没打通或无法判定，已在日志与 Step Summary 里逐条写明，
        # 不该让整轮日报变成红叉 —— 否则真失败会被淹没。
        return 1 if self.failed else 0


def print_console(summary: Summary, config: Config) -> None:
    print()
    print("=" * 62)
    print("QQ 每日任务结果")
    print("=" * 62)
    print(f"账号        : {config.uin or '未识别'}")
    print(f"登录态      : {config.identity_report()}")
    print("-" * 62)
    for r in summary.results:
        line = f"{r.icon} {r.name}"
        if r.reward:
            line += f"（{r.reward}）"
        print(line)
        if r.detail:
            print(f"     → {r.detail}")
        for ev in r.evidence:
            print(f"     · {ev}")
    print("-" * 62)
    print(summary.counts())
    print("=" * 62)


def to_markdown(summary: Summary, config: Config, heading: str = "QQ 每日任务结果") -> str:
    lines: List[str] = []
    lines.append(f"## {heading}\n")
    lines.append(f"- **账号**：`{config.uin or '未识别'}`")
    lines.append(f"- **登录态**：{config.identity_report()}")
    lines.append(f"- **汇总**：{summary.counts()}\n")

    lines.append("| 状态 | 任务 | 奖励 | 说明 |")
    lines.append("| --- | --- | --- | --- |")
    for r in summary.results:
        detail = (r.detail or "").replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {r.icon} {r.text} | {r.name} | {r.reward or '-'} | {detail} |")

    if summary.fresh:
        lines.append("\n### 本次新完成\n")
        for r in summary.fresh:
            lines.append(f"- {r.name} → {r.detail}")

    if summary.unverified:
        lines.append("\n### 需要人工复核\n")
        for r in summary.unverified:
            lines.append(f"- **{r.name}**：{r.detail}")

    if summary.failed:
        lines.append("\n### 失败\n")
        for r in summary.failed:
            lines.append(f"- **{r.name}**：{r.detail}")

    lines.append("\n### 只能 App 内完成的任务\n")
    app_items = [r for r in summary.skipped if "App 内" in (r.detail or "")]
    if app_items:
        for r in app_items:
            lines.append(f"- {r.name}（{r.reward or '-'}）")
        lines.append("\n> 这些任务需要 QQ 客户端内的点击/播放行为，任何纯 HTTP 方案都做不到。")
    else:
        lines.append("- 无")

    return "\n".join(lines)


def write_step_summary(markdown: str) -> None:
    """写 GitHub Actions 的 Job Summary。"""
    path = os.getenv("GITHUB_STEP_SUMMARY", "")
    if path:
        try:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(markdown + "\n")
        except OSError as exc:
            print(f"写入 Step Summary 失败：{exc}")


def write_artifact(summary: Summary, config: Config, path: str = "qq-auto-result.json") -> None:
    payload = {
        "account": config.uin,
        "counts": {
            "done": len(summary.done),
            "fresh": len(summary.fresh),
            "failed": len(summary.failed),
            "unverified": len(summary.unverified),
            "skipped": len(summary.skipped),
        },
        "tasks": [
            {
                "key": r.key,
                "name": r.name,
                "reward": r.reward,
                "status": r.status,
                "detail": r.detail,
                "evidence": r.evidence,
            }
            for r in summary.results
        ],
    }
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        print(f"结果已写入 {path}")
    except OSError as exc:
        print(f"写入 {path} 失败：{exc}")


def push(summary: Summary, config: Config) -> None:
    """可选的推送通道；失败不影响主流程。"""
    if not config.push_key:
        return

    title = f"QQ 每日任务：完成 {len(summary.done)} 项"
    body_lines = [f"账号 {config.uin or '?'}", summary.counts()]
    for r in summary.done:
        body_lines.append(f"{r.icon} {r.name} → {r.detail}")
    for r in summary.unverified:
        body_lines.append(f"{r.icon} {r.name} → {r.detail}")
    body = "\n".join(body_lines)

    push_type = (config.push_type or "pushplus").lower()
    try:
        if push_type in ("pushplus", "push_plus"):
            requests.post(
                "https://www.pushplus.plus/send",
                json={"token": config.push_key, "title": title, "content": body.replace("\n", "<br>"),
                      "template": "html"},
                timeout=10,
            )
        elif push_type in ("serverchan", "sct", "server_chan"):
            url = (
                f"https://sctapi.ftqq.com/{config.push_key}.send"
                if not config.push_key.startswith("https")
                else config.push_key
            )
            requests.post(url, data={"title": title, "desp": body}, timeout=10)
        elif push_type == "telegram":
            # PUSH_KEY 形如 "<bot_token>|<chat_id>"
            token, _, chat_id = config.push_key.partition("|")
            requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id or token, "text": f"{title}\n{body}"},
                timeout=10,
            )
        else:
            print(f"未知推送类型 {push_type}，跳过推送")
    except Exception as exc:
        print(f"推送失败（不影响任务结果）：{type(exc).__name__}: {exc}")
