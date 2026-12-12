/**
 * QQ 每日打卡 —— 模拟点击版
 *
 * 思路：让 QQ 用**自己的内置浏览器**打开打卡页（登录态是 QQ 自带的，不用导出 cookie），
 * 然后用无障碍把页面里的「签到」按钮挨个点掉。
 *
 * 打开页面有三条路依次试，全失败就转「手动导航」：你手动在 QQ 里进到打卡页，
 * 脚本一旦检测到签到按钮就立刻接管。
 *
 * 为什么用坐标点击而不是 node.click()：
 * QQ 内置浏览器是 X5 内核，页面里的按钮经无障碍代理之后，click() 经常是空操作，
 * 点 bounds 中心坐标才真正落到页面上。
 *
 * 用法：AutoJs 里直接运行。首次会要无障碍权限。
 * 调试：把 DEBUG 改成 true，会把当前界面的所有可点节点打到控制台。
 */

"auto";

var DEBUG = false;

var QQ = "com.tencent.mobileqq";
var PAGE = "https://ti.qq.com/signin/public/index.html";

/* 同一个地址的 base64，mqqapi 的 url_prefix 参数要求 base64 */
var PAGE_B64 = "aHR0cHM6Ly90aS5xcS5jb20vc2lnbmluL3B1YmxpYy9pbmRleC5odG1s";

/* 页面里「签到」类按钮可能出现的文字。宁可多列，命中后再按可点性过滤。 */
var SIGN_WORDS = ["立即签到", "签到", "立即打卡", "打卡", "领取", "立即领取", "收下"];

/* 签到后弹窗的关闭按钮 */
var CLOSE_WORDS = ["知道了", "确定", "确定并领取", "开心收下", "收下", "好的", "我知道了", "关闭"];

/* 说明性文字，命中要排除掉，避免点到「签到规则」这种 */
var NOISE_WORDS = ["规则", "说明", "详情", "查看", "帮助", "更多", "历史"];

toast("等待无障碍权限…");
auto.waitFor();

log("═══ QQ 每日打卡（模拟点击）═══");

/* ────────────────────────── 工具 ────────────────────────── */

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

/** 节点自身或往上任一层可点，就算可点（WebView 常把 clickable 挂在父节点） */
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

function isNoise(text) {
  for (var i = 0; i < NOISE_WORDS.length; i++) {
    if (text.indexOf(NOISE_WORDS[i]) >= 0) return true;
  }
  return false;
}

/** 点一个节点：优先坐标点击，坐标失败再退回 node.click() */
function tapNode(node, label) {
  var b = null;
  try {
    b = node.bounds();
  } catch (e) {}

  if (!b) {
    try {
      node.click();
      log("  · click() 无坐标：" + label);
      return true;
    } catch (e2) {
      return false;
    }
  }

  if (b.centerY() <= 0 || b.centerY() >= device.height) {
    log("  · 跳过屏幕外元素：" + label + " y=" + b.centerY());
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

  log(
    (ok ? "  ✓ 点击：" : "  ✗ 点击失败：") +
      label +
      " @(" +
      b.centerX() +
      "," +
      b.centerY() +
      ")"
  );
  return ok;
}

/** 把页面里的签到类按钮全找出来 */
function findSignButtons() {
  var out = [];
  var seen = {};

  for (var w = 0; w < SIGN_WORDS.length; w++) {
    var word = SIGN_WORDS[w];
    var nodes = [];
    try {
      nodes = textContains(word).find();
    } catch (e) {
      continue;
    }

    for (var i = 0; i < nodes.length; i++) {
      var t = String(nodes[i].text() || "").replace(/\s+/g, "");
      if (!t) continue;
      if (t.length > 8) continue; // 长句是说明文字
      if (isNoise(t)) continue;
      if (!clickableUp(nodes[i], 4)) continue;

      var b = null;
      try {
        b = nodes[i].bounds();
      } catch (e2) {}
      var key = t + "@" + (b ? b.centerX() + "," + b.centerY() : "?");
      if (seen[key]) continue;
      seen[key] = true;

      out.push({ node: nodes[i], text: t });
    }
  }
  return out;
}

/** 点掉签到后的弹窗 */
function dismissPopups() {
  var closed = 0;
  for (var round = 0; round < 3; round++) {
    var hit = false;
    for (var i = 0; i < CLOSE_WORDS.length; i++) {
      var n = null;
      try {
        n = text(CLOSE_WORDS[i]).findOnce();
      } catch (e) {}
      if (n) {
        tapNode(n, "弹窗按钮「" + CLOSE_WORDS[i] + "」");
        hit = true;
        closed++;
        sleep(800);
        break;
      }
    }
    if (!hit) break;
  }
  return closed;
}

/** 页面上滚动，让可能有按钮的区域进入视野 */
function scrollPage() {
  try {
    var w = device.width;
    var h = device.height;
    swipe(w / 2, h * 0.68, w / 2, h * 0.4, 500);
    sleep(1500);
    return true;
  } catch (e) {
    return false;
  }
}

/** 当前前台是不是 QQ */
function inQQ() {
  return fg() === QQ;
}

/** 等页面上出现签到按钮，最多等 timeout 毫秒 */
function waitForSignButton(timeoutMs) {
  var end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    var list = findSignButtons();
    if (list.length > 0) return list;
    sleep(600);
  }
  return [];
}

/** 调试：把当前屏幕上有文字/可点的节点全打出来 */
function dumpUI() {
  log("──── 界面结构 dump ────");
  log("前台：" + fg());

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
    log("拿不到根节点");
    return;
  }

  var count = 0;
  var MAX = 600;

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
      log(line);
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
  log("──── dump 结束，节点 " + count + " 个 ────");
}

/**
 * 试一次指定 intent。返回 true 表示发出去了（不代表 QQ 真的接了）。
 */
function fireIntent(action, data, pkg) {
  try {
    app.startActivity({
      action: action,
      data: data,
      packageName: pkg,
      flags: 0x10000000,
    });
    return true;
  } catch (e) {
    log("  × intent 抛出异常：" + e);
    return false;
  }
}

/* ────────────────────────── 打开打卡页 ────────────────────────── */

var MQQAPI_URL =
  "mqqapi://forward/url?url_prefix=" + PAGE_B64 + "&version=1&src_type=web";

var ATTEMPTS = [
  { name: "mqqapi 内部转发", action: "android.intent.action.VIEW", data: MQQAPI_URL },
  { name: "https 直达 QQ", action: "android.intent.action.VIEW", data: PAGE },
];

var opened = false;

for (var a = 0; a < ATTEMPTS.length; a++) {
  log("① 尝试打开 [" + ATTEMPTS[a].name + "]…");
  fireIntent(ATTEMPTS[a].action, ATTEMPTS[a].data, QQ);
  sleep(5000);

  if (inQQ()) {
    log("  ✓ 已进入 QQ（" + ATTEMPTS[a].name + "）");
    opened = true;
    break;
  }
  log("  × 前台是 " + fg() + "，没进 QQ");
}

if (!opened) {
  log("① 兜底：直接启动 QQ 首页…");
  try {
    app.launch(QQ);
  } catch (e) {
    log("  × app.launch 失败：" + e);
  }
  sleep(4000);
  if (inQQ()) {
    log("  ✓ 已启动 QQ 首页（但没自动到打卡页）");
    opened = true;
  }
}

/* 自动打开全失败 → 转手动导航，脚本盯着屏幕等 */
if (!opened) {
  log("✗ 三条路都没能把 QQ 拉到前台");
  log("  当前前台：" + fg());
  toast("自动打开失败，请手动打开 QQ 并进入打卡页");
  log("② 转手动模式：请手动打开 QQ → 进入打卡页，脚本等你 90 秒…");

  var endWait = Date.now() + 90000;
  var manualList = [];
  while (Date.now() < endWait) {
    if (inQQ()) {
      var probe = findSignButtons();
      if (probe.length > 0) {
        manualList = probe;
        log("  ✓ 检测到签到按钮，接管");
        break;
      }
    }
    sleep(800);
  }

  if (manualList.length === 0) {
    log("✗ 90 秒内没检测到签到按钮");
    log("  当前前台：" + fg());
    toast("没等到打卡页，先看看界面结构");
    dumpUI();
    exit();
  }

  // 手动模式下已经拿到按钮，直接跳到点击环节
  runClicks(manualList);
  finish();
  exit();
}

/* ────────────────────────── 自动模式主流程 ────────────────────────── */

log("② 等页面渲染出签到按钮…");
var found = waitForSignButton(18000);

if (found.length === 0) {
  log("页面上没找到签到按钮，先滚动一次再试");
  scrollPage();
  found = waitForSignButton(8000);
}

if (found.length === 0) {
  log("✗ 仍然没找到签到按钮");
  toast("没找到签到按钮，界面结构已打印");
  dumpUI();
  exit();
}

runClicks(found);
finish();

/* ────────────────────────── 点击与收口 ────────────────────────── */

function runClicks(list) {
  log("③ 找到 " + list.length + " 个可点的签到类按钮：");
  for (var i = 0; i < list.length; i++) {
    log("  [" + i + "] " + list[i].text);
  }

  var tapped = 0;
  for (var k = 0; k < list.length; k++) {
    if (tapNode(list[k].node, list[k].text)) {
      tapped++;
      sleep(1600);
      var closed = dismissPopups();
      if (closed > 0) log("  关掉 " + closed + " 个弹窗");
    }
  }

  // 滚一屏看有没有藏着的（日签/晚安/收集卡常分屏）
  log("④ 向下滚动，检查是否还有未点的卡…");
  scrollPage();
  var more = waitForSignButton(6000);
  var extra = 0;
  for (var m = 0; m < more.length; m++) {
    var t2 = more[m].text;
    var dup = false;
    for (var n = 0; n < list.length; n++) {
      if (list[n].text === t2) dup = true;
    }
    if (dup) continue;
    if (tapNode(more[m].node, t2)) {
      extra++;
      sleep(1600);
      dismissPopups();
    }
  }

  log("═══ 完成：点了 " + (tapped + extra) + " 个（首页 " + tapped + "，滚动后 " + extra + "）═══");
  if (tapped + extra === 0) {
    toast("一个都没点上，建议把 DEBUG 改成 true 再跑");
    dumpUI();
  } else {
    toast("打卡完成，共点击 " + (tapped + extra) + " 处");
  }

  if (DEBUG) dumpUI();
}

function finish() {
  // 占位：保持结构对称，方便以后加落盘日志
}
