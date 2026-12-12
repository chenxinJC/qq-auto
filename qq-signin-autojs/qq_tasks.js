/**
 * QQ 每日任务流水线 —— 模拟点击版
 *
 * 覆盖的任务（QQ 等级页「每日任务」里的那批）：
 *   · 去日签打卡一次卡
 *   · 浏览十条空间好友动态
 *   · 发布空间私密说说
 *   · 参与盲盒签并发布至空间
 *   · 每日登录 QQ 经典农场
 *   · 完成视频任务
 *   · 看 10 秒漫剧
 *   · QQ 会员福利社领福利券
 *
 * 做法：读任务列表 → 逐条点「去完成」→ 按任务类型做对应动作 → 返回 → 领奖。
 * 每个任务独立执行，某一条失败不影响其它。
 *
 * 用法：
 *   1. 先手动把 QQ 的「QQ等级 / 每日任务」页面打开（入口：QQ 侧边栏 → QQ等级）
 *   2. 切回 AutoJs 运行本脚本
 *   3. 脚本会自动扫任务、点「去完成」、做动作、返回
 *
 * 调试：DEBUG = true 会把每一屏的界面结构打到控制台并写文件。
 */

"auto";

/* 一开始就把控制台弹出来，出问题能直接看到日志（需要悬浮窗权限，失败不报错） */
try {
  console.show();
  console.setPosition(0, 120);
} catch (e) {}

var DEBUG = false;

var QQ = "com.tencent.mobileqq";
var OUT_DIR = "/sdcard/qq-signin-autojs/data";
var OUT_FILE = OUT_DIR + "/tasks_dump.txt";

/* 「去完成」类按钮的文案（真实界面上出现过这四种） */
var GO_WORDS = ["去完成", "去添加", "去参与", "去查看", "立即完成", "立即领取"];

/* 已完成状态文案（用来判定这条要不要做） */
var DONE_WORDS = ["已完成", "已领取", "已打卡", "已签到"];

/*
 * 必须跳过的任务：这些点进去是充值页或会员购买页，
 * 脚本绝不能替用户下单，扫到直接略过。
 */
var SKIP_WORDS = [
  "包月", "连续包月", "开通", "专享", "特权", "战令", "至尊榜",
  "黄钻", "SVIP", "超级会员", "大会员", "元宝", "礼包", "周年庆",
];

/* 弹窗关闭 */
var CLOSE_WORDS = ["知道了", "确定", "开心收下", "收下", "好的", "我知道了", "关闭", "取消"];

/* 不等 auto.waitFor()——它没有超时，无障碍没开就静默卡死。先检测，再引导。 */
if (!ensureAccessibility()) {
  exit();
}

var dumpLines = [];

/* ─────────────────────── 基础工具 ─────────────────────── */

/** 无障碍是否已就绪（auto 在个别版本/权限下会抛错，包一层） */
function accessibilityOn() {
  try {
    return !!auto.service;
  } catch (e) {
    return false;
  }
}

/**
 * 确保无障碍开启：检测 → 跳设置页 → 轮询等 90 秒 → 超时明确退出。
 * 用户能看见每一步在做什么，不会像 waitFor() 那样静默卡住。
 */
function ensureAccessibility() {
  if (accessibilityOn()) return true;

  console.warn("======== 无障碍未开启 ========");
  console.warn("去 系统设置 → 无障碍 → 已下载的服务 → Auto.js/AutoX → 打开开关");
  toast("请开启无障碍服务");

  try {
    app.startActivity({ action: "android.settings.ACCESSIBILITY_SETTINGS" });
    console.warn("已跳到无障碍设置页，请把 Auto.js 的开关打开");
  } catch (e) {
    console.warn("跳转设置页失败：" + e);
    console.warn("请手动打开：系统设置 → 无障碍 → 已下载的服务 → Auto.js");
  }

  var deadline = Date.now() + 90000;
  var lastToast = 0;
  while (Date.now() < deadline) {
    sleep(1000);
    if (accessibilityOn()) {
      console.info("无障碍已就绪 ✓");
      toast("无障碍已开启，开始工作");
      sleep(1500);
      return true;
    }
    if (Date.now() - lastToast > 15000) {
      toast("等待无障碍开启…剩 " + Math.round((deadline - Date.now()) / 1000) + " 秒");
      lastToast = Date.now();
    }
  }

  console.error("等了 90 秒仍未检测到无障碍服务，退出");
  toast("无障碍没开起来");
  return false;
}

function pad(n) {
  var s = "";
  for (var i = 0; i < n; i++) s += "  ";
  return s;
}

function fg() {
  try {
    return String(currentPackage() || "?");
  } catch (e) {
    return "?";
  }
}

function L(msg) {
  log(msg);
  dumpLines.push(msg);
}

function clickableUp(node, depth) {
  var cur = node;
  var d = 0;
  while (cur && d < (depth || 4)) {
    try {
      if (cur.clickable()) return true;
    } catch (e) {}
    try {
      cur = cur.parent();
    } catch (e2) {
      return false;
    }
    d++;
  }
  return false;
}

function tapNode(node, label) {
  var b = null;
  try {
    b = node.bounds();
  } catch (e) {}

  if (!b) {
    try {
      node.click();
      L("  · click()：" + label);
      return true;
    } catch (e2) {
      return false;
    }
  }

  if (b.centerY() <= 0 || b.centerY() >= device.height) {
    L("  · 屏幕外跳过：" + label + " y=" + b.centerY());
    return false;
  }

  var ok = false;
  try {
    ok = click(b.centerX(), b.centerY());
  } catch (e3) {}
  if (!ok) {
    try {
      ok = node.click();
    } catch (e4) {}
  }
  L((ok ? "  ✓ 点：" : "  ✗ 点失败：") + label + " @(" + b.centerX() + "," + b.centerY() + ")");
  return ok;
}

/** 找第一个匹配文字的可见节点 */
function findText(words, timeoutMs) {
  var end = Date.now() + (timeoutMs || 0);
  do {
    for (var i = 0; i < words.length; i++) {
      var n = null;
      try {
        n = textContains(words[i]).findOnce();
      } catch (e) {}
      if (n) return n;
    }
    if (timeoutMs) sleep(500);
  } while (Date.now() < end);
  return null;
}

/** 找文字并点它，返回是否点到 */
function tapText(words, timeoutMs, label) {
  var n = findText(words, timeoutMs || 6000);
  if (!n) {
    L("  · 没找到[" + (label || words.join("/")) + "]");
    return false;
  }
  return tapNode(n, label || words[0]);
}

function swipeUp() {
  try {
    swipe(device.width / 2, device.height * 0.72, device.width / 2, device.height * 0.32, 450);
    return true;
  } catch (e) {
    return false;
  }
}

function dismissPopups() {
  var closed = 0;
  for (var r = 0; r < 3; r++) {
    var hit = false;
    for (var i = 0; i < CLOSE_WORDS.length; i++) {
      var n = null;
      try {
        n = text(CLOSE_WORDS[i]).findOnce();
      } catch (e) {}
      if (n) {
        tapNode(n, "弹窗「" + CLOSE_WORDS[i] + "」");
        hit = true;
        closed++;
        sleep(700);
        break;
      }
    }
    if (!hit) break;
  }
  return closed;
}

/** 付费页守卫：万一跳到了充值/支付页，立刻退回，绝不停留 */
function guardPayment() {
  var hit = findText(["立即支付", "确认支付", "微信支付", "立即开通", "确认购买"], 0);
  if (hit) {
    L("    ⚠ 检测到付费页，立即返回");
    try {
      back();
    } catch (e) {}
    sleep(1200);
    return true;
  }
  return false;
}

/** 收回子树的全部文字，用来拼出一行任务 */
function collectText(node, depth, out) {
  if (!node || depth > 6) return;
  var t = "";
  try {
    t = String(node.text() || "").trim();
  } catch (e) {}
  if (t) out.push(t);

  var n = 0;
  try {
    n = node.childCount();
  } catch (e2) {}
  for (var i = 0; i < n; i++) {
    var c = null;
    try {
      c = node.child(i);
    } catch (e3) {}
    if (c) collectText(c, depth + 1, out);
  }
}

/* ─────────────────────── 任务扫描 ─────────────────────── */

/**
 * 从按钮往上找「行容器」：第一个文字段数 >= 2、且总长不超过 120 的祖先。
 *
 * 为什么不能取"文字最多的一层"：一直往上会到整个滚动容器的文字，
 * 那样每一行的 label 都会变成整页文字，所有任务都匹配成同一个，
 * 去重之后只剩一条能跑 —— 这就是之前"跑了没效果"的原因。
 */
function rowLabelOf(btn) {
  var cur = btn;
  for (var up = 0; up < 5 && cur; up++) {
    var parts = [];
    collectText(cur, 0, parts);
    if (parts.length >= 2) {
      var joined = parts.join(" | ");
      if (joined.length <= 120) {
        return { text: joined, parts: parts };
      }
    }
    try {
      cur = cur.parent();
    } catch (e) {
      cur = null;
    }
  }
  return null;
}

/**
 * 扫当前屏幕，返回任务行：
 *   { label, title, goNode, goWord, done, skip }
 */
function scanTasks() {
  if (!inQQ()) return [];
  var rows = [];
  var seen = {};

  for (var w = 0; w < GO_WORDS.length; w++) {
    var word = GO_WORDS[w];
    var nodes = [];
    try {
      nodes = textContains(word).find();
    } catch (e) {
      continue;
    }

    for (var i = 0; i < nodes.length; i++) {
      var btn = nodes[i];
      var b = null;
      try {
        b = btn.bounds();
      } catch (e2) {}
      if (!b) continue;
      if (b.centerY() <= 0 || b.centerY() >= device.height) continue;

      var rowInfo = rowLabelOf(btn);
      if (!rowInfo) continue;

      var key = rowInfo.text + "@" + b.centerY();
      if (seen[key]) continue;
      seen[key] = true;

      // 任务名就是行内第一段文字（图标右边那行标题）
      var title = rowInfo.parts[0] || rowInfo.text;

      var skip = false;
      for (var s = 0; s < SKIP_WORDS.length; s++) {
        if (rowInfo.text.indexOf(SKIP_WORDS[s]) >= 0) skip = true;
      }

      var done = false;
      for (var d = 0; d < DONE_WORDS.length; d++) {
        if (rowInfo.text.indexOf(DONE_WORDS[d]) >= 0) done = true;
      }

      rows.push({
        label: rowInfo.text,
        title: title,
        goNode: btn,
        goWord: word,
        done: done,
        skip: skip,
      });
    }
  }
  return rows;
}

/* ─────────────────────── 各任务的执行动作 ─────────────────────── */

/** 日签打卡：页面里找签到按钮点掉 */
function doSignIn() {
  L("    → 日签打卡");
  var ok = false;
  var words = ["立即签到", "签到", "立即打卡", "打卡"];
  for (var i = 0; i < words.length; i++) {
    if (tapText([words[i]], 4000, "签到按钮")) {
      ok = true;
      sleep(1800);
      dismissPopups();
      break;
    }
  }
  if (!ok) L("    · 没找到签到按钮");
  return ok;
}

/** 浏览空间动态：滑 10 屏，每屏停 1.6 秒（够生成阅读记录） */
function doBrowseFeed() {
  L("    → 浏览空间动态（滑 10 次）");
  sleep(2000);
  dismissPopups();
  for (var i = 0; i < 10; i++) {
    swipeUp();
    sleep(1600);
    L("      第 " + (i + 1) + "/10 屏");
  }
  return true;
}

/**
 * 发布私密说说：进说说编辑页 → 输入文字 → 权限切「私密」→ 发表
 * 输入框和权限入口位置不固定，找不到就放弃这一条（不影响其它任务）。
 */
function doPostSecret() {
  L("    → 发布私密说说");
  sleep(2000);

  var editors = [];
  try {
    editors = className("android.widget.EditText").find();
  } catch (e) {}

  if (editors.length === 0) {
    L("    · 没有输入框，可能不在说说编辑页，跳过");
    return false;
  }

  var editor = editors[0];
  try {
    editor.setText("今天也要元气满满呀");
  } catch (e2) {
    L("    · 填字失败：" + e2);
    return false;
  }
  sleep(900);
  L("    ✓ 已填入文字");

  // 切私密：找「公开」「权限」「谁可以看」这类入口
  var permWords = ["公开", "谁可以看", "权限设置", "可见范围"];
  var permNode = findText(permWords, 2500);
  if (permNode) {
    tapNode(permNode, "权限入口");
    sleep(1200);
    var secret = findText(["私密", "仅自己可见", "仅自己"], 3000);
    if (secret) {
      tapNode(secret, "私密");
      sleep(1000);
      L("    ✓ 已切私密");
    } else {
      L("    · 没找到「私密」选项");
    }
  } else {
    L("    · 没找到权限入口，按默认权限发");
  }

  var posted = tapText(["发表", "发布", "发送"], 4000, "发表按钮");
  sleep(2000);
  dismissPopups();
  return posted;
}

/** 盲盒签：点开盲盒 → 分享/发布到空间 */
function doBlindBox() {
  L("    → 盲盒签");
  sleep(1500);
  var opened = tapText(["开启盲盒", "立即开启", "抽盲盒", "开盒", "立即参与", "参与"], 5000, "开盲盒");
  sleep(2000);
  dismissPopups();
  L("    · 开盒" + (opened ? "已点" : "没找到按钮"));
  return opened;
}

/** 经典农场：打开小游戏，停留一会儿 */
function doFarm() {
  L("    → QQ经典农场");
  sleep(4000);
  dismissPopups();
  sleep(3000);
  return true;
}

/** 视频 / 漫剧：播放并停留 12 秒 */
function doVideo() {
  L("    → 视频任务（停留 12 秒）");
  sleep(2000);
  dismissPopups();
  sleep(12000);
  return true;
}

/** 福利券：找领取按钮点掉 */
function doClaim() {
  L("    → 会员福利券");
  sleep(1500);
  var got = false;
  var words = ["立即领取", "领取", "一键领取", "收下"];
  for (var i = 0; i < words.length; i++) {
    var nodes = [];
    try {
      nodes = textContains(words[i]).find();
    } catch (e) {}
    for (var k = 0; k < nodes.length && k < 5; k++) {
      if (tapNode(nodes[k], "领券「" + words[i] + "」")) {
        got = true;
        sleep(1200);
        dismissPopups();
      }
    }
    if (got) break;
  }
  return got;
}

/** 体验小游戏 15 秒：等加载 → 点几下屏幕触发开始 → 停留凑够时长 */
function doMiniGame() {
  L("    → 体验小游戏（停留 18 秒）");
  sleep(5000);
  dismissPopups();
  for (var i = 0; i < 3; i++) {
    try {
      click(device.width / 2, device.height / 2);
    } catch (e) {}
    sleep(1500);
  }
  sleep(12000);
  return true;
}

/** 看免费小说：进去翻几页，停留一会儿 */
function doReadNovel() {
  L("    → 看免费小说（翻页 + 停留）");
  sleep(3000);
  dismissPopups();
  for (var i = 0; i < 3; i++) {
    swipeUp();
    sleep(6000);
  }
  return true;
}

/** 听歌领金币：点播放，停留 */
function doListenSong() {
  L("    → 听歌领金币");
  sleep(3000);
  dismissPopups();
  var played = tapText(["播放", "立即播放", "听歌", "去听歌"], 4000, "播放按钮");
  L("    · 播放" + (played ? "已点" : "没找到按钮"));
  sleep(15000);
  return played;
}

/* 任务名 → 动作 的映射。顺序即优先级，先匹配到的先用。 */
var TASK_SPECS = [
  { match: ["日签"], run: doSignIn, name: "日签打卡" },
  { match: ["盲盒"], run: doBlindBox, name: "盲盒签" },
  { match: ["农场"], run: doFarm, name: "经典农场" },
  { match: ["漫剧"], run: doVideo, name: "10秒漫剧" },
  { match: ["视频"], run: doVideo, name: "视频任务" },
  { match: ["说说"], run: doPostSecret, name: "发布空间说说" },
  { match: ["好友动态"], run: doBrowseFeed, name: "浏览空间动态" },
  { match: ["小游戏"], run: doMiniGame, name: "小游戏15s" },
  { match: ["小说"], run: doReadNovel, name: "看免费小说" },
  { match: ["听歌"], run: doListenSong, name: "听歌领金币" },
  { match: ["福利社", "福利券"], run: doClaim, name: "会员福利券" },
];

function pickHandler(label) {
  for (var i = 0; i < TASK_SPECS.length; i++) {
    var spec = TASK_SPECS[i];
    for (var k = 0; k < spec.match.length; k++) {
      if (label.indexOf(spec.match[k]) >= 0) return spec;
    }
  }
  return null;
}

/* ─────────────────────── 返回任务页 ─────────────────────── */

/** 当前是否真的在 QQ 里（AutoJs 自己的界面也有「QQ等级加速打卡」「每日任务」这类字，必须先卡包名） */
function inQQ() {
  var pkg = "";
  try {
    pkg = currentPackage() || "";
  } catch (e) {}
  return pkg === QQ;
}

function onTaskPage() {
  if (!inQQ()) return false;
  return findText(["去完成", "立即完成", "每日任务", "任务中心"], 0) !== null;
}

function backToTasks() {
  for (var i = 0; i < 4; i++) {
    if (onTaskPage()) return true;
    try {
      back();
    } catch (e) {}
    sleep(1200);
    dismissPopups();
  }
  return onTaskPage();
}

/* ─────────────────────── dump ─────────────────────── */

function dumpScreen(tag) {
  L("──── dump[" + (tag || "") + "] 前台=" + fg() + " ────");

  var root = null;
  try {
    root = auto.root;
  } catch (e) {}
  if (!root) {
    try {
      root = auto.rootInActiveWindow;
    } catch (e2) {}
  }
  if (!root) root = className("").findOnce();
  if (!root) {
    L("拿不到根节点");
    return;
  }

  var count = 0;
  var MAX = 500;

  function walk(node, depth) {
    if (!node || count > MAX) return;
    count++;

    var cls = String(node.className() || "")
      .replace("android.widget.", "")
      .replace("android.view.", "");
    var text = String(node.text() || "").replace(/\s+/g, " ").trim();
    var desc = String(node.desc() || "").replace(/\s+/g, " ").trim();
    var clk = false;
    try {
      clk = !!node.clickable();
    } catch (e) {}
    var b = null;
    try {
      b = node.bounds();
    } catch (e2) {}

    if (text || desc || clk) {
      var line = pad(depth) + cls;
      if (clk) line += " [可点]";
      if (text) line += ' text="' + text + '"';
      if (desc) line += ' desc="' + desc + '"';
      if (b) line += " (" + b.centerX() + "," + b.centerY() + ")";
      L(line);
    }

    var n = 0;
    try {
      n = node.childCount();
    } catch (e3) {}
    for (var i = 0; i < n; i++) {
      var c = null;
      try {
        c = node.child(i);
      } catch (e4) {}
      if (c) walk(c, depth + 1);
    }
  }

  walk(root, 0);
  L("──── dump 结束，节点 " + count + " 个 ────");
}

/* ─────────────────────── 打开 QQ 并导航到任务页 ─────────────────────── */

var MY_UIN = "3571756351"; // 本人 QQ 号，个人资料卡 scheme 要用
var SCHEME_CARD =
  "mqqapi://card/show_pslcard?src_type=internal&version=1&uin=" +
  MY_UIN +
  "&card_type=person&source=1";

/** 判断是否到了「账号信息 / 我的等级」页（任务列表就在这页往下滚） */
function onLevelPage() {
  if (!inQQ()) return false;
  var words = ["今日加速", "我的等级", "QQ等级加速", "每日任务", "等级加速"];
  for (var i = 0; i < words.length; i++) {
    if (textContains(words[i]).findOnce()) return true;
  }
  return onTaskPage();
}

/** 等 QQ 到前台，等到了返回 true */
function waitQQ(ms) {
  var end = Date.now() + ms;
  while (Date.now() < end) {
    sleep(600);
    var p = "";
    try {
      p = currentPackage() || "";
    } catch (e) {}
    if (p === QQ) {
      L("QQ 已在前台 ✓");
      sleep(2000);
      return true;
    }
  }
  return false;
}

/** 打开 QQ：三条路依次试，每步都记日志 */
function launchQQ() {
  var pkg = "";
  try {
    pkg = currentPackage() || "";
  } catch (e) {}
  L("当前前台包名：" + (pkg ? pkg : "(读不到，无障碍可能没连)"));

  if (pkg === QQ) {
    L("QQ 已经在前台");
    return true;
  }

  // 路 1：app.launch
  L("正在打开 QQ（路 1：app.launch）…");
  try {
    var r1 = app.launch(QQ);
    L("  app.launch 返回：" + r1);
  } catch (e) {
    L("  app.launch 抛错：" + e);
  }
  if (waitQQ(6000)) return true;

  // 路 2：直接发 LAUNCHER Intent（绕开 app.launch 的包名查询）
  L("换路 2：LAUNCHER Intent…");
  try {
    app.startActivity({
      action: "android.intent.action.MAIN",
      category: "android.intent.category.LAUNCHER",
      packageName: QQ,
      flags: 0x10200000, // NEW_TASK | RESET_TASK_IF_NEEDED
    });
    L("  Intent 已发出");
  } catch (e) {
    L("  Intent 抛错：" + e);
  }
  if (waitQQ(8000)) return true;

  // 路 3：shell am start（有 root 或 Shizuku 时可用）
  L("换路 3：am start…");
  try {
    var r3 = shell("am start -n com.tencent.mobileqq/.activity.SplashActivity", true);
    L("  am start: code=" + r3.code + " " + String(r3.result || "").slice(0, 120));
  } catch (e) {
    L("  shell 不可用：" + e);
  }
  if (waitQQ(8000)) return true;

  L("✗ 三条路都没把 QQ 拉起来");
  toast("打不开 QQ：请给 AutoJs 开「后台弹出界面」权限");
  return false;
}

/** 用 mqqapi scheme 直接打开自己的个人资料卡 */
function openProfileCard() {
  L("用 scheme 打开个人资料卡（uin=" + MY_UIN + "）…");
  try {
    app.startActivity({
      action: "android.intent.action.VIEW",
      data: SCHEME_CARD,
      flags: 0x10000000,
    });
  } catch (e) {
    L("scheme 抛错：" + e);
    return false;
  }
  sleep(3500);
  var pkg = "";
  try {
    pkg = currentPackage() || "";
  } catch (e) {}
  L("scheme 之后前台：" + pkg);
  return pkg === QQ;
}

/** 在「我的资料」页点等级徽章。等级信息在 desc 里（text 是一串符号），必须用 descContains */
function tapLevelBadge() {
  var n = descContains("等级").findOnce();
  if (!n) n = textContains("等级").findOnce();
  if (!n) {
    L("  没找到等级徽章");
    return false;
  }
  var label = "";
  try {
    label = n.desc() || n.text() || "";
  } catch (e) {}
  L("  点等级徽章：「" + label + "」");
  tapNode(n, "等级徽章");
  sleep(3000);
  return true;
}

/** 进「我的资料」页：点左上角头像 */
function openMyProfile() {
  if (descContains("等级").findOnce() || text("我的资料").findOnce()) {
    L("✓ 已在「我的资料」页");
    return true;
  }

  L("点左上角头像进个人资料…");
  var cands = ["头像", "查看大头像或编辑头像"];
  for (var i = 0; i < cands.length; i++) {
    var n = descContains(cands[i]).findOnce();
    if (n) {
      L("  命中「" + cands[i] + "」");
      tapNode(n, cands[i]);
      sleep(2800);
      break;
    }
  }

  if (!descContains("等级").findOnce() && !text("我的资料").findOnce()) {
    L("  desc 没命中，按坐标点头像兜底");
    try {
      click(Math.round(device.width * 0.09), Math.round(device.height * 0.055));
    } catch (e) {}
    sleep(2800);
  }

  return !!(descContains("等级").findOnce() || text("我的资料").findOnce());
}

/** 综合导航：QQ → 我的资料 → 等级徽章 → 任务列表 */
function reachTaskPage() {
  if (onLevelPage()) {
    L("✓ 已经在等级页");
    return true;
  }

  if (!launchQQ()) return false;
  if (onLevelPage()) {
    L("✓ QQ 恢复后就在等级页");
    return true;
  }

  // 主路：头像 → 我的资料 → 等级徽章，全程无障碍点击，不依赖 scheme
  if (openMyProfile()) {
    if (tapLevelBadge()) {
      for (var k = 0; k < 3; k++) {
        if (onLevelPage()) {
          L("✓ 已进入等级页");
          return true;
        }
        swipeUp();
        sleep(1500);
      }
    }
  }

  // 备路：scheme 打开资料卡（MIUI 会弹一次确认，慢一点再判断）
  L("尝试 scheme 打开资料卡…");
  if (openProfileCard()) {
    if (onLevelPage()) {
      L("✓ scheme 直达等级页");
      return true;
    }
    if (tapLevelBadge() && onLevelPage()) {
      L("✓ 经 scheme 资料卡进入等级页");
      return true;
    }
  }

  // 兜底：滚动继续找
  for (var i = 0; i < 3; i++) {
    swipeUp();
    sleep(1200);
    if (onLevelPage()) {
      L("✓ 滚动后找到等级页");
      return true;
    }
  }

  return false;
}

/* ─────────────────────── 主流程 ─────────────────────── */

L("═══ QQ 每日任务流水线 ═══ " + new Date().toLocaleString());
L("前台：" + fg());

if (!reachTaskPage()) {
  L("✗ 自动导航失败，先把当前界面结构存下来");
  dumpScreen("导航失败");
  try {
    files.ensureDir(OUT_DIR + "/");
    files.write(OUT_FILE, dumpLines.join("\n"));
    L("界面结构已写入：" + OUT_FILE);
  } catch (e) {
    L("写文件失败：" + e);
  }

  // 兜底：给你 60 秒手动切过去
  L("给你 60 秒手动打开 QQ 的等级页…");
  toast("自动打开失败，请手动切到 QQ 等级页");

  var waitEnd = Date.now() + 60000;
  var ready = false;
  while (Date.now() < waitEnd) {
    if (onLevelPage()) {
      ready = true;
      break;
    }
    sleep(900);
  }

  if (!ready) {
    L("60 秒内仍没检测到等级页，退出");
    toast("没找到任务页，结构已存 " + OUT_FILE);
    exit();
  }
}

L("✓ 已在等级页，开始扫描任务");

// 任务列表通常在等级卡片下方，先滚到出现任务行为止
L("定位任务列表…");
var foundList = false;
for (var s = 0; s < 5; s++) {
  if (
    text("去完成").findOnce() ||
    text("去添加").findOnce() ||
    text("已完成").findOnce()
  ) {
    foundList = true;
    break;
  }
  swipeUp();
  sleep(1200);
}
L(foundList ? "✓ 已定位到任务列表" : "· 首屏没看到任务按钮，边滚边找");

var finished = {};
var round = 0;
var MAX_ROUND = 3;

while (round < MAX_ROUND) {
  round++;
  var rows = scanTasks();
  L("── 第 " + round + " 轮：扫到 " + rows.length + " 个「去完成」按钮");

  if (rows.length === 0) {
    L("   这一屏没有可执行的任务");
    swipeUp();
    sleep(1500);
    rows = scanTasks();
    L("   滚动后：" + rows.length + " 个");
    if (rows.length === 0) break;
  }

  var acted = 0;

  for (var i = 0; i < rows.length; i++) {
    var row = rows[i];
    if (row.done) {
      L("  [跳过] 已完成：" + row.title);
      continue;
    }
    if (row.skip) {
      L("  [跳过] 付费/会员类，不代下单：" + row.title);
      continue;
    }
    if (finished[row.label]) {
      L("  [跳过] 本轮已处理过：" + row.title);
      continue;
    }

    var spec = pickHandler(row.title);
    if (!spec) {
      L("  [未知任务] " + row.title + " —— 没有对应动作，跳过");
      continue;
    }

    L("  [执行] " + spec.name + "　任务：" + row.title);
    finished[row.label] = true;

    // 点「去完成」
    var jumped = tapNode(row.goNode, row.goWord);
    if (!jumped) {
      L("    · 点「去完成」失败");
      continue;
    }

    sleep(2500);
    dismissPopups();

    if (guardPayment()) {
      L("    · 已退出付费页，跳过这条");
      backToTasks();
      continue;
    }

    // 做动作
    var ok = false;
    try {
      ok = spec.run();
    } catch (e) {
      L("    · 动作抛异常：" + e);
    }

    // 领奖（有些任务完成后要手动点领）
    if (ok) {
      dismissPopups();
      tapText(["领取奖励", "领取", "立即领取"], 2500, "完成后领奖");
      dismissPopups();
    }

    // 回到任务页
    if (!backToTasks()) {
      L("    · 回不到任务页，本轮结束");
      break;
    }
    acted++;
    sleep(1200);
  }

  if (acted === 0) {
    // 这一屏没做成任何事，滚一下找下一批
    swipeUp();
    sleep(1500);
  }
}

/* ─────────────────────── 收口 ─────────────────────── */

L("═══ 结束，处理了 " + Object.keys(finished).length + " 条 ═══");
for (var key in finished) {
  L("  · " + key);
}

dumpScreen("收尾");

try {
  files.ensureDir(OUT_DIR + "/");
  files.write(OUT_FILE, dumpLines.join("\n"));
  L("日志已写入：" + OUT_FILE);
} catch (e2) {
  L("写日志失败：" + e2);
}

toast("任务跑完，处理 " + Object.keys(finished).length + " 条");
