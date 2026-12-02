#!/usr/bin/env node
/**
 * 「오늘의 영어」 홈 카드 회귀 테스트.
 *
 * 홈에 추가한 회화·독해·말하기·콜로케이션·단어 가족 카드가
 *   (1) 데이터와 연결되어 있고,
 *   (2) 데이터 모양이 비어 있지 않으며,
 *   (3) 복수 지문 독해에서 정답 근거가 화면에 남아 있는지 확인합니다.
 *
 * 실행: node tools/test-daily-cards.mjs
 * 외부 의존성 없음(Node 내장 모듈만 사용).
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (p) => fs.readFileSync(path.join(ROOT, p), "utf8");

let checks = 0;
let failures = 0;
function assert(cond, name, detail = "") {
  checks++;
  if (cond) console.log(`  ✓ ${name}`);
  else {
    failures++;
    console.log(`  ✗ ${name}${detail ? ` — ${detail}` : ""}`);
  }
}

console.log("🧩 오늘의 영어 카드 테스트");

/* ------------------------------------------------------------------ */
/* 1. 데이터 로드와 모양                                               */
/* ------------------------------------------------------------------ */

const ctx = { window: {} };
vm.createContext(ctx);
for (const file of ["data/app-data.js", "data/extra.js"]) {
  vm.runInContext(read(file), ctx, { filename: file });
}
const extra = ctx.window.TOEIC_EXTRA || {};
const data = {
  situations: extra.situations || [],
  part7: extra.part7 || [],
  speaking: ctx.SPEAKING_PROMPTS || [],
  collocations: ctx.COLLOCATIONS || [],
  wordFamilies: ctx.WORD_FAMILIES || [],
  readingMini: ctx.READING_MINI || [],
};

console.log("\n[1] 데이터 배열");
assert(data.situations.length >= 5, "회화 상황 5개 이상", `${data.situations.length}개`);
assert(data.part7.length >= 3, "Part 7 지문 3개 이상", `${data.part7.length}개`);
assert(data.speaking.length >= 5, "말하기 프롬프트 5개 이상", `${data.speaking.length}개`);
assert(data.collocations.length >= 20, "콜로케이션 20개 이상", `${data.collocations.length}개`);
assert(data.wordFamilies.length >= 12, "단어 가족 12개 이상", `${data.wordFamilies.length}개`);
assert(data.readingMini.length >= 5, "미니 지문 5개 이상", `${data.readingMini.length}개`);

console.log("\n[2] 문항 모양");
{
  let bad = 0;
  for (const s of data.situations) {
    if (!s || !s.title || !Array.isArray(s.lines) || s.lines.length < 3) bad++;
    if (!Array.isArray(s.quiz) || !s.quiz.length) bad++;
    for (const q of s.quiz || []) {
      if (!q || !q.q || !q.a || !Array.isArray(q.opts) || !q.opts.includes(q.a)) bad++;
    }
    for (const line of s.lines || []) {
      if (!Array.isArray(line) || line.length < 3 || !line[2]) bad++;
    }
  }
  assert(bad === 0, "회화 상황·대화·퀴즈 정답 일치", `${bad}건`);

  bad = 0;
  for (const p of data.part7) {
    if (!p || !p.title || !Array.isArray(p.passages) || p.passages.length < 2) bad++;
    if (!Array.isArray(p.qs) || !p.qs.length) bad++;
    for (const q of p.qs || []) {
      if (!q || !q.q || !q.a || !Array.isArray(q.opts) || !q.opts.includes(q.a)) bad++;
    }
    for (const passage of p.passages || []) {
      if (!passage || !passage.text) bad++;
    }
  }
  assert(bad === 0, "Part 7 복수 지문·문항 정답 일치", `${bad}건`);

  bad = 0;
  for (const r of data.readingMini) {
    if (!r || !r.title || !r.text || !r.q || !r.a) bad++;
    if (!Array.isArray(r.opts) || !r.opts.includes(r.a)) bad++;
  }
  assert(bad === 0, "미니 지문·문항 정답 일치", `${bad}건`);

  bad = 0;
  for (const p of data.speaking) {
    if (!Array.isArray(p) || p.length < 2 || !p[0] || !p[1]) bad++;
  }
  assert(bad === 0, "말하기 프롬프트·키워드", `${bad}건`);

  bad = 0;
  for (const c of data.collocations) {
    if (!c || !c.phrase || !c.ko || !c.ex || !c.exKo) bad++;
  }
  assert(bad === 0, "콜로케이션 필수 필드", `${bad}건`);

  bad = 0;
  for (const f of data.wordFamilies) {
    if (!f || !f.root || !Array.isArray(f.forms) || f.forms.length < 3 || !f.ex) bad++;
  }
  assert(bad === 0, "단어 가족 필수 필드", `${bad}건`);
}

/* ------------------------------------------------------------------ */
/* 3. 마크업·스크립트·스타일 연결                                      */
/* ------------------------------------------------------------------ */

console.log("\n[3] 홈 카드 연결");
const index = read("index.html");
const app = read("assets/app.js");
const css = read("assets/app.css");
for (const [id, label] of [
  ["dailyConvCard", "오늘의 회화"],
  ["dailyReadingCard", "1분 독해"],
  ["dailySpeakCard", "10초 말하기"],
  ["dailyColloCard", "오늘의 콜로케이션"],
  ["wordFamilyCard", "단어 가족"],
]) {
  assert(index.includes(`id="${id}"`), `${label} 카드 마크업`);
  assert(index.includes(`aria-label="${label}"`), `${label} 섹션 이름`);
  assert(app.includes(`getElementById("${id}")`), `${label} 렌더 함수 연결`);
}
assert(app.includes("renderDailyConversation();") && app.includes("renderDailySpeak();") &&
  app.includes("renderDailyCollocation();") && app.includes("renderWordFamily();"),
  "renderHome 에서 카드 렌더 함수 호출");
assert(css.includes(".daily-card") && css.includes(".daily-tag") && css.includes(".wf-chip"),
  "카드 스타일 클래스");

/* ------------------------------------------------------------------ */
/* 4. 복수 지문 근거 선택                                              */
/* ------------------------------------------------------------------ */

console.log("\n[4] 독해 근거 지문 선택");
const start = app.indexOf("  function dailyReadingText(");
const end = app.indexOf("  function renderDailyReading(", start);
assert(start >= 0 && end > start, "dailyReadingText 함수 위치");
let dailyReadingText = () => "";
if (start >= 0 && end > start) {
  dailyReadingText = new Function(`${app.slice(start, end)}\nreturn dailyReadingText;`)();
}
const passages = [
  { label: "지문 1 · 이메일", text: "Thank you for your order. " + "It is in stock. ".repeat(30) },
  { label: "지문 2 · 배송 표", text: "Standard: $5 | Express: $15 | Overnight: $28." },
];
const excerpt = dailyReadingText(passages, {
  q: "밤샘 배송비는?", a: "$28", why: "Overnight: $28이며 무료 배송은 $100 초과 주문에만 적용됩니다.",
});
assert(excerpt.includes("$28") && excerpt.includes("Overnight"),
  "복수 지문에서 정답 근거가 있는 지문을 고릅니다", excerpt.slice(0, 80));
assert(excerpt.length <= 245, "카드에 보여 줄 지문 길이 상한", `${excerpt.length}자`);
assert(dailyReadingText([], { a: "x" }) === "", "지문이 없으면 빈 문자열");
{
  const koPassages = [
    { label: "지문 1 · 채용 공고", text: "Requirements: three years of experience. " + "Other duties. ".repeat(30) },
    { label: "지문 2 · 지원자 이메일", text: "My forklift license expired last month. I have applied for renewal." },
  ];
  const koExcerpt = dailyReadingText(koPassages, {
    q: "지원자가 부족한 요건은?", a: "유효한 지게차 면허", why: "면허가 만료되어 갱신 신청 중입니다.",
  });
  assert(koExcerpt.includes("expired") && koExcerpt.includes("지원자 이메일") === false,
    "한국어 해설만 있어도 발문과 지문 라벨로 근거를 고릅니다", koExcerpt.slice(0, 80));
}
assert(app.includes('daily-tag">단어 가족 · '), "단어 가족 라벨이 뜻과 일치");

console.log(`\n${failures ? "❌" : "✅"} 오늘의 영어 카드 테스트 ${failures ? `실패 ${failures}건` : `통과 (${checks}건)`}`);
process.exit(failures ? 1 : 0);
