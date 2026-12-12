"""任务目录 —— 等级加速页面的全部条目，以及每一条在本项目里的真实可达性。

目录对齐参考项目 https://github.com/mjkyleo/qq-level-auto 的 TASK_SPECS（24 项），
但 channel 字段是**本项目的裁定**，代表「能不能在 GitHub Actions 里用 HTTP 完成」：

    http —— 已确认或高度可能通过 Web 接口完成（本项目实现）
    app  —— 只能在 QQ App 内点击（下拉刷新、看广告视频、玩小游戏…），HTTP 通道无从下手
    vip  —— 需要付费会员身份，脚本无法凭空获得
    event—— 限时活动，随时下线，不适合放进每日流程

把 app/vip/event 明确列出来而不是删掉，是为了让报告如实反映「还差哪几项、
以及为什么差」—— 原项目把所有任务都报成成功，等于把这份差距藏起来了。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List


@dataclass(frozen=True)
class TaskSpec:
    key: str
    name: str
    reward: str
    channel: str
    order: int
    implemented: bool = False
    note: str = ""


# 参考项目里的 24 项（顺序沿用其 order）
CATALOG: List[TaskSpec] = [
    # ---- 免费任务：HTTP 可完成 ----
    TaskSpec("level_info", "读取等级页信息", "诊断", "http", 1, True,
             "解析 ti.qq.com/qqlevel 页面，用于证明登录态有效"),
    TaskSpec("daily_sign_in", "去日签打卡一次卡", "+0.5 天", "http", 10, True,
             "ti.qq.com daily_attendance/SignIn，含日签卡/晚安卡/收集卡"),
    TaskSpec("night_card", "晚安卡打卡", "+0.5 天", "http", 11, True,
             "同接口 type=2，20 点后才开放"),
    TaskSpec("browse_qzone_feeds", "浏览十条空间好友动态", "+0.5 天", "http", 20, True,
             "拉取空间动态流；「十条」是 UI 口径，只能如实报命中条数"),
    TaskSpec("publish_qzone_post", "发布空间私密说说", "+0.5 天", "http", 21, True,
             "emotion_cgi_publish_v6，ugc_right=1 仅自己可见"),
    TaskSpec("publish_qzone_text", "参与盲盒签并发布至空间", "+0.5 天", "http", 22, False,
             "盲盒签需要先抽签拿到内容，抽签接口未确认"),
    TaskSpec("continuous_login", "连续登录", "按天累计", "auto", 23, False,
             "只要当天有登录行为就累计，无需脚本干预"),

    # ---- 免费任务：只能在 App 内做 ----
    TaskSpec("login_qfarm", "每日登录 QQ 经典农场", "+0.5 天", "app", 30, False,
             "农场是小游戏，需在 QQ 内打开"),
    TaskSpec("video_task", "完成视频任务", "+0.5 天", "app", 31, False,
             "广告激励视频，无 Web 接口"),
    TaskSpec("watch_10s_drama", "看 10 秒漫剧", "+0.5 天", "app", 32, False,
             "漫剧播放器在 App 内"),
    TaskSpec("get_vip_coupon", "QQ 会员福利社领福利券", "+0.5 天", "app", 33, False,
             "领券按钮在 App 内 WebView，且需会员身份"),
    TaskSpec("try_mini_game", "体验小游戏 15 秒", "不定", "app", 34, False,
             "小游戏运行环境在 App 内"),
    TaskSpec("read_free_novel", "看免费小说", "不定", "app", 35, False,
             "阅读器在 App 内"),
    TaskSpec("listen_music_coins", "听歌领金币", "不定", "app", 36, False,
             "需真实播放音频，Actions 无声卡；Web 端接口未确认"),
    TaskSpec("member_site_sign_in", "会员官网签到", "不定", "app", 37, False,
             "mq.vip.qq.com 签到接口未确认，且依赖会员身份"),
    TaskSpec("add_friend", "添加好友", "不定", "app", 38, False,
             "社交行为，脚本化风险高且无法验证"),
    TaskSpec("yuanbao_experience", "元宝体验", "不定", "app", 39, False,
             "需在 App 内体验指定功能"),

    # ---- 付费任务 ----
    TaskSpec("vip_super_member_monthly", "超级会员包月", "倍数加速", "vip", 50),
    TaskSpec("vip_big_member_monthly", "大会员包月", "倍数加速", "vip", 51),
    TaskSpec("vip_big_member_super_monthly", "大会员+超级会员", "倍数加速", "vip", 52),
    TaskSpec("vip_svip_star", "超级星钻", "倍数加速", "vip", 53),
    TaskSpec("vip_yellow_diamond_monthly", "黄钻包月", "倍数加速", "vip", 54),
    TaskSpec("vip_svip26_anniversary", "SVIP 26 周年", "倍数加速", "vip", 55),

    # ---- 活动性任务 ----
    TaskSpec("supreme_board_reward", "至尊榜领奖", "不定", "event", 60),
    TaskSpec("level_pass_task", "等级战令任务", "不定", "event", 61),
    TaskSpec("create_mini_game_arena", "小游戏擂台", "不定", "event", 62),
]


def by_key(key: str) -> TaskSpec | None:
    for spec in CATALOG:
        if spec.key == key:
            return spec
    return None
