# qq-auto

QQ 等级加速的每日任务自动化，跑在 GitHub Actions 上。

> **先说结论**：QQ 等级页的 24 项加速任务里，只有一部分能靠 HTTP 接口完成，
> 其余需要在 QQ 客户端里点按钮、看广告视频、玩小游戏。本项目的做法是
> **能做的一律做完，做不到的如实标出来** —— 不会再出现「Actions 显示全绿、实际一个都没做」的情况。

---

## 为什么旧版一个任务都没完成

旧实现里有 5 个接口是凭空写出来的，而且每个任务函数最后都无条件 `return True`：

| 旧代码里的接口 | 实际情况 |
| --- | --- |
| `ti.qq.com/qqlevel/reportOnlineTime` | 不存在 |
| `proxy.vac.qq.com/cgi-bin/srfentry.fcgi?cmd=sign&acttype=2` | 不存在 |
| `mobile.qzone.qq.com/fcgi-bin/fcg_addsign` | 早已废弃 |
| `game.qq.com/comm-htdocs/mrqz/mrqz_gameLogin.shtml` | 是网页，不是接口 |
| QQ 音乐 `music.recommend.RecommendFeed` | 把模块名当签到接口用了 |

请求全部失败也没关系 —— 日志照样打印「✅ 完成」，因为代码里没有任何一处检查返回值。
所以 Actions 永远是绿的，等级加速一个都没涨。

---

## 现在怎么做的

### 唯一经过实证的接口：三张卡每日打卡

接口来自 [ZakoAlice/QQSignAuto](https://github.com/ZakoAlice/QQSignAuto) —— 一个在 QQ 9.2.65 上
逐帧抓包、并在真机连续 21 天打卡成功的 LLSPosed 模块。它的结论是：

```
POST https://ti.qq.com/hybrid-h5/api/json/daily_attendance/SignInMainPage?bkn=238667809
     {"uin":"<uin>"}
  -> data.vecSignInfo.value[] 每项 {type, subType, signInResult, signInCover.title}
     signInResult == 0 表示还没打

POST https://ti.qq.com/hybrid-h5/api/json/daily_attendance/SignIn?bkn=238667809
     {"uin":"<uin>","type":N,"subType":M,"qua":"<qua>"}
  -> retCode 0=已打卡 / 1=今天已打过 / 2=还没到点 / -1=登录态被拒
```

`qua` 是手Q客户端版本标识，参考实现对漏了它。本项目按卡种分开填：

| 卡种 | type | 报文补充 |
| :--- | :--- | :--- |
| 日签卡 | 1 | `sId:""` + `qua:V1_AND_SQ_8.8.83_2654_YYB_D` + `mpExtend.tianshuAdsReq` |
| 晚安卡 | 2 | `qua:V1_AND_SQ_8.9.25_3640_YYB_D` |
| 收集卡 | 4 / subType 245 | `qua:V1_AND_SQ_8.9.25_3640_YYB_D` |

因为三张卡的报文都已实测确认，脚本**不再依赖先读卡片列表**：`SignInMainPage`
不返回卡片时，会按上表直接盲打三张卡，命中即视为打卡完成。

三个关键点（都是踩过坑才确认的）：

1. `getSkey()` / `getRealSkey()` 返回的字面量 `"MMMMM"` 是诱饵，拿它算 `bkn` 必被拒；
2. 用的必须是**按域下发的 ti.qq.com pskey**（44 字符）；空间那份同名字段打这个接口会被回 `ret:-3000`；
3. `bkn` 是 `skey` 的派生值（djb2 取低 31 位），写死的 `238667809` 只对参考项目那个账号成立。
   本项目按 `skey` / `p_skey` 现算并优先使用，常量只作兜底候选。

`retCode=2` 不是失败，是「还没到点」—— 晚安卡 20 点后才开放，跑在早上的话本来就打不了。

### 每个任务都要过校验

```
网络失败  → error        （请求根本没发出去 / TLS 失败）
HTTP 非 200 → unverified （接口可能下线）
返回非 JSON → unverified （说明打到了错误页面）
业务码非 0 → unverified （登录态失效：cookie 取自别的域或已过期）
业务码为 0 → ok          （唯一算「完成」的情况）
```

只有 `ok` 才算「本次完成」。`already` 算今日已完成但不算新完成。`unverified` 单独列出，
既不算成功也不算失败 —— 它表示「需要你去抓包确认」，而不是「假装做完了」。

### 能力矩阵

| 任务 | 通道 | 状态 |
| --- | --- | --- |
| 读取等级页信息 | HTTP | ✅ 实现，用于验证登录态 |
| 日签卡 / 晚安卡 / 收集卡打卡 | HTTP | ✅ 实现（实证接口） |
| 发布空间私密说说 | HTTP | ✅ 实现（`emotion_cgi_publish_v6`，`ugc_right=1` 仅自己可见） |
| 浏览空间好友动态 | HTTP | ✅ 实现（拉取动态流，「十条」只能如实报命中数） |
| 连续登录 | 自动 | 登录即累计，无需脚本 |
| 盲盒签发布 | HTTP | ⏳ 抽签接口未确认 |
| 农场 / 视频 / 漫剧 / 小游戏 / 小说 / 听歌 / 领券 | **App 内** | ⏭️ HTTP 做不到，明确跳过 |
| 6 项会员加速 | 付费 | ⏭️ 需付费身份 |
| 至尊榜 / 等级战令 / 小游戏擂台 | 活动 | ⏭️ 限时活动，未纳入 |

被跳过的任务不是被删掉，而是在报告里逐条列出并说明原因 —— 这样你能清楚知道
「今天到底拿到了哪几项、还差哪几项、差的能不能补」。

---

## 快速开始

### 1. 拿 Cookie

**要点：`p_skey` 必须取自 `ti.qq.com` 这个域。**

打卡接口 `ti.qq.com/hybrid-h5/api/json/daily_attendance/*` 只认 ti.qq.com 自己下发的
那份 `p_skey`。QQ 空间的 `p_skey` 虽然同名字段，换到 ti.qq.com 上会被回
`{"ret":-3000}`（登录态不被接受）—— 实测三套 cookie 组合 × 三种 bkn 全部被拒，
而同一份 cookie 打空间接口完全正常。

推荐两种取法：

**A. 电脑浏览器**

1. 打开并登录 <https://ti.qq.com/signin/public/index.html>；
2. `F12` → **Application** → **Cookies** → `https://ti.qq.com`；
3. 把 `uin`、`skey`、`p_skey` 等条目按 `name=value; name=value` 拼成一行；
   或切到 **Network** → 刷新 → 点任意一条 `ti.qq.com` 请求，整段复制
   Request Headers 里的 `Cookie`。

**B. 手机抓包（最稳）**

在 QQ 内打开打卡页，用 Reqable / Stream 抓 `SignInMainPage` 请求，直接复制它的
`Cookie` 头发给 Secret —— 那正是脚本要发的东西，一定对得上。

> 脚本会自己重试多套组合（`skey`/`p_skey` 互换、预热打卡页取新票据、按 skey
> 现算 `bkn`），但前提是 cookie 里那份 **ti.qq.com 的 `p_skey` 本身有效**。
> 如果日志里清一色 `ret:-3000`，就是 cookie 拿错了域或已过期，与脚本无关。

### 2. 配 Secret

仓库 → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**：

| 名称 | 必填 | 说明 |
| --- | --- | --- |
| `QQ_COOKIE` | ✅ | 上面复制的 Cookie |
| `PUSH_KEY` | ❌ | 推送 token（PushPlus / Server酱 / Telegram） |
| `PUSH_TYPE` | ❌ | `pushplus`（默认）/ `serverchan` / `telegram` |

### 3. 手动跑一次

**Actions** → **QQ 每日任务** → **Run workflow**：

- 勾上 `diagnose` 只看诊断（**只读探测，不打卡**）；
- 不勾就是正式执行。

---

## 诊断模式

```bash
python -m qq_auto --diagnose
```

它会做三件事，并把每次请求的响应摘要打出来（票据已脱敏）：

1. 请求等级页，判断 Cookie 有没有被接受；
2. 调用 `SignInMainPage`（**只读，不产生打卡**），打印 `retCode` 和每张卡的状态；
3. 打印 Cookie 字段名清单（不含值），方便核对缺了哪个。

`retCode=0` 说明通道正常（日志里会标出被接受的 cookie 组合与 `bkn`）；
`ret:-3000` 说明 cookie 里的 ti.qq.com 登录态无效 —— 多半是取自 qzone 域或已过期。

**最快的一条自查口诀**：正式跑完先看「读取等级页信息」这一条。

| 等级页回报 | 说明 |
| :--- | :--- |
| 昵称 / 当前等级 / 活跃天数 | Cookie 对 `ti.qq.com` 有效，打卡接口也会通 |
| 只回了未登录骨架页 | Cookie 对 `ti.qq.com` **无效**，去按上面第 2 节重新导出 |
| 有内容但没解析出等级字段 | 登录态没问题，是腾讯改了字段名，提 issue |

未登录时 `ti.qq.com/qqlevel/` 只吐一个约 5.7KB 的空壳页（数据全靠前端 XHR 拉），
登录后才把 `window.__INITIAL_STATE__` 内联进 HTML —— 所以「页面很短 + 没有
`__INITIAL_STATE__`」基本等同于「没登录」，脚本已按这个特征直接给出判定。

---

## 多账号

`QQ_COOKIE` 里可以放多个账号，用**换行**或 `;;` 分隔：

```
uin=o111111; skey=AAA; p_skey=AAA
uin=o222222; skey=BBB; p_skey=BBB
```

脚本会依次跑完，每个账号单独输出一段报告和一条 Job Summary 小节。

---

## 命令行

```bash
python -m qq_auto --dry-run       # 只列任务清单，不发任何请求
python -m qq_auto --diagnose      # 只读诊断
python -m qq_auto                 # 正式执行
python -m qq_auto --only daily_sign_in,publish_qzone_post
python -m qq_auto --skip publish_qzone_post
python -m qq_auto --verbose       # 打印每次请求的响应
python -m qq_auto --lenient       # 有失败也返回 0
```

环境变量：`QQ_COOKIE`、`QQ_VERBOSE`、`QQ_ONLY`、`QQ_SKIP`、`QQ_TIMEOUT`、`QQ_LENIENT`、`QQ_DIAGNOSE`。

退出码：有待复核或失败时返回 `1`，让 CI 变红 —— 绿的代表真的做完了。

---

## 排查

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `缺少可用登录态` | Cookie 里没有 `p_skey`/`skey` | 重新复制完整 Cookie |
| `retCode=-1` | pskey 与该域不匹配 / 已过期 | 重新登录 QQ 空间再复制 |
| `晚安卡还没到开放时间` | 20 点前跑 | 正常，等 UTC 16:05 那一次 |
| `发布被拒 code=-30001` | 空间登录态失效 | 重新登录 `user.qzone.qq.com` |
| 全部 `unverified` | Cookie 过期 | 跑一次 `--diagnose` 看详情 |
| 动态流命中 0 条 | 接口结构变更 | 需要重新抓包更新 |

---

## 已知边界

- **App 内任务做不到**：看广告视频、玩小游戏、听歌、看漫剧都需要真实客户端行为，
  任何纯 HTTP 方案都过不了服务端的行为校验。参考项目
  [mjkyleo/qq-level-auto](https://github.com/mjkyleo/qq-level-auto) 是用 Android 真机 +
  uiautomator2 + OCR 点按钮实现的，那套方案需要一台常开的安卓设备，无法在 GitHub Actions 里跑。
- **Cookie 会过期**：一般几天到几周。过期后跑一次 `--diagnose` 就能看出来，重新复制即可。
  建议开一个 Issue 提醒，或者靠推送通知兜底。
- **打卡结果以服务端为准**：脚本每次打完都会重新拉一次 `SignInMainPage` 复核，
  复核说没打上就是没打上，不会靠本地推断报成功。

## 目录结构

```
qq_auto/
├── catalog.py            任务目录（24 项 + 通道裁定）
├── config.py             Cookie 解析、多账号、pskey 选取
├── client.py             统一 HTTP 客户端（区分 4 种失败）
├── reporter.py           汇总 / Job Summary / 推送
├── cli.py                入口
└── tasks/
    ├── base.py           任务基类与状态语义
    ├── registry.py       目录 ↔ 执行器映射
    ├── daily_sign_in.py  三张卡打卡（实证）
    ├── level_info.py     等级页解析
    └── qzone.py          空间说说 / 动态流
```

## License

MIT
