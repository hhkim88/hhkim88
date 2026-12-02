const test = require('node:test');
const assert = require('node:assert');
const L = require('../logic.js');

const ok = (s) => assert.ok(L.validateEquation(s).ok, `${s}: ${L.validateEquation(s).error}`);
const bad = (s) => assert.ok(!L.validateEquation(s).ok, `${s} should be invalid`);

test('대표 케이스', () => {
  ok('12×3+4=40');   // 9자리
  ok('2^3+1=3×3');   // 지수
  ok('2^3^2=512');   // 우결합 2^(3^2)=512
  ok('8÷4+1=1+2');   // 나눗셈
  ok('7÷2=35÷10');    // 유리수 비교 (3.5)
  ok('2^10=1024'); // 여러 자리 지수

  ok('3×3=9×1+0');
  ok('0+9=3×1+6');
});

test('잘못된 수식', () => {
  bad('09+1=10+0');    // 선행 0
  bad('2^+3=1111');    // ^ 뒤 숫자 아님
  bad('12+34=45');     // 8자리
  bad('12+34=470');    // 불일치
  bad('1+1=2=1+1');    // = 두 개
  bad('123456789');    // = 없음
  bad('=12345678');    // 좌변 없음
  bad('-1+2=1+00');    // 단항 마이너스/선행0
  bad('1÷0=1÷0+0');    // 0 나누기
  bad('0^0=1+0+0');    // 0^0
  bad('9^9^9=999');    // 너무 큼
  bad('1++2=3+00');
});

test('9자리가 아닌 경우는 8자리 수식도 거부', () => {
  for (const s of ['100-1=99', '10-2×3=4']) bad(s);
});

test('채점: 기본', () => {
  assert.deepStrictEqual(L.score('12×3+4=40', '12×3+4=40'), Array(9).fill('green'));
  assert.ok(L.isSolved(L.score('12×3+4=40', '12×3+4=40')));
  // 정답 12×3+4=40, 추측 21×3+4=40 → 1,2 노랑
  assert.deepStrictEqual(L.score('12×3+4=40', '21×3+4=40'),
    ['yellow', 'yellow', 'green', 'green', 'green', 'green', 'green', 'green', 'green']);
});

test('채점: 중복 문자 — 정답에 2개, 추측에 3개면 하나는 빨강', () => {
  // 정답 '11+22=33+' 같은 형태 대신 단순 문자열로 규칙만 검증
  const secret = '1+1=2+0+0'; // '1' 2개
  const guess = '111111111';  // '1' 9개
  const r = L.score(secret, guess);
  assert.strictEqual(r.filter((c) => c !== 'red').length, 2);
  assert.strictEqual(r[0], 'green');
  assert.strictEqual(r[2], 'green');

  const r2 = L.score('1+1=2+0+0', '0111+++++');
  // 0: 정답에 0 2개(위치 6,8) → 노랑; 1,1,1: 정답 '1' 2개(0,2) → idx2 초록, idx1 노랑, idx3 빨강
  assert.deepStrictEqual(r2.slice(0, 4), ['yellow', 'yellow', 'green', 'red']);
  // '+' 5개 추측, 정답 '+' 3개(1,5,7) → idx5,7 초록, idx4 노랑, 나머지 빨강
  assert.deepStrictEqual(r2.slice(4), ['yellow', 'green', 'red', 'green', 'red']);
});
