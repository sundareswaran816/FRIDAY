/* ==========================================================================
   F.R.I.D.A.Y. HUD client
   Vanilla JS, zero dependencies, zero external requests. Everything talks to
   the local server on this machine (REST + WebSocket) and browser APIs.
   ========================================================================== */
(() => {
  'use strict';

  // ------------------------------------------------------------------ helpers
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
  const pad2 = (n) => String(n).padStart(2, '0');
  const sleep = (ms) => new Promise((res) => setTimeout(res, ms));
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmtClock = (d) => `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
  const fmtHM = (d) => `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
  const shortModel = (m) => String(m || '').replace(/:latest$/i, '');
  const nowMs = () => performance.now();

  function b64ToBlob(b64, mime) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new Blob([bytes], { type: mime || 'audio/wav' });
  }

  // ------------------------------------------------------------------ settings
  const STORE_KEY = 'friday.settings.v1';
  const DEFAULT_SETTINGS = Object.freeze({
    speak: true,          // speak replies aloud
    wakeDefault: false,   // switch wake mode on when the HUD loads
    browserVoice: '',     // voiceURI for the browser speechSynthesis fallback
    rate: 1.0,            // browser voice rate
    pitch: 1.0,           // browser voice pitch
    vad: 0.022,           // RMS threshold for wake-mode voice activity
    silence: 0.9,         // seconds of silence before a wake clip is sent
  });

  function loadSettings() {
    const out = { ...DEFAULT_SETTINGS };
    try {
      const raw = JSON.parse(localStorage.getItem(STORE_KEY) || 'null');
      if (raw && typeof raw === 'object') {
        for (const key of Object.keys(out)) {
          if (typeof raw[key] === typeof out[key] && raw[key] !== null) out[key] = raw[key];
        }
      }
    } catch (_) { /* private mode / corrupt value */ }
    out.rate = clamp(Number(out.rate) || 1, 0.7, 1.4);
    out.pitch = clamp(Number(out.pitch) || 1, 0.7, 1.3);
    out.vad = clamp(Number(out.vad) || 0.022, 0.006, 0.06);
    out.silence = clamp(Number(out.silence) || 0.9, 0.5, 2);
    return out;
  }
  function persistSettings() {
    try { localStorage.setItem(STORE_KEY, JSON.stringify(state.settings)); } catch (_) {}
  }

  // ------------------------------------------------------------------ state
  const state = {
    ws: null,
    wsReady: false,
    reconnectDelay: 800,
    reconnectTimer: 0,
    status: null,
    welcome: '',
    ttsMode: 'browser',
    onlineSkills: false,
    settings: loadSettings(),
    muted: !loadSettings().speak,
    phase: 'idle',
    phaseThinking: false,
    pendingIntent: null,
    streaming: null,
    // audio playback queue (server-sent WAV/MP3 chunks)
    audioQueue: [],
    audioUrls: new Set(),
    audioEl: null,
    playing: false,
    currentAudio: null,
    blockedToastShown: false,
    // browser speechSynthesis fallback
    speech: { gen: 0, active: false, utterances: 0 },
    // push-to-talk
    ptt: { starting: false, active: false, stream: null, recorder: null, chunks: [], mime: '', startedAt: 0, timer: 0, maxTimer: 0 },
    // wake mode (always listening: RMS VAD + PCM pre-roll capture)
    wake: {
      active: false, starting: false, stream: null, ctx: null, source: null, analyser: null, buf: null, raf: 0,
      proc: null, mute: null, pcm: null,
      capturing: false, silentSince: 0, hadSpeech: false,
      speechFrames: 0, startedAt: 0, maxTimer: 0, cooldownUntil: 0, speakingUntil: 0, pillTimer: 0,
    },
    micLevel: 0,
    sttBusy: false,
    autoWakeTried: false,
    messageCount: 0,
    drawer: { open: false, tab: 'memories', data: { memories: [], notes: [], reminders: [] } },
  };

  // Cached elements (script is deferred, so the DOM is ready here).
  const chatLog = $('#chat-log');
  const chatMeta = $('#chat-meta');
  const chatInput = $('#chat-input');
  const recPill = $('#rec-pill');
  const btnMic = $('#btn-mic');
  const btnWake = $('#btn-wake');
  const btnMute = $('#btn-mute');
  const btnStop = $('#btn-stop');

  // ------------------------------------------------------------------ toasts
  function toast(message, kind = 'info', ttl = 3800) {
    const host = $('#toasts');
    if (!host) return;
    const node = document.createElement('div');
    node.className = `toast ${kind}`;
    const text = document.createElement('span');
    text.textContent = String(message ?? '');
    node.appendChild(text);
    host.appendChild(node);
    while (host.children.length > 4) host.firstElementChild.remove();
    setTimeout(() => {
      node.classList.add('out');
      setTimeout(() => node.remove(), 320);
    }, ttl);
  }

  // ------------------------------------------------------------------ markdown-lite
  // Every string is HTML-escaped first; only a tiny safe subset is re-introduced.
  function renderMarkdown(raw) {
    const src = String(raw ?? '').replace(/\r\n?/g, '\n');
    const codeBlocks = [];
    let text = src.replace(/```[^\n`]*\n?([\s\S]*?)```/g, (_, body) => {
      codeBlocks.push(body.replace(/\n$/, ''));
      return `\u0001C${codeBlocks.length - 1}\u0001`;
    });
    text = esc(text);
    text = text.replace(/\u0001C(\d+)\u0001/g, (_, i) => `\u0002${i}\u0002`);

    const inline = (s) => s
      .replace(/\u0002(\d+)\u0002/g, (_, i) => `<pre><code>${esc(codeBlocks[Number(i)])}</code></pre>`)
      .replace(/`([^`\n]+)`/g, '<code>$1</code>')
      .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
      .replace(/__([^_\n]+)__/g, '<strong>$1</strong>')
      .replace(/(^|[^\w*])\*([^*\n]+)\*/g, '$1<em>$2</em>');

    const lines = text.split('\n');
    const parts = [];
    let list = null;
    const closeList = () => { if (list) { parts.push(`</${list}>`); list = null; } };

    for (const line of lines) {
      const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
      const numbered = line.match(/^\s*\d+[.)]\s+(.*)$/);
      if (bullet || numbered) {
        const kind = numbered ? 'ol' : 'ul';
        if (list !== kind) { closeList(); list = kind; parts.push(`<${kind}>`); }
        parts.push(`<li>${inline((bullet || numbered)[1])}</li>`);
        continue;
      }
      closeList();
      const trimmed = line.trim();
      if (/^\u0002\d+\u0002$/.test(trimmed)) { parts.push(inline(trimmed)); continue; }
      const heading = line.match(/^\s*#{1,6}\s+(.*)$/);
      if (heading) { parts.push(`<strong>${inline(heading[1])}</strong><br>`); continue; }
      if (!trimmed) { parts.push('<br>'); continue; }
      parts.push(inline(line) + '<br>');
    }
    closeList();
    const html = parts.join('').replace(/(<br>)+$/, '').replace(/^(<br>)+/, '');
    return html || '';
  }

  // ------------------------------------------------------------------ chat UI
  function nearBottom() {
    return chatLog.scrollHeight - chatLog.scrollTop - chatLog.clientHeight < 110;
  }
  function scrollBottom(force = false) {
    if (force || nearBottom()) chatLog.scrollTop = chatLog.scrollHeight;
  }

  function emptyState() {
    const wrap = document.createElement('div');
    wrap.className = 'chat-empty';
    wrap.id = 'chat-empty';
    wrap.innerHTML =
      '<svg viewBox="0 0 64 64" aria-hidden="true"><path d="M32 6 54 19v26L32 58 10 45V19Z"/><path d="M32 20v14M32 42v.5"/></svg>' +
      '<b>F.R.I.D.A.Y. standing by</b>' +
      '<small>Instant commands (time, reminders, notes, memory, maths, system vitals, apps, media, lock, screenshots) work with no AI call. Everything else goes to your local brain.</small>';
    chatLog.appendChild(wrap);
  }

  function dropEmptyState() {
    const empty = $('#chat-empty');
    if (empty) empty.remove();
  }

  function updateChatMeta() {
    const count = chatLog.querySelectorAll('.msg.user, .msg.assistant').length;
    state.messageCount = count;
    chatMeta.textContent = `${count} message${count === 1 ? '' : 's'} · local only`;
  }

  function sourceChip(meta) {
    const src = meta.source || 'history';
    if (src === 'skill') {
      const intent = meta.intent ? ` · ${String(meta.intent).replace(/_/g, ' ')}` : '';
      return `<span class="chip skill">INSTANT${esc(intent)}</span>`;
    }
    if (src === 'llm') {
      const model = meta.model ? ` · ${shortModel(meta.model)}` : '';
      const secs = typeof meta.duration_ms === 'number' && meta.duration_ms > 0 ? ` · ${(meta.duration_ms / 1000).toFixed(1)}s` : '';
      return `<span class="chip llm">LOCAL BRAIN${esc(model)}${esc(secs)}</span>`;
    }
    if (src === 'fallback') return '<span class="chip fallback">FALLBACK</span>';
    if (src === 'welcome') return '<span class="chip">READY</span>';
    return '<span class="chip history">HISTORY</span>';
  }

  function addMessage(role, text, meta = {}) {
    dropEmptyState();
    const msg = document.createElement('div');
    msg.className = `msg ${role}`;
    const when = meta.time || fmtHM(new Date());
    const head = document.createElement('div');
    head.className = 'msg-meta';
    if (role === 'user') {
      head.innerHTML = `<span class="who">BOSS</span><span>${esc(when)}</span>`;
    } else if (role === 'assistant') {
      head.innerHTML = `<span class="who">F.R.I.D.A.Y.</span>${sourceChip(meta)}<span>${esc(when)}</span>`;
    } else {
      head.innerHTML = `<span class="who">SYSTEM</span><span>${esc(when)}</span>`;
    }
    const bubble = document.createElement('div');
    bubble.className = 'bubble';
    if (role === 'assistant') bubble.innerHTML = renderMarkdown(text);
    else bubble.textContent = String(text ?? '');
    msg.append(head, bubble);
    chatLog.appendChild(msg);
    updateChatMeta();
    scrollBottom(role === 'user');
    return { msg, bubble, head };
  }

  function beginStream() {
    if (state.streaming) finalizeStream({ cancelled: true });
    dropEmptyState();
    const msg = document.createElement('div');
    msg.className = 'msg assistant streaming';
    const head = document.createElement('div');
    head.className = 'msg-meta';
    head.innerHTML = '<span class="who">F.R.I.D.A.Y.</span><span class="chip llm">RECEIVING…</span>';
    const bubble = document.createElement('div');
    bubble.className = 'bubble streaming';
    msg.append(head, bubble);
    chatLog.appendChild(msg);
    state.streaming = { msg, bubble, head, raw: '' };
    scrollBottom(true);
  }

  function appendStream(text) {
    if (!state.streaming) beginStream();
    const s = state.streaming;
    s.raw += String(text ?? '');
    const stick = nearBottom();
    s.bubble.innerHTML = renderMarkdown(s.raw);
    if (stick) scrollBottom(true);
  }

  function finalizeStream(meta = {}) {
    const s = state.streaming;
    if (!s) return;
    state.streaming = null;
    const raw = s.raw.trim();
    s.msg.classList.remove('streaming');
    s.bubble.classList.remove('streaming');
    if (meta.cancelled) {
      if (!raw) s.bubble.textContent = 'Stopped.';
      s.head.innerHTML = `<span class="who">F.R.I.D.A.Y.</span><span class="chip fallback">STOPPED</span><span>${esc(fmtHM(new Date()))}</span>`;
      return;
    }
    s.bubble.innerHTML = renderMarkdown(raw || meta.text || '');
    s.head.innerHTML =
      `<span class="who">F.R.I.D.A.Y.</span>${sourceChip(meta)}<span>${esc(fmtHM(new Date()))}</span>`;
    updateChatMeta();
    scrollBottom();
  }

  function clearChatUI(keepEmpty = true) {
    state.streaming = null;
    chatLog.innerHTML = '';
    if (keepEmpty) emptyState();
    updateChatMeta();
  }

  function loadHistory() {
    dropEmptyState();
  }

  async function fetchHistory() {
    try {
      const res = await fetch('/api/history?limit=100', { cache: 'no-store' });
      if (!res.ok) throw new Error(`history ${res.status}`);
      const data = await res.json();
      chatLog.innerHTML = '';
      const list = Array.isArray(data.messages) ? data.messages : [];
      if (!list.length) {
        emptyState();
        if (state.welcome) addMessage('assistant', state.welcome, { source: 'welcome' });
      } else {
        for (const item of list) {
          const role = item.role === 'user' ? 'user' : 'assistant';
          addMessage(role, item.content, { source: 'history' });
        }
      }
      updateChatMeta();
      scrollBottom(true);
    } catch (_) {
      if (!chatLog.children.length) emptyState();
    }
  }

  // ------------------------------------------------------------------ phase + waveform
  const PHASE_TEXT = { idle: 'STANDBY', listening: 'LISTENING', thinking: 'THINKING', speaking: 'SPEAKING', offline: 'LINK OFFLINE' };

  function currentPhase() {
    const p = state.ptt, w = state.wake;
    if (p.active) return 'listening';
    if (w.capturing) return 'listening';
    if (state.sttBusy) return 'thinking';
    if (state.phaseThinking) return 'thinking';
    if (state.playing || state.speech.active) return 'speaking';
    if (w.active) return 'listening';
    if (!state.wsReady) return 'offline';
    return 'idle';
  }

  function phaseHint(phase) {
    const w = state.wake, p = state.ptt;
    if (phase === 'listening') {
      if (p.active) return 'Recording — tap the mic again to send, Esc to stop speech';
      if (w.capturing) return 'Heard you — keep going, I\'ll send when you pause';
      if (w.active) return 'Wake mode on — say “Friday, …” followed by your request';
    }
    if (phase === 'thinking') {
      if (state.sttBusy) return 'Transcribing with local faster-whisper…';
      return 'Local brain composing a reply…';
    }
    if (phase === 'speaking') {
      const text = state.currentAudio?.text || state.lastSpoken || '';
      if (text) {
        const cut = text.length > 52 ? text.slice(0, 52).trimEnd() + '…' : text;
        return cut;
      }
      return 'Press Esc or Stop to cut me off';
    }
    if (phase === 'offline') return 'Reconnecting to local core — typing still works over REST';
    if (state.status && state.status.tts && state.status.tts.mode === 'browser') {
      return 'Tap the mic or type — replies use the browser voice';
    }
    return 'Tap the mic or type below';
  }

  function refreshPhase() {
    const phase = currentPhase();
    state.phase = phase;
    const box = $('#phase');
    box.dataset.phase = phase;
    $('#phase-text').textContent = PHASE_TEXT[phase] || 'STANDBY';
    $('#phase-hint').textContent = phaseHint(phase);
    $('#holo').dataset.phase = phase;
  }

  // Waveform renderer (idle sine, live mic level while listening, speech envelope)
  const wave = { canvas: $('#waveform'), ctx: null, w: 0, h: 0, dpr: 1, bars: [], t: 0, last: 0 };
  function sizeWave() {
    const c = wave.canvas;
    const rect = c.getBoundingClientRect();
    wave.dpr = Math.min(window.devicePixelRatio || 1, 2);
    wave.w = Math.max(1, Math.round(rect.width));
    wave.h = Math.max(1, Math.round(rect.height));
    c.width = Math.round(wave.w * wave.dpr);
    c.height = Math.round(wave.h * wave.dpr);
    wave.ctx = c.getContext('2d');
  }
  function drawWave(ts) {
    requestAnimationFrame(drawWave);
    const ctx = wave.ctx;
    if (!ctx) return;
    const dt = Math.min(0.05, (ts - wave.last) / 1000 || 0.016);
    wave.last = ts;
    wave.t += dt;
    const { w, h, dpr } = wave;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const phase = state.phase;
    const count = Math.max(24, Math.min(72, Math.floor(w / 11)));
    const step = w / count;
    const mid = h / 2;
    const mic = clamp(state.micLevel / 0.12, 0, 1.6); // normalised live RMS

    // amplitude envelope target per phase
    let level = 0.12;
    if (phase === 'listening') level = histogramSmooth(0.18 + mic * 0.95);
    else if (phase === 'thinking') level = 0.24 + 0.1 * Math.sin(wave.t * 6);
    else if (phase === 'speaking') level = 0.34 + 0.3 * Math.abs(Math.sin(wave.t * 7.3) * Math.sin(wave.t * 2.9 + 0.6));
    else if (phase === 'offline') level = 0.05;
    else level = 0.12 + 0.05 * Math.sin(wave.t * 1.6);

    const grad = ctx.createLinearGradient(0, 0, w, 0);
    if (phase === 'offline') { grad.addColorStop(0, 'rgba(255,107,134,0.15)'); grad.addColorStop(0.5, 'rgba(255,107,134,0.6)'); grad.addColorStop(1, 'rgba(255,107,134,0.15)'); }
    else { grad.addColorStop(0, 'rgba(47,125,255,0.25)'); grad.addColorStop(0.5, 'rgba(110,225,255,0.95)'); grad.addColorStop(1, 'rgba(47,125,255,0.25)'); }
    ctx.fillStyle = grad;

    for (let i = 0; i < count; i++) {
      const x = i * step + step / 2;
      const u = i / (count - 1);
      const center = 1 - Math.abs(u - 0.5) * 2; // 0 at the edges, 1 in the middle
      let shape;
      if (phase === 'listening') {
        shape = (0.35 + 0.65 * Math.abs(Math.sin(wave.t * 9 + i * 0.55) * Math.cos(wave.t * 4.3 + i * 0.21)));
        shape *= 0.55 + 0.45 * Math.sin(wave.t * 13 + i * 1.7) ** 2;
      } else if (phase === 'speaking') {
        shape = 0.3 + 0.7 * Math.abs(Math.sin(wave.t * 8.5 + i * 0.42) * Math.cos(wave.t * 3.1 + i * 0.17));
      } else if (phase === 'thinking') {
        const sweep = Math.exp(-((u - ((wave.t * 0.45) % 1)) ** 2) / 0.018);
        shape = 0.18 + 0.82 * sweep;
      } else {
        shape = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(wave.t * 2.2 + i * 0.45));
      }
      const amp = Math.max(2, level * shape * center * (h / 2) * 1.55);
      const bw = Math.max(2, step * 0.42);
      const r = bw / 2;
      ctx.globalAlpha = 0.55 + 0.45 * center;
      roundBar(ctx, x - bw / 2, mid - amp, bw, amp * 2, r);
      ctx.fill();
      // glow cap
      ctx.globalAlpha = 0.9;
      ctx.fillStyle = phase === 'offline' ? 'rgba(255,107,134,0.5)' : 'rgba(180,240,255,0.85)';
      ctx.beginPath(); ctx.arc(x, mid - amp, Math.min(1.6, r), 0, Math.PI * 2); ctx.fill();
      ctx.beginPath(); ctx.arc(x, mid + amp, Math.min(1.6, r), 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = grad;
    }
    ctx.globalAlpha = 1;
  }
  function histogramSmooth(v) { return clamp(v, 0.08, 1.5); }
  function roundBar(ctx, x, y, w, h, r) {
    const rr = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rr, y);
    ctx.arcTo(x + w, y, x + w, y + h, rr);
    ctx.arcTo(x + w, y + h, x, y + h, rr);
    ctx.arcTo(x, y + h, x, y, rr);
    ctx.arcTo(x, y, x + w, y, rr);
    ctx.closePath();
  }

  // ------------------------------------------------------------------ audio queue (server TTS)
  function clearAudioQueue() {
    for (const url of state.audioUrls) { try { URL.revokeObjectURL(url); } catch (_) {} }
    state.audioUrls.clear();
    state.audioQueue = [];
    if (state.audioEl) {
      try { state.audioEl.onended = state.audioEl.onerror = null; state.audioEl.pause(); state.audioEl.removeAttribute('src'); state.audioEl.load(); } catch (_) {}
    }
    state.playing = false;
    state.currentAudio = null;
  }

  function enqueueAudio(message) {
    if (state.muted || !message.data) return;
    let blob;
    try { blob = b64ToBlob(message.data, message.mime || 'audio/wav'); } catch (err) { console.warn('Bad audio payload', err); return; }
    const url = URL.createObjectURL(blob);
    state.audioUrls.add(url);
    state.audioQueue.push({ url, text: message.text || '' });
    pumpAudio();
  }

  function pumpAudio() {
    if (state.playing || state.muted) { refreshPhase(); return; }
    const next = state.audioQueue.shift();
    if (!next) {
      refreshPhase();
      return;
    }
    if (!state.audioEl) state.audioEl = new Audio();
    const el = state.audioEl;
    state.playing = true;
    state.currentAudio = next;
    state.lastSpoken = next.text;
    const finish = () => {
      el.onended = el.onerror = null;
      URL.revokeObjectURL(next.url);
      state.audioUrls.delete(next.url);
      state.playing = false;
      state.currentAudio = null;
      state.wake.speakingUntil = nowMs() + 280;
      refreshPhase();
      pumpAudio();
    };
    el.onended = finish;
    el.onerror = finish;
    el.src = next.url;
    refreshPhase();
    const p = el.play();
    if (p && typeof p.catch === 'function') {
      p.catch((err) => {
        console.warn('Audio playback blocked or failed', err);
        if (!state.blockedToastShown) {
          state.blockedToastShown = true;
          toast('Click anywhere on the page once so the browser lets F.R.I.D.A.Y. speak aloud.', 'warn', 6000);
        }
        finish();
      });
    }
  }

  // ------------------------------------------------------------------ browser speechSynthesis fallback
  function browserVoices() {
    try { return window.speechSynthesis ? window.speechSynthesis.getVoices() : []; } catch (_) { return []; }
  }

  function pickBrowserVoice() {
    const voices = browserVoices();
    if (!voices.length) return null;
    const wanted = state.settings.browserVoice;
    if (wanted) {
      const hit = voices.find((v) => v.voiceURI === wanted || v.name === wanted);
      if (hit) return hit;
    }
    const byLang = (prefix) => voices.find((v) => (v.lang || '').toLowerCase().replace('_', '-').startsWith(prefix));
    return byLang('en-ie') || byLang('en-gb') || byLang('en') || voices[0];
  }

  function splitSentences(text) {
    const clean = String(text || '').replace(/[*`#]+/g, '').replace(/\s+/g, ' ').trim();
    if (!clean) return [];
    const parts = clean.match(/[^.!?]+[.!?]+(\s+|$)|[^.!?]+$/g) || [clean];
    const out = [];
    for (const part of parts) {
      const s = part.trim();
      if (!s) continue;
      if (s.length > 220) {
        let buf = '';
        for (const word of s.split(' ')) {
          if ((buf + ' ' + word).trim().length > 220) { if (buf) out.push(buf); buf = word; }
          else buf = (buf ? buf + ' ' : '') + word;
        }
        if (buf) out.push(buf);
      } else out.push(s);
    }
    return out;
  }

  function cancelBrowserSpeech() {
    state.speech.gen += 1;
    state.speech.active = false;
    try { if (window.speechSynthesis) window.speechSynthesis.cancel(); } catch (_) {}
  }

  function browserSpeak(text) {
    if (state.muted || !text) return;
    const synth = window.speechSynthesis;
    if (!synth || typeof SpeechSynthesisUtterance === 'undefined') {
      toast('This browser has no speechSynthesis voice; replies stay on screen.', 'warn');
      return;
    }
    const sentences = splitSentences(text);
    if (!sentences.length) return;
    cancelBrowserSpeech();
    const gen = ++state.speech.gen;
    const voice = pickBrowserVoice();
    state.speech.active = true;
    state.speech.total = sentences.length;
    state.speech.done = 0;
    sentences.forEach((sentence, idx) => {
      const utter = new SpeechSynthesisUtterance(sentence);
      if (voice) { utter.voice = voice; utter.lang = voice.lang || 'en-IE'; } else utter.lang = 'en-IE';
      utter.rate = state.settings.rate;
      utter.pitch = state.settings.pitch;
      utter.volume = 1;
      if (idx === 0) state.lastSpoken = sentence;
      utter.onstart = () => { if (state.speech.gen === gen && idx === 0) { state.lastSpoken = sentence; refreshPhase(); } };
      utter.onend = () => {
        if (state.speech.gen !== gen) return;
        state.speech.done += 1;
        if (state.speech.done >= state.speech.total) {
          state.speech.active = false;
          state.wake.speakingUntil = nowMs() + 300;
          refreshPhase();
        }
      };
      utter.onerror = () => {
        if (state.speech.gen !== gen) return;
        state.speech.active = false;
        refreshPhase();
      };
      try { synth.speak(utter); } catch (_) { state.speech.active = false; }
    });
    refreshPhase();
  }

  // ------------------------------------------------------------------ REST chat fallback
  async function sendViaRest(text) {
    addMessage('user', text);
    state.phaseThinking = true;
    refreshPhase();
    try {
      const res = await fetch('/api/text', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, speak: false }),
      });
      let data = null;
      try { data = await res.json(); } catch (_) {}
      if (!res.ok) {
        addMessage('system', data?.detail || `The local server answered with HTTP ${res.status}.`);
        return;
      }
      if (data.intent === 'clear_chat') {
        clearChatUI(false);
        addMessage('assistant', data.reply, { source: data.source, intent: data.intent, model: data.model });
      } else {
        addMessage('assistant', data.reply, { source: data.source, intent: data.intent, model: data.model });
      }
      if (!state.muted) browserSpeak(data.reply);
      refreshStatus();
    } catch (err) {
      addMessage('system', 'The local server is not answering. Is F.R.I.D.A.Y. still running?');
    } finally {
      state.phaseThinking = false;
      refreshPhase();
    }
  }

  // ------------------------------------------------------------------ WebSocket
  function wsUrl() {
    const scheme = location.protocol === 'https:' ? 'wss://' : 'ws://';
    return scheme + location.host + '/ws';
  }

  function scheduleReconnect() {
    clearTimeout(state.reconnectTimer);
    const delay = state.reconnectDelay;
    state.reconnectDelay = Math.min(8000, Math.round(state.reconnectDelay * 1.6));
    state.reconnectTimer = setTimeout(connectWS, delay);
  }

  function setLink(online) {
    const pill = $('#pill-net');
    pill.dataset.state = online ? 'on' : 'off';
    pill.querySelector('b').textContent = online ? 'live' : 'reconnecting';
    const badge = $('#live-badge');
    badge.dataset.state = online ? 'on' : 'off';
    badge.innerHTML = online ? '<i></i>LIVE' : '<i></i>OFFLINE';
  }

  function connectWS() {
    clearTimeout(state.reconnectTimer);
    if (state.ws && (state.ws.readyState === WebSocket.OPEN || state.ws.readyState === WebSocket.CONNECTING)) return;
    let ws;
    try { ws = new WebSocket(wsUrl()); } catch (_) { scheduleReconnect(); return; }
    state.ws = ws;
    ws.onopen = () => {
      if (state.ws !== ws) return;
      state.wsReady = true;
      state.reconnectDelay = 800;
      setLink(true);
      refreshPhase();
      refreshStatus();
    };
    ws.onmessage = (event) => {
      let msg;
      try { msg = JSON.parse(event.data); } catch (_) { return; }
      if (msg && typeof msg === 'object') handleEvent(msg);
    };
    ws.onclose = () => {
      if (state.ws !== ws) return;
      state.ws = null;
      state.wsReady = false;
      setLink(false);
      state.phaseThinking = false;
      state.pendingIntent = null;
      if (state.streaming) finalizeStream({ cancelled: true });
      scheduleReconnect();
      refreshPhase();
    };
    ws.onerror = () => { try { ws.close(); } catch (_) {} };
  }

  function wsSend(payload) {
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify(payload));
      return true;
    }
    return false;
  }

  function bargeIn() {
    clearAudioQueue();
    cancelBrowserSpeech();
    state.wake.speakingUntil = nowMs() + 300;
  }

  function requestStop() {
    bargeIn();
    if (state.wsReady) wsSend({ type: 'stop' });
    else {
      state.phaseThinking = false;
      if (state.streaming) finalizeStream({ cancelled: true });
      refreshPhase();
    }
  }

  function sendChat(rawText, source = 'text') {
    let text = String(rawText ?? '').trim();
    if (!text) return;
    if (text.length > 4000) text = text.slice(0, 4000);
    bargeIn();
    if (state.streaming) finalizeStream({ cancelled: true });
    state.pendingIntent = null;
    state.phaseThinking = true;
    const sent = wsSend({ type: 'chat', text, speak: !state.muted, source });
    if (!sent) {
      state.phaseThinking = false;
      sendViaRest(text);
      return;
    }
    refreshPhase();
    scrollBottom(true);
  }

  // ------------------------------------------------------------------ server events
  function handleEvent(msg) {
    switch (msg.type) {
      case 'ready': {
        const sub = $('#holo-sub');
        if (sub) sub.textContent = `v${msg.version || '0.1.0'} · local core`;
        break;
      }
      case 'user_message': {
        addMessage('user', msg.text, { source: 'user', time: fmtHM(new Date()) });
        break;
      }
      case 'intent': {
        state.pendingIntent = msg.intent || null;
        break;
      }
      case 'assistant_start': {
        beginStream();
        break;
      }
      case 'token': {
        appendStream(msg.text);
        break;
      }
      case 'assistant_done': {
        state.phaseThinking = false;
        finalizeStream({ source: msg.source, intent: msg.intent || state.pendingIntent, model: msg.model, duration_ms: msg.duration_ms });
        state.pendingIntent = null;
        state.lastSpoken = '';
        if (!state.playing && !state.speech.active) refreshPhase();
        // If the server has no local neural voice, speak in the browser.
        const ttsActive = !!(state.status && state.status.tts && state.status.tts.available);
        if (!ttsActive && !state.muted && msg.text) browserSpeak(msg.text);
        // Light status refresh so vitals/counts stay current after skills like reminders/notes.
        setTimeout(() => { if (!state.phaseThinking) refreshStatus(); }, 400);
        break;
      }
      case 'audio': {
        enqueueAudio(msg);
        break;
      }
      case 'reminder': {
        toast(`Reminder, boss: ${msg.text}`, 'reminder', 10000);
        chime();
        break;
      }
      case 'history_cleared': {
        clearChatUI(true);
        break;
      }
      case 'error': {
        const text = msg.message || 'Something went sideways.';
        if (msg.scope === 'tts' || msg.scope === 'input') toast(text, 'warn', 5000);
        else { addMessage('system', text); toast(text, 'error', 5000); }
        if (msg.scope === 'brain' || msg.scope === 'server') { state.phaseThinking = false; refreshPhase(); }
        break;
      }
      case 'stopped': {
        state.phaseThinking = false;
        state.pendingIntent = null;
        if (state.streaming) finalizeStream({ cancelled: true });
        refreshPhase();
        break;
      }
      case 'pong': break;
      default: break;
    }
  }

  // ------------------------------------------------------------------ chime (reminders)
  function chime() {
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      const ctx = new AC();
      const now = ctx.currentTime;
      const play = (freq, start, dur) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(freq, now + start);
        gain.gain.setValueAtTime(0.0001, now + start);
        gain.gain.exponentialRampToValueAtTime(0.14, now + start + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, now + start + dur);
        osc.connect(gain).connect(ctx.destination);
        osc.start(now + start);
        osc.stop(now + start + dur + 0.02);
      };
      play(880, 0, 0.28);
      play(1174.66, 0.17, 0.38);
      setTimeout(() => { try { ctx.close(); } catch (_) {} }, 900);
    } catch (_) { /* audio is a nicety, never fatal */ }
  }

  // ------------------------------------------------------------------ microphone plumbing
  const MIME_CANDIDATES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];
  const MIC_CONSTRAINTS = {
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
  };

  function pickMime() {
    if (!window.MediaRecorder || typeof MediaRecorder.isTypeSupported !== 'function') return '';
    for (const mime of MIME_CANDIDATES) {
      try { if (MediaRecorder.isTypeSupported(mime)) return mime; } catch (_) {}
    }
    return '';
  }
  function stopStream(stream) {
    try { stream?.getTracks().forEach((track) => track.stop()); } catch (_) {}
  }
  function micError(err) {
    const name = err?.name || '';
    if (name === 'NotAllowedError' || name === 'SecurityError') return 'Microphone permission denied, boss. Allow the mic for this page and try again.';
    if (name === 'NotFoundError' || name === 'OverconstrainedError') return "I can't find a microphone on this machine, boss.";
    if (name === 'NotReadableError' || name === 'AbortError') return 'The microphone is busy in another app, boss.';
    return "I couldn't open the microphone, boss. Check Windows microphone privacy settings.";
  }
  function micSupported() {
    return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);
  }
  function sttReadyReason() {
    const stt = state.status?.stt;
    if (stt && stt.available === false) return stt.reason || 'The speech model is not ready yet.';
    return '';
  }

  function showRecPill(mode) {
    recPill.hidden = false;
    recPill.classList.toggle('wake', mode === 'wake');
    recPill.innerHTML = mode === 'wake'
      ? '<i></i>WAKE MODE <b id="rec-time">armed</b>'
      : '<i></i>LISTENING <b id="rec-time">0.0s</b>';
  }

  // ------------------------------------------------------------------ push-to-talk
  async function startPTT() {
    const p = state.ptt;
    if (p.active || p.starting) return;
    if (!micSupported()) { toast("This browser can't record audio, boss. Use Chrome or Edge, or type instead.", 'error', 5000); return; }
    const notReady = sttReadyReason();
    if (notReady) { toast(`My ears aren't ready yet: ${notReady}`, 'warn', 6500); return; }
    if (state.wake.active) stopWake(true);
    else if (state.wake.stream) stopWake(true);
    p.starting = true;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia(MIC_CONSTRAINTS);
    } catch (err) {
      toast(micError(err), 'error', 6000);
      return;
    } finally {
      p.starting = false;
    }
    const mime = pickMime();
    let rec = null;
    try { rec = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream); }
    catch (_) {
      try { rec = new MediaRecorder(stream); }
      catch (err2) { stopStream(stream); toast("Recording isn't supported in this browser, boss.", 'error'); return; }
    }
    p.stream = stream; p.recorder = rec; p.chunks = []; p.mime = rec.mimeType || mime || 'audio/webm';
    rec.ondataavailable = (e) => { if (e.data && e.data.size) p.chunks.push(e.data); };
    rec.onstop = () => finalizePTT(rec);
    try { rec.start(200); }
    catch (_) { stopStream(stream); p.stream = null; p.recorder = null; toast("Recording wouldn't start, boss.", 'error'); return; }
    p.active = true; p.startedAt = nowMs();
    btnMic.classList.add('recording');
    btnMic.setAttribute('aria-pressed', 'true');
    showRecPill('ptt');
    clearInterval(p.timer);
    p.timer = setInterval(() => {
      const el = $('#rec-time');
      if (el) el.textContent = ((nowMs() - p.startedAt) / 1000).toFixed(1) + 's';
    }, 100);
    clearTimeout(p.maxTimer);
    p.maxTimer = setTimeout(() => { if (p.active) stopPTT(); }, 30000);
    refreshPhase();
  }

  function stopPTT() {
    const p = state.ptt;
    if (!p.active) return;
    p.active = false;
    clearInterval(p.timer); clearTimeout(p.maxTimer);
    btnMic.classList.remove('recording');
    btnMic.setAttribute('aria-pressed', 'false');
    recPill.hidden = true;
    try {
      if (p.recorder && p.recorder.state !== 'inactive') p.recorder.stop();
      else if (p.recorder) finalizePTT(p.recorder);
    } catch (_) { finalizePTT(p.recorder); }
    refreshPhase();
  }

  function cancelPTT() {
    const p = state.ptt;
    p.active = false;
    clearInterval(p.timer); clearTimeout(p.maxTimer);
    if (p.recorder) { p.recorder.onstop = null; p.recorder.ondataavailable = null; try { if (p.recorder.state !== 'inactive') p.recorder.stop(); } catch (_) {} }
    p.recorder = null; p.chunks = [];
    stopStream(p.stream); p.stream = null;
    btnMic.classList.remove('recording');
    btnMic.setAttribute('aria-pressed', 'false');
    if (!state.wake.active) recPill.hidden = true;
    refreshPhase();
  }

  function finalizePTT(rec) {
    const p = state.ptt;
    if (!rec || p.recorder !== rec) return;
    p.recorder = null;
    const chunks = p.chunks; p.chunks = [];
    const mime = rec.mimeType || p.mime || 'audio/webm';
    stopStream(p.stream); p.stream = null;
    const blob = new Blob(chunks, { type: mime });
    if (blob.size < 400) { toast('That was too short to make out, boss.', 'warn'); refreshPhase(); return; }
    transcribeAndSend(blob, { mode: 'ptt' });
  }

  async function transcribeAndSend(blob, opts = {}) {
    const mode = opts.mode || 'ptt';
    state.sttBusy = true;
    refreshPhase();
    try {
      const fd = new FormData();
      const type = blob.type || 'audio/webm';
      const ext = type.includes('wav') ? 'wav' : type.includes('mp4') ? 'm4a' : type.includes('ogg') ? 'ogg' : 'webm';
      fd.append('audio', blob, `speech.${ext}`);
      const res = await fetch('/api/voice/stt', { method: 'POST', body: fd });
      let data = null;
      try { data = await res.json(); } catch (_) {}
      if (!res.ok) {
        const detail = data?.detail || `Speech recognition failed (HTTP ${res.status}).`;
        if (opts.silent) console.warn('STT:', detail);
        else toast(detail, mode === 'wake' ? 'warn' : 'error', 5000);
        return;
      }
      const text = String(data.text || '').trim();
      if (!text) { if (!opts.silent) toast("I didn't catch that, boss.", 'warn'); return; }
      if (mode === 'wake' && !data.wake) return; // background chatter: ignore
      state.sttBusy = false;
      refreshPhase();
      sendChat(text, 'voice');
    } catch (_) {
      if (!opts.silent) toast("I couldn't reach the local ears, boss.", 'error');
    } finally {
      state.sttBusy = false;
      refreshPhase();
    }
  }

  // ------------------------------------------------------------------ wake mode (always listening, RMS VAD)
  function updateWakePill() {
    const w = state.wake;
    if (!w.active) return;
    const el = $('#rec-time');
    if (!el) return;
    if (w.capturing) el.textContent = ((nowMs() - w.startedAt) / 1000).toFixed(1) + 's';
    else if (state.sttBusy) el.textContent = 'thinking…';
    else el.textContent = 'armed';
  }

  // Downsample float blocks from the context rate to 16 kHz mono 16-bit WAV.
  // faster-whisper decodes WAV directly, so this skips MediaRecorder entirely
  // and lets us keep a pre-roll of the moments before the VAD triggers.
  function encodeWav16k(blocks, inRate) {
    let total = 0;
    for (const b of blocks) total += b.length;
    if (!total) return null;
    const merged = new Float32Array(total);
    let off = 0;
    for (const b of blocks) { merged.set(b, off); off += b.length; }
    const rate = 16000;
    const ratio = inRate / rate;
    const outLen = Math.max(1, Math.floor(total / ratio));
    const pcm = new Int16Array(outLen);
    for (let i = 0; i < outLen; i++) {
      const start = i * ratio;
      const stop = Math.min(total, start + ratio);
      let sum = 0, n = 0;
      for (let j = Math.floor(start); j < stop; j++) { sum += merged[j]; n += 1; }
      if (!n) { sum = merged[Math.min(total - 1, Math.floor(start))] || 0; n = 1; }
      const v = clamp(sum / n, -1, 1);
      pcm[i] = v < 0 ? Math.round(v * 32768) : Math.round(v * 32767);
    }
    const buf = new ArrayBuffer(44 + pcm.length * 2);
    const view = new DataView(buf);
    const tag = (pos, text) => { for (let i = 0; i < text.length; i++) view.setUint8(pos + i, text.charCodeAt(i)); };
    tag(0, 'RIFF'); view.setUint32(4, 36 + pcm.length * 2, true); tag(8, 'WAVE');
    tag(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
    tag(36, 'data'); view.setUint32(40, pcm.length * 2, true);
    new Int16Array(buf, 44).set(pcm);
    return new Blob([buf], { type: 'audio/wav' });
  }

  async function startWake() {
    const w = state.wake;
    if (w.active || w.starting) return;
    if (!micSupported()) { toast("This browser can't do always-listening, boss. Use Chrome or Edge.", 'error', 5000); return; }
    const notReady = sttReadyReason();
    if (notReady) { toast(`Wake mode needs my ears: ${notReady}`, 'warn', 6500); return; }
    if (state.ptt.active) cancelPTT();
    let stream;
    w.starting = true;
    try {
      stream = await navigator.mediaDevices.getUserMedia(MIC_CONSTRAINTS);
    } catch (err) {
      w.starting = false;
      toast(micError(err), 'error', 6000);
      return;
    }
    w.starting = false;
    if (w.active) { stopStream(stream); return; }
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) { stopStream(stream); toast("Web Audio isn't available in this browser, boss.", 'error'); return; }
    let ctx = null, source = null, analyser = null, proc = null, mute = null;
    try {
      ctx = new AC();
      if (ctx.state === 'suspended') { try { await ctx.resume(); } catch (_) {} }
      source = ctx.createMediaStreamSource(stream);
      analyser = ctx.createAnalyser();
      analyser.fftSize = 2048;
      analyser.smoothingTimeConstant = 0.55;
      source.connect(analyser);
      proc = ctx.createScriptProcessor(4096, 1, 1);
      mute = ctx.createGain();
      mute.gain.value = 0;
    } catch (_) {
      stopStream(stream);
      try { ctx?.close(); } catch (__) {}
      toast("I couldn't start audio analysis for wake mode, boss.", 'error');
      return;
    }
    const pcm = { sr: ctx.sampleRate, roll: [], frames: 0, limit: Math.ceil(ctx.sampleRate * 1.6), clip: null };
    w.pcm = pcm;
    proc.onaudioprocess = (event) => {
      if (!w.active || w.pcm !== pcm) return;
      const input = event.inputBuffer.getChannelData(0);
      const block = new Float32Array(input.length);
      block.set(input);
      pcm.roll.push(block);
      pcm.frames += block.length;
      while (pcm.roll.length > 1 && pcm.frames - pcm.roll[0].length >= pcm.limit) {
        pcm.frames -= pcm.roll.shift().length;
      }
      if (w.capturing && pcm.clip) pcm.clip.push(block);
    };
    try {
      source.connect(proc);
      proc.connect(mute);
      mute.connect(ctx.destination); // zero gain: keeps the processor pulled, silent
    } catch (_) {
      w.pcm = null;
      stopStream(stream);
      try { ctx.close(); } catch (__) {}
      toast("I couldn't start audio capture for wake mode, boss.", 'error');
      return;
    }
    Object.assign(w, {
      active: true, stream, ctx, source, analyser, proc, mute, buf: new Float32Array(analyser.fftSize),
      pcm, capturing: false, silentSince: 0, hadSpeech: false, speechFrames: 0,
      startedAt: 0, maxTimer: 0, cooldownUntil: 0, speakingUntil: 0,
    });
    btnWake.setAttribute('aria-pressed', 'true');
    showRecPill('wake');
    clearInterval(w.pillTimer);
    w.pillTimer = setInterval(updateWakePill, 100);
    updateWakePill();
    toast('Wake mode on — say “Friday, …” followed by your request.', 'ok', 4200);
    wakeLoop();
    refreshPhase();
  }

  function wakeLoop() {
    const w = state.wake;
    if (!w.active || !w.analyser) return;
    w.raf = requestAnimationFrame(wakeLoop);
    w.analyser.getFloatTimeDomainData(w.buf);
    let sum = 0;
    for (let i = 0; i < w.buf.length; i++) { const v = w.buf[i]; sum += v * v; }
    const rms = Math.sqrt(sum / w.buf.length);
    state.micLevel = rms;
    const now = nowMs();
    const settings = state.settings;
    const busy = state.playing || state.speech.active || state.sttBusy || state.phaseThinking || now < w.cooldownUntil || now < w.speakingUntil;

    if (w.capturing) {
      if (busy) { abortWakeCapture(); return; }
      const voiced = rms > settings.vad * 0.85;
      if (voiced) { w.hadSpeech = true; w.silentSince = 0; }
      else if (w.silentSince === 0) { w.silentSince = now; }
      if (w.hadSpeech && w.silentSince && (now - w.silentSince) >= settings.silence * 1000) stopWakeCapture();
      return;
    }
    if (busy) { w.speechFrames = 0; return; }
    // A softer onset gate so the first consonant of "Friday" (a quiet "F")
    // isn't clipped while we wait for loudness: 3 frames above 60% of the
    // threshold starts the clip; the full threshold keeps it alive.
    if (rms > settings.vad * 0.6) {
      w.speechFrames += 1;
      if (w.speechFrames >= 3) { w.speechFrames = 0; startWakeCapture(); }
    } else if (w.speechFrames > 0) {
      w.speechFrames -= 1;
    }
  }

  function startWakeCapture() {
    const w = state.wake;
    const pcm = w.pcm;
    if (!w.active || w.capturing || !pcm) return;
    w.capturing = true; w.hadSpeech = false; w.silentSince = 0; w.startedAt = nowMs();
    pcm.clip = pcm.roll.slice(); // pre-roll keeps the soft start of "Friday"
    clearTimeout(w.maxTimer);
    w.maxTimer = setTimeout(() => { if (w.capturing) stopWakeCapture(); }, 14000);
    updateWakePill();
    refreshPhase();
  }

  function stopWakeCapture() {
    const w = state.wake;
    if (!w.capturing) return;
    w.capturing = false;
    clearTimeout(w.maxTimer);
    w.cooldownUntil = nowMs() + 250;
    const pcm = w.pcm;
    const blocks = pcm?.clip || [];
    if (pcm) pcm.clip = null;
    refreshPhase();
    if (!w.active || !pcm || !blocks.length) return;
    const blob = encodeWav16k(blocks, pcm.sr);
    if (!blob || blob.size < 1400) return; // under ~40 ms of audio
    transcribeAndSend(blob, { mode: 'wake', silent: true }).then(() => {
      if (state.wake.active) state.wake.cooldownUntil = nowMs() + 450;
      refreshPhase();
    });
  }

  function abortWakeCapture() {
    const w = state.wake;
    if (!w.capturing) return;
    w.capturing = false;
    clearTimeout(w.maxTimer);
    if (w.pcm) w.pcm.clip = null;
    refreshPhase();
  }

  function stopWake(silent = false) {
    const w = state.wake;
    if (!w.active && !w.stream) return;
    w.active = false;
    cancelAnimationFrame(w.raf);
    clearTimeout(w.maxTimer);
    clearInterval(w.pillTimer);
    if (w.proc) { w.proc.onaudioprocess = null; try { w.proc.disconnect(); } catch (_) {} }
    try { w.mute?.disconnect(); } catch (_) {}
    w.proc = w.mute = w.pcm = null;
    w.capturing = false;
    stopStream(w.stream); w.stream = null;
    try { w.source?.disconnect(); } catch (_) {}
    w.source = w.analyser = w.buf = null;
    try { w.ctx?.close(); } catch (_) {}
    w.ctx = null;
    state.micLevel = 0;
    btnWake.setAttribute('aria-pressed', 'false');
    if (!state.ptt.active) recPill.hidden = true;
    if (!silent) toast('Wake mode off.', 'info', 2000);
    refreshPhase();
  }

  // ------------------------------------------------------------------ status rendering
  async function refreshStatus() {
    try {
      const res = await fetch('/api/status', { cache: 'no-store' });
      if (!res.ok) throw new Error(`status ${res.status}`);
      const data = await res.json();
      applyStatus(data);
      return data;
    } catch (_) {
      return null;
    }
  }

  function setPill(sel, stateName, text, title) {
    const pill = $(sel);
    if (!pill) return;
    pill.dataset.state = stateName;
    pill.querySelector('b').textContent = text;
    pill.title = title || '';
  }

  function setModule(sel, stateName, detail, tag, title) {
    const mod = $(sel);
    if (!mod) return;
    mod.dataset.state = stateName;
    mod.querySelector('small').textContent = detail;
    mod.querySelector('.tag').textContent = tag;
    mod.title = title || '';
  }

  function setBar(id, pct, level = '') {
    const bar = $(id);
    if (!bar) return;
    bar.style.width = `${clamp(Number(pct) || 0, 0, 100)}%`;
    const meter = bar.closest('.meter');
    if (meter) meter.dataset.level = level;
  }

  function renderVitals(v) {
    if (!v) return;
    const cpu = Number(v.cpu_percent) || 0;
    $('#cpu-val').textContent = `${cpu.toFixed(0)}%`;
    setBar('#cpu-bar', cpu, cpu >= 88 ? 'hot' : '');
    const cpuMeter = $('#cpu-bar').closest('.meter');
    if (cpuMeter) cpuMeter.title = `${v.cpu_count || '?'} logical processors`;

    const mem = Number(v.mem_percent) || 0;
    $('#mem-val').textContent = `${mem.toFixed(0)}% · ${Number(v.mem_used_gb || 0).toFixed(1)}/${Number(v.mem_total_gb || 0).toFixed(1)} GB`;
    setBar('#mem-bar', mem, mem >= 90 ? 'hot' : '');

    if (v.disk_percent === null || v.disk_percent === undefined) {
      $('#disk-val').textContent = 'n/a';
      setBar('#disk-bar', 0, 'none');
    } else {
      const disk = Number(v.disk_percent) || 0;
      $('#disk-val').textContent = `${disk.toFixed(0)}% · ${Number(v.disk_free_gb || 0).toFixed(0)} GB free`;
      setBar('#disk-bar', disk, disk >= 90 ? 'hot' : '');
    }

    const bat = v.battery;
    if (!bat) {
      $('#battery-val').textContent = 'n/a';
      setBar('#battery-bar', 0, 'none');
    } else {
      const pct = clamp(Number(bat.percent) || 0, 0, 100);
      $('#battery-val').textContent = `${pct}%${bat.plugged ? ' · plugged in' : ''}`;
      setBar('#battery-bar', pct, pct <= 20 && !bat.plugged ? 'hot' : '');
    }
    $('#vitals-stamp').textContent = fmtClock(new Date());
  }

  function applyStatus(data) {
    if (!data) return;
    const first = !state.status;
    state.status = data;
    const brain = data.brain || {};
    const tts = data.tts || {};
    const stt = data.stt || {};
    const counts = data.counts || {};
    const app = data.app || {};
    state.welcome = app.welcome || state.welcome;
    state.ttsMode = tts.mode || 'browser';
    state.onlineSkills = !!app.online_skills;

    // pills
    setPill('#pill-brain', brain.available ? 'on' : 'warn', brain.available ? shortModel(brain.model) : 'offline', brain.reason || (brain.available ? `Local model: ${brain.model}` : ''));
    setPill('#pill-voice', tts.available ? 'on' : 'warn', tts.available ? (tts.engine || 'local') : 'browser', tts.reason || tts.voice || '');
    setPill('#pill-ears', stt.available ? 'on' : 'warn', stt.available ? (stt.model || 'ready') : 'not ready', stt.reason || '');
    const modePill = $('#pill-mode');
    if (modePill) modePill.textContent = state.onlineSkills ? 'ONLINE SKILLS ON' : 'OFFLINE-FIRST';

    // modules
    setModule('#mod-brain', brain.available ? 'on' : 'warn',
      brain.available ? shortModel(brain.model) : 'No local LLM reachable',
      brain.available ? 'local' : 'offline',
      brain.reason || '');
    setModule('#mod-voice', tts.available ? 'on' : 'warn',
      tts.voice || 'Browser speechSynthesis',
      tts.available ? (tts.engine || 'ready') : 'browser',
      [tts.note, tts.reason].filter(Boolean).join(' '));
    setModule('#mod-ears', stt.available ? 'on' : 'warn',
      stt.available ? `${stt.model || 'whisper'} · ${stt.device || 'cpu'}` : (stt.reason || 'Not ready'),
      stt.available ? 'ready' : 'setup',
      stt.reason || '');
    setModule('#mod-memory', 'on',
      `${counts.memories || 0} facts · ${counts.notes || 0} notes · ${counts.reminders || 0} reminders`,
      'local',
      'Stored in the local SQLite database, on this machine only.');

    // voice card
    $('#voice-mode-tag').textContent = (tts.mode || '—').toUpperCase();
    $('#voice-readout').textContent = tts.voice || 'No voice engine reported.';
    $('#voice-note').textContent = tts.note || '';
    $('#voice-reason').textContent = tts.reason || '';

    // settings hint
    const hint = $('#voice-engine-hint');
    if (hint) {
      const bits = [];
      if (tts.voice) bits.push(`Active voice: ${tts.voice}.`);
      if (tts.note) bits.push(tts.note);
      if (tts.reason) bits.push(tts.reason);
      hint.textContent = bits.join(' ');
    }

    // tab counters + vitals
    const setCount = (id, n) => { const el = $(id); if (el) el.textContent = String(n ?? 0); };
    setCount('#tab-count-memories', counts.memories);
    setCount('#tab-count-notes', counts.notes);
    setCount('#tab-count-reminders', counts.reminders);
    renderVitals(data.vitals);

    // boot log niceties
    const bootLog = $('#boot-log');
    if (bootLog && bootLog.children.length >= 5) {
      bootLog.children[1].textContent = `BRAIN LINK — ${brain.available ? shortModel(brain.model) : 'offline (instant skills still work)'}`;
      bootLog.children[3].textContent = `VOICE — ${tts.voice || 'browser speechSynthesis'}`;
      bootLog.children[2].textContent = `EARS — ${stt.available ? (stt.model || 'faster-whisper') + ' ready' : 'setup needed'}`;
    }

    if (first) {
      if (!state.historyLoaded) { state.historyLoaded = true; fetchHistory(); }
      maybeAutoWake();
    }
  }

  function wakeTouched() {
    try { return localStorage.getItem('friday.wake.touched') === '1'; } catch (_) { return false; }
  }

  function maybeAutoWake() {
    if (state.autoWakeTried) return;
    state.autoWakeTried = true;
    const serverDefault = !!(state.status?.wake?.enabled_default);
    const want = state.settings.wakeDefault || (serverDefault && !wakeTouched());
    if (want && !state.wake.active) {
      setTimeout(() => { if (!state.wake.active) startWake(); }, 700);
    }
  }

  // ------------------------------------------------------------------ memory drawer
  function fetchJson(url, opts) {
    return fetch(url, opts).then(async (res) => {
      let data = null;
      try { data = await res.json(); } catch (_) {}
      if (!res.ok) { const err = new Error(data?.detail || `HTTP ${res.status}`); err.status = res.status; throw err; }
      return data;
    });
  }

  function formatWhen(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '';
    return d.toLocaleDateString([], { day: 'numeric', month: 'short' }) + ' ' + fmtHM(d);
  }

  async function openDrawer(tab) {
    state.drawer.open = true;
    if (tab) state.drawer.tab = tab;
    const d = $('#drawer'), bd = $('#drawer-backdrop');
    bd.hidden = false;
    requestAnimationFrame(() => bd.classList.add('open'));
    d.classList.add('open');
    d.setAttribute('aria-hidden', 'false');
    syncDrawerTabs();
    await loadDrawer();
    const input = $('#drawer-input');
    if (input && state.drawer.tab !== 'reminders') { try { input.focus({ preventScroll: true }); } catch (_) {} }
  }

  function closeDrawer() {
    state.drawer.open = false;
    const d = $('#drawer'), bd = $('#drawer-backdrop');
    d.classList.remove('open');
    d.setAttribute('aria-hidden', 'true');
    bd.classList.remove('open');
    setTimeout(() => { if (!state.drawer.open) bd.hidden = true; }, 280);
  }

  function syncDrawerTabs() {
    const tab = state.drawer.tab;
    $$('#drawer .tab').forEach((btn) => {
      const active = btn.dataset.tab === tab;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-selected', String(active));
    });
    const form = $('#drawer-add'), input = $('#drawer-input');
    if (form) form.hidden = tab === 'reminders';
    if (input) {
      input.value = '';
      input.placeholder = tab === 'memories' ? 'Add a fact to remember…' : tab === 'notes' ? 'Add a quick note…' : '';
    }
  }

  async function loadDrawer() {
    try {
      const [m, n, r] = await Promise.all([
        fetchJson('/api/memories'), fetchJson('/api/notes'), fetchJson('/api/reminders'),
      ]);
      state.drawer.data.memories = m.memories || [];
      state.drawer.data.notes = n.notes || [];
      state.drawer.data.reminders = r.reminders || [];
      renderDrawer();
    } catch (_) {
      const list = $('#drawer-list');
      if (list) { list.innerHTML = ''; const p = document.createElement('p'); p.className = 'drawer-empty'; p.textContent = "Couldn't reach the local server, boss."; list.appendChild(p); }
    }
  }

  function drawerItem({ body, sub, cls = '', actions = [] }) {
    const item = document.createElement('div');
    item.className = `drawer-item ${cls}`.trim();
    const text = document.createElement('div');
    text.className = 'body';
    text.textContent = body;
    if (sub) {
      const small = document.createElement('span');
      small.className = 'sub';
      small.textContent = sub;
      text.appendChild(small);
    }
    item.appendChild(text);
    for (const act of actions) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `item-btn ${act.cls || ''}`.trim();
      btn.dataset.action = act.action;
      btn.dataset.id = String(act.id);
      btn.title = act.title;
      btn.setAttribute('aria-label', act.title);
      btn.innerHTML = act.icon;
      item.appendChild(btn);
    }
    return item;
  }

  const ICON_CHECK = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 5 5 9-10"/></svg>';
  const ICON_TRASH = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M7 7l1 13h8l1-13"/></svg>';

  function renderDrawer() {
    const list = $('#drawer-list');
    if (!list) return;
    const tab = state.drawer.tab;
    const data = state.drawer.data[tab] || [];
    list.innerHTML = '';
    if (!data.length) {
      const p = document.createElement('p');
      p.className = 'drawer-empty';
      p.textContent = tab === 'memories'
        ? 'Nothing saved yet, boss. Add a fact above, or say “Remember that …”.'
        : tab === 'notes'
          ? 'No notes yet, boss. Add one above, or say “Take a note: …”.'
          : 'No pending reminders, boss. Say “Remind me in 10 minutes to …”.';
      list.appendChild(p);
      return;
    }
    if (tab === 'memories') {
      for (const m of data) {
        list.appendChild(drawerItem({
          body: m.content,
          sub: `FACT #${m.id} · SAVED ${formatWhen(m.created_at).toUpperCase()}`,
          actions: [{ action: 'del-memory', id: m.id, title: 'Forget this', cls: 'danger', icon: ICON_TRASH }],
        }));
      }
    } else if (tab === 'notes') {
      for (const n of data) {
        const actions = [];
        if (!n.done) actions.push({ action: 'done-note', id: n.id, title: 'Mark as done', cls: 'ok', icon: ICON_CHECK });
        actions.push({ action: 'del-note', id: n.id, title: 'Delete note', cls: 'danger', icon: ICON_TRASH });
        list.appendChild(drawerItem({
          body: n.content,
          sub: `NOTE #${n.id} · ${n.done ? 'DONE' : 'OPEN'}`,
          cls: n.done ? 'done' : '',
          actions,
        }));
      }
    } else {
      for (const r of data) {
        list.appendChild(drawerItem({
          body: r.text,
          sub: `DUE ${String(r.due_label || '').toUpperCase()} · REMINDER #${r.id}`,
          actions: [{ action: 'del-reminder', id: r.id, title: 'Cancel reminder', cls: 'danger', icon: ICON_TRASH }],
        }));
      }
    }
  }

  async function onDrawerListClick(event) {
    const btn = event.target.closest('[data-action]');
    if (!btn) return;
    const action = btn.dataset.action;
    const id = btn.dataset.id;
    btn.disabled = true;
    try {
      if (action === 'del-memory') { await fetchJson(`/api/memories/${id}`, { method: 'DELETE' }); toast('Forgotten, boss.', 'ok', 1800); }
      else if (action === 'done-note') { await fetchJson(`/api/notes/${id}/done`, { method: 'POST' }); toast('Note marked done, boss.', 'ok', 1800); }
      else if (action === 'del-note') { await fetchJson(`/api/notes/${id}`, { method: 'DELETE' }); toast('Note deleted, boss.', 'ok', 1800); }
      else if (action === 'del-reminder') { await fetchJson(`/api/reminders/${id}`, { method: 'DELETE' }); toast('Reminder cancelled, boss.', 'ok', 1800); }
    } catch (err) {
      toast(err.message || "That didn't work, boss.", 'error');
    }
    await loadDrawer();
    refreshStatus();
  }

  async function onDrawerAdd(event) {
    event.preventDefault();
    const input = $('#drawer-input');
    const content = (input?.value || '').trim();
    if (!content) return;
    const tab = state.drawer.tab;
    try {
      if (tab === 'memories') await fetchJson('/api/memories', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ content }) });
      else if (tab === 'notes') await fetchJson('/api/notes', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ content }) });
      if (input) input.value = '';
      await loadDrawer();
      refreshStatus();
    } catch (err) {
      toast(err.message || "I couldn't save that, boss.", 'error');
    }
  }

  // ------------------------------------------------------------------ settings dialog
  function populateVoiceSelect() {
    const sel = $('#set-browser-voice');
    if (!sel) return;
    const voices = browserVoices();
    const current = state.settings.browserVoice;
    sel.innerHTML = '';
    const auto = document.createElement('option');
    auto.value = '';
    auto.textContent = 'Auto (prefer Irish, then British English)';
    sel.appendChild(auto);
    for (const v of voices) {
      const opt = document.createElement('option');
      opt.value = v.voiceURI || v.name;
      opt.textContent = `${v.name} — ${v.lang}${v.localService ? '' : ' (network)'}`;
      sel.appendChild(opt);
    }
    if (current && !Array.from(sel.options).some((o) => o.value === current)) {
      const saved = document.createElement('option');
      saved.value = current;
      saved.textContent = `${current} (not available right now)`;
      sel.appendChild(saved);
    }
    sel.value = current;
  }

  function syncSettingsOutputs() {
    $('#out-rate').textContent = Number($('#set-rate').value).toFixed(2);
    $('#out-pitch').textContent = Number($('#set-pitch').value).toFixed(2);
    $('#out-vad').textContent = Number($('#set-vad').value).toFixed(3);
    $('#out-silence').textContent = `${Number($('#set-silence').value).toFixed(1)}s`;
  }

  function fillSettingsForm(values) {
    $('#set-speak').checked = !!values.speak;
    $('#set-wake-default').checked = !!values.wakeDefault;
    $('#set-rate').value = values.rate;
    $('#set-pitch').value = values.pitch;
    $('#set-vad').value = values.vad;
    $('#set-silence').value = values.silence;
    syncSettingsOutputs();
    populateVoiceSelect();
    try { $('#set-browser-voice').value = values.browserVoice || ''; } catch (_) {}
  }

  function openSettings() {
    fillSettingsForm(state.settings);
    const dlg = $('#settings');
    if (dlg && typeof dlg.showModal === 'function') { if (!dlg.open) dlg.showModal(); }
    else if (dlg) dlg.setAttribute('open', '');
  }

  function saveSettingsFromForm() {
    const next = {
      speak: $('#set-speak').checked,
      wakeDefault: $('#set-wake-default').checked,
      browserVoice: $('#set-browser-voice').value || '',
      rate: clamp(Number($('#set-rate').value) || 1, 0.7, 1.4),
      pitch: clamp(Number($('#set-pitch').value) || 1, 0.7, 1.3),
      vad: clamp(Number($('#set-vad').value) || 0.022, 0.006, 0.06),
      silence: clamp(Number($('#set-silence').value) || 0.9, 0.5, 2),
    };
    state.settings = next;
    persistSettings();
    try { localStorage.setItem('friday.wake.touched', '1'); } catch (_) {}
    applyMuted(!next.speak, true);
    populateVoiceSelect();
    const dlg = $('#settings');
    if (dlg && dlg.open) dlg.close();
    toast('Settings saved, boss.', 'ok', 2200);
    if (next.wakeDefault && !state.wake.active && micSupported()) startWake();
  }

  function applyMuted(muted, skipPersist = false) {
    state.muted = !!muted;
    state.settings.speak = !state.muted;
    if (!skipPersist) persistSettings();
    btnMute.setAttribute('aria-pressed', String(state.muted));
    btnMute.title = state.muted ? 'Unmute voice replies' : 'Mute voice replies';
    if (state.muted) bargeIn();
    refreshPhase();
  }

  // ------------------------------------------------------------------ chat actions
  function submitTyped() {
    const text = chatInput.value;
    if (!text.trim()) return;
    chatInput.value = '';
    sendChat(text, 'text');
  }

  async function clearChat() {
    bargeIn();
    if (state.streaming) finalizeStream({ cancelled: true });
    try {
      const res = await fetch('/api/history', { method: 'DELETE' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      clearChatUI(true);
      refreshStatus();
      toast('History cleared, boss.', 'ok', 1800);
    } catch (_) {
      toast("I couldn't clear the history, boss. Is the server still running?", 'error');
    }
  }

  function setDrawerTab(tab) {
    if (!['memories', 'notes', 'reminders'].includes(tab)) return;
    state.drawer.tab = tab;
    syncDrawerTabs();
    renderDrawer();
    if (tab !== 'reminders') { const input = $('#drawer-input'); try { input?.focus({ preventScroll: true }); } catch (_) {} }
  }

  // ------------------------------------------------------------------ wiring
  function wireUI() {
    // chat form
    $('#chat-form').addEventListener('submit', (e) => { e.preventDefault(); submitTyped(); });
    chatInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); submitTyped(); }
    });
    // suggestion chips
    $('#chips')?.addEventListener('click', (e) => {
      const chip = e.target.closest('[data-say]');
      if (chip) sendChat(chip.dataset.say, 'text');
    });
    // dock
    btnMic.addEventListener('click', () => { if (state.ptt.active) stopPTT(); else startPTT(); });
    btnWake.addEventListener('click', () => { if (state.wake.active) stopWake(); else startWake(); });
    btnStop.addEventListener('click', requestStop);
    btnMute.addEventListener('click', () => {
      applyMuted(!state.muted);
      toast(state.muted ? 'Voice replies muted, boss.' : 'Voice replies on, boss.', 'info', 1800);
    });
    // header
    $('#btn-clear').addEventListener('click', clearChat);
    $('#btn-settings').addEventListener('click', openSettings);
    $('#btn-drawer').addEventListener('click', () => openDrawer());
    // drawer
    $('#drawer-close').addEventListener('click', closeDrawer);
    $('#drawer-backdrop').addEventListener('click', closeDrawer);
    $$('#drawer .tab').forEach((btn) => btn.addEventListener('click', () => setDrawerTab(btn.dataset.tab)));
    $('#drawer-add').addEventListener('submit', onDrawerAdd);
    $('#drawer-list').addEventListener('click', onDrawerListClick);
    // settings dialog
    const dlg = $('#settings');
    $('#settings-close').addEventListener('click', () => dlg.close());
    $('#settings-cancel').addEventListener('click', () => dlg.close());
    $('#settings-form').addEventListener('submit', (e) => { e.preventDefault(); saveSettingsFromForm(); });
    $('#settings-reset').addEventListener('click', () => { fillSettingsForm({ ...DEFAULT_SETTINGS }); syncedSafetyNote(); });
    dlg.addEventListener('click', (e) => { if (e.target === dlg) dlg.close(); });
    ['#set-rate', '#set-pitch', '#set-vad', '#set-silence'].forEach((sel) => $(sel).addEventListener('input', syncSettingsOutputs));
    // voices load lazily in Chromium
    try {
      if (window.speechSynthesis) {
        window.speechSynthesis.addEventListener?.('voiceschanged', () => { if (dlg.open) populateVoiceSelect(); });
      }
    } catch (_) {}
    // keyboard
    document.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape') return;
      if (dlg.open) return; // native dialog handles Esc
      if (state.drawer.open) { closeDrawer(); return; }
      if (state.ptt.active) { cancelPTT(); return; }
      requestStop();
    });
    // resume suspended audio contexts on interaction
    document.addEventListener('pointerdown', () => {
      const ctx = state.wake.ctx;
      if (ctx && ctx.state === 'suspended') { try { ctx.resume(); } catch (_) {} }
    }, { passive: true });
    // resize -> re-measure waveform
    window.addEventListener('resize', sizeWave);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshStatus(); });
    window.addEventListener('beforeunload', () => {
      try { wsSend({ type: 'stop' }); } catch (_) {}
      cancelPTT(); stopWake(true); cancelBrowserSpeech(); clearAudioQueue();
    });
  }

  function syncedSafetyNote() {
    // called after Reset defaults fills the form; just make sure the voice select resets too.
    try { $('#set-browser-voice').value = ''; } catch (_) {}
  }

  // ------------------------------------------------------------------ clock
  function tickClock() {
    const el = $('#clock');
    if (el) el.textContent = fmtClock(new Date());
  }

  // ------------------------------------------------------------------ boot
  function start() {
    // sync mute state from stored settings
    state.muted = !state.settings.speak;
    btnMute.setAttribute('aria-pressed', String(state.muted));
    btnMute.title = state.muted ? 'Unmute voice replies' : 'Mute voice replies';

    sizeWave();
    requestAnimationFrame(drawWave);
    wireUI();
    tickClock();
    setInterval(tickClock, 1000);
    setInterval(() => { if (!document.hidden) refreshStatus(); }, 5000);

    refreshPhase();
    setLink(false);
    connectWS();

    const firstStatus = refreshStatus();
    const minBoot = sleep(2100);
    Promise.race([Promise.all([minBoot, firstStatus]), sleep(3400)]).then(() => {
      const boot = $('#boot');
      if (boot) {
        boot.classList.add('done');
        setTimeout(() => boot.remove(), 700);
      }
      if (!state.historyLoaded) { state.historyLoaded = true; fetchHistory(); }
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
