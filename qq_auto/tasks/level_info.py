"""QQ 等级页信息读取 —— 用来证明登录态有效、并报告当前等级/加速状态。

等级页 https://ti.qq.com/qqlevel/ 把数据内联在 HTML 的
`window.__INITIAL_STATE__` 里（字段：qqLevelInfo / levelInfo.levelProgress /
levelInfo.oriInfo / taskList）。字段在不同版本间会变，所以这里先按结构取，
取不到再退回多候选正则；都没有就如实报「待复核」，绝不因为页面 200 就宣称
拿到了等级。
"""

from __future__ import annotations

import json
import re
from typing import Any, List, Optional

from .base import (
    STATUS_OK,
    STATUS_UNVERIFIED,
    Task,
    TaskResult,
)

LEVEL_URL = "https://ti.qq.com/qqlevel/index?_wv=3&_wwv=1&tab=7&source=1"

STATE_MARK = "__INITIAL_STATE__"

# ti.qq.com 未登录时返回的 SPA 骨架页实测约 5.7KB；低于这个门槛且没有状态数据，
# 就基本可以判定是「没登录」而不是「页面改版」。
SPA_SHELL_BYTES = 20000

# 候选字段（不同版本出现过不同命名），在整页 HTML 上兜底匹配
LEVEL_PATTERNS = (
    r'"iLevel"\s*:\s*(\d+)',
    r'"oriLevel"\s*:\s*(\d+)',
    r'"curLevel"\s*:\s*(\d+)',
    r'"nLevel"\s*:\s*(\d+)',
    r'"qqLevel"\s*:\s*(\d+)',
)

ACTIVE_PATTERNS = (
    r'"curLevelDays"\s*:\s*(\d+)',
    r'"activeDays"\s*:\s*(\d+)',
    r'"iActiveDays"\s*:\s*(\d+)',
    r'"totalActiveDays"\s*:\s*(\d+)',
)


def _first_match(html: str, patterns) -> Optional[int]:
    for pattern in patterns:
        found = re.search(pattern, html)
        if found:
            try:
                return int(found.group(1))
            except ValueError:
                continue
    return None


def _balanced_json(text: str, start: int) -> Optional[str]:
    """从 start 处的 '{' 开始，按括号平衡切出一段完整 JSON（跳过字符串里的括号）。"""
    depth = 0
    in_str = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_str:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_str = False
            continue
        if char == '"':
            in_str = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


def parse_state(html: str) -> Optional[Any]:
    """取出 window.__INITIAL_STATE__ 并解析成对象，取不到返回 None。"""
    mark = html.find(STATE_MARK)
    if mark < 0:
        return None
    brace = html.find("{", mark)
    if brace < 0:
        return None
    blob = _balanced_json(html, brace)
    if not blob:
        return None
    try:
        return json.loads(blob)
    except ValueError:
        return None


def _dig(data: Any, *path: str) -> Any:
    current = data
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _as_int(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return None


def _brief_tasks(state: Any) -> List[str]:
    tasks = _dig(state, "taskList")
    if not isinstance(tasks, list):
        return []
    lines: List[str] = []
    for item in tasks[:8]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("sTitle") or "?")
        status = _as_int(item.get("status"))
        days = _as_int(item.get("finishedAccelerateDays"))
        mark = "已完成" if status not in (None, 0) else "未完成"
        if days is not None:
            lines.append(f"{title} {mark}(+{days}天)")
        else:
            lines.append(f"{title} {mark}")
    return lines


class LevelInfoTask(Task):
    key = "level_info"
    name = "读取等级页信息"
    reward = "诊断"
    channel = "http"
    order = 1

    def run(self) -> TaskResult:
        blocked = self.need_identity()
        if blocked:
            return blocked

        jar = self.ctx.config.jar
        uin = self.ctx.config.uin or ""
        skey = jar.get("p_skey") or jar.get("skey") or ""
        cookie = f"uin=o{uin}; skey={skey}; p_skey={skey}"

        resp = self.ctx.client.get(
            LEVEL_URL,
            headers={
                "Accept": "text/html,application/xhtml+xml,*/*",
                "Referer": "https://ti.qq.com/",
            },
            cookies=cookie,
            label="qqlevel page",
        )

        if not resp.ok:
            return self.result(STATUS_UNVERIFIED, f"请求失败：{resp.error}")
        if resp.status != 200:
            return self.result(STATUS_UNVERIFIED, f"HTTP {resp.status}，可能被重定向到登录页")

        html = resp.text or ""
        evidence: List[str] = [f"页面长度 {len(html)} 字节"]

        state = parse_state(html)
        level: Optional[int] = None
        days: Optional[int] = None
        total: Optional[int] = None
        rank: Optional[int] = None
        nickname = ""

        if isinstance(state, dict):
            evidence.append(
                "已解析 __INITIAL_STATE__，顶层键：" + "、".join(list(state.keys())[:10])
            )
            nickname = str(_dig(state, "qqLevelInfo", "sNickName") or "")
            level = _as_int(_dig(state, "levelInfo", "oriInfo", "oriLevel"))
            rank = _as_int(_dig(state, "levelInfo", "oriInfo", "oriRank"))
            days = _as_int(_dig(state, "levelInfo", "levelProgress", "curLevelDays"))
            total = _as_int(_dig(state, "levelInfo", "levelProgress", "curLevelTotalDays"))
            task_lines = _brief_tasks(state)
            if task_lines:
                evidence.append("加速任务：" + "；".join(task_lines))
        else:
            evidence.append("页面内没有 window.__INITIAL_STATE__（返回的可能是骨架页或登录页）")

        if level is None:
            level = _first_match(html, LEVEL_PATTERNS)
        if days is None:
            days = _first_match(html, ACTIVE_PATTERNS)

        login_hint = any(k in html for k in ("请登录", "登录后查看", "ptlogin", "login?"))

        if level is not None:
            evidence.append(f"解析等级 Lv.{level}")
        if days is not None:
            evidence.append(f"活跃天数 {days}")
        if nickname:
            evidence.append(f"昵称 {nickname}")
        if login_hint:
            evidence.append("页面含登录引导字样")

        if level is None and days is None:
            if login_hint:
                return self.result(
                    STATUS_UNVERIFIED,
                    "等级页要求登录：Cookie 未被接受或已过期，请重新导出",
                    evidence,
                )
            if isinstance(state, dict):
                return self.result(
                    STATUS_UNVERIFIED,
                    "登录态可能有效（已解析出页面状态），但没匹配到等级字段，字段名可能已变更",
                    evidence,
                )
            # 未登录时 ti.qq.com 只吐 SPA 骨架（实测约 5.7KB，数据全靠 XHR），
            # 登录后才会把 __INITIAL_STATE__ 内联进 HTML。因此「短页面 + 无状态」
            # 指向的是 Cookie 域不对，而不是页面改版。
            if len(html) < SPA_SHELL_BYTES:
                evidence.append(
                    f"页面仅 {len(html)} 字节且无状态数据，符合 ti.qq.com 未登录骨架页特征"
                )
                return self.result(
                    STATUS_UNVERIFIED,
                    "等级页只回了未登录骨架页：这份 Cookie 对 ti.qq.com 无效，需从 ti.qq.com 域重新导出",
                    evidence,
                )
            return self.result(
                STATUS_UNVERIFIED,
                "等级页内容较长但未解析出等级字段，字段名或数据接口可能已变更",
                evidence,
            )

        parts: List[str] = []
        if nickname:
            parts.append(f"昵称 {nickname}")
        if level is not None:
            parts.append(f"当前等级 Lv.{level}")
        if days is not None:
            if total:
                parts.append(f"升级进度 {days}/{total} 天")
            else:
                parts.append(f"活跃天数 {days}")
        if rank:
            parts.append(f"好友排名 {rank}")
        return self.result(STATUS_OK, "，".join(parts), evidence)
