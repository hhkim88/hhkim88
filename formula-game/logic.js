/* 수식 추리 대결 — 게임 규칙 로직 (브라우저/Node 공용) */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.FormulaLogic = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  const LEN = 9;
  const DIGITS = ['0', '1', '2', '3', '4', '5', '6', '7', '8', '9'];
  const OPS = ['+', '-', '×', '÷', '^', '='];
  const SYMBOLS = DIGITS.concat(OPS);
  const MAX_EXP = 1000n;

  const isDigit = (c) => c >= '0' && c <= '9';

  // ---------- 유리수(BigInt 분수) ----------
  const absB = (x) => (x < 0n ? -x : x);
  function gcd(a, b) { a = absB(a); b = absB(b); while (b) { [a, b] = [b, a % b]; } return a; }
  function frac(n, d = 1n) {
    if (d === 0n) throw new Error('0으로 나눌 수 없습니다');
    if (d < 0n) { n = -n; d = -d; }
    const g = gcd(n, d) || 1n;
    return { n: n / g, d: d / g };
  }
  const add = (a, b) => frac(a.n * b.d + b.n * a.d, a.d * b.d);
  const sub = (a, b) => frac(a.n * b.d - b.n * a.d, a.d * b.d);
  const mul = (a, b) => frac(a.n * b.n, a.d * b.d);
  const div = (a, b) => { if (b.n === 0n) throw new Error('0으로 나눌 수 없습니다'); return frac(a.n * b.d, a.d * b.n); };

  // ---------- 토큰화 + 구문 검사 ----------
  // 한 변(side)은 "숫자 (연산자 숫자)*" 형태여야 함. 단항 마이너스 불가.
  function tokenizeSide(s) {
    if (s.length === 0) throw new Error('= 양쪽에 식이 있어야 합니다');
    const tokens = [];
    let i = 0;
    while (i < s.length) {
      if (isDigit(s[i])) {
        let j = i;
        while (j < s.length && isDigit(s[j])) j++;
        const num = s.slice(i, j);
        if (num.length > 1 && num[0] === '0') throw new Error(`'${num}'처럼 0으로 시작하는 수는 쓸 수 없습니다`);
        tokens.push({ type: 'num', value: BigInt(num) });
        i = j;
      } else {
        const op = s[i];
        if (tokens.length === 0 || tokens[tokens.length - 1].type !== 'num') {
          throw new Error(op === '^' ? '^ 앞에는 숫자가 와야 합니다' : `'${op}' 앞에 숫자가 필요합니다 (연산자 연속/맨 앞 불가)`);
        }
        if (i + 1 >= s.length || !isDigit(s[i + 1])) {
          throw new Error(op === '^' ? '^ 뒤에는 반드시 숫자가 와야 합니다' : `'${op}' 뒤에 숫자가 필요합니다`);
        }
        tokens.push({ type: 'op', value: op });
        i++;
      }
    }
    return tokens;
  }

  // ---------- 평가 (우선순위: ^ > ×÷ > +-, ^는 우결합) ----------
  function evaluateTokens(tokens) {
    let pos = 0;
    const peek = () => tokens[pos];
    function power() {
      const base = tokens[pos++].value; // 항상 숫자 (구문 검사 완료)
      if (peek() && peek().value === '^') {
        pos++;
        const exp = power(); // 우결합, 결과는 항상 0 이상 정수
        if (exp.d !== 1n) throw new Error('지수는 정수여야 합니다');
        if (base === 0n && exp.n === 0n) throw new Error('0^0은 정의되지 않습니다');
        if (exp.n > MAX_EXP && base > 1n) throw new Error('수가 너무 큽니다');
        return frac(base ** exp.n);
      }
      return frac(base);
    }
    function term() {
      let v = power();
      while (peek() && (peek().value === '×' || peek().value === '÷')) {
        const op = tokens[pos++].value;
        const r = power();
        v = op === '×' ? mul(v, r) : div(v, r);
      }
      return v;
    }
    function expr() {
      let v = term();
      while (peek() && (peek().value === '+' || peek().value === '-')) {
        const op = tokens[pos++].value;
        const r = term();
        v = op === '+' ? add(v, r) : sub(v, r);
      }
      return v;
    }
    return expr();
  }

  function evaluate(side) { return evaluateTokens(tokenizeSide(side)); }

  /** 문제 수식 검증. cells: 길이 9 배열 또는 문자열. */
  function validateEquation(cells) {
    const arr = Array.isArray(cells) ? cells : Array.from(cells);
    if (arr.length !== LEN || arr.some((c) => !c)) return { ok: false, error: `${LEN}칸을 모두 채워야 합니다` };
    if (arr.some((c) => !SYMBOLS.includes(c))) return { ok: false, error: '허용되지 않은 문자가 있습니다' };
    const s = arr.join('');
    const parts = s.split('=');
    if (parts.length === 1) return { ok: false, error: '= 가 하나 있어야 합니다' };
    if (parts.length > 2) return { ok: false, error: '= 는 하나만 쓸 수 있습니다' };
    try {
      const l = evaluate(parts[0]);
      const r = evaluate(parts[1]);
      if (l.n * r.d !== r.n * l.d) return { ok: false, error: `좌변(${fmt(l)})과 우변(${fmt(r)})이 같지 않습니다` };
      return { ok: true };
    } catch (e) {
      return { ok: false, error: e.message };
    }
  }

  function fmt(f) { return f.d === 1n ? f.n.toString() : `${f.n}/${f.d}`; }

  /** 추측 검증: 9칸 모두 허용 문자이면 OK (수식이 말이 안 돼도 됨) */
  function validateGuess(cells) {
    const arr = Array.isArray(cells) ? cells : Array.from(cells);
    if (arr.length !== LEN || arr.some((c) => !c)) return { ok: false, error: `${LEN}칸을 모두 채워야 합니다` };
    if (arr.some((c) => !SYMBOLS.includes(c))) return { ok: false, error: '허용되지 않은 문자가 있습니다' };
    return { ok: true };
  }

  /**
   * 채점: green(자리 일치) / yellow(포함, 자리 불일치) / red(미포함 또는 개수 초과).
   * 정답에 같은 문자가 k개면, 추측에서 그 문자는 최대 k개까지만 green/yellow가 되고
   * 초과분은 red (예: 정답에 1이 2개인데 1을 3개 넣으면 하나는 빨강).
   */
  function score(secret, guess) {
    const s = Array.isArray(secret) ? secret : Array.from(secret);
    const g = Array.isArray(guess) ? guess : Array.from(guess);
    const res = new Array(LEN).fill('red');
    const remain = {};
    for (let i = 0; i < LEN; i++) {
      if (g[i] === s[i]) res[i] = 'green';
      else remain[s[i]] = (remain[s[i]] || 0) + 1;
    }
    for (let i = 0; i < LEN; i++) {
      if (res[i] !== 'green' && remain[g[i]] > 0) {
        res[i] = 'yellow';
        remain[g[i]]--;
      }
    }
    return res;
  }

  const isSolved = (colors) => colors.length === LEN && colors.every((c) => c === 'green');

  return { LEN, DIGITS, OPS, SYMBOLS, validateEquation, validateGuess, score, isSolved, evaluate };
});
