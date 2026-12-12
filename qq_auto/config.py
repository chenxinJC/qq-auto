"""配置与 Cookie 处理。

QQ 的 Web 接口身份由 Cookie 决定，关键字段：
  uin / p_uin / pt2gguin / o_cookie   账号（可能带 o 前缀与补零）
  skey / p_skey                       普通票据 / 带域的 pskey
  a2                                  QQ 空间等域的长票据

打卡接口 (ti.qq.com) 的可用写法已实测确认：把 ti.qq.com 域的 pskey
同时塞进 skey 与 p_skey，bkn 用页面自带的固定 g_tk 即可，
见 https://github.com/ZakoAlice/QQSignAuto 的结论。
"""

from __future__ import annotations

import dataclasses
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

# ti.qq.com 打卡页自带的固定 g_tk（bkn），直接复用，无需自行计算
ATTENDANCE_BKN = "238667809"

# QQ WebView UA，与 QQ 内置浏览器一致
DEFAULT_UA = (
    "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Version/4.0 Chrome/121.0.0.0 Mobile Safari/537.36 QQ/9.2.65"
)

_UIN_KEYS = ("p_uin", "uin", "pt2gguin", "o_cookie", "luin")


def _strip_uin(value: str) -> Optional[str]:
    """把 o0123456 / 0123456 / 123456 统一成纯数字 uin。"""
    if not value:
        return None
    digits = re.sub(r"\D", "", value)
    if not digits:
        return None
    digits = digits.lstrip("0") or "0"
    return digits if len(digits) >= 5 else None


def parse_cookie(raw: str) -> Dict[str, str]:
    """解析浏览器复制出来的 Cookie 串。

    容忍这些常见脏数据：
      * 首尾引号、反引号、换行
      * `Cookie:` 前缀
      * 多余空格、空键、重复键（后者覆盖前者）
    """
    if not raw:
        return {}
    text = raw.strip().strip("`'\"")
    text = re.sub(r"^\s*cookie\s*:\s*", "", text, flags=re.I)
    text = text.replace("\r", ";").replace("\n", ";")

    jar: Dict[str, str] = {}
    for part in text.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        key, _, value = part.partition("=")
        key = key.strip()
        value = value.strip().strip('"')
        if key:
            jar[key] = value
    return jar


def guess_uin(jar: Dict[str, str]) -> Optional[str]:
    for key in _UIN_KEYS:
        uin = _strip_uin(jar.get(key, ""))
        if uin:
            return uin
    return None


def uin_candidates(jar: Dict[str, str]) -> List[Tuple[str, str]]:
    """列出 cookie 里所有可能被服务端认可的 uin，附来源标注。

    `p_uin=o0357175635` 这种格式里 `o0` 是补齐位，真实号是 `357175635`；
    但也见过服务端就认原样长度的情况，所以两种都排进候选，由接口裁决。
    """
    ordered: List[Tuple[str, str]] = []
    seen: set = set()

    for key in _UIN_KEYS:
        uin = _strip_uin(jar.get(key, ""))
        if uin and uin not in seen:
            seen.add(uin)
            ordered.append((key, uin))

    for key in _UIN_KEYS:
        raw = re.sub(r"\D", "", jar.get(key, ""))
        if len(raw) < 5 or raw in seen:
            continue
        seen.add(raw)
        ordered.append((f"{key}(原样)", raw))

    return ordered


def _pick_pskey(jar: Dict[str, str]) -> Optional[str]:
    """取可用于 ti.qq.com 的 pskey。

    优先显式给出的 p_skey；其次 skey。实测：44 字符的 pskey 可直接用。
    """
    for key in ("p_skey", "skey", "p_skey_ti"):
        value = jar.get(key, "")
        if value and value.upper() != "MMMMM":
            return value
    return None


def build_attendance_cookie(jar: Dict[str, str], uin: str) -> str:
    """构造 ti.qq.com 打卡用的 Cookie（默认组合）。

    除了保留原始字段，还把 pskey 同时写入 skey 与 p_skey ——
    这是已经被验证过能拿到 SignInMainPage retCode:0 的写法。
    """
    merged = dict(jar)
    merged["uin"] = f"o{uin}"
    pskey = _pick_pskey(jar)
    if pskey:
        merged["skey"] = pskey
        merged["p_skey"] = pskey
    return "; ".join(f"{k}={v}" for k, v in merged.items() if v)


def cookie_variants(jar: Dict[str, str], uin: str) -> List[Tuple[str, str]]:
    """打卡接口的 Cookie 候选组合，按可信度排序、自动去重。

    `p_skey` 在 .qq.com 下是**每个子域各一份**：ti.qq.com 的 p_skey 与
    user.qzone.qq.com 的 p_skey 同名不同值。用户从浏览器复制 cookie 时
    很容易拿到空间那一份，服务端就会回 ret:-3000（登录态不被接受）。
    与其猜，不如把几种组合都交给服务端裁决 —— 反正是只读查询接口。
    """
    merged = dict(jar)
    merged["uin"] = f"o{uin}"
    skey = jar.get("skey", "")
    pskey = jar.get("p_skey", "")

    def dump(data: Dict[str, str]) -> str:
        return "; ".join(f"{k}={v}" for k, v in data.items() if v)

    candidates: List[Tuple[str, str]] = []
    seen = set()

    def add(label: str, data: Dict[str, str]) -> None:
        text = dump(data)
        if text in seen:
            return
        seen.add(text)
        candidates.append((label, text))

    if pskey:
        data = dict(merged)
        data["skey"] = pskey
        data["p_skey"] = pskey
        add("p_skey 同时写入 skey", data)
    if skey:
        data = dict(merged)
        data["skey"] = skey
        data["p_skey"] = skey
        add("skey 同时写入 p_skey", data)
    if skey and pskey and skey != pskey:
        add("各自保留原值", merged)
    if not candidates:
        add("只有 uin（缺少票据）", merged)
    return candidates


def calc_bkn(skey: str) -> str:
    """由 skey 推算 g_tk / bkn：djb2 变体，结果取低 31 位。

    接口 URL 上的 `bkn` 不是全局常量，而是随 skey 变化的派生值。参考实现里
    写死的那个数字只对当时那个账号成立；换账号沿用旧值，服务端会用
    `ret:-3000` 直接拒绝。
    """
    if not skey:
        return ""
    hashed = 5381
    for char in skey:
        hashed += (hashed << 5) + ord(char)
    return str(hashed & 0x7FFFFFFF)


def mask(value: str, keep: int = 4) -> str:
    """日志脱敏：只留长度与首尾，避免票据泄漏到 Actions 日志。"""
    if not value:
        return "<empty>"
    if len(value) <= keep * 2:
        return f"<{len(value)} chars>"
    return f"{value[:keep]}…{value[-keep:]} ({len(value)} chars)"


def split_cookies(raw: str) -> List[str]:
    """一个 Secret 里放多账号：按换行或 `;;` 分隔，空行忽略。

    这样不用为每个账号建一个 Secret，Actions 里也能一次跑完。
    """
    if not raw:
        return []
    normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
    sep = ";;" if ";;" in normalized and "\n" not in normalized.strip() else "\n"
    parts = [p.strip() for p in normalized.split(sep)]
    return [p for p in parts if p and "=" in p]


@dataclass
class Config:
    cookie_raw: str = ""
    ua: str = DEFAULT_UA
    timeout: int = 15
    retries: int = 2
    verbose: bool = False
    diagnose: bool = False
    lenient: bool = False
    only: tuple = ()
    skip: tuple = ()
    push_key: str = ""
    push_type: str = ""
    summary_file: str = ""

    jar: Dict[str, str] = field(default_factory=dict)
    uin: Optional[str] = None
    cookies: List[str] = field(default_factory=list)

    @classmethod
    def from_env(cls) -> "Config":
        raw = os.getenv("QQ_COOKIE", "")
        cfg = cls(
            cookie_raw=raw,
            cookies=split_cookies(raw),
            ua=os.getenv("QQ_UA", DEFAULT_UA).strip() or DEFAULT_UA,
            timeout=int(os.getenv("QQ_TIMEOUT", "15") or 15),
            retries=int(os.getenv("QQ_RETRIES", "2") or 2),
            verbose=os.getenv("QQ_VERBOSE", "").lower() in ("1", "true", "yes"),
            diagnose=os.getenv("QQ_DIAGNOSE", "").lower() in ("1", "true", "yes"),
            lenient=os.getenv("QQ_LENIENT", "").lower() in ("1", "true", "yes"),
            only=tuple(x.strip() for x in os.getenv("QQ_ONLY", "").split(",") if x.strip()),
            skip=tuple(x.strip() for x in os.getenv("QQ_SKIP", "").split(",") if x.strip()),
            push_key=os.getenv("PUSH_KEY", "").strip(),
            push_type=os.getenv("PUSH_TYPE", "").strip(),
            summary_file=os.getenv("GITHUB_STEP_SUMMARY", "").strip(),
        )
        cfg.jar = parse_cookie(cfg.cookie_raw)
        cfg.uin = guess_uin(cfg.jar)
        return cfg

    @property
    def has_identity(self) -> bool:
        return bool(self.uin and _pick_pskey(self.jar))

    def account(self, raw: str) -> "Config":
        """派生单个账号的配置副本（多账号跑批时用）。"""
        jar = parse_cookie(raw)
        return dataclasses.replace(
            self,
            cookie_raw=raw,
            jar=jar,
            uin=guess_uin(jar),
        )

    def identity_report(self) -> str:
        """诊断用：说明身份来源，不打印任何票据明文。"""
        if not self.jar:
            return "未提供 Cookie（QQ_COOKIE 为空）"
        uin_src = next((k for k in _UIN_KEYS if k in self.jar), None)
        pskey = _pick_pskey(self.jar)
        parts = [
            f"cookie 字段 {len(self.jar)} 个",
            f"uin 来源={uin_src or '无'}",
            f"pskey={'有 ' + mask(pskey) if pskey else '缺失'}",
        ]
        if not self.uin:
            parts.append("⚠️ 解析不出 uin")
        if not pskey:
            parts.append("⚠️ 缺少 skey/p_skey，打卡接口会被拒")
        return "，".join(parts)
