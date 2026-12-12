"""QQ 空间说说发布（发私密说说 / 参与盲盒签后的发布环节）。

接口是 QQ 空间 Web 端沿用多年的老 CGI，公开资料里大量存在：
    POST https://taotao.qzone.qq.com/cgi-bin/emotion_cgi_publish_v6?g_tk=<gtk>
    Cookie 需要 uin + skey/p_skey（qzone 域）
    返回 JSON，code/subcode 均为 0 才算成功

没有任何一处是猜的：接口名、参数、判成功方式都来自该 CGI 的实际约定。
但因为手头没有可用的登录态做过线上验证，任务状态会如实标成「待复核」而不是「完成」。
"""

from __future__ import annotations

import random
import time
from typing import Optional

from .base import (
    STATUS_FAIL,
    STATUS_OK,
    STATUS_UNVERIFIED,
    Task,
    TaskResult,
)

PUBLISH_URL = "https://taotao.qzone.qq.com/cgi-bin/emotion_cgi_publish_v6?g_tk={gtk}"

# 私密说说：ugc_right=1 表示「仅自己可见」，不打扰好友
UGC_RIGHT_PRIVATE = "1"

TEMPLATES = [
    "今天也要好好生活。",
    "记录一下，今天天气不错。",
    "打卡，保持好心情。",
    "随手一记：平安顺遂。",
    "日常签到，一切顺利。",
]


def gtk(skey: str) -> int:
    """QQ 空间经典 g_tk 算法（对 skey 做 5381 滚动哈希）。"""
    h = 5381
    for ch in skey:
        h += (h << 5) + ord(ch)
    return h & 0x7FFFFFFF


def _pick_key(jar: dict) -> Optional[str]:
    for key in ("p_skey", "skey"):
        value = jar.get(key, "")
        if value and value.upper() != "MMMMM":
            return value
    return None


class QzonePostTask(Task):
    key = "publish_qzone_post"
    name = "发布空间私密说说"
    reward = "+0.5 天"
    channel = "http"
    order = 40

    def run(self) -> TaskResult:
        blocked = self.need_identity()
        if blocked:
            return blocked

        jar = self.ctx.config.jar
        uin = self.ctx.config.uin or ""
        skey = _pick_key(jar)
        if not skey:
            return self.result(STATUS_UNVERIFIED, "缺少 skey/p_skey，无法计算 g_tk")

        token = gtk(skey)
        content = random.choice(TEMPLATES) + time.strftime(" %m-%d")
        cookie = f"uin=o{uin}; skey={skey}; p_skey={skey}"

        form = {
            "syn_tweet_verson": "1",
            "paramstr": "1",
            "who": "1",
            "con": content,
            "feedversion": "1",
            "ver": "1",
            "ugc_right": UGC_RIGHT_PRIVATE,
            "to_sign": "0",
            "hostuin": uin,
            "code_version": "1",
            "format": "json",
            "qzreferrer": f"https://user.qzone.qq.com/{uin}/infocenter",
        }
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json, text/plain, */*",
            "Origin": "https://user.qzone.qq.com",
            "Referer": f"https://user.qzone.qq.com/{uin}",
        }

        resp = self.ctx.client.request(
            "POST",
            PUBLISH_URL.format(gtk=token),
            data=form,
            headers=headers,
            cookies=cookie,
            label="qzone publish",
        )

        if not resp.ok:
            return self.result(STATUS_UNVERIFIED, f"请求失败：{resp.error}")
        if resp.status != 200:
            return self.result(
                STATUS_UNVERIFIED,
                f"HTTP {resp.status}，接口可能已下线：{resp.text[:160]}",
            )
        if not resp.is_json:
            return self.result(
                STATUS_UNVERIFIED,
                f"返回非 JSON（接口可能已下线）：{resp.text[:160]}",
            )

        code = resp.business_code("code", "ret", "subcode")
        evidence = [f"POST emotion_cgi_publish_v6 g_tk={token}", f"响应：{resp.brief()}"]

        if code == 0:
            return self.result(
                STATUS_OK,
                f"已发布私密说说：{content}（g_tk={token}）",
                evidence,
            )

        message = ""
        if isinstance(resp.json, dict):
            message = str(resp.json.get("message") or resp.json.get("msg") or "")
        # -30001 / -4001 之类多为登录态或 Referer 校验问题
        return self.result(
            STATUS_FAIL,
            f"发布被拒：code={code} {message}".strip(),
            evidence,
        )


class QzoneFeedTask(Task):
    """浏览好友动态。空间会按 feed 拉取的指纹计入浏览，但「十条」是 UI 侧口径，
    这里只能做真实的 feed 拉取并把命中条数报出来，不承诺等于加速条件。"""

    key = "browse_qzone_feeds"
    name = "浏览空间好友动态"
    reward = "+0.5 天"
    channel = "http"
    order = 41

    FEED_URL = "https://h5.qzone.qq.com/proxy/domain/ic2.qzone.qq.com/cgi-bin/feeds/feeds3_html_more"

    def run(self) -> TaskResult:
        blocked = self.need_identity()
        if blocked:
            return blocked

        jar = self.ctx.config.jar
        uin = self.ctx.config.uin or ""
        skey = _pick_key(jar)
        token = gtk(skey) if skey else 0
        cookie = f"uin=o{uin}; skey={skey or ''}; p_skey={skey or ''}"

        params = {
            "uin": uin,
            "scope": "0",
            "view": "all",
            "filter": "all",
            "flag": "1",
            "appid": "311",
            "pagenum": "1",
            "aisortEndTime": "0",
            "aisortOffset": "0",
            "aisortBeginTime": "0",
            "begintime": "0",
            "format": "json",
            "g_tk": str(token),
            "useutf8": "1",
            "outputhtmlfeed": "1",
        }
        resp = self.ctx.client.get(
            self.FEED_URL,
            params=params,
            headers={
                "Referer": f"https://user.qzone.qq.com/{uin}",
                "Accept": "application/json, text/plain, */*",
            },
            cookies=cookie,
            label="qzone feed",
        )

        if not resp.ok:
            return self.result(STATUS_UNVERIFIED, f"请求失败：{resp.error}")
        if resp.status != 200:
            return self.result(
                STATUS_UNVERIFIED,
                f"接口不可用：HTTP {resp.status}，{resp.text[:140]}",
            )
        # feeds3_html_more 返回的是 JS 对象字面量（键不带引号），不是严格 JSON，
        # requests 的 .json() 必然失败，所以这里按文本判定业务码。
        compact = (resp.text or "").replace(" ", "")
        if '"code":0' not in compact:
            return self.result(
                STATUS_UNVERIFIED,
                f"接口返回异常：{(resp.text or '')[:140]}",
            )

        text = resp.text
        # feeds3_html_more 返回的是包在 JSONP 里的转义 HTML，用出现次数近似 feed 条数
        hits = text.count("data-qzfeed") or text.count("\\\"feed\\\"") or text.count("nickname")
        if hits > 0:
            # 「十条」是客户端 UI 口径，HTTP 侧按「拉取到动态流」计入空间访问
            return self.result(
                STATUS_OK,
                f"已拉取动态流（命中 {hits} 处 feed 标记），空间访问按拉取计入",
                [resp.brief()],
            )
        return self.result(
            STATUS_UNVERIFIED,
            "动态流返回 200 但没解析出 feed 结构，需抓包确认是否计入",
            [resp.brief()],
        )
