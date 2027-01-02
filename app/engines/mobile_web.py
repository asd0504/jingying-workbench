"""手机网页版语言助手页面（内置单页 HTML，无外部 CDN 依赖）。

v0.20.0：豆包风格移动端聊天界面，由 app.engines.mobile_server 在局域网内提供。
页面只负责展示与交互，不包含任何 API Key；所有模型调用都在电脑端完成。
"""

from __future__ import annotations

MOBILE_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0d1117">
<title>净影 · 对话助手</title>
<style>
  :root {
    --bg: #0d1117;
    --panel: #121821;
    --panel-2: #171f2b;
    --line: rgba(255, 255, 255, .08);
    --text: #e8eef8;
    --muted: #8e9bb0;
    --accent: #4f8dff;
    --accent-2: #2f6ef0;
    --user: #2b66e8;
    --assistant: #1a2230;
    --danger: #ff6b6b;
    --ok: #4ade80;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html, body { height: 100%; margin: 0; }
  body {
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    font-size: 15px;
    line-height: 1.55;
    overscroll-behavior: none;
  }
  .hidden { display: none !important; }
  .muted { color: var(--muted); }
  button, input, select, textarea { font: inherit; color: inherit; }
  button { cursor: pointer; }

  /* ---------- 登录 ---------- */
  .login-screen {
    position: fixed; inset: 0; z-index: 100;
    display: flex; align-items: center; justify-content: center;
    padding: 24px;
    background: radial-gradient(circle at 50% 15%, rgba(79, 141, 255, .20), transparent 55%), var(--bg);
  }
  .login-card {
    width: 100%; max-width: 360px;
    background: linear-gradient(180deg, rgba(23, 31, 43, .98), rgba(16, 22, 32, .98));
    border: 1px solid var(--line);
    border-radius: 20px;
    padding: 28px 22px 22px;
    box-shadow: 0 22px 60px rgba(0, 0, 0, .45);
  }
  .brand-logo {
    width: 54px; height: 54px; border-radius: 16px;
    display: flex; align-items: center; justify-content: center;
    background: linear-gradient(145deg, #5b9dff, #2457d6);
    color: #fff; font-size: 18px; font-weight: 800; letter-spacing: 1px;
    margin-bottom: 16px;
    box-shadow: 0 8px 24px rgba(47, 110, 240, .38);
  }
  .login-card h1 { font-size: 21px; margin: 0 0 6px; }
  .login-card p { margin: 0 0 18px; color: var(--muted); font-size: 13px; }
  .login-input {
    width: 100%; height: 46px; border-radius: 12px;
    border: 1px solid var(--line); background: #0b1017;
    padding: 0 13px; font-size: 16px; outline: none;
    letter-spacing: 1px;
  }
  .login-input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(79, 141, 255, .16); }
  .login-btn {
    width: 100%; height: 46px; margin-top: 12px; border: 0; border-radius: 12px;
    background: linear-gradient(135deg, #5b9dff, #2f6ef0);
    color: #fff; font-weight: 700; font-size: 16px;
  }
  .login-btn:disabled { opacity: .6; }
  .login-error { min-height: 20px; margin-top: 10px; color: var(--danger); font-size: 13px; }
  .login-tip { margin-top: 10px; color: var(--muted); font-size: 12px; line-height: 1.6; }

  /* ---------- 应用骨架 ---------- */
  .app { display: flex; height: 100dvh; width: 100%; overflow: hidden; position: relative; }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; height: 100dvh; position: relative; }
  .overlay {
    position: fixed; inset: 0; z-index: 30;
    background: rgba(0, 0, 0, .55); opacity: 0; pointer-events: none; transition: opacity .2s;
  }
  .overlay.show { opacity: 1; pointer-events: auto; }

  /* ---------- 侧栏 ---------- */
  .drawer {
    position: fixed; top: 0; left: 0; bottom: 0; z-index: 40;
    width: min(84vw, 330px);
    background: #111722;
    border-right: 1px solid var(--line);
    transform: translateX(-104%);
    transition: transform .22s ease;
    display: flex; flex-direction: column;
    padding-top: env(safe-area-inset-top);
  }
  .drawer.open { transform: translateX(0); }
  .drawer-head {
    display: flex; align-items: center; justify-content: space-between;
    padding: 16px 14px 10px;
  }
  .drawer-brand { font-size: 18px; font-weight: 800; letter-spacing: .5px; }
  .drawer-brand span { color: var(--muted); font-size: 12px; font-weight: 500; margin-left: 6px; }
  .icon-btn {
    width: 36px; height: 36px; border-radius: 10px; border: 1px solid transparent;
    background: transparent; color: var(--text); font-size: 19px; line-height: 1;
    display: inline-flex; align-items: center; justify-content: center;
  }
  .icon-btn:active { background: rgba(255, 255, 255, .08); }
  .drawer-new {
    margin: 4px 12px 10px; height: 40px; border-radius: 11px;
    border: 1px solid rgba(79, 141, 255, .35);
    background: rgba(79, 141, 255, .15);
    color: #b9d1ff; font-weight: 700;
  }
  .session-list { flex: 1; overflow-y: auto; padding: 0 8px 8px; -webkit-overflow-scrolling: touch; }
  .session-item {
    display: flex; align-items: center; gap: 2px;
    border-radius: 11px; padding: 3px 2px; margin-bottom: 4px;
    border: 1px solid transparent;
  }
  .session-item.active { background: rgba(79, 141, 255, .14); border-color: rgba(79, 141, 255, .28); }
  .session-main {
    flex: 1; min-width: 0; text-align: left; background: transparent; border: 0;
    padding: 7px 8px; border-radius: 9px;
  }
  .session-name { font-size: 14px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .session-meta { font-size: 11px; color: var(--muted); margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .session-act {
    width: 30px; height: 30px; border-radius: 8px; border: 0; background: transparent;
    color: var(--muted); font-size: 14px; flex: 0 0 auto;
  }
  .session-act:active { background: rgba(255, 255, 255, .08); color: var(--text); }
  .drawer-foot { border-top: 1px solid var(--line); padding: 10px 12px calc(12px + env(safe-area-inset-bottom)); }
  .drawer-foot-btn {
    width: 100%; height: 36px; margin-bottom: 7px; border-radius: 10px;
    border: 1px solid var(--line); background: rgba(255, 255, 255, .03);
    font-size: 13px;
  }
  .drawer-note { font-size: 11px; color: var(--muted); line-height: 1.55; margin-top: 4px; }

  /* ---------- 顶栏与模型栏 ---------- */
  .topbar {
    display: flex; align-items: center; gap: 4px;
    padding: calc(8px + env(safe-area-inset-top)) 8px 6px;
    background: rgba(13, 17, 23, .92);
    border-bottom: 1px solid var(--line);
  }
  .title-wrap { flex: 1; min-width: 0; text-align: center; }
  .session-title { font-size: 15px; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .mode-hint { font-size: 11px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 1px; }
  .modelbar {
    display: flex; align-items: center; gap: 7px; padding: 7px 10px;
    background: rgba(18, 24, 33, .88);
    border-bottom: 1px solid var(--line);
  }
  .provider-toggle {
    display: flex; background: #0b1017; border: 1px solid var(--line);
    border-radius: 10px; padding: 2px; flex: 0 0 auto;
  }
  .provider-btn {
    border: 0; background: transparent; color: var(--muted);
    height: 28px; padding: 0 9px; border-radius: 8px; font-size: 12px; font-weight: 600;
  }
  .provider-btn.active { background: #26354d; color: #dbe8ff; }
  .model-select {
    flex: 1; min-width: 0; height: 34px; border-radius: 10px;
    background: #0b1017; border: 1px solid var(--line);
    padding: 0 8px; font-size: 13px; outline: none;
  }
  .model-notice {
    padding: 7px 12px; font-size: 12px; color: #ffd28a;
    background: rgba(255, 190, 90, .08); border-bottom: 1px solid rgba(255, 190, 90, .16);
  }

  /* ---------- 消息区 ---------- */
  .messages {
    flex: 1; overflow-y: auto; padding: 14px 12px 8px;
    -webkit-overflow-scrolling: touch; overscroll-behavior: contain;
  }
  .welcome { padding: 8vh 10px 20px; text-align: center; }
  .welcome-logo {
    width: 58px; height: 58px; border-radius: 18px; margin: 0 auto 14px;
    display: flex; align-items: center; justify-content: center;
    background: linear-gradient(145deg, #5b9dff, #2457d6);
    font-size: 18px; font-weight: 800; color: #fff;
    box-shadow: 0 10px 28px rgba(47, 110, 240, .32);
  }
  .welcome h2 { margin: 0 0 6px; font-size: 20px; }
  .welcome p { margin: 0 auto 18px; color: var(--muted); font-size: 13px; max-width: 280px; }
  .quick-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; max-width: 310px; margin: 0 auto; }
  .quick-chip {
    border: 1px solid var(--line); background: rgba(255, 255, 255, .04);
    color: #cdd9ee; border-radius: 12px; padding: 10px 8px; font-size: 13px;
    text-align: center;
  }
  .quick-chip:active { background: rgba(79, 141, 255, .16); border-color: rgba(79, 141, 255, .35); }
  .chat-list { display: flex; flex-direction: column; gap: 12px; padding-bottom: 6px; }
  .msg { display: flex; gap: 8px; align-items: flex-start; max-width: 100%; }
  .msg.user { justify-content: flex-end; }
  .msg.assistant { justify-content: flex-start; }
  .avatar {
    width: 28px; height: 28px; border-radius: 9px; flex: 0 0 auto;
    display: flex; align-items: center; justify-content: center;
    font-size: 12px; font-weight: 800; color: #fff; margin-top: 2px;
    background: linear-gradient(145deg, #5b9dff, #2457d6);
  }
  .bubble-wrap { max-width: 84%; min-width: 0; }
  .bubble {
    padding: 9px 12px; border-radius: 15px;
    word-break: break-word; overflow-wrap: anywhere;
  }
  .msg.user .bubble {
    background: linear-gradient(135deg, #3a78f5, #2b5fe0);
    color: #fff; border-bottom-right-radius: 5px;
    white-space: pre-wrap;
  }
  .msg.assistant .bubble {
    background: var(--assistant); border: 1px solid var(--line);
    border-top-left-radius: 5px; color: var(--text);
  }
  .bubble .cursor {
    display: inline-block; width: 7px; height: 15px; margin-left: 2px;
    vertical-align: -2px; background: #8fb6ff; border-radius: 1px;
    animation: blink 1s steps(2, start) infinite;
  }
  @keyframes blink { to { visibility: hidden; } }
  .bubble pre {
    margin: 8px 0; padding: 9px 10px; border-radius: 9px;
    background: #0b1017; border: 1px solid var(--line);
    overflow-x: auto; font-size: 12.5px; line-height: 1.5;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  }
  .bubble code {
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: .92em; background: rgba(255, 255, 255, .08);
    padding: 1px 4px; border-radius: 4px;
  }
  .bubble pre code { background: transparent; padding: 0; font-size: inherit; }
  .bubble h1, .bubble h2, .bubble h3, .bubble h4 { margin: 8px 0 4px; line-height: 1.35; }
  .bubble h1 { font-size: 17px; } .bubble h2 { font-size: 16px; } .bubble h3, .bubble h4 { font-size: 15px; }
  .bubble p { margin: 0 0 6px; } .bubble p:last-child { margin-bottom: 0; }
  .bubble ul, .bubble ol { margin: 5px 0 6px; padding-left: 20px; }
  .bubble li { margin: 2px 0; }
  .bubble a { color: #8ab6ff; }
  .bubble blockquote { margin: 6px 0; padding: 4px 9px; border-left: 3px solid rgba(79, 141, 255, .6); color: #b9c6da; background: rgba(79, 141, 255, .07); border-radius: 0 7px 7px 0; }
  .msg-actions { display: flex; gap: 6px; margin-top: 4px; padding-left: 2px; }
  .msg-action-btn {
    border: 0; background: transparent; color: var(--muted);
    font-size: 11px; padding: 2px 5px; border-radius: 6px;
  }
  .msg-action-btn:active { background: rgba(255, 255, 255, .08); color: var(--text); }
  .error-text { color: #ffb3b3; }

  .scroll-bottom {
    position: absolute; right: 14px; bottom: 112px; z-index: 5;
    width: 36px; height: 36px; border-radius: 50%;
    border: 1px solid var(--line); background: #1b2432; color: #cfe0ff;
    box-shadow: 0 6px 18px rgba(0, 0, 0, .35); font-size: 16px;
  }

  /* ---------- 底部输入 ---------- */
  .composer {
    border-top: 1px solid var(--line);
    background: rgba(15, 20, 28, .96);
    padding: 8px 10px calc(8px + env(safe-area-inset-bottom));
  }
  .composer-row { display: flex; align-items: flex-end; gap: 8px; }
  #input {
    flex: 1; min-height: 42px; max-height: 132px; resize: none;
    border-radius: 14px; border: 1px solid var(--line);
    background: #0b1017; padding: 10px 12px; font-size: 16px; line-height: 1.4;
    outline: none; overflow-y: auto;
  }
  #input:focus { border-color: rgba(79, 141, 255, .65); box-shadow: 0 0 0 3px rgba(79, 141, 255, .12); }
  .send-btn, .stop-btn {
    flex: 0 0 auto; height: 42px; padding: 0 15px; border-radius: 13px; border: 0;
    font-weight: 700; font-size: 14px;
  }
  .send-btn { background: linear-gradient(135deg, #5b9dff, #2f6ef0); color: #fff; }
  .send-btn:disabled { opacity: .45; }
  .stop-btn { background: rgba(255, 107, 107, .16); color: #ffb3b3; border: 1px solid rgba(255, 107, 107, .4); }
  .stop-btn:disabled { opacity: .6; }
  .composer-hint { margin-top: 5px; text-align: center; color: #69768a; font-size: 10.5px; }

  .toast {
    position: fixed; left: 50%; bottom: calc(84px + env(safe-area-inset-bottom));
    transform: translateX(-50%); z-index: 80;
    max-width: min(86vw, 360px);
    background: rgba(26, 34, 48, .96); color: #e9f0fb;
    border: 1px solid var(--line); border-radius: 12px;
    padding: 9px 14px; font-size: 13px; text-align: center;
    box-shadow: 0 10px 30px rgba(0, 0, 0, .45);
  }

  @media (min-width: 720px) {
    .app { max-width: 520px; margin: 0 auto; border-left: 1px solid var(--line); border-right: 1px solid var(--line); }
    .drawer { left: 50%; transform: translateX(calc(-50% - 520px)); }
    .drawer.open { transform: translateX(calc(-50% - 520px)); }
  }
</style>
</head>
<body>

<div id="login" class="login-screen">
  <div class="login-card">
    <div class="brand-logo">净影</div>
    <h1>手机访问对话助手</h1>
    <p>请输入电脑端「手机访问」面板中显示的访问口令</p>
    <input id="tokenInput" class="login-input" type="text" inputmode="text" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="访问口令">
    <button id="loginBtn" class="login-btn">进入对话</button>
    <div id="loginError" class="login-error"></div>
    <div class="login-tip">手机与电脑需要连接同一个 Wi-Fi 或电脑热点；在线 API Key 不会下发到手机。</div>
  </div>
</div>

<div id="app" class="app hidden">
  <div id="overlay" class="overlay"></div>
  <aside id="drawer" class="drawer">
    <div class="drawer-head">
      <div class="drawer-brand">净影<span>会话</span></div>
      <button id="closeDrawerBtn" class="icon-btn" aria-label="关闭会话列表">✕</button>
    </div>
    <button id="newChatBtn" class="drawer-new">＋ 新建对话</button>
    <div id="sessionList" class="session-list"></div>
    <div class="drawer-foot">
      <button id="clearCurrentBtn" class="drawer-foot-btn">清空当前对话</button>
      <button id="logoutBtn" class="drawer-foot-btn">退出登录</button>
      <div class="drawer-note">与电脑端共用会话与模型配置；回复由电脑端生成，在线 API Key 仅保存在电脑上。</div>
    </div>
  </aside>

  <main class="main">
    <header class="topbar">
      <button id="menuBtn" class="icon-btn" aria-label="打开会话列表">☰</button>
      <div class="title-wrap">
        <div id="sessionTitle" class="session-title">净影 · 对话助手</div>
        <div id="modeHint" class="mode-hint">本地 Ollama</div>
      </div>
      <button id="newChatTopBtn" class="icon-btn" aria-label="新建对话">＋</button>
    </header>

    <div class="modelbar">
      <div class="provider-toggle">
        <button class="provider-btn active" data-provider="local">本地</button>
        <button class="provider-btn" data-provider="online">在线</button>
      </div>
      <select id="modelSelect" class="model-select" aria-label="选择模型"></select>
      <button id="refreshModelsBtn" class="icon-btn" aria-label="刷新模型列表">↻</button>
    </div>
    <div id="modelNotice" class="model-notice hidden"></div>

    <div id="messages" class="messages">
      <div id="welcome" class="welcome">
        <div class="welcome-logo">净影</div>
        <h2>你好，我是净影助手</h2>
        <p>由电脑端本地 Ollama 或在线 API 提供支持，和桌面版共用会话与长期记忆。</p>
        <div class="quick-grid">
          <button class="quick-chip" data-prompt="请根据我刚检测到的显卡和显存，推荐适合离线运行的模型与参数，并说明理由。">推荐适合我的模型</button>
          <button class="quick-chip" data-prompt="请用简洁的中文说明净影工作台能做什么，以及去水印、快速高清、文生图、视频生成的区别。">解释当前功能</button>
          <button class="quick-chip" data-prompt="请给我一个从素材导入到导出成品的通用工作流，分步骤列出。">整理工作流</button>
          <button class="quick-chip" data-prompt="请帮我写一段适合文生图的中文提示词，主题是：">写一段提示词</button>
        </div>
      </div>
      <div id="chatList" class="chat-list"></div>
    </div>

    <button id="scrollBottomBtn" class="scroll-bottom hidden" aria-label="回到底部">↓</button>

    <div class="composer">
      <div class="composer-row">
        <textarea id="input" rows="1" placeholder="输入消息…"></textarea>
        <button id="sendBtn" class="send-btn">发送</button>
        <button id="stopBtn" class="stop-btn hidden">停止</button>
      </div>
      <div class="composer-hint">与电脑端同步 · 生成中可点击停止</div>
    </div>
  </main>
</div>

<div id="toast" class="toast hidden"></div>

<script>
(function () {
  'use strict';

  var $ = function (id) { return document.getElementById(id); };
  var state = {
    token: localStorage.getItem('jy_mobile_token') || '',
    provider: localStorage.getItem('jy_mobile_provider') || 'local',
    model: '',
    models: [],
    sessions: [],
    activeId: '',
    session: null,
    busy: false,
    requestId: '',
    stopRequested: false,
    accepted: false,
    gotDone: false,
    abort: null,
    streamingText: '',
    streamEl: null,
    streamRow: null,
    renderPending: false,
    stick: true
  };

  function AuthError() { this.name = 'AuthError'; this.message = '登录已失效'; }
  AuthError.prototype = Object.create(Error.prototype);

  function legacyCopy(text) {
    var ta = document.createElement('textarea');
    ta.value = String(text || '');
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    ta.style.top = '0';
    document.body.appendChild(ta);
    var ok = false;
    try {
      ta.focus();
      ta.select();
      ta.setSelectionRange(0, ta.value.length);
      ok = document.execCommand('copy');
    } catch (e) { ok = false; }
    document.body.removeChild(ta);
    return ok;
  }

  function copyText(text, onOk) {
    function fallback() {
      if (legacyCopy(text)) onOk();
      else showToast('复制失败，请长按文字手动复制');
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(onOk).catch(fallback);
    } else {
      fallback();
    }
  }

  function showToast(msg, ms) {
    var t = $('toast');
    t.textContent = String(msg || '');
    t.classList.remove('hidden');
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(function () { t.classList.add('hidden'); }, ms || 2600);
  }

  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function inlineMd(escaped) {
    var codes = [];
    var s = escaped.replace(/`([^`\n]+)`/g, function (m, c) {
      codes.push(c);
      return '\u0001' + (codes.length - 1) + '\u0001';
    });
    s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/__([^_]+)__/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>');
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    s = s.replace(/\u0001(\d+)\u0001/g, function (m, i) {
      return '<code>' + (codes[Number(i)] || '') + '</code>';
    });
    return s;
  }

  function formatBlock(seg) {
    var lines = escapeHtml(seg).split(/\n/);
    var out = [];
    var listType = '';
    var para = [];
    function flushPara() {
      if (para.length) { out.push('<p>' + inlineMd(para.join('<br>')) + '</p>'); para = []; }
    }
    function closeList() {
      if (listType) { out.push('</' + listType + '>'); listType = ''; }
    }
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i];
      var trimmed = line.replace(/\s+$/, '');
      if (!trimmed.trim()) { flushPara(); closeList(); continue; }
      var hm = trimmed.match(/^(#{1,6})\s+(.*)$/);
      if (hm) {
        flushPara(); closeList();
        var lvl = Math.min(4, hm[1].length);
        out.push('<h' + lvl + '>' + inlineMd(hm[2]) + '</h' + lvl + '>');
        continue;
      }
      var ulm = trimmed.match(/^\s*[-*+]\s+(.*)$/);
      var olm = trimmed.match(/^\s*\d+[.、]\s+(.*)$/);
      if (ulm || olm) {
        flushPara();
        var want = ulm ? 'ul' : 'ol';
        if (listType !== want) { closeList(); out.push('<' + want + '>'); listType = want; }
        out.push('<li>' + inlineMd((ulm || olm)[1]) + '</li>');
        continue;
      }
      var bqm = trimmed.match(/^&gt;\s?(.*)$/);
      if (bqm) {
        flushPara(); closeList();
        out.push('<blockquote>' + inlineMd(bqm[1]) + '</blockquote>');
        continue;
      }
      closeList();
      para.push(trimmed);
    }
    flushPara(); closeList();
    return out.join('');
  }

  function renderMarkdown(src) {
    var text = String(src == null ? '' : src);
    var re = /```([\w+-]*)\s*\n?([\s\S]*?)```/g;
    var out = [];
    var last = 0;
    var m;
    while ((m = re.exec(text)) !== null) {
      if (m.index > last) out.push(formatBlock(text.slice(last, m.index)));
      out.push('<pre><code>' + escapeHtml(m[2].replace(/\n$/, '')) + '</code></pre>');
      last = re.lastIndex;
    }
    if (last < text.length) out.push(formatBlock(text.slice(last)));
    return out.join('') || '<p></p>';
  }

  /* ---------- HTTP / 认证 ---------- */
  function authHeaders(extra) {
    var h = extra || {};
    if (state.token) h['X-Auth-Token'] = state.token;
    return h;
  }

  function showLogin(msg) {
    $('app').classList.add('hidden');
    $('login').classList.remove('hidden');
    $('loginError').textContent = msg || '';
    $('loginBtn').disabled = false;
    $('loginBtn').textContent = '进入对话';
    setTimeout(function () { try { $('tokenInput').focus(); } catch (e) {} }, 60);
  }

  function handleUnauthorized(msg) {
    state.token = '';
    localStorage.removeItem('jy_mobile_token');
    showLogin(msg || '口令已失效，请重新输入。');
    throw new AuthError();
  }

  async function apiFetch(path, opts) {
    opts = opts || {};
    var headers = authHeaders(opts.headers || {});
    var body = opts.body;
    if (body !== undefined && typeof body !== 'string') {
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(body);
    }
    var res;
    try {
      res = await fetch(path, { method: opts.method || 'GET', headers: headers, body: body, cache: 'no-store', signal: opts.signal });
    } catch (err) {
      if (err && err.name === 'AbortError') throw err;
      var e = new Error('无法连接电脑端，请确认手机与电脑在同一 Wi-Fi 或热点，且电脑端已开启「手机访问」。');
      e.network = true;
      throw e;
    }
    if (res.status === 401) {
      var data = null;
      try { data = await res.json(); } catch (e2) {}
      handleUnauthorized((data && data.error) ? data.error : '访问口令错误或已失效，请重新输入。');
    }
    return res;
  }

  async function apiJson(path, opts) {
    var res = await apiFetch(path, opts);
    var data = {};
    try { data = await res.json(); } catch (e) {}
    if (!res.ok) {
      var err = new Error((data && (data.error || data.message)) || ('请求失败 HTTP ' + res.status));
      err.status = res.status;
      throw err;
    }
    return data;
  }

  async function doLogin() {
    var input = $('tokenInput');
    var token = input.value.trim();
    var errEl = $('loginError');
    if (!token) { errEl.textContent = '请输入访问口令。'; return; }
    var btn = $('loginBtn');
    btn.disabled = true; btn.textContent = '验证中…'; errEl.textContent = '';
    try {
      var res = await fetch('/api/auth', { method: 'POST', headers: { 'X-Auth-Token': token }, cache: 'no-store' });
      if (!res.ok) {
        errEl.textContent = res.status === 401 ? '口令不正确，请核对电脑端显示的 8 位访问口令。' : ('验证失败：HTTP ' + res.status);
        btn.disabled = false; btn.textContent = '进入对话';
        return;
      }
      state.token = token;
      localStorage.setItem('jy_mobile_token', token);
      input.value = '';
      $('login').classList.add('hidden');
      $('app').classList.remove('hidden');
      await initApp();
    } catch (e) {
      errEl.textContent = '无法连接电脑端，请确认电脑端已开启「手机访问」并且手机与电脑在同一局域网。';
      btn.disabled = false; btn.textContent = '进入对话';
    }
  }

  /* ---------- 侧栏 ---------- */
  function openDrawer() {
    $('drawer').classList.add('open');
    $('overlay').classList.add('show');
  }
  function closeDrawer() {
    $('drawer').classList.remove('open');
    $('overlay').classList.remove('show');
  }

  function formatTime(iso) {
    var s = String(iso || '');
    if (s.length >= 16) return s.slice(5, 16).replace('T', ' ');
    return s;
  }

  function renderSessionList() {
    var box = $('sessionList');
    box.innerHTML = '';
    if (!state.sessions.length) {
      var empty = document.createElement('div');
      empty.className = 'session-meta';
      empty.style.padding = '12px 8px';
      empty.textContent = '暂无会话';
      box.appendChild(empty);
      return;
    }
    state.sessions.forEach(function (s) {
      var row = document.createElement('div');
      row.className = 'session-item' + (s.id === state.activeId ? ' active' : '');
      row.dataset.id = s.id;
      var main = document.createElement('button');
      main.className = 'session-main';
      main.dataset.action = 'open';
      main.dataset.id = s.id;
      var name = document.createElement('div');
      name.className = 'session-name';
      name.textContent = s.title || '新对话';
      var meta = document.createElement('div');
      meta.className = 'session-meta';
      meta.textContent = (s.message_count || 0) + ' 条消息 · ' + formatTime(s.updated_at);
      main.appendChild(name); main.appendChild(meta);
      var ren = document.createElement('button');
      ren.className = 'session-act';
      ren.dataset.action = 'rename';
      ren.dataset.id = s.id;
      ren.textContent = '✎';
      ren.setAttribute('aria-label', '重命名');
      var del = document.createElement('button');
      del.className = 'session-act';
      del.dataset.action = 'delete';
      del.dataset.id = s.id;
      del.textContent = '🗑';
      del.setAttribute('aria-label', '删除');
      row.appendChild(main); row.appendChild(ren); row.appendChild(del);
      box.appendChild(row);
    });
  }

  async function loadSessions() {
    var data = await apiJson('/api/sessions');
    state.sessions = data.sessions || [];
    state.activeId = data.active_id || (state.sessions[0] && state.sessions[0].id) || '';
    renderSessionList();
    return data;
  }

  async function openSession(id, opts) {
    if (!id) return;
    if (state.busy && !(opts && opts.force)) { showToast('正在生成回复，请先停止或等待完成'); return; }
    var session = await apiJson('/api/sessions/' + encodeURIComponent(id));
    state.session = session;
    state.activeId = session.id;
    $('sessionTitle').textContent = session.title || '新对话';
    renderSessionList();
    renderMessages(session.messages || []);
    closeDrawer();
    if (!(opts && opts.silent)) {
      apiFetch('/api/sessions/' + encodeURIComponent(id) + '/activate', { method: 'POST' }).catch(function () {});
    }
  }

  async function newSession() {
    if (state.busy) { showToast('正在生成回复，请先停止或等待完成'); return; }
    try {
      var data = await apiJson('/api/sessions', { method: 'POST', body: { title: '新对话' } });
      await loadSessions();
      var sid = (data.session && data.session.id) || state.activeId;
      await openSession(sid);
      closeDrawer();
      $('input').focus();
    } catch (e) {
      if (e.name !== 'AuthError') showToast(e.message || '新建对话失败');
    }
  }

  async function renameSession(id) {
    if (state.busy) { showToast('正在生成回复，请先停止或等待完成'); return; }
    var item = state.sessions.filter(function (s) { return s.id === id; })[0] || {};
    var title = window.prompt('重命名会话：', item.title || '');
    if (title === null) return;
    title = title.trim();
    if (!title) { showToast('标题不能为空'); return; }
    try {
      await apiJson('/api/sessions/' + encodeURIComponent(id) + '/rename', { method: 'POST', body: { title: title } });
      await loadSessions();
      if (id === state.activeId) {
        if (state.session) state.session.title = title;
        $('sessionTitle').textContent = title;
      }
    } catch (e) {
      if (e.name !== 'AuthError') showToast(e.message || '重命名失败');
    }
  }

  async function deleteSession(id) {
    if (state.busy) { showToast('正在生成回复，请先停止或等待完成'); return; }
    var item = state.sessions.filter(function (s) { return s.id === id; })[0] || {};
    if (!window.confirm('确定删除会话「' + (item.title || '新对话') + '」吗？删除后不可恢复。')) return;
    try {
      var data = await apiJson('/api/sessions/' + encodeURIComponent(id), { method: 'DELETE' });
      await loadSessions();
      var nextId = (data.active && data.active.id) || state.activeId;
      await openSession(nextId, { force: true, silent: true });
    } catch (e) {
      if (e.name !== 'AuthError') showToast(e.message || '删除失败');
    }
  }

  async function clearCurrent() {
    if (state.busy) { showToast('正在生成回复，请先停止或等待完成'); return; }
    if (!state.activeId) return;
    if (!window.confirm('确定清空当前会话的全部消息吗？')) return;
    try {
      await apiJson('/api/sessions/' + encodeURIComponent(state.activeId) + '/clear', { method: 'POST' });
      await loadSessions();
      await openSession(state.activeId, { force: true, silent: true });
      closeDrawer();
      showToast('已清空当前对话');
    } catch (e) {
      if (e.name !== 'AuthError') showToast(e.message || '清空失败');
    }
  }

  /* ---------- 模型选择 ---------- */
  function updateModeHint() {
    var name = state.provider === 'online' ? '在线 API' : '本地 Ollama';
    var model = $('modelSelect').value || state.model || '';
    $('modeHint').textContent = name + (model ? ' · ' + model : '');
  }

  function syncProviderButtons() {
    document.querySelectorAll('.provider-btn').forEach(function (b) {
      b.classList.toggle('active', b.dataset.provider === state.provider);
    });
  }

  async function loadModels() {
    var sel = $('modelSelect');
    var notice = $('modelNotice');
    notice.classList.add('hidden');
    notice.textContent = '';
    sel.disabled = true;
    sel.innerHTML = '<option value="">加载模型中…</option>';
    try {
      var data = await apiJson('/api/models?provider=' + encodeURIComponent(state.provider));
      state.models = data.models || [];
      var saved = localStorage.getItem('jy_mobile_model_' + state.provider) || '';
      sel.innerHTML = '';
      var names = state.models.slice();
      if (!names.length && data.default_model) names = [data.default_model];
      if (!names.length) {
        var ph = document.createElement('option');
        ph.value = '';
        ph.textContent = state.provider === 'online' ? '未获取到在线模型' : '未检测到本地模型';
        sel.appendChild(ph);
        state.model = '';
      } else {
        names.forEach(function (m) {
          var opt = document.createElement('option');
          opt.value = m; opt.textContent = m;
          sel.appendChild(opt);
        });
        var chosen = names.indexOf(saved) >= 0 ? saved : (names.indexOf(data.default_model) >= 0 ? data.default_model : names[0]);
        sel.value = chosen;
        state.model = chosen;
        localStorage.setItem('jy_mobile_model_' + state.provider, chosen);
      }
      if (state.provider === 'local') {
        if (!data.running) {
          notice.textContent = data.installed
            ? '电脑端 Ollama 服务未启动，请到「净影工作台 → 模型部署」启动服务后再试。'
            : '电脑端未检测到 Ollama，请先安装并启动 Ollama；也可以切换到「在线」模式。';
          notice.classList.remove('hidden');
        }
      } else {
        if (!data.configured) {
          notice.textContent = '在线 API 尚未配置：请在电脑端「API 与 MCP」或对话助手设置中填写 Base URL、模型和 API Key。';
          notice.classList.remove('hidden');
        } else if (!state.models.length) {
          notice.textContent = '未获取到在线模型列表，将使用电脑端配置的默认模型：' + (data.default_model || '（未填写）');
          notice.classList.remove('hidden');
        }
      }
    } catch (e) {
      if (e.name === 'AuthError') return;
      state.models = [];
      sel.innerHTML = '<option value="">模型列表加载失败</option>';
      notice.textContent = e.message || '模型列表加载失败';
      notice.classList.remove('hidden');
    } finally {
      sel.disabled = false;
      updateModeHint();
    }
  }

  /* ---------- 消息渲染 ---------- */
  function scrollBottom(force) {
    var box = $('messages');
    if (force) state.stick = true;
    if (state.stick) box.scrollTop = box.scrollHeight;
    $('scrollBottomBtn').classList.toggle('hidden', state.stick);
  }

  function isNearBottom() {
    var box = $('messages');
    return box.scrollHeight - box.scrollTop - box.clientHeight < 90;
  }

  function makeAssistantBubble() {
    var row = document.createElement('div');
    row.className = 'msg assistant';
    var avatar = document.createElement('div');
    avatar.className = 'avatar'; avatar.textContent = '净';
    var wrap = document.createElement('div');
    wrap.className = 'bubble-wrap';
    var bubble = document.createElement('div');
    bubble.className = 'bubble';
    wrap.appendChild(bubble);
    row.appendChild(avatar); row.appendChild(wrap);
    return { row: row, wrap: wrap, bubble: bubble };
  }

  function addUserBubble(text) {
    var row = document.createElement('div');
    row.className = 'msg user';
    var wrap = document.createElement('div');
    wrap.className = 'bubble-wrap';
    var bubble = document.createElement('div');
    bubble.className = 'bubble';
    bubble.textContent = text;
    wrap.appendChild(bubble);
    row.appendChild(wrap);
    return row;
  }

  function addAssistantFinished(text, opts) {
    var refs = makeAssistantBubble();
    if (opts && opts.error) {
      refs.bubble.classList.add('error-text');
      refs.bubble.textContent = text;
    } else {
      refs.bubble.innerHTML = renderMarkdown(text);
      var actions = document.createElement('div');
      actions.className = 'msg-actions';
      var copyBtn = document.createElement('button');
      copyBtn.className = 'msg-action-btn';
      copyBtn.dataset.copy = '1';
      copyBtn.textContent = '复制';
      actions.appendChild(copyBtn);
      refs.wrap.appendChild(actions);
    }
    return refs.row;
  }

  function renderMessages(messages) {
    var list = $('chatList');
    list.innerHTML = '';
    state.streamRow = null; state.streamEl = null; state.streamingText = '';
    $('welcome').classList.toggle('hidden', messages.length > 0);
    messages.forEach(function (m) {
      if (m.role === 'user') list.appendChild(addUserBubble(m.content || ''));
      else list.appendChild(addAssistantFinished(m.content || ''));
    });
    scrollBottom(true);
  }

  function scheduleStreamRender() {
    if (state.renderPending) return;
    state.renderPending = true;
    requestAnimationFrame(function () {
      state.renderPending = false;
      if (!state.streamEl) return;
      state.streamEl.innerHTML = renderMarkdown(state.streamingText) + '<span class="cursor"></span>';
      if (state.stick) scrollBottom(false);
    });
  }

  /* ---------- 发送与流式接收 ---------- */
  function autoResize() {
    var ta = $('input');
    ta.style.height = 'auto';
    ta.style.height = Math.min(132, Math.max(42, ta.scrollHeight)) + 'px';
  }

  function setBusyUI(busy) {
    state.busy = busy;
    $('sendBtn').classList.toggle('hidden', busy);
    $('stopBtn').classList.toggle('hidden', !busy);
    $('sendBtn').disabled = busy;
    $('stopBtn').disabled = false;
    $('stopBtn').textContent = '停止';
    document.querySelectorAll('.provider-btn, #modelSelect, #refreshModelsBtn').forEach(function (el) {
      if (el.id === 'modelSelect') el.disabled = busy; else el.style.pointerEvents = busy ? 'none' : '';
      if (el.classList.contains('provider-btn')) el.style.opacity = busy ? '.5' : '1';
    });
  }

  function restoreInput(text) {
    var ta = $('input');
    if (!ta.value.trim()) { ta.value = text; autoResize(); ta.focus(); }
  }

  async function sendMessage(presetText) {
    if (state.busy) return;
    var input = $('input');
    var text = String(presetText !== undefined ? presetText : input.value).trim();
    if (!text) return;
    if (!state.activeId) {
      try { await loadSessions(); } catch (e) { showToast(e.message || '会话加载失败'); return; }
    }
    if (!state.activeId) { showToast('没有可用会话，请先新建对话'); return; }
    var model = $('modelSelect').value || state.model || '';
    if (!model) {
      showToast(state.provider === 'online' ? '请先在电脑端配置在线 API' : '没有可用模型，请检查电脑端 Ollama');
      return;
    }

    var userRow = addUserBubble(text);
    $('chatList').appendChild(userRow);
    $('welcome').classList.add('hidden');
    if (presetText === undefined) { input.value = ''; autoResize(); }

    var refs = makeAssistantBubble();
    refs.bubble.innerHTML = '<span class="muted">思考中…</span>';
    $('chatList').appendChild(refs.row);
    state.streamRow = refs.row;
    state.streamEl = refs.bubble;
    state.streamingText = '';
    state.accepted = false;
    state.gotDone = false;
    state.requestId = '';
    state.stopRequested = false;
    state.abort = new AbortController();
    setBusyUI(true);
    scrollBottom(true);

    try {
      var res = await apiFetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: { session_id: state.activeId, text: text, provider: state.provider, model: model },
        signal: state.abort.signal
      });
      if (!res.ok) {
        var data = {};
        try { data = await res.json(); } catch (e) {}
        var err = new Error((data && data.error) || ('发送失败 HTTP ' + res.status));
        err.httpStatus = res.status;
        throw err;
      }
      state.accepted = true;
      await consumeStream(res);
      if (!state.gotDone) {
        if (state.streamingText && state.streamEl) {
          state.streamEl.innerHTML = renderMarkdown(state.streamingText);
        } else if (state.streamEl) {
          state.streamEl.classList.add('error-text');
          state.streamEl.textContent = '生成失败：连接意外中断';
        }
        showToast('连接意外中断，未收到完整回复', 3600);
      }
    } catch (err) {
      if (err && err.name === 'AuthError') return;
      if (err && err.name === 'AbortError') {
        showToast('连接已中断');
      } else {
        var msg = (err && err.message) || '发送失败';
        if (!state.accepted) {
          userRow.remove();
          restoreInput(text);
          showToast(msg, 3600);
        } else if (refs.bubble && !state.streamingText) {
          refs.bubble.classList.add('error-text');
          refs.bubble.textContent = '生成失败：' + msg;
        } else {
          showToast('生成中断：' + msg, 3600);
        }
      }
    } finally {
      state.streamRow = null; state.streamEl = null; state.requestId = '';
      state.abort = null;
      setBusyUI(false);
      if (state.accepted) {
        refreshSessionsSoon(350);
        setTimeout(function () { refreshSessionsSoon(0); }, 5000);
      }
    }
  }

  async function consumeStream(res) {
    var reader = res.body.getReader();
    var decoder = new TextDecoder('utf-8');
    var buffer = '';
    var finished = false;
    while (!finished) {
      var chunk = await reader.read();
      if (chunk.done) break;
      buffer += decoder.decode(chunk.value, { stream: true });
      var idx;
      while ((idx = buffer.indexOf('\n\n')) >= 0) {
        var raw = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        if (handleSseEvent(raw)) finished = true;
      }
      if (finished) break;
    }
    if (!finished && buffer.trim()) handleSseEvent(buffer);
  }

  function handleSseEvent(raw) {
    var lines = String(raw || '').split(/\r?\n/);
    var dataLines = [];
    for (var i = 0; i < lines.length; i++) {
      if (lines[i].indexOf('data:') === 0) dataLines.push(lines[i].slice(5).replace(/^\s/, ''));
    }
    if (!dataLines.length) return false;
    var payload;
    try { payload = JSON.parse(dataLines.join('\n')); } catch (e) { return false; }
    if (payload.type === 'start') {
      state.requestId = payload.request_id || '';
      if (state.stopRequested && state.requestId) requestStop();
      return false;
    }
    if (payload.type === 'delta') {
      if (payload.text) {
        state.streamingText += String(payload.text);
        scheduleStreamRender();
      }
      return false;
    }
    if (payload.type === 'done') {
      finishAssistant(payload);
      return true;
    }
    if (payload.type === 'error') {
      finishAssistantError(payload.message || '模型调用失败');
      return true;
    }
    return false;
  }

  function finishAssistant(payload) {
    state.gotDone = true;
    var refs = state.streamEl;
    if (!refs) return;
    var content = payload.content !== undefined ? String(payload.content) : state.streamingText;
    var stopped = !!payload.stopped;
    if (!content) {
      if (state.streamRow) state.streamRow.remove();
      if (stopped) showToast('已停止生成');
      state.streamEl = null;
      return;
    }
    state.streamingText = content;
    refs.innerHTML = renderMarkdown(content);
    if (payload.blocked) {
      showToast(payload.note || '该回复未通过对话内容审查，已拦截。', 3600);
    } else if (stopped) {
      showToast('已停止生成，已保留已生成的内容');
    }
    if (state.streamRow) {
      var wrap = state.streamRow.querySelector('.bubble-wrap');
      if (wrap && !wrap.querySelector('.msg-actions')) {
        var actions = document.createElement('div');
        actions.className = 'msg-actions';
        var copyBtn = document.createElement('button');
        copyBtn.className = 'msg-action-btn';
        copyBtn.dataset.copy = '1';
        copyBtn.textContent = '复制';
        actions.appendChild(copyBtn);
        wrap.appendChild(actions);
      }
    }
    if (state.stick) scrollBottom(false);
    state.streamEl = null;
  }

  function finishAssistantError(message) {
    state.gotDone = true;
    var refs = state.streamEl;
    if (!refs) return;
    if (state.streamingText) {
      refs.innerHTML = renderMarkdown(state.streamingText);
      showToast('生成中断：' + message, 3600);
    } else {
      refs.classList.add('error-text');
      refs.textContent = '生成失败：' + message;
    }
    state.streamEl = null;
  }

  async function requestStop() {
    if (!state.requestId) return;
    var btn = $('stopBtn');
    btn.disabled = true;
    btn.textContent = '停止中';
    try {
      await apiJson('/api/chat/stop', { method: 'POST', body: { request_id: state.requestId } });
    } catch (e) {
      if (e.name === 'AuthError') return;
      if (state.abort) { try { state.abort.abort(); } catch (e2) {} }
    }
  }

  function stopGeneration() {
    if (!state.busy) return;
    state.stopRequested = true;
    if (state.requestId) requestStop();
    else {
      var btn = $('stopBtn');
      btn.disabled = true; btn.textContent = '停止中';
    }
  }

  /* ---------- 刷新 ---------- */
  var _refreshTimer = null;
  function refreshSessionsSoon(delay) {
    clearTimeout(_refreshTimer);
    _refreshTimer = setTimeout(async function () {
      try {
        var data = await apiJson('/api/sessions');
        state.sessions = data.sessions || [];
        renderSessionList();
        if (state.session && state.activeId) {
          var cur = state.sessions.filter(function (s) { return s.id === state.activeId; })[0];
          if (cur && cur.title) {
            state.session.title = cur.title;
            $('sessionTitle').textContent = cur.title;
          }
        }
      } catch (e) { /* 静默失败，不打断聊天 */ }
    }, delay || 300);
  }

  async function initApp() {
    syncProviderButtons();
    try {
      await loadSessions();
      var sid = state.activeId;
      if (sid) {
        await openSession(sid, { silent: true });
      } else {
        var created = await apiJson('/api/sessions', { method: 'POST', body: { title: '新对话' } });
        await loadSessions();
        sid = (created.session && created.session.id) || state.activeId;
        if (sid) await openSession(sid, { silent: true });
      }
    } catch (e) {
      if (e.name === 'AuthError') return;
      showToast(e.message || '会话加载失败', 3600);
    }
    await loadModels();
  }

  /* ---------- 事件绑定 ---------- */
  $('loginBtn').addEventListener('click', doLogin);
  $('tokenInput').addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); doLogin(); }
  });

  $('menuBtn').addEventListener('click', openDrawer);
  $('closeDrawerBtn').addEventListener('click', closeDrawer);
  $('overlay').addEventListener('click', closeDrawer);
  $('newChatBtn').addEventListener('click', newSession);
  $('newChatTopBtn').addEventListener('click', newSession);
  $('clearCurrentBtn').addEventListener('click', clearCurrent);
  $('logoutBtn').addEventListener('click', function () {
    closeDrawer();
    state.token = '';
    localStorage.removeItem('jy_mobile_token');
    state.busy = false;
    showLogin('已退出登录。');
  });

  $('sessionList').addEventListener('click', function (e) {
    var target = e.target.closest('[data-action]');
    if (!target) return;
    var action = target.dataset.action;
    var id = target.dataset.id;
    if (action === 'open') openSession(id).catch(function (err) { if (err.name !== 'AuthError') showToast(err.message || '打开会话失败'); });
    else if (action === 'rename') renameSession(id);
    else if (action === 'delete') deleteSession(id);
  });

  document.querySelectorAll('.provider-btn').forEach(function (btn) {
    btn.addEventListener('click', function () {
      if (state.busy) return;
      var p = btn.dataset.provider;
      if (p === state.provider) return;
      state.provider = p;
      localStorage.setItem('jy_mobile_provider', p);
      syncProviderButtons();
      loadModels();
    });
  });

  $('modelSelect').addEventListener('change', function () {
    state.model = $('modelSelect').value;
    try { localStorage.setItem('jy_mobile_model_' + state.provider, state.model); } catch (e) {}
    updateModeHint();
  });
  $('refreshModelsBtn').addEventListener('click', function () {
    if (state.busy) return;
    loadModels();
  });

  document.querySelectorAll('.quick-chip').forEach(function (chip) {
    chip.addEventListener('click', function () {
      if (state.busy) return;
      $('input').value = chip.dataset.prompt || chip.textContent;
      autoResize();
      $('input').focus();
    });
  });

  $('sendBtn').addEventListener('click', function () { sendMessage(); });
  $('stopBtn').addEventListener('click', stopGeneration);
  $('input').addEventListener('input', autoResize);
  $('input').addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      sendMessage();
    }
  });

  $('messages').addEventListener('scroll', function () {
    state.stick = isNearBottom();
    $('scrollBottomBtn').classList.toggle('hidden', state.stick);
  });
  $('scrollBottomBtn').addEventListener('click', function () { scrollBottom(true); });

  $('chatList').addEventListener('click', function (e) {
    var btn = e.target.closest('[data-copy]');
    if (!btn) return;
    var wrap = btn.closest('.bubble-wrap');
    var bubble = wrap && wrap.querySelector('.bubble');
    if (!bubble) return;
    var text = bubble.innerText || bubble.textContent || '';
    copyText(text, function () {
      btn.textContent = '已复制';
      setTimeout(function () { btn.textContent = '复制'; }, 1500);
    });
  });

  window.addEventListener('beforeunload', function () {
    if (state.busy && state.abort) { try { state.abort.abort(); } catch (e) {} }
  });

  /* ---------- 启动 ---------- */
  (async function boot() {
    if (state.token) {
      try {
        var res = await fetch('/api/auth', { method: 'POST', headers: { 'X-Auth-Token': state.token }, cache: 'no-store' });
        if (res.ok) {
          $('login').classList.add('hidden');
          $('app').classList.remove('hidden');
          await initApp();
          return;
        }
      } catch (e) {}
      localStorage.removeItem('jy_mobile_token');
      state.token = '';
    }
    showLogin(location.protocol === 'http:' ? '' : '请使用 http://电脑地址:8765 打开本页面。');
  })();
})();
</script>
</body>
</html>
"""
