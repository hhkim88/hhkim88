/* 수식 추리 대결 — UI + 2인 P2P 동기화 */
(function () {
  'use strict';
  const L = window.FormulaLogic;
  const $ = (id) => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const LOCAL = params.get('local') === '1'; // 같은 브라우저 두 탭으로 테스트할 때
  const PEER_PREFIX = 'formula-duel-v1-';

  // ---------------- 상태 ----------------
  const S = {
    phase: 'home', // home | lobby | setup | play | over
    role: null, code: null,
    myName: '', oppName: '상대',
    connected: false,
    cells: Array(L.LEN).fill(''), cursor: 0,
    secret: null, oppReady: false,
    round: 1, my: {}, opp: {}, // round -> { guess, colors }
    result: null, oppSecret: null,
    rematchMe: false, rematchOpp: false,
  };

  // ---------------- 통신 ----------------
  let transport = null;

  function makeLocalTransport(code, role, h) {
    const ch = new BroadcastChannel('formula-duel-' + code);
    ch.onmessage = (e) => {
      const m = e.data;
      if (m.__sys === 'knock' && role === 'host') { ch.postMessage({ __sys: 'welcome' }); h.open(); return; }
      if (m.__sys === 'welcome' && role === 'guest') { h.open(); return; }
      if (m.__sys === 'bye') { h.close(); return; }
      if (!m.__sys) h.data(m);
    };
    if (role === 'guest') ch.postMessage({ __sys: 'knock' });
    window.addEventListener('beforeunload', () => ch.postMessage({ __sys: 'bye' }));
    return { send: (m) => ch.postMessage(m), destroy: () => ch.close() };
  }

  function makePeerTransport(code, role, h) {
    if (typeof Peer === 'undefined') { h.error('PeerJS를 불러오지 못했습니다. 인터넷 연결을 확인하세요.'); return null; }
    let conn = null;
    const peer = role === 'host' ? new Peer(PEER_PREFIX + code) : new Peer();
    const bind = (c) => {
      conn = c;
      c.on('open', h.open);
      c.on('data', h.data);
      c.on('close', h.close);
      c.on('error', () => h.close());
    };
    peer.on('open', () => {
      if (role === 'guest') bind(peer.connect(PEER_PREFIX + code, { reliable: true }));
      else h.listening();
    });
    peer.on('connection', (c) => {
      if (conn) { c.on('open', () => c.close()); return; } // 이미 2명
      bind(c);
    });
    peer.on('error', (err) => {
      if (err.type === 'unavailable-id') h.error('UNAVAILABLE_ID');
      else if (err.type === 'peer-unavailable') h.error('방을 찾을 수 없습니다. 코드를 확인하세요.');
      else if (!S.connected) h.error('연결 오류: ' + err.type);
    });
    peer.on('disconnected', () => { if (!peer.destroyed) peer.reconnect(); });
    return { send: (m) => conn && conn.open && conn.send(m), destroy: () => peer.destroy() };
  }

  function connect(role, code) {
    S.role = role; S.code = code;
    const h = {
      listening: () => render(),
      open: onOpen,
      data: onMessage,
      close: onClose,
      error: (msg) => {
        if (msg === 'UNAVAILABLE_ID') { transport && transport.destroy(); connect('host', randomCode()); render(); return; }
        toast(msg);
        if (!S.connected) goHome();
      },
    };
    transport = LOCAL ? makeLocalTransport(code, role, h) : makePeerTransport(code, role, h);
  }

  function send(m) { transport && transport.send(m); }

  function onOpen() {
    S.connected = true;
    send({ t: 'hello', name: S.myName });
    render();
  }

  function onClose() {
    if (!S.connected) return;
    S.connected = false;
    toast('상대와 연결이 끊겼습니다');
    render();
  }

  function onMessage(m) {
    switch (m.t) {
      case 'hello':
        S.oppName = (m.name || '상대').slice(0, 10);
        if (S.phase === 'home' || S.phase === 'lobby') { S.phase = 'setup'; resetInput(); }
        break;
      case 'ready':
        S.oppReady = true;
        if (S.phase === 'setup' && S.secret) startPlay();
        break;
      case 'guess': {
        if (!S.secret || S.opp[m.r]) break;
        const colors = L.score(S.secret, m.g);
        S.opp[m.r] = { guess: m.g, colors };
        send({ t: 'fb', r: m.r, c: colors });
        tryResolve();
        break;
      }
      case 'fb':
        if (S.my[m.r]) { S.my[m.r].colors = m.c; tryResolve(); }
        break;
      case 'reveal':
        S.oppSecret = m.secret;
        break;
      case 'rematch':
        S.rematchOpp = true;
        if (S.rematchMe) resetGame();
        break;
    }
    render();
  }

  // ---------------- 게임 진행 ----------------
  function randomCode() { return String(Math.floor(100000 + Math.random() * 900000)); }

  function resetInput() { S.cells = Array(L.LEN).fill(''); S.cursor = 0; }

  function resetGame() {
    Object.assign(S, {
      phase: 'setup', secret: null, oppReady: false, round: 1, my: {}, opp: {},
      result: null, oppSecret: null, rematchMe: false, rematchOpp: false,
    });
    resetInput();
  }

  function startPlay() { S.phase = 'play'; S.round = 1; resetInput(); }

  function submitSecret() {
    const v = L.validateEquation(S.cells);
    if (!v.ok) { toast(v.error); return; }
    S.secret = S.cells.slice();
    send({ t: 'ready' });
    if (S.oppReady) startPlay();
    render();
  }

  function submitGuess() {
    if (S.phase !== 'play' || S.my[S.round] || !S.connected) return;
    const v = L.validateGuess(S.cells);
    if (!v.ok) { toast(v.error); return; }
    const g = S.cells.slice();
    S.my[S.round] = { guess: g, colors: null };
    send({ t: 'guess', r: S.round, g });
    resetInput();
    render();
  }

  // 한 라운드는 (내 추측의 채점 결과) + (상대 추측) 둘 다 있을 때 종료
  function tryResolve() {
    const r = S.round;
    const mine = S.my[r], theirs = S.opp[r];
    if (!mine || !mine.colors || !theirs) return;
    const meWin = L.isSolved(mine.colors);
    const oppWin = L.isSolved(theirs.colors);
    if (meWin || oppWin) {
      S.phase = 'over';
      S.result = { outcome: meWin && oppWin ? 'draw' : meWin ? 'win' : 'lose', round: r };
      send({ t: 'reveal', secret: S.secret });
    } else {
      S.round = r + 1;
    }
  }

  function goHome() {
    transport && transport.destroy();
    transport = null;
    S.phase = 'home'; S.connected = false;
    render();
  }

  // ---------------- 입력 ----------------
  function pressKey(k) {
    if (k === '⌫') {
      if (S.cells[S.cursor]) S.cells[S.cursor] = '';
      else if (S.cursor > 0) { S.cursor--; S.cells[S.cursor] = ''; }
    } else if (k === '◀') {
      S.cursor = Math.max(0, S.cursor - 1);
    } else if (k === '▶') {
      S.cursor = Math.min(L.LEN - 1, S.cursor + 1);
    } else if (k === 'submit') {
      if (S.phase === 'setup') submitSecret(); else submitGuess();
      return;
    } else {
      S.cells[S.cursor] = k;
      if (S.cursor < L.LEN - 1) S.cursor++;
    }
    render();
  }

  function keyStatus() {
    const rank = { red: 1, yellow: 2, green: 3 };
    const best = {};
    Object.values(S.my).forEach(({ guess, colors }) => {
      if (!colors) return;
      guess.forEach((ch, i) => { if (!best[ch] || rank[colors[i]] > rank[best[ch]]) best[ch] = colors[i]; });
    });
    return best;
  }

  // ---------------- 렌더링 ----------------
  const KEYS = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '0', '+', '-', '×', '÷', '^', '=', '◀', '▶'];

  function buildKeypad() {
    const kp = $('keypad');
    KEYS.forEach((k) => {
      const b = document.createElement('button');
      b.textContent = k; b.dataset.k = k;
      kp.appendChild(b);
    });
    const back = document.createElement('button');
    back.textContent = '⌫ 지우기'; back.dataset.k = '⌫'; back.className = 'wide';
    const sub = document.createElement('button');
    sub.textContent = '제출'; sub.dataset.k = 'submit'; sub.className = 'wide primary'; sub.id = 'btn-submit';
    kp.append(back, sub);
    kp.addEventListener('click', (e) => { const b = e.target.closest('button'); if (b && !b.disabled) pressKey(b.dataset.k); });
  }

  function cell(ch, cls) {
    const d = document.createElement('div');
    d.className = 'cell' + (cls ? ' ' + cls : '');
    d.textContent = ch || '';
    return d;
  }

  function boardRows(el, data, showUpTo) {
    el.innerHTML = '';
    for (let r = 1; r <= showUpTo; r++) {
      const item = data[r];
      if (!item) continue;
      const row = document.createElement('div');
      row.className = 'row';
      const rn = document.createElement('div'); rn.className = 'rn'; rn.textContent = r;
      row.appendChild(rn);
      item.guess.forEach((ch, i) => row.appendChild(cell(ch, item.colors ? item.colors[i] : 'pending')));
      el.appendChild(row);
    }
  }

  function render() {
    const inGame = ['setup', 'play', 'over'].includes(S.phase);
    $('screen-home').classList.toggle('hidden', S.phase !== 'home');
    $('screen-lobby').classList.toggle('hidden', S.phase !== 'lobby');
    $('screen-game').classList.toggle('hidden', !inGame);

    const conn = $('conn');
    conn.className = 'conn ' + (S.phase === 'home' ? '' : S.connected ? 'on' : 'off');
    conn.textContent = S.phase === 'home' ? '' : S.connected ? `${S.oppName} 연결됨` : '연결 안 됨';

    if (S.phase === 'lobby') {
      $('room-code').textContent = S.code || '…';
    }
    if (!inGame) return;

    // 상태 문구
    let status = '';
    if (!S.connected && S.phase !== 'over') status = '⚠️ 연결이 끊겼습니다. 새로고침 후 다시 시작하세요.';
    else if (S.phase === 'setup') {
      status = S.secret
        ? `비밀 수식 제출 완료 — ${S.oppName}의 제출을 기다리는 중…`
        : `상대가 맞힐 <b>9자리 비밀 수식</b>을 만드세요` + (S.oppReady ? ` · ${S.oppName} 제출 완료` : '');
    } else if (S.phase === 'play') {
      const r = S.round;
      status = !S.my[r]
        ? `<b>라운드 ${r}</b> — ${S.oppName}의 수식을 추측하세요` + (S.opp[r] ? ` · ${S.oppName} 제출 완료` : '')
        : `<b>라운드 ${r}</b> — ${S.oppName}의 제출을 기다리는 중…`;
    } else if (S.phase === 'over') {
      status = `게임 종료 (라운드 ${S.result.round})`;
    }
    $('status').innerHTML = status;

    // 보드
    const showBoards = S.phase !== 'setup';
    $('boards').classList.toggle('hidden', !showBoards);
    if (showBoards) {
      $('opp-name').textContent = S.oppName;
      $('my-secret-mini').textContent = (S.secret || []).join('');
      boardRows($('my-board'), S.my, S.round);
      boardRows($('opp-board'), S.opp, S.round);
    }

    // 입력부
    const canInput = S.connected && ((S.phase === 'setup' && !S.secret) || (S.phase === 'play' && !S.my[S.round]));
    $('composer').classList.toggle('hidden', S.phase === 'over' || !canInput);
    if (canInput) {
      const row = $('input-row');
      row.innerHTML = '';
      S.cells.forEach((ch, i) => {
        const c = cell(ch, i === S.cursor ? 'cursor' : '');
        c.addEventListener('click', () => { S.cursor = i; render(); });
        row.appendChild(c);
      });
      const hint = $('hint');
      if (S.phase === 'setup') {
        const filled = S.cells.every(Boolean);
        const v = L.validateEquation(S.cells);
        hint.className = 'hint ' + (filled ? (v.ok ? 'ok' : 'err') : '');
        hint.textContent = filled ? (v.ok ? '✓ 올바른 수식입니다' : v.error) : '예) 12×3+4=40, 2^3+1=3×3';
      } else {
        hint.className = 'hint';
        hint.textContent = '추측은 말이 안 되는 수식이어도 괜찮아요';
      }
      const ks = S.phase === 'play' ? keyStatus() : {};
      $('keypad').querySelectorAll('button').forEach((b) => {
        const k = b.dataset.k;
        b.classList.remove('green', 'yellow', 'red');
        if (ks[k]) b.classList.add(ks[k]);
      });
      $('btn-submit').textContent = S.phase === 'setup' ? '비밀 수식 제출' : `라운드 ${S.round} 제출`;
    }

    // 결과
    $('result').classList.toggle('hidden', S.phase !== 'over');
    if (S.phase === 'over') {
      const t = { win: '🎉 승리!', lose: '😢 패배', draw: '🤝 무승부' }[S.result.outcome];
      $('result-title').textContent = t;
      const opp = S.oppSecret ? S.oppSecret.join('') : '…';
      $('result-detail').innerHTML =
        `<div class="muted">${S.oppName}의 수식</div><div class="secret-line">${opp}</div>` +
        `<div class="muted">내 수식</div><div class="secret-line">${S.secret.join('')}</div>`;
      const btn = $('btn-rematch');
      btn.disabled = !S.connected || S.rematchMe;
      btn.textContent = S.rematchMe ? `${S.oppName}의 수락 대기 중…` : S.rematchOpp ? `${S.oppName}님이 재대결 신청! 수락` : '다시 하기';
    }
  }

  let toastTimer = null;
  function toast(msg) {
    const t = $('toast');
    t.textContent = msg;
    t.classList.remove('hidden');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.add('hidden'), 2500);
  }

  // ---------------- 이벤트 ----------------
  function readName() {
    S.myName = ($('name').value.trim() || '플레이어').slice(0, 10);
    localStorage.setItem('formula-duel-name', S.myName);
  }

  $('btn-create').addEventListener('click', () => {
    readName();
    S.phase = 'lobby';
    connect('host', randomCode());
    render();
  });

  $('btn-join').addEventListener('click', () => {
    const code = $('join-code').value.trim();
    if (!/^\d{6}$/.test(code)) { toast('6자리 방 코드를 입력하세요'); return; }
    readName();
    connect('guest', code);
    toast('접속 중…');
  });

  $('btn-share').addEventListener('click', async () => {
    const url = `${location.origin}${location.pathname}?room=${S.code}${LOCAL ? '&local=1' : ''}`;
    const text = `수식 추리 대결 하자! 방 코드: ${S.code}`;
    try {
      if (navigator.share) await navigator.share({ title: '수식 추리 대결', text, url });
      else { await navigator.clipboard.writeText(`${text}\n${url}`); toast('링크를 복사했습니다'); }
    } catch (_) { /* 공유 취소 */ }
  });

  $('btn-cancel').addEventListener('click', goHome);

  $('btn-rematch').addEventListener('click', () => {
    S.rematchMe = true;
    send({ t: 'rematch' });
    if (S.rematchOpp) resetGame();
    render();
  });

  // 실제 키보드 입력도 지원 (PC 테스트용)
  document.addEventListener('keydown', (e) => {
    if (document.activeElement && document.activeElement.tagName === 'INPUT') return;
    if (!['setup', 'play'].includes(S.phase)) return;
    const map = { '*': '×', x: '×', '/': '÷', Backspace: '⌫', ArrowLeft: '◀', ArrowRight: '▶', Enter: 'submit' };
    const k = map[e.key] || e.key;
    if (L.SYMBOLS.includes(k) || ['⌫', '◀', '▶', 'submit'].includes(k)) { e.preventDefault(); pressKey(k); }
  });

  // 초기화
  $('name').value = localStorage.getItem('formula-duel-name') || '';
  if (params.get('room')) $('join-code').value = params.get('room');
  buildKeypad();
  render();
})();
