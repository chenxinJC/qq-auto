"""QQ 等级页信息读取 —— 用来证明登录态有效、并报告当前等级/加速状态。

等级页 https://ti.qq.com/qqlevel/ 是 SSR 页面，数据以 JSON 形式内联在 HTML 里。
字段在不同版本间会变，所以这里用多候选正则提取，找不到就如实报「待复核」，
绝不因为页面 200 就宣称拿到了等级。
"""

from __future__ import annotations

import re
from typing import List, Optional

from .base import (
    STATUS_OK,
    STATUS_UNVERIFIED,
    Task,
    TaskResult,
)

LEVEL_URL = "https://ti.qq.com/qqlevel/index?tab=7"

# 候选字段（不同版本出现过不同命名）
LEVEL_PATTERNS = (
    r'"iLevel"\s*:\s*(\d+)',
    r'"level"\s*:\s*(\d+)',
    r'"qqLevel"\s*:\s*(\d+)',
    r'"nLevel"\s*:\s*(\d+)',
    r'"curLevel"\s*:\s*(\d+)',
)

ACTIVE_PATTERNS = (
    r'"activeDays"\s*:\s*(\d+)',
    r'"iActiveDays"\s*:\s*(\d+)',
    r'"activeDay"\s*:\s*(\d+)',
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
        level = _first_match(html, LEVEL_PATTERNS)
        active = _first_match(html, ACTIVE_PATTERNS)

        # 页面里出现登录引导关键词说明 cookie 没被接受
        login_hint = any(k in html for k in ("请登录", "登录后查看", "ptlogin", "login?"))

        evidence: List[str] = [f"页面长度 {len(html)} 字节"]
        if level is not None:
            evidence.append(f"解析等级 Lv.{level}")
        if active is not None:
            evidence.append(f"活跃天数 {active}")
        if login_hint:
            evidence.append("页面含登录引导字样")

        if level is None and active is None:
            if login_hint:
                return self.result(
                    STATUS_UNVERIFIED,
                    "等级页要求登录：Cookie 未被接受或已过期，请重新导出",
                    evidence,
                )
            return self.result(
                STATUS_UNVERIFIED,
                "等级页可访问但未解析出等级字段（页面结构可能已变更）",
                evidence,
            )

        parts = []
        if level is not None:
            parts.append(f"当前等级 Lv.{level}")
        if active is not None:
            parts.append(f"活跃天数 {active}")
        return self.result(STATUS_OK, "，".join(parts), evidence)
