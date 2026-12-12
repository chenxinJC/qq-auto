"""命令行入口。"""

from __future__ import annotations

import argparse
import dataclasses
import sys
import traceback
from typing import List, Optional

from . import __version__
from .catalog import CATALOG
from .client import Client
from .config import Config, cookie_variants, uin_candidates
from .reporter import (
    Summary,
    print_console,
    push,
    to_markdown,
    write_artifact,
    write_step_summary,
)
from .tasks import Context, TaskResult, build_tasks
from .tasks.base import STATUS_ERROR

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qq_auto",
        description="QQ 等级加速每日任务（GitHub Actions 版）",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--diagnose", action="store_true", help="只做接口连通性与登录态诊断，不执行任务")
    parser.add_argument("--dry-run", action="store_true", help="只列出任务清单，不发送任何请求")
    parser.add_argument("--only", default="", help="只跑指定任务（逗号分隔 key）")
    parser.add_argument("--skip", default="", help="跳过指定任务（逗号分隔 key）")
    parser.add_argument("--lenient", action="store_true", help="即使有失败/待复核也返回 0")
    parser.add_argument("--verbose", action="store_true", help="打印每次请求的响应摘要")
    parser.add_argument("--json", default="qq-auto-result.json", help="结果 JSON 落盘路径")
    return parser


def apply_args(config: Config, args: argparse.Namespace) -> Config:
    if args.diagnose:
        config.diagnose = True
    if args.verbose:
        config.verbose = True
    if args.lenient:
        config.lenient = True
    if args.only:
        config.only = tuple(x.strip() for x in args.only.split(",") if x.strip())
    if args.skip:
        config.skip = config.skip + tuple(x.strip() for x in args.skip.split(",") if x.strip())
    return config


def print_header(config: Config, index: int = 0, total: int = 1) -> None:
    banner = f"QQ 每日任务 v{__version__}"
    if total > 1:
        banner += f"  [账号 {index}/{total}]"
    print(banner)
    print(f"UA         : {config.ua[:60]}…")
    print(f"登录态     : {config.identity_report()}")
    if not config.has_identity:
        print()
        print("!! 没有可用登录态：打卡类任务会返回「待复核」，不会假报成功。")
        print("!! 请检查 Secret QQ_COOKIE 是否含 uin 与 ti.qq.com 的 p_skey。")


def run_diagnose(config: Config, client: Client) -> int:
    """诊断模式：把「能不能连、认不认我」摊开讲，不执行任何写操作。"""
    print()
    print("=" * 62)
    print("诊断模式（只读，不发打卡请求）")
    print("=" * 62)

    if not config.uin:
        print("✗ 解析不出 uin，后续请求必然被拒。")
        print("  期望格式：uin=o0123456789; skey=...; p_skey=...")
        return 1

    print(f"· uin        : {config.uin}")
    print(f"· Cookie 字段: {len(config.jar)} 个")

    ctx = Context(config=config, client=client)

    from .tasks.level_info import LevelInfoTask
    info = LevelInfoTask(ctx).run()
    print(f"\n[等级页]   {info.icon} {info.text} — {info.detail}")

    # 只读探测：SignInMainPage 不产生打卡，可以安全地把登录态组合逐个试一遍
    from .tasks.daily_sign_in import BASE, _bkn_candidates, parse_cards
    print("\n[打卡主接口] 逐个尝试 uin / 登录态 / bkn 组合（只读）")
    uins = uin_candidates(config.jar)
    print("  uin 候选：" + "、".join(f"{k}={v}" for k, v in uins))
    winner = ""
    for uin_key, uin in uins:
        for label, cookie in cookie_variants(config.jar, uin):
            for bkn in _bkn_candidates(cookie):
                tag = f"{uin_key}/{label}/bkn={bkn}"
                resp = client.post_json(
                    f"{BASE}SignInMainPage?bkn={bkn}",
                    {"uin": uin},
                    headers={
                        "Referer": "https://ti.qq.com/signin/public/index.html?_wv=1090528161&_wwv=13",
                        "Origin": "https://ti.qq.com",
                    },
                    cookies=cookie,
                    label=f"SignInMainPage({tag})",
                )
                if not resp.ok:
                    print(f"  ✗ {tag}: 网络失败 {resp.error}")
                    continue
                if not resp.is_json:
                    print(f"  ✗ {tag}: HTTP {resp.status} 非 JSON {resp.text[:80]}")
                    continue
                code = resp.business_code("retCode")
                top = resp.business_code("ret")
                if code == 0:
                    cards = parse_cards(resp.json)
                    print(f"  ✓ {tag}: retCode=0，卡片 {len(cards)} 张")
                    for card in cards:
                        state = "已打" if card.done else "未打"
                        print(f"      - {card.title}({card.key}) {state}")
                    winner = cookie
                    break
                print(f"  ✗ {tag}: ret={top} retCode={code}")
            if winner:
                break
        if winner:
            break

    print("\n" + "-" * 62)
    print("请求明细（脱敏）：")
    for line in client.dump_trace():
        print(line)
    print("-" * 62)

    if winner:
        print("结论：Cookie 可用，打卡通道正常（上面打勾的那套组合会被主流程自动采用）。")
        return 0

    print("结论：打卡通道未打通，所有组合都被服务端拒绝。按顺序排查：")
    print("  1) Cookie 必须来自 ti.qq.com 域（不是 user.qzone.qq.com）")
    print("     打开 https://ti.qq.com/signin/public/index.html 后再复制")
    print("  2) 该 Cookie 已过期 —— 在 App 里重新打开一次「我的-等级」页，再复制")
    print("  3) 缺少 p_skey —— 至少要有 uin / skey / p_skey 三项")
    return 1


def run_round(config: Config, ctx: Context) -> Summary:
    """跑完一个账号的全部任务。"""
    tasks = build_tasks(config, ctx)
    if not tasks:
        print("没有匹配的任务，检查 --only / --skip")
        return Summary(results=[])

    results: List[TaskResult] = []
    for task in tasks:
        print(f"\n▶ {task.name}（{task.reward or '-'}）")
        try:
            result = task.run()
        except Exception as exc:  # 单个任务异常不能拖垮整轮
            result = task.result(STATUS_ERROR, f"{type(exc).__name__}: {exc}")
            if config.verbose:
                traceback.print_exc()
        results.append(result)
        print(f"  {result.icon} {result.text} — {result.detail}")

    summary = Summary(results=results)
    print_console(summary, config)

    if config.verbose:
        print("\n请求明细（脱敏）：")
        for line in ctx.client.dump_trace():
            print(line)

    return summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    base = apply_args(Config.from_env(), args)

    if args.dry_run:
        print(f"QQ 每日任务 v{__version__}  —— dry-run，不发请求")
        print()
        print(f"{'状态':<4} {'key':<30} {'通道':<6} {'奖励':<10} 任务")
        print("-" * 88)
        for spec in CATALOG:
            mark = "实现" if spec.implemented else "跳过"
            print(f"{mark:<4} {spec.key:<30} {spec.channel:<6} {spec.reward:<10} {spec.name}")
        print("-" * 88)
        implemented = sum(1 for s in CATALOG if s.implemented)
        print(f"共 {len(CATALOG)} 项：已实现 {implemented} 项，其余按通道如实跳过")
        return 0

    raw_accounts = base.cookies or ([base.cookie_raw] if base.cookie_raw else [""])
    total = len(raw_accounts)

    summaries: List[Summary] = []
    codes: List[int] = []

    for index, raw in enumerate(raw_accounts, 1):
        config = base.account(raw) if raw else dataclasses.replace(
            base, cookie_raw="", jar={}, uin=None
        )
        client = Client(config)
        ctx = Context(config=config, client=client)

        print()
        print("#" * 62)
        print_header(config, index, total)

        if config.diagnose:
            return run_diagnose(config, client)

        summary = run_round(config, ctx)
        summaries.append(summary)
        codes.append(summary.exit_code(config.lenient))

        heading = f"QQ 每日任务结果（账号 {index}/{total}　{config.uin or '未识别'}）"
        write_step_summary(to_markdown(summary, config, heading=heading))
        if total > 1:
            print()
            print(f"账号 {index} 完成，继续下一个…")

    # 合并落盘与推送
    merged = Summary(results=[r for s in summaries for r in s.results])
    write_artifact(merged, base, args.json)
    for summary, raw in zip(summaries, raw_accounts):
        push(summary, base.account(raw) if raw else base)

    if total > 1:
        print()
        print("=" * 62)
        print(f"全部 {total} 个账号完成")
        for i, s in enumerate(summaries, 1):
            print(f"  账号 {i}: {s.counts()}")
        print("=" * 62)

    return max(codes) if codes else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
