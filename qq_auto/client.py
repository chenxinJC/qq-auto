"""统一 HTTP 客户端。

职责：
1. 复用连接、统一 UA/Cookie；
2. 把「网络失败」「HTTP 非 200」「返回不是 JSON」「业务码非成功」四件事区分开，
   避免把任何一种都当成成功（原项目正是全部当成成功）；
3. 保留每次请求的判定依据供诊断输出。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, Optional

import requests
from requests.adapters import HTTPAdapter

from .config import Config, mask

try:  # urllib3 2.x
    from urllib3.util.retry import Retry
except Exception:  # pragma: no cover
    Retry = None  # type: ignore


@dataclass
class Response:
    url: str
    ok: bool                      # 网络层是否拿到响应
    status: Optional[int] = None
    json: Optional[Any] = None
    text: str = ""
    error: str = ""

    @property
    def is_json(self) -> bool:
        return self.json is not None

    def brief(self, limit: int = 220) -> str:
        if not self.ok:
            return f"网络失败: {self.error}"
        body = self.text.replace("\n", " ")
        if len(body) > limit:
            body = body[:limit] + "…"
        return f"HTTP {self.status} {body}"

    def business_code(self, *keys: str) -> Optional[int]:
        """依次尝试常见业务码字段。"""
        if not isinstance(self.json, dict):
            return None
        for scope in (self.json, self.json.get("data")):
            if not isinstance(scope, dict):
                continue
            for key in keys:
                value = scope.get(key)
                if isinstance(value, bool):
                    continue
                if isinstance(value, int):
                    return value
                if isinstance(value, str) and value.lstrip("-").isdigit():
                    return int(value)
        return None


@dataclass
class Client:
    config: Config
    session: requests.Session = field(init=False)
    trace: list = field(default_factory=list)

    def __post_init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": self.config.ua,
            "Accept-Language": "zh-CN,zh;q=0.9",
        })
        if Retry is not None:
            retry = Retry(
                total=self.config.retries,
                backoff_factor=0.8,
                status_forcelist=(429, 500, 502, 503, 504),
                allowed_methods=frozenset({"GET", "POST"}),
                raise_on_status=False,
            )
            adapter = HTTPAdapter(max_retries=retry, pool_connections=4, pool_maxsize=8)
            self.session.mount("https://", adapter)
            self.session.mount("http://", adapter)

    # ------------------------------------------------------------------ 基础请求
    def request(
        self,
        method: str,
        url: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[dict] = None,
        data: Optional[dict] = None,
        headers: Optional[Dict[str, str]] = None,
        cookies: Optional[str] = None,
        allow_redirects: bool = True,
        label: str = "",
    ) -> Response:
        hdrs: Dict[str, str] = {}
        if headers:
            hdrs.update(headers)
        if cookies:
            hdrs["Cookie"] = cookies

        try:
            raw = self.session.request(
                method,
                url,
                params=params,
                json=json_body,
                data=data,
                headers=hdrs,
                timeout=self.config.timeout,
                allow_redirects=allow_redirects,
            )
        except Exception as exc:  # 网络/TLS/DNS
            resp = Response(url=url, ok=False, error=f"{type(exc).__name__}: {exc}")
            self._record(label or url, method, resp)
            return resp

        text = raw.text or ""
        parsed: Optional[Any] = None
        try:
            parsed = raw.json()
        except Exception:
            parsed = None

        resp = Response(url=url, ok=True, status=raw.status_code, json=parsed, text=text)
        self._record(label or url, method, resp)
        return resp

    def post_json(self, url: str, payload: dict, **kwargs) -> Response:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/plain, */*",
        }
        headers.update(kwargs.pop("headers", {}) or {})
        return self.request("POST", url, json_body=payload, headers=headers, **kwargs)

    def get(
        self,
        url: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        cookies: Optional[str] = None,
        label: str = "",
    ) -> Response:
        return self.request(
            "GET",
            url,
            params=params,
            headers=headers,
            cookies=cookies,
            label=label,
        )

    # ------------------------------------------------------------------ 诊断记录
    def _record(self, label: str, method: str, resp: Response) -> None:
        self.trace.append({
            "label": label,
            "method": method,
            "url": resp.url,
            "ok": resp.ok,
            "status": resp.status,
            "error": resp.error,
            "snippet": (resp.text or "")[:400].replace("\n", " "),
        })
        if self.config.verbose:
            print(f"    · {method} {label} -> {resp.brief()}")

    def dump_trace(self) -> Iterable[str]:
        for item in self.trace:
            head = f"[{item['method']}] {item['label']}  {item['url']}"
            if not item["ok"]:
                yield f"{head}\n    ✗ {item['error']}"
                continue
            yield f"{head}\n    HTTP {item['status']}  {item['snippet']}"
