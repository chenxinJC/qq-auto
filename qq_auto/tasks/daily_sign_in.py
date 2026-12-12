"""「我的」页三张卡每日打卡 —— 本项目唯一有实证的接口。

接口来源与验证：https://github.com/ZakoAlice/QQSignAuto 在 QQ 9.2.65 上逐帧抓包得到，
并在真机上连续 21 天打卡成功（日志：「已打卡：日签卡、晚安卡、收集卡」）。

    POST https://ti.qq.com/hybrid-h5/api/json/daily_attendance/SignInMainPage?bkn=238667809
         {"uin":"<uin>"}
      -> data.vecSignInfo.value[] 每项 {type, subType, signInResult, signInCover.title}
         signInResult == 0 表示还没打
    POST https://ti.qq.com/hybrid-h5/api/json/daily_attendance/SignIn?bkn=238667809
         {"uin":"<uin>","type":N,"subType":M}
      -> retCode: 0 已打卡 / 1 今天已打过 / 2 还没到点 / -1 登录态被拒

bkn 用页面自带的固定值，不需要自己算 g_tk。
"""

from __future__ import annotations

import datetime as _dt
from typing import List, Optional, Tuple

from ..config import ATTENDANCE_BKN, cookie_variants
from .base import (
    STATUS_ALREADY,
    STATUS_FAIL,
    STATUS_OK,
    STATUS_UNVERIFIED,
    Task,
    TaskResult,
)

BASE = "https://ti.qq.com/hybrid-h5/api/json/daily_attendance/"
PAGE = "https://ti.qq.com/signin/public/index.html?_wv=1090528161&_wwv=13"

# SignIn 返回码语义（实测）
CODE_TEXT = {
    0: "已打卡",
    1: "今天已打过",
    2: "还没到点",
    -1: "参数或登录态被拒",
}


def _code_text(code: Optional[int]) -> str:
    if code is None:
        return "无返回码"
    return CODE_TEXT.get(code, f"retCode={code}")


class _Card:
    __slots__ = ("type", "sub_type", "result", "title")

    def __init__(self, type_: int, sub_type: int, result: int, title: str) -> None:
        self.type = type_
        self.sub_type = sub_type
        self.result = result
        self.title = title

    @property
    def done(self) -> bool:
        return self.result != 0

    @property
    def key(self) -> str:
        return f"{self.type}/{self.sub_type}"

    def __str__(self) -> str:
        return f"{self.title}({self.key})"


def parse_cards(payload: object) -> List[_Card]:
    """从 SignInMainPage 响应里取出卡片列表。结构不符时返回空列表。"""
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    if not isinstance(data, dict):
        return []
    vec = data.get("vecSignInfo")
    if not isinstance(vec, dict):
        return []
    values = vec.get("value")
    if not isinstance(values, list):
        return []

    cards: List[_Card] = []
    for item in values:
        if not isinstance(item, dict):
            continue
        type_raw = item.get("type")
        if not isinstance(type_raw, (int, str)):
            continue
        try:
            type_ = int(type_raw)
        except ValueError:
            continue
        sub_raw = item.get("subType")
        sub_type = int(sub_raw) if isinstance(sub_raw, (int, str)) else 0
        res_raw = item.get("signInResult")
        result = int(res_raw) if isinstance(res_raw, (int, str)) else 0
        cover = item.get("signInCover")
        title = "?"
        if isinstance(cover, dict) and cover.get("title"):
            title = str(cover["title"])
        cards.append(_Card(type_, sub_type, result, title))
    return cards


class DailySignInTask(Task):
    key = "daily_sign_in"
    name = "去日签打卡一次卡"
    reward = "+0.5 天"
    channel = "http"
    order = 10

    def run(self) -> TaskResult:
        blocked = self.need_identity()
        if blocked:
            return blocked

        uin = self.ctx.config.uin or ""
        cookie, cards, err = self._resolve(uin)
        if cards is None:
            return self.result(STATUS_UNVERIFIED, f"SignInMainPage 不可用：{err}")
        if not cards:
            return self.result(STATUS_UNVERIFIED, "SignInMainPage 未返回任何卡片，页面结构可能已变更")

        self.detail(f"服务端卡片列表：{', '.join(str(c) for c in cards)}")

        opened = [c for c in cards if not c.done]
        if not opened:
            return self.result(
                STATUS_ALREADY,
                f"今日 {len(cards)} 张卡都已打卡",
                [f"{c.title} 已完成" for c in cards],
            )

        # 逐张打卡
        signed: List[str] = []
        not_yet: List[str] = []
        rejected: List[str] = []
        for card in opened:
            code, ev = self._sign(uin, cookie, card)
            text = _code_text(code)
            self.detail(f"打卡 {card} -> {text}")
            if code == 0:
                signed.append(card.title)
            elif code == 1:
                signed.append(f"{card.title}(已打过)")
            elif code == 2:
                not_yet.append(card.title)
            else:
                rejected.append(f"{card.title}({text})")

        # 复核：以服务端最新状态为准，不采信本地推断
        after, err2 = self._main_page(uin, cookie)
        still_open: List[str] = []
        if after is not None:
            still_open = [c.title for c in after if not c.done]

        detail_parts: List[str] = []
        if signed:
            detail_parts.append("已打卡：" + "、".join(signed))
        if not_yet:
            detail_parts.append("未到点：" + "、".join(not_yet) + "（晚安卡通常 20 点后才开放）")
        if rejected:
            detail_parts.append("被拒：" + "、".join(rejected))
        if still_open:
            detail_parts.append("复核仍缺：" + "、".join(still_open))

        ev = [
            f"卡片 {len(cards)} 张，待打卡 {len(opened)} 张",
            f"本次成功 {len(signed)} 张",
        ]
        if after is not None:
            ev.append(f"复核剩余 {len(still_open)} 张")
        else:
            ev.append(f"复核失败：{err2}")
        if err:
            ev.append(f"首查异常：{err}")

        # 状态判定
        if after is not None and not still_open:
            return self.result(STATUS_OK, "；".join(detail_parts) or "全部完成", ev)
        if signed and not rejected:
            # 打卡成功，但有的卡还没到点 —— 属于正常，算完成
            return self.result(STATUS_OK, "；".join(detail_parts), ev)
        if signed:
            return self.result(STATUS_OK, "；".join(detail_parts), ev)
        if rejected:
            return self.result(STATUS_FAIL, "；".join(detail_parts), ev)
        return self.result(STATUS_UNVERIFIED, "；".join(detail_parts) or "未取得可判定结果", ev)

    # ---------------------------------------------------------------- 内部请求
    def _resolve(self, uin: str) -> Tuple[str, Optional[List[_Card]], str]:
        """找出一套被服务端接受的登录态组合，成功后缓存给同轮其它卡复用。

        p_skey 是按子域隔离的：ti.qq.com 与 user.qzone.qq.com 各有一份，
        从浏览器复制时很容易拿到空间那份，服务端就回 ret:-3000（登录态不被接受）。
        与其猜，不如把几种组合依次交给服务端裁决 —— SignInMainPage 是只读查询。
        """
        ctx = self.ctx
        if ctx.attendance_cookie:
            cards, err = self._main_page(uin, ctx.attendance_cookie)
            return ctx.attendance_cookie, cards, err

        failures: List[str] = []
        for label, cookie in cookie_variants(ctx.config.jar, uin):
            cards, err = self._main_page(uin, cookie)
            if cards is not None:
                if failures:
                    self.detail(f"登录态组合「{label}」被接受，前 {len(failures)} 种被拒")
                else:
                    self.detail(f"登录态组合「{label}」被接受")
                ctx.attendance_cookie = cookie
                return cookie, cards, ""
            failures.append(f"{label}→{err}")
            self.detail(f"组合「{label}」被拒：{err}")
        return "", None, "；".join(failures)

    def _main_page(self, uin: str, cookie: str) -> Tuple[Optional[List[_Card]], str]:
        resp = self.ctx.client.post_json(
            f"{BASE}SignInMainPage?bkn={ATTENDANCE_BKN}",
            {"uin": uin},
            headers={"Referer": PAGE, "Origin": "https://ti.qq.com"},
            cookies=cookie,
            label="SignInMainPage",
        )
        if not resp.ok:
            return None, resp.error
        if resp.status != 200:
            return None, f"HTTP {resp.status} {resp.text[:120]}"
        if not resp.is_json:
            return None, f"返回非 JSON：{resp.text[:160]}"

        top = resp.business_code("ret")
        code = resp.business_code("retCode")
        if code is None:
            if top is not None:
                # ret=-3000 在这条接口上表示登录态不被接受
                return None, f"ret={top}（登录态未被接受，pskey 可能取自别的子域）"
            return None, f"无 retCode：{resp.text[:120]}"
        if code != 0:
            return None, f"retCode={code}（{_code_text(code)}）"
        return parse_cards(resp.json), ""

    def _sign(self, uin: str, cookie: str, card: _Card) -> Tuple[Optional[int], str]:
        resp = self.ctx.client.post_json(
            f"{BASE}SignIn?bkn={ATTENDANCE_BKN}",
            {"uin": uin, "type": card.type, "subType": card.sub_type},
            headers={"Referer": PAGE, "Origin": "https://ti.qq.com"},
            cookies=cookie,
            label=f"SignIn {card.key}",
        )
        if not resp.ok:
            return None, resp.error
        if not resp.is_json:
            return None, f"返回非 JSON：{resp.text[:120]}"
        return resp.business_code("retCode"), resp.brief()


class NightCardTask(DailySignInTask):
    """晚安卡单独成列，便于报告里看出「晚上没跑」这件事。"""

    key = "night_card"
    name = "晚安卡打卡"
    reward = "+0.5 天"
    channel = "http"
    order = 11

    def run(self) -> TaskResult:
        blocked = self.need_identity()
        if blocked:
            return blocked

        uin = self.ctx.config.uin or ""
        cookie, cards, err = self._resolve(uin)
        if cards is None:
            return self.result(STATUS_UNVERIFIED, f"SignInMainPage 不可用：{err}")

        night = next((c for c in cards if c.title == "晚安卡" or (c.type == 2 and c.sub_type == 0)), None)
        if night is None:
            return self.result(STATUS_UNVERIFIED, "卡片列表中没有晚安卡，活动可能已调整")
        if night.done:
            return self.result(STATUS_ALREADY, "晚安卡今日已完成")

        code = self._sign(uin, cookie, night)[0]
        text = _code_text(code)
        self.detail(f"打卡 {night} -> {text}")
        if code == 0:
            return self.result(STATUS_OK, f"晚安卡已打卡（{text}）")
        if code == 1:
            return self.result(STATUS_ALREADY, "晚安卡今天已打过")
        if code == 2:
            hour = _dt.datetime.now().hour
            return self.result(
                STATUS_UNVERIFIED,
                f"晚安卡还没到开放时间（当前 {hour} 点，通常 20 点后开放），本次未完成",
            )
        return self.result(STATUS_FAIL, f"晚安卡打卡被拒：{text}")
