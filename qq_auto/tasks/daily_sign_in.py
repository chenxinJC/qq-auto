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
from typing import Dict, List, Optional, Tuple

from ..config import ATTENDANCE_BKN, calc_bkn, cookie_variants, uin_candidates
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

# 手Q 客户端标识（qua）。接口对缺失 qua 的请求更容易直接回 -3000，
# 具体取值来自公开抓包记录：日签卡用 8.8.83 那版，其余卡用 8.9.25 那版。
QUA = "V1_AND_SQ_8.9.25_3640_YYB_D"
QUA_DAY = "V1_AND_SQ_8.8.83_2654_YYB_D"
TANSHU = '{"app":"QQ","os":"AND","version":"8.8.83.7540","imei":""}'

# 三张卡的 (名称, type, subType)。接口不需要先读列表就能直接打，
# 抓包记录里也是直接 POST SignIn。
BLIND_CARDS: Tuple[Tuple[str, int, Optional[int]], ...] = (
    ("日签卡", 1, None),
    ("晚安卡", 2, None),
    ("收集卡", 4, 245),
)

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


def _bkn_candidates(cookie: str) -> List[str]:
    """接口 URL 上的 bkn 必须与 cookie 里的 skey 匹配。

    先试按 skey / p_skey 推算出来的值，最后兜底参考实现里的常量，
    由服务端裁决哪一个是它认的。
    """
    fields: Dict[str, str] = {}
    for part in cookie.split("; "):
        if "=" in part:
            key, value = part.split("=", 1)
            fields[key] = value

    ordered: List[str] = []
    for field in ("skey", "p_skey"):
        computed = calc_bkn(fields.get(field, ""))
        if computed and computed not in ordered:
            ordered.append(computed)
    if ATTENDANCE_BKN not in ordered:
        ordered.append(ATTENDANCE_BKN)
    return ordered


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

        uin, cookie, cards, err = self._resolve()
        if cards is None:
            return self._run_blind(err)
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
    def _resolve(self) -> Tuple[str, str, Optional[List[_Card]], str]:
        """找出一套被服务端接受的 (uin, cookie)，成功后缓存给同轮其它卡复用。

        ti.qq.com 的票据与 QQ 空间不通用，直接拿空间 cookie 打接口会回
        ret:-3000（登录态不被接受）。所以先把手上所有能当 uin 用的值、
        cookie 组合、bkn 候选全交给只读的 SignInMainPage 裁决；全被拒时再像
        浏览器那样打开一次打卡页，让服务端下发属于 ti.qq.com 的 skey，然后用
        新票据重试一轮。
        """
        ctx = self.ctx
        if ctx.attendance_cookie and ctx.attendance_uin:
            cards, err = self._main_page(ctx.attendance_uin, ctx.attendance_cookie)
            return ctx.attendance_uin, ctx.attendance_cookie, cards, err

        uins = uin_candidates(ctx.config.jar)
        if not uins:
            return "", "", None, "cookie 里没有可用的 uin"

        self.detail("uin 候选：" + "、".join(f"{k}={v}" for k, v in uins))

        failures: List[str] = []
        for uin_key, uin in uins:
            base = cookie_variants(ctx.config.jar, uin)
            for label, cookie in base:
                cards = self._attempt(uin, f"{uin_key}/{label}", cookie, failures)
                if cards is not None:
                    return uin, cookie, cards, ""

            harvested = self._harvest(uin, base[0][1] if base else "")
            if harvested:
                self.detail(f"uin={uin} 预热打卡页后得到 {len(harvested)} 套新票据组合，重试")
                for label, cookie in harvested:
                    cards = self._attempt(uin, f"{uin_key}/{label}", cookie, failures)
                    if cards is not None:
                        return uin, cookie, cards, ""
        total = len(failures)
        tail = "；".join(failures[-3:]) if failures else "无"
        return "", "", None, f"共试 {total} 种 uin/票据/bkn 组合全被拒。最近 3 条：{tail}"

    def _attempt(
        self,
        uin: str,
        label: str,
        cookie: str,
        failures: List[str],
    ) -> Optional[List[_Card]]:
        for bkn in _bkn_candidates(cookie):
            cards, err = self._main_page(uin, cookie, bkn)
            if cards is not None:
                self.detail(f"登录态组合「{label}」被接受（bkn={bkn}）")
                self.ctx.attendance_cookie = cookie
                self.ctx.attendance_bkn = bkn
                self.ctx.attendance_uin = uin
                return cards
            failures.append(f"{label}/bkn={bkn}→{err}")
            self.detail(f"组合「{label}」bkn={bkn} 被拒：{err}")
        return None

    def _current_bkn(self) -> str:
        return self.ctx.attendance_bkn or ATTENDANCE_BKN

    def _harvest(self, uin: str, base_cookie: str) -> List[Tuple[str, str]]:
        """打开一次打卡页，把服务端下发的 qq.com 域票据收进来。

        浏览器访问 https://ti.qq.com/signin/public/index.html 时会走一次
        静默登录，服务端据此 Set-Cookie 一份属于 ti.qq.com 的 skey。脚本
        照做一遍，再从会话 cookie 罐里捞出新增的票据拼成候选组合。
        """
        client = self.ctx.client
        resp = client.get(
            PAGE,
            headers={"Referer": "https://ti.qq.com/", "Accept": "text/html,*/*"},
            cookies=base_cookie,
            label="signin page(预热)",
        )
        if not resp.ok:
            self.detail(f"预热打卡页失败：{resp.error}")
            return []

        scoped: Dict[str, str] = {}
        for item in client.session.cookies:
            value = getattr(item, "value", "")
            if not value:
                continue
            domain = (getattr(item, "domain", "") or "").lstrip(".").lower()
            if domain.endswith("qq.com"):
                scoped[item.name] = value
        if not scoped:
            self.detail("预热未收到任何 qq.com 域 cookie")
            return []

        jar = dict(self.ctx.config.jar)
        jar.update(scoped)
        return [(f"预热后·{label}", cookie) for label, cookie in cookie_variants(jar, uin)]

    def _main_page(
        self,
        uin: str,
        cookie: str,
        bkn: Optional[str] = None,
    ) -> Tuple[Optional[List[_Card]], str]:
        resp = self.ctx.client.post_json(
            f"{BASE}SignInMainPage?bkn={bkn or self._current_bkn()}",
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

    def _send_sign(
        self,
        uin: str,
        cookie: str,
        type_: int,
        sub_type: Optional[int],
        label: str,
    ) -> Tuple[Optional[int], str]:
        resp = self.ctx.client.post_json(
            f"{BASE}SignIn?bkn={self._current_bkn()}",
            self._sign_body(uin, type_, sub_type),
            headers={"Referer": PAGE, "Origin": "https://ti.qq.com"},
            cookies=cookie,
            label=label,
        )
        # 无论成败都把原始响应摘要带回上游：业务码字段名在版本间会变
        # （retCode / ret），只看「无返回码」四个字无法定位问题。
        snippet = " ".join((resp.text or "").split())[:200]
        if not resp.ok:
            return None, f"{resp.error}｜{snippet}"
        if not resp.is_json:
            return None, f"返回非 JSON｜HTTP {resp.status} {snippet}"

        code = resp.business_code("retCode")
        if code is None:
            code = resp.business_code("ret")
        return code, f"HTTP {resp.status} {snippet}"

    def _sign_body(
        self,
        uin: str,
        type_: int,
        sub_type: Optional[int],
    ) -> Dict[str, object]:
        """按实测报文拼 SignIn 的请求体。

        日签卡的抓包额外带 sId 与 dstu 上报体，其余卡只要 uin/type/qua。
        """
        if type_ == 1:
            return {
                "uin": uin,
                "type": 1,
                "sId": "",
                "qua": QUA_DAY,
                "mpExtend": {"tianshuAdsReq": TANSHU},
            }
        body: Dict[str, object] = {"uin": uin, "type": type_, "qua": QUA}
        if sub_type is not None:
            body["subType"] = sub_type
        return body

    def _run_blind(self, first_err: str) -> TaskResult:
        """SignInMainPage 打不通时的最后一条路：按实测报文直接打三张卡。

        SignIn 本身不要求先读卡片列表（抓包记录里就是直接 POST），所以只要
        登录态可用，这里能直接打上；返回码会说明卡在哪一步。已经打过的卡会回
        retCode=1，不会重复提交，所以盲打本身是安全的。
        """
        uins = uin_candidates(self.ctx.config.jar)
        if not uins:
            return self.result(STATUS_UNVERIFIED, f"SignInMainPage 不可用：{first_err}")

        uin_key, uin = uins[0]
        combos = cookie_variants(self.ctx.config.jar, uin)
        cookie = combos[0][1] if combos else ""
        if not cookie:
            return self.result(STATUS_UNVERIFIED, f"SignInMainPage 不可用：{first_err}")

        self.detail(f"只读接口全被拒，改用实测报文直接打卡（uin={uin}，来源 {uin_key}）")

        signed: List[str] = []
        already: List[str] = []
        not_yet: List[str] = []
        rejected: List[str] = []

        for title, type_, sub_type in BLIND_CARDS:
            code, brief = self._send_sign(uin, cookie, type_, sub_type, f"SignIn {title}")
            text = _code_text(code)
            self.detail(f"{title} -> {text}（{brief}）")
            if code == 0:
                signed.append(title)
                self.ctx.attendance_cookie = cookie
                self.ctx.attendance_uin = uin
            elif code == 1:
                already.append(title)
                self.ctx.attendance_cookie = cookie
                self.ctx.attendance_uin = uin
            elif code == 2:
                not_yet.append(title)
            else:
                rejected.append(f"{title}({text})")

        parts: List[str] = []
        if signed:
            parts.append("已打卡：" + "、".join(signed))
        if already:
            parts.append("已打过：" + "、".join(already))
        if not_yet:
            parts.append("未到点：" + "、".join(not_yet) + "（晚安卡通常 20 点后开放）")
        if rejected:
            parts.append("被拒：" + "、".join(rejected))
        text = "；".join(parts) or "未取得可判定结果"

        ev = [
            "SignInMainPage 不可用，已按实测报文直接 POST SignIn 三张卡",
            f"首查异常：{first_err}",
        ]
        if signed:
            return self.result(STATUS_OK, text, ev)
        if already and not rejected:
            return self.result(STATUS_ALREADY, text, ev)
        if not_yet and not rejected and not already:
            return self.result(STATUS_UNVERIFIED, text, ev)
        return self.result(STATUS_UNVERIFIED, text, ev)

    def _sign(self, uin: str, cookie: str, card: _Card) -> Tuple[Optional[int], str]:
        return self._send_sign(
            uin, cookie, card.type, card.sub_type, f"SignIn {card.key}"
        )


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

        uin, cookie, cards, err = self._resolve()
        if cards is None:
            return self._blind_night(err)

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

    def _blind_night(self, first_err: str) -> TaskResult:
        """只读接口打不通时的兜底：直接 POST SignIn type=2。"""
        uins = uin_candidates(self.ctx.config.jar)
        if not uins:
            return self.result(STATUS_UNVERIFIED, f"SignInMainPage 不可用：{first_err}")

        uin = uins[0][1]
        combos = cookie_variants(self.ctx.config.jar, uin)
        cookie = combos[0][1] if combos else ""
        if not cookie:
            return self.result(STATUS_UNVERIFIED, f"SignInMainPage 不可用：{first_err}")

        code, brief = self._send_sign(uin, cookie, 2, None, "SignIn 晚安卡")
        text = _code_text(code)
        self.detail(f"晚安卡（盲打）-> {text}（{brief}）")
        ev = [
            "SignInMainPage 不可用，已按实测报文直接 POST SignIn type=2",
            f"首查异常：{first_err}",
        ]

        if code == 0:
            return self.result(STATUS_OK, f"晚安卡已打卡（{text}）", ev)
        if code == 1:
            return self.result(STATUS_ALREADY, "晚安卡今天已打过", ev)
        if code == 2:
            hour = _dt.datetime.now().hour
            return self.result(
                STATUS_UNVERIFIED,
                f"晚安卡还没到开放时间（当前 {hour} 点，通常 20 点后开放），本次未完成",
                ev,
            )
        return self.result(STATUS_UNVERIFIED, f"晚安卡打卡被拒：{text}", ev)
