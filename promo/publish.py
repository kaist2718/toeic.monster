#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
toeic.monster 홍보 자동 배포 — YouTube Shorts / Instagram Reels / TikTok 원클릭 게시

사용법:
  python publish.py --video assets/shorts/unit01.mp4 --unit 1
  python publish.py --video assets/shorts/my.mp4 --title "제목" --desc "설명"
  python publish.py --video assets/shorts/my.mp4 --platforms yt,ig --youtube-privacy unlisted
  python publish.py --video assets/shorts/idioms_x.mp4 --idioms   # 숙어 영상용 제목·설명
  python publish.py --video assets/shorts/quiz_x.mp4 --paraphrase # 동의어 치환 퀴즈 영상용 제목·설명
  python publish.py --video assets/shorts/x.mp4 --platforms yt --publish-at "2026-10-26 19:00"
                                                    # YouTube 예약 게시 — 지금 업로드, 그 시각 공개
  python publish.py --batch 3 --platforms yt --publish-at "2026-10-26 19:00" --plan-days 1
                                                    # 여러 영상 예약 — 지금 업로드, 간격두고 공개
  python publish.py --auto-plan 5 --plan-start "2026-11-01 19:00" --plan-mode native
                                                    # N일치 생성 + YouTube 예약 게시 (PC 불필요)
  python publish.py --schedules                     # 로컬 예약 + YouTube 예약 게시 현황
  python publish.py --verify-schedules              # YouTube 예약이 실제로 공개됐는지 확인
  python publish.py --youtube-login-full            # 읽기·삭제 권한으로 따로 로그인(확인·취소용)
  python publish.py --cancel-native 예약ID          # YouTube 예약 취소 — 예약된 영상 삭제
  python publish.py --dry-run                       # 업로드 없이 계획만 출력
  python publish.py --list-posted                    # 사용한 단어·게시한 영상 기록 보기
  python publish.py --list-remaining                 # 종류별 남은 콘텐츠 수량 보기
  python publish.py --quota                          # YouTube 업로드 가능 시간·쿼터 잔량 보기
  python publish.py --reset-posted 1                 # UNIT 1 중복 방지 기록 초기화

자동 제목/설명 (우선순위):
  ① 영상 옆 메타(*.json, make_shorts.py 가 기록) — 영상에 실제로 들어간 항목이라 내용과 일치합니다.
     단어 영상: "money | TOEIC 필수 어휘 UNIT 5 | toeic.monster"
     숙어 영상: "come across 외 숙어 1개 | TOEIC 빈출 숙어 | toeic.monster"
  ② 메타가 없으면 --unit N(data/unitNN.js) · --idioms(data/idioms.js) ·
     --frequency(data/extra.js frequency) · --paraphrase(data/extra.js paraphrase)에서
     남은 항목 중 하나를 골라 생성합니다.

중복 방지: 사용한 단어와 게시한 영상(내용 해시)을 promo/posted.json 에 기록해 다음
게시에서 같은 단어·같은 숏폼을 자동으로 건너뜁니다. 다시 게시하려면 --allow-repeat,
기록을 비우려면 --reset-posted(all, UNIT 번호, idioms, frequency, paraphrase, 새 포맷 종류 이름)를 사용하세요.

남은 콘텐츠: 생성·게시가 끝날 때마다 종류별 사용·남은 수량을 표시합니다(--list-posted 는 기록만).

플랫폼:
  - YouTube Shorts : 공식 YouTube Data API v3 (OAuth, 무료, 하루 6개 제한)
  - Instagram Reels: instagrapi (비공식 라이브러리, 계정 아이디/비밀번호)
  - TikTok        : 선택 사항. 공식 API 승인이 어려워 비공식 라이브러리 사용(불안정)

주의: 대량 업로드는 계정 정책 위반으로 이어질 수 있습니다. 하루 1~2개 권장.
"""

from __future__ import annotations

import argparse
import ast
import base64
import csv
import difflib
import getpass
import hashlib
import importlib.util
import json
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

# Windows 콘솔(cp949)에서 IPA 발음기호(ˈ, ʌ 등) 출력 시 UnicodeEncodeError 방지
for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
# 배치·파이프 입력(테스트·자동화)은 UTF-8 로 넘어오므로 같은 기준으로 읽습니다 —
# 아니면 cp949 로 디코딩돼 한글 키워드(예: "문법")가 깨져 검색에 실패합니다.
# 콘솔에서 직접 치는 입력은 Windows 넓은 API(input)를 쓰므로 영향이 없습니다.
if sys.stdin is not None and not sys.stdin.isatty() and hasattr(sys.stdin, "reconfigure"):
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PROMO = Path(__file__).resolve().parent
ROOT = PROMO.parent

# 홍보 보강 콘텐츠 — 같은 폴더의 extra_content.py(사이트 데이터는 그대로 둡니다).
if str(PROMO) not in sys.path:
    sys.path.insert(0, str(PROMO))
import extra_content as EXTRA_CONTENT  # noqa: E402
CONFIG_FILE = PROMO / "config.json"
CONFIG_EXAMPLE = PROMO / "config.example.json"
SECRETS_DIR = PROMO / ".secrets"
SHORTS_DIR = PROMO / "assets" / "shorts"
SCHEDULE_FILE = PROMO / "scheduled_posts.json"
# YouTube 예약 게시(publishAt) 장부 — 실행 큐가 아니라 "무엇을 언제 공개하기로 했는지" 기록입니다.
# 로컬 예약과 달리 YouTube 서버가 공개하므로, --verify-schedules 가 이 장부와 실제 상태를 대조합니다.
NATIVE_SCHEDULE_FILE = PROMO / "native_schedules.json"
HISTORY_FILE = PROMO / "publish_history.csv"
REPORT_DIR = PROMO / "reports"
PERF_FILE = PROMO / "performance.json"
POSTED_FILE = PROMO / "posted.json"
# 로컬 TTS(Piper) — promo/assets/tts 에 .onnx 음성 모델을 내려받아 오프라인으로 씁니다.
# 내려받기: 메뉴 31 또는
#   python -m piper.download_voices en_US-amy-medium --download-dir promo/assets/tts
# (설치: pip install piper-tts — 안 되면 엔진을 windows 로 두면 Windows 내장 SAPI 를 씁니다)
PIPER_VOICE_DIR = PROMO / "assets" / "tts"
DEFAULT_TTS_ENGINE = "auto"
TTS_ENGINES = (
    ("auto", "자동 — 내려받은 로컬(Piper) 음성 우선, 없으면 Windows 내장"),
    ("piper", "로컬 Piper TTS (오프라인)"),
    ("windows", "Windows 내장 TTS(SAPI)"),
)
# 기본 후보 — 내려받았다면 남성·여성 목소리로 먼저 쓰는 이름 순서입니다.
PIPER_FEMALE_DEFAULTS = ("en_US-amy", "en_GB-southern_english_female", "en_US-kathleen",
                          "en_US-hfc_female", "en_US-ljspeech")
PIPER_MALE_DEFAULTS = ("en_US-ryan", "en_GB-alan", "en_GB-northern_english_male",
                       "en_US-hfc_male", "en_US-norman")
PIPER_LOCALE_LABELS = {"US": "미국 영어", "GB": "영국 영어", "AU": "호주 영어"}
_PIPER_VOICES: list[str] | None = None
SCHED_TASK_NAME = "toeic_monster_promo"
HISTORY_FIELDS = [
    "timestamp", "event", "status", "schedule_id", "scheduled_at", "platform",
    "video", "unit", "title", "url", "message",
]

UNIT_FILE_RE = re.compile(r"window\.VOCAB_UNITS\s*\[\s*(\d+)\s*\]\s*=\s*(\[[\s\S]*?\]);")
# 숙어는 한 덩어리입니다: window.VOCAB_IDIOMS = [ [표현, 뜻, 예문, 해석], ... ];
IDIOM_FILE_RE = re.compile(r"window\.VOCAB_IDIOMS\s*=\s*(\[[\s\S]*?\]);")
UNITS_BLOCK_RE = re.compile(r"var UNITS\s*=\s*\[([\s\S]*?)\];")
# title·level·icon 사이는 sub 같은 다른 필드가 끼어들 수 있어 [^}]*? 로 건너뜁니다.
UNIT_ENTRY_RE = re.compile(r"\{\s*id:\s*(\d+)[^}]*?title:\s*\"([^\"]*)\"[^}]*?level:\s*\"([^\"]*)\"[^}]*?icon:\s*\"([^\"]*)\"[^}]*?\}")


def log(msg: str) -> None:
    print(msg, flush=True)


def warn(msg: str) -> None:
    print("⚠️  " + msg, flush=True)


def ok(msg: str) -> None:
    print("✅ " + msg, flush=True)


def fail(msg: str) -> None:
    print("❌ " + msg, flush=True)


# --------------------------------------------------------------------------- #
# 설정 / 데이터
# --------------------------------------------------------------------------- #
def load_config() -> dict:
    """실제 설정을 우선 로드하고, 없으면 안전한 예제 설정을 사용합니다."""
    path = CONFIG_FILE if CONFIG_FILE.exists() else CONFIG_EXAMPLE
    if not path.exists():
        sys.exit("설정 파일이 없습니다. promo/config.example.json 을 복사해 config.json 을 만드세요.")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit(f"설정 파일을 읽지 못했습니다: {path} ({exc})")
    if not isinstance(data, dict):
        sys.exit(f"설정 파일의 최상위 값은 JSON 객체여야 합니다: {path}")
    return data


def save_config(cfg: dict) -> None:
    """config.json을 UTF-8 JSON으로 저장합니다."""
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def config_is_real() -> bool:
    return CONFIG_FILE.exists() and CONFIG_FILE.resolve() != CONFIG_EXAMPLE.resolve()


def config_issues(cfg: dict) -> tuple[list[str], list[str]]:
    """설정 오류와 안내 경고를 분리해 반환합니다."""
    errors = []
    warnings = []
    if not config_is_real():
        warnings.append("promo/config.json이 없어 예제 설정을 사용 중입니다.")
    site_url = str(cfg.get("site_url", "")).strip()
    if not site_url.startswith(("http://", "https://")):
        errors.append("site_url은 http:// 또는 https://로 시작해야 합니다.")
    enabled = resolve_platforms(cfg, "auto")
    if not enabled:
        errors.append("활성화된 플랫폼이 없습니다.")
    yt = cfg.get("youtube", {})
    if yt.get("enabled", True):
        secret = resolve_client_secret(cfg)
        if secret is None:
            warnings.append("YouTube OAuth 파일이 없습니다: .secrets/client_secret.json — --youtube-setup 참고")
        else:
            valid, message = validate_client_secret(secret)
            if valid:
                if message.startswith("'웹"):
                    warnings.append(f"YouTube {secret.name}: {message}")
            else:
                errors.append(f"YouTube {secret.name} 문제: {message}")
    ig = cfg.get("instagram", {})
    if ig.get("enabled", True):
        if not ig.get("username") or str(ig.get("username")).startswith("YOUR_"):
            warnings.append("Instagram username이 아직 설정되지 않았습니다.")
        if not ig.get("password") or str(ig.get("password")).startswith("YOUR_"):
            warnings.append("Instagram password가 아직 설정되지 않았습니다.")
    tt = cfg.get("tiktok", {})
    if tt.get("enabled") and not tt.get("ms_token"):
        warnings.append("TikTok이 활성화됐지만 ms_token이 비어 있습니다.")
    # 낭독 TTS 엔진 점검 — 로컬 TTS(Piper) 를 골랐는데 준비가 안 됐으면 알려 줍니다.
    promo = cfg.get("promo", {})
    engine = tts_engine_of(cfg)
    if engine == "piper":
        if not piper_available():
            warnings.append("TTS 엔진이 piper 인데 piper-tts 가 미설치입니다 — pip install piper-tts (또는 엔진을 windows 로)")
        elif not list_piper_voices():
            warnings.append("TTS 엔진이 piper 인데 내려받은 로컬 음성이 없습니다 — 메뉴 31 에서 내려받으세요.")
        else:
            for key in ("default_voice", "default_voice2"):
                value = str(promo.get(key, "") or "")
                if value and not piper_voice_path(value):
                    warnings.append(
                        f"piper 엔진인데 {key} '{value}' 는 내려받은 Piper 음성이 아닙니다 — 메뉴 31 에서 다시 고르세요.")
    elif engine == "auto" and piper_available() and not list_piper_voices() \
            and promo.get("default_tts", True):
        warnings.append("로컬 TTS(piper-tts) 는 설치됐지만 내려받은 음성이 없어 Windows 내장 TTS 로 낭독합니다 — 메뉴 31 에서 음성을 내려받으세요.")
    return errors, warnings


def dependency_status() -> list[tuple[str, bool, str]]:
    """필수·선택 Python 모듈과 실행 파일의 설치 상태를 확인합니다."""
    checks = [
        ("Pillow", "PIL", "쇼츠 이미지 렌더링"),
        ("imageio-ffmpeg", "imageio_ffmpeg", "쇼츠 영상 인코딩"),
        ("Google API", "googleapiclient", "YouTube 업로드"),
        ("Google OAuth", "google_auth_oauthlib", "YouTube 로그인"),
        ("instagrapi", "instagrapi", "Instagram 업로드"),
        ("pyotp", "pyotp", "Instagram 2단계 인증 자동 입력(선택)"),
        ("TikTokApi", "TikTokApi", "TikTok 업로드(선택)"),
        ("playwright", "playwright", "TikTok 브라우저 자동화(선택)"),
    ]
    result = [(name, importlib.util.find_spec(module) is not None, purpose)
              for name, module, purpose in checks]
    # 낭독은 로컬 TTS(Piper) 또는 Windows 내장 TTS(SAPI)로 만듭니다 — 온라인 TTS 는 쓰지 않습니다.
    result.append(("로컬 TTS(Piper)", piper_ready(), "쇼츠 영어 낭독(오프라인 · pip install piper-tts + 음성 내려받기)"))
    result.append(("Windows 내장 TTS", windows_tts_available(), "쇼츠 영어 낭독(네트워크 불필요)"))
    ffmpeg_ok = bool(shutil.which("ffmpeg"))
    try:
        import imageio_ffmpeg  # noqa: F401
        ffmpeg_ok = True
    except Exception:
        pass
    result.append(("ffmpeg", ffmpeg_ok, "영상 인코딩 명령"))
    return result


def init_config(force: bool = False) -> bool:
    """예제 설정으로 config.json을 만들고, 기존 파일은 기본적으로 보존합니다."""
    if CONFIG_FILE.exists() and not force:
        warn(f"설정 파일이 이미 있습니다: {CONFIG_FILE}")
        return False
    if not CONFIG_EXAMPLE.exists():
        fail(f"설정 예제를 찾을 수 없습니다: {CONFIG_EXAMPLE}")
        return False
    CONFIG_FILE.write_text(CONFIG_EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    ok(f"설정 파일을 만들었습니다: {CONFIG_FILE}")
    return True


def load_unit_words(unit_no: int):
    """data/unitNN.js 에서 단어 배열 로드 (없으면 None)."""
    file = ROOT / "data" / f"unit{unit_no:02d}.js"
    if not file.exists():
        return None
    text = file.read_text(encoding="utf-8")
    m = UNIT_FILE_RE.search(text)
    if not m:
        return None
    raw = m.group(2)
    for loader in (json.loads, ast.literal_eval):
        try:
            return loader(raw)
        except Exception:
            continue
    return None


def load_idioms():
    """data/idioms.js 의 숙어 배열 로드 — [표현, 뜻, 예문, 해석] 4필드 (없으면 None).

    사이트의 126선이 모두 소진돼도 쇼츠를 이어 갈 수 있도록, 홍보 전용 시즌 2 표현을
    뒤에 붙입니다. 같은 표현이 이미 있으면 중복해서 넣지 않습니다.
    """
    file = ROOT / "data" / "idioms.js"
    rows: list | None = None
    if file.exists():
        text = file.read_text(encoding="utf-8")
        m = IDIOM_FILE_RE.search(text)
        if m:
            for loader in (json.loads, ast.literal_eval):
                try:
                    rows = loader(m.group(1))
                    break
                except Exception:
                    continue
    if rows is None:
        return None
    seen = {normalize_word(r[0]) for r in rows if isinstance(r, (list, tuple)) and r}
    extras = [list(r) for r in EXTRA_CONTENT.EXTRA_IDIOMS
              if r and normalize_word(r[0]) not in seen]
    return list(rows) + extras


def extract_array_block(text: str, key: str) -> str | None:
    """`key: [` 부터 짝이 맞는 `]` 까지 잘라냅니다(문자열 안의 대괄호는 무시)."""
    m = re.search(r"(?m)^\s*" + re.escape(key) + r":\s*\[", text)
    if not m:
        return None
    start = m.end() - 1
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


FREQ_ROW_RE = re.compile(r'\[((?:"(?:[^"\\]|\\.)*"\s*,\s*)*"(?:[^"\\]|\\.)*")\]')
FREQ_STR_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')


def load_frequency():
    """data/extra.js 의 빈도순 기출 어휘를 단어장 순서 튜플로 로드합니다.

    extra.js 행은 [단어, 뜻, 품사, IPA, 한글발음, 예문, 해석, 예문한글발음] 8필드이고,
    여기서는 단어장(unitNN.js)과 같은 [단어, IPA, 한글발음, 뜻, 예문, 해석, 예문한글발음] 순서로 맞춰 줍니다.
    아직 보강되지 않은 3필드 행은 IPA·예문을 빈 값으로 둡니다.
    """
    file = ROOT / "data" / "extra.js"
    if not file.exists():
        return None
    text = file.read_text(encoding="utf-8")
    block = extract_array_block(text, "frequency")
    if not block:
        return None
    out = []
    for m in FREQ_ROW_RE.finditer(block):
        f = FREQ_STR_RE.findall(m.group(1))
        if len(f) >= 8:
            word, meaning, _pos, ipa, kor, ex, tr, ex_kor = f[:8]
        elif len(f) == 3:
            word, meaning, _pos = f
            ipa = kor = ex = tr = ex_kor = ""
        else:
            continue
        out.append([word, ipa, kor, meaning, ex, tr, ex_kor])
    return out


PARA_OBJ_RE = re.compile(r"\{[^{}]*\}")
PARA_STR_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')


def load_paraphrase():
    """data/extra.js 의 동의어 치환(paraphrase) 목록 로드 — 퀴즈 숏폼용 (없으면 None)."""
    file = ROOT / "data" / "extra.js"
    if not file.exists():
        return None
    text = file.read_text(encoding="utf-8")
    block = extract_array_block(text, "paraphrase")
    if not block:
        return None
    out = []
    for m in PARA_OBJ_RE.finditer(block):
        item = m.group(0)

        def grab(key: str, text: str = item) -> str:
            mm = re.search(key + r'\s*:\s*"((?:[^"\\]|\\.)*)"', text)
            return mm.group(1) if mm else ""

        opts_m = re.search(r'opts\s*:\s*\[((?:"(?:[^"\\]|\\.)*"\s*,?\s*)*)\]', item)
        opts = PARA_STR_RE.findall(opts_m.group(1)) if opts_m else []
        ko_m = re.search(r'(?<![A-Za-z])ko\s*:\s*"((?:[^"\\]|\\.)*)"', item)
        out.append({"tag": grab("tag"), "prompt": grab("prompt"),
                    "a": grab("a"), "opts": opts, "why": grab("why"),
                    "ko": ko_m.group(1) if ko_m else ""})
    return out


# 동의어 치환 문제의 표적 표현은 prompt 안에서 『』 로 감싸 두었습니다.
PARA_TARGET_RE = re.compile(r"『([^』]+)』")


def parse_target(prompt: str) -> str:
    """prompt 한 줄에서 표적 표현(『』)만 꺼냅니다 — 중복 방지 키로 씁니다."""
    m = PARA_TARGET_RE.search(str(prompt))
    return m.group(1).strip() if m else ""


def quiz_item_from(row: dict) -> dict:
    """동의어 치환 행 → 영상 메타와 같은 모양(term·meaning·example·options)."""
    prompt = str(row.get("prompt", ""))
    en, _, _ko = prompt.partition("—")
    return {"term": parse_target(prompt),
            "meaning": str(row.get("a", "")),
            "example": PARA_TARGET_RE.sub(lambda m: m.group(1), en).strip(),
            "translation": str(row.get("why", "")),
            "ko": str(row.get("ko", "")),
            "options": [str(o) for o in (row.get("opts") or [])]}


# --------------------------------------------------------------------------- #
# 새 쇼츠 포맷 17종 — 혼동 어휘·문법 빈칸·숫자 듣기·Part 2 함정·발음 비교·받아쓰기·
# 비즈니스 이메일·전치사/연결어·전략 가이드·어원·30일 스프린트 + 상황 회화·1분 독해·
# LC 실전·콜로케이션·10초 말하기·단어 가족
#
# 데이터는 사이트가 쓰는 것과 같은 소스(data/app-data.js · data/extra.js ·
# data/grammar-*.js)를 읽습니다. 콘텐츠가 사이트에 이미 있으므로 복제가 없고,
# 사이트 콘텐츠를 고치면 쇼츠도 함께 따라갑니다.
#
# 각 항목은 아래 통일된 행(row) 모양으로 정규화됩니다. make_shorts.py 는 이 행을
# 슬라이드로, publish.py 는 같은 행으로 제목·설명을 만듭니다.
# --------------------------------------------------------------------------- #


def _js_skip_ws(text: str, i: int) -> int:
    """공백·주석(// · /* */)을 건너뜁니다."""
    n = len(text)
    while i < n:
        if text[i] in " \t\r\n":
            i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            break
    return i


def js_parse_value(text: str, i: int = 0) -> tuple[object, int]:
    """JS 리터럴(문자열·숫자·배열·객체·true/false/null) 하나를 파싱합니다.

    data/*.js 처럼 사람이 손으로 쓴 JS 데이터를 npm 없이 Python 만으로 읽기 위한
    미니 파서입니다. 함수·표현식이 나오면 ValueError — 그 데이터는 건너뜁니다.
    """
    i = _js_skip_ws(text, i)
    if i >= len(text):
        raise ValueError("끝에 도달")
    ch = text[i]
    if ch == '"':
        out: list[str] = []
        i += 1
        while i < len(text):
            c = text[i]
            if c == "\\":
                if i + 1 >= len(text):
                    raise ValueError("이스케이프가 끝남")
                out.append({"n": "\n", "t": "\t", "r": "\r"}.get(text[i + 1], text[i + 1]))
                i += 2
            elif c == '"':
                return "".join(out), i + 1
            else:
                out.append(c)
                i += 1
        raise ValueError("문자열이 끝나지 않음")
    if ch == "[":
        arr: list = []
        i += 1
        while True:
            i = _js_skip_ws(text, i)
            if i < len(text) and text[i] == "]":
                return arr, i + 1
            val, i = js_parse_value(text, i)
            arr.append(val)
            i = _js_skip_ws(text, i)
            if i < len(text) and text[i] == ",":
                i += 1
    if ch == "{":
        obj: dict = {}
        i += 1
        while True:
            i = _js_skip_ws(text, i)
            if i < len(text) and text[i] == "}":
                return obj, i + 1
            if i < len(text) and text[i] == '"':
                key, i = js_parse_value(text, i)
            else:
                m = re.match(r"[A-Za-z_$][\w$]*", text[i:])
                if not m:
                    raise ValueError(f"객체 키를 읽을 수 없음: {text[i:i + 20]!r}")
                key = m.group(0)
                i += len(key)
            i = _js_skip_ws(text, i)
            if i >= len(text) or text[i] != ":":
                raise ValueError(f"객체 키 {key!r} 뒤에 : 가 없음")
            val, i = js_parse_value(text, i + 1)
            obj[key] = val
            i = _js_skip_ws(text, i)
            if i < len(text) and text[i] == ",":
                i += 1
    m = re.match(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", text[i:])
    if m:
        raw = m.group(0)
        val = float(raw) if any(c in raw for c in ".eE") else int(raw)
        return val, i + len(raw)
    for word, val in (("true", True), ("false", False), ("null", None)):
        if text.startswith(word, i):
            return val, i + len(word)
    raise ValueError(f"알 수 없는 값: {text[i:i + 20]!r}")


def _js_values_after(text: str, matches) -> list:
    """정규식 매치 위치(값 시작 직전)마다 값을 파싱해 모읍니다(실패한 것은 건너뜀)."""
    out = []
    for m in matches:
        try:
            val, _ = js_parse_value(text, m.end())
        except (ValueError, IndexError):
            continue
        out.append(val)
    return out


def load_app_data_list(name: str) -> list | None:
    """data/app-data.js 의 `var NAME = [ ... ]` 배열을 파싱합니다."""
    path = ROOT / "data" / "app-data.js"
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8")
    values = _js_values_after(text, re.finditer(r"\bvar\s+" + re.escape(name) + r"\s*=\s*(?=[\[{])", text))
    return values[0] if values else None


def load_extra_list(key: str) -> list | None:
    """data/extra.js 의 `key: [ ... ]` 블록을 파싱합니다(중첩 객체·주석 포함)."""
    path = ROOT / "data" / "extra.js"
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8")
    values = _js_values_after(text, re.finditer(r"(?m)^\s*" + re.escape(key) + r":\s*(?=\[)", text))
    return values[0] if values else None


def load_grammar_books() -> list[dict]:
    """data/grammar-*.js 의 교재 객체(window.GRAMMAR_BOOKS.push({...}))를 파싱합니다."""
    books: list[dict] = []
    for fname in ("grammar-basic.js", "grammar-intermediate.js"):
        path = ROOT / "data" / fname
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for val in _js_values_after(text, re.finditer(r"\.push\(\s*(?=\{)", text)):
            if isinstance(val, dict):
                books.append(val)
    return books


def load_conversation_books() -> list[dict]:
    """data/conversation-*.js 의 회화 교재 3권(window.CONVERSATION_BOOKS.push({...}))."""
    books: list[dict] = []
    for fname in ("conversation-basic.js", "conversation-intermediate.js",
                  "conversation-advanced.js"):
        path = ROOT / "data" / fname
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for val in _js_values_after(text, re.finditer(r"\.push\(\s*(?=\{)", text)):
            if isinstance(val, dict):
                books.append(val)
    return books


BLANK = "＿＿＿＿"   # 사이트 문법 드릴과 같은 빈칸 표기


def _blank_mark(sentence: str) -> str:
    """문장에서 빈칸 표기(＿＿＿＿ / ____ 등)를 찾습니다."""
    for mark in (BLANK, "____", "___"):
        if mark in sentence:
            return mark
    return ""


def _blank_reveal(sentence: str, answer: str) -> str:
    """빈칸 표기를 정답으로 바꾼 문장(정답 슬라이드용)."""
    mark = _blank_mark(sentence)
    return sentence.replace(mark, answer) if mark else sentence


def _blank_speak(sentence: str) -> str:
    """낭독용 — 빈칸은 'blank' 라고 읽습니다(정답을 말로 새지 않기 위해)."""
    mark = _blank_mark(sentence)
    return sentence.replace(mark, "blank") if mark else sentence


# 표제어가 문장에서 굴절된 형태(complimented · devised · insured)로 나오는 경우가 있어
# 어미를 붙여 봅니다. 규칙 변화로 만들 수 없는 형태만 여기에 적습니다.
IRREGULAR_WORD_FORMS = {
    "rise": ("rose", "risen"),
    "lie": ("lay", "lain"),
    "bear": ("bore", "borne"),
}


def _word_forms(word: str) -> list[str]:
    """표제어 하나로 문장에 나타날 수 있는 굴절 형태를 만듭니다."""
    w = str(word or "").strip()
    if not w:
        return []
    forms = [w, w + "s", w + "es", w + "ed", w + "d", w + "ing"]
    if w.endswith("e"):
        forms.append(w[:-1] + "ing")
    if w.endswith("y") and len(w) > 1:
        forms += [w[:-1] + "ies", w[:-1] + "ied"]
    forms += list(IRREGULAR_WORD_FORMS.get(w.lower(), ()))
    return forms


def _blank_word(sentence: str, word: str) -> str:
    """문장 속 표제어(굴절형 포함) 첫 등장을 빈칸으로 바꿉니다(없으면 빈 문자열).

    예전에는 표제어와 글자가 정확히 같을 때만 빈칸을 만들었습니다. 그래서
    "The manager complimented her …" 처럼 과거형이 쓰인 예문은 통째로 빠져
    혼동 어휘 20쌍 중 4문항이 영상에서 사라졌습니다.
    """
    forms = sorted({f for f in _word_forms(word) if f}, key=len, reverse=True)
    if not forms:
        return ""
    pattern = r"\b(?:" + "|".join(re.escape(f) for f in forms) + r")\b"
    m = re.search(pattern, sentence, flags=re.I)
    if not m:
        return ""
    return sentence[:m.start()] + BLANK + sentence[m.end():]


def _pick_distractors(pool: list[str], correct: str, n: int, offset: int) -> list[str]:
    """오답 보기 n개 — 결정적(항상 같은 결과)으로 뽑습니다."""
    out: list[str] = []
    for k in range(len(pool) * 2):
        cand = str(pool[(offset * 7 + k * 3 + 1) % len(pool)]).strip()
        if cand and cand != correct and cand not in out:
            out.append(cand)
        if len(out) >= n:
            break
    return out


def _shuffled_opts(correct: str, distractors: list[str], seed: str) -> list[str]:
    """정답 위치를 섞은 보기 목록 — 같은 항목은 항상 같은 순서(재현 가능)."""
    opts = [correct] + [d for d in distractors if d]
    random.Random(seed).shuffle(opts)
    return opts


def _short_head(text: str, limit: int = 30) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _row(**kw) -> dict:
    """통일된 쇼츠 행 — 렌더링 필드와 사이드카(제목·설명) 필드를 한 번에 채웁니다."""
    row = {
        "key": "", "question": "", "sentence": "", "target": "", "note": "",
        "opts": [], "a": "", "why": "", "tr": "", "tag": "",
        "pair": None, "sentence_a": None, "target_a": None,
        "speak": None, "speak_a": None,
        "term": "", "meaning": "", "example": "", "translation": "", "ko": "",
        "title_head": "", "sub": "", "bullets": [],
    }
    row.update(kw)
    if not row["term"]:
        row["term"] = row["key"]
    if not row["meaning"]:
        row["meaning"] = row["a"]
    if not row["example"]:
        row["example"] = row["sentence"]
    if not row["translation"]:
        row["translation"] = row["why"]
    if not row["ko"]:
        row["ko"] = row["tr"]
    if not row["title_head"]:
        row["title_head"] = row["term"]
    return row


def _load_confusables() -> list[dict]:
    """혼동 어휘(CONFUSABLES) — 예문의 표제어를 빈칸으로 만든 4지선다."""
    data = (load_app_data_list("CONFUSABLES") or []) + list(EXTRA_CONTENT.EXTRA_CONFUSABLES)
    words: list[str] = []
    for d in data:
        if isinstance(d, dict):
            words += [w.strip() for w in str(d.get("pair", "")).split("/") if w.strip()]
    rows: list[dict] = []
    for i, d in enumerate(data):
        if not isinstance(d, dict):
            continue
        pair = str(d.get("pair", ""))
        sides = [w.strip() for w in pair.split("/") if w.strip()]
        tip = str(d.get("tip", ""))
        for si, side in enumerate(("a", "b")):
            block = d.get(side)
            if not isinstance(block, dict):
                continue
            en, ko = str(block.get("en", "")), str(block.get("ko", ""))
            word = sides[si] if si < len(sides) else ""
            blanked = _blank_word(en, word) if word else ""
            if not blanked:
                continue
            other = sides[1 - si] if len(sides) > 1 else ""
            dist = _pick_distractors([w for w in words if w not in (word, other)], "", 2, i + si)
            opts = _shuffled_opts(word, ([other] if other else []) + dist, f"confusable-{i}-{si}")
            rows.append(_row(
                key=f"{pair} · {word}", question="빈칸에 들어갈 알맞은 말은?",
                sentence=blanked, target=BLANK,
                sentence_a=en, target_a=word,
                opts=opts, a=word, why=tip, tr=ko, tag=pair,
                pair=word, speak=("", _blank_speak(blanked)), speak_a=("", en),
                title_head=pair))
    return rows


def _load_grammar_blanks() -> list[dict]:
    """문법 빈칸 — 교재 연습 문제(빈칸 채우기) + 문법 팁(설명 → 포인트 이름)."""
    rows: list[dict] = []
    for book in load_grammar_books():
        for ch in book.get("chapters") or []:
            if not isinstance(ch, dict):
                continue
            tag = f"{ch.get('no', '')}과 {ch.get('title', '')}".strip()
            for p in ch.get("practice") or []:
                if not isinstance(p, dict):
                    continue
                q, a, why = str(p.get("q", "")), str(p.get("a", "")), str(p.get("why", ""))
                opts = [str(o) for o in p.get("opts") or []]
                if not q or not a or len(opts) < 2 or not _blank_mark(q):
                    continue
                rows.append(_row(
                    key=q, question="빈칸에 들어갈 말은?",
                    sentence=q, target=_blank_mark(q),
                    sentence_a=_blank_reveal(q, a), target_a=a,
                    opts=opts, a=a, why=why, tag=tag, title_head=tag,
                    pair=a, speak=("", _blank_speak(q)), speak_a=("", _blank_reveal(q, a))))
    tips = load_app_data_list("GRAMMAR_TIPS") or []
    titles = [str(t[0]) for t in tips if isinstance(t, (list, tuple)) and t]
    for i, t in enumerate(tips):
        if not isinstance(t, (list, tuple)):
            continue
        title, examples, tip = (list(t) + ["", "", ""])[:3]
        title, examples, tip = str(title), str(examples), str(tip)
        if not title or not examples:
            continue
        dist = _pick_distractors([x for x in titles if x != title], "", 3, i)
        rows.append(_row(
            key=title, question="이 예문이 보여 주는 문법 포인트는?",
            sentence=examples.replace(" / ", "  ·  "), target="",
            opts=_shuffled_opts(title, dist, f"grammartip-{i}"), a=title, why=tip,
            tag="문법 팁", title_head=title, pair=title,
            speak=("", examples.replace(" / ", ". ")), speak_a=("", "")))
    return rows


def _load_numbers() -> list[dict]:
    """숫자 듣기 — 들리는 숫자·표현을 고르는 청취 퀴즈(시즌 2 포함)."""
    rows: list[dict] = []
    for d in (load_extra_list("numbers") or []) + list(EXTRA_CONTENT.EXTRA_NUMBERS):
        if not isinstance(d, dict):
            continue
        audio, a = str(d.get("audio", "")), str(d.get("a", ""))
        opts = [str(o) for o in d.get("opts") or []]
        if not audio or not a or len(opts) < 2:
            continue
        rows.append(_row(
            key=audio, question="들리는 숫자·표현은?",
            note="🎧 두 번 들립니다 — 숫자를 귀로 확인하세요",
            opts=opts, a=a, why=str(d.get("why", "")), tag=str(d.get("tag", "")),
            pair=a, speak=("", audio), speak_a=("", audio), title_head="숫자를 듣고 맞혀 보세요"))
    return rows


def _load_traps() -> list[dict]:
    """Part 2 함정 응답 — 간접 응답·의문사·부정 의문문 등 함정 유형(시즌 2 포함)."""
    rows: list[dict] = []
    for d in (load_extra_list("traps") or []) + list(EXTRA_CONTENT.EXTRA_TRAPS):
        if not isinstance(d, dict):
            continue
        audio, a = str(d.get("audio", "")), str(d.get("a", ""))
        opts = [str(o) for o in d.get("opts") or []]
        if not audio or not a or len(opts) < 2:
            continue
        tag = str(d.get("tag", ""))
        rows.append(_row(
            key=audio, question=f"[{tag}] 이 물음에 어떻게 답해야 할까요?",
            sentence=audio, target="",
            opts=opts, a=a, why=str(d.get("why", "")), tr=str(d.get("ko", "")), tag=tag,
            pair=a, speak=("", audio), speak_a=("", audio), title_head=tag))
    return rows


def _load_minimal() -> list[dict]:
    """최소대립쌍 발음 비교 — 두 단어의 소리 차이와 뜻."""
    data = (load_app_data_list("MINIMAL_PAIRS") or []) + list(EXTRA_CONTENT.EXTRA_MINIMAL_PAIRS)
    pool = [str(d.get(k, "")) for d in data if isinstance(d, dict) for k in ("aKo", "bKo")]
    rows: list[dict] = []
    for i, d in enumerate(data):
        if not isinstance(d, dict):
            continue
        a, b = str(d.get("a", "")), str(d.get("b", ""))
        a_ko, b_ko = str(d.get("aKo", "")), str(d.get("bKo", ""))
        if not a or not b or not a_ko:
            continue
        dist = _pick_distractors([x for x in pool if x not in (a_ko, b_ko)], "", 2, i)
        rows.append(_row(
            key=f"{a} / {b}", question=f"‘{a}’의 뜻은?",
            sentence=f"{a}    vs    {b}", target=a,
            opts=_shuffled_opts(a_ko, ([b_ko] if b_ko else []) + dist, f"minimal-{i}"),
            a=a_ko, why=str(d.get("tip", "")), tag="발음 비교",
            pair=f"{a} {a_ko} ↔ {b} {b_ko}",
            speak=("", f"{a}. {b}."), speak_a=("", f"{a}. {b}."),
            title_head=f"{a} / {b}"))
    return rows


def _load_dictation() -> list[dict]:
    """받아쓰기 챌린지 — 듣고 문장을 그대로 쓰기.

    기존 24문장이 소진되면, 사이트 단어 카드의 예문(UNIT 1~30)에서 받아쓰기에 알맞은
    길이(5~14단어)의 문장을 모아 뒤에 붙입니다. 이미 있는 문장은 건너뜁니다.
    """
    rows: list[dict] = []
    texts = [str(s).strip() for s in (load_extra_list("dictation") or []) if str(s).strip()]
    seen = {t.lower() for t in texts}
    derived: list[str] = []
    for unit in range(1, 31):
        for w in load_unit_words(unit) or []:
            ex = str(w[4]).strip() if len(w) > 5 else ""
            if not ex or ex.lower() in seen:
                continue
            if 5 <= len(ex.split()) <= 14 and ex.endswith((".", "?", "!")):
                seen.add(ex.lower())
                derived.append(ex)
            if len(derived) >= 180:
                break
        if len(derived) >= 180:
            break
    for text in texts + derived:
        n = len(text.split())
        rows.append(_row(
            key=text, question="듣고 문장을 그대로 써 보세요",
            note=f"🎧 단어 {n}개 — 띄어쓰기까지 확인",
            opts=[], a=text, why=f"단어 {n}개 — 못 들린 부분만 반복해 귀에 익히세요.",
            sentence_a=text, target_a="",
            tag="받아쓰기", title_head="들리는 문장을 써 보세요",
            pair="", speak=("", text), speak_a=("", text)))
    return rows


def _load_bizmail() -> list[dict]:
    """비즈니스 이메일 한 줄 — 상황에 맞는 정중한 표현 뒤집기 퀴즈."""
    rows: list[dict] = []
    for d in load_app_data_list("BIZ_TEMPLATES") or []:
        if not isinstance(d, dict):
            continue
        cat, ko = str(d.get("cat", "")), str(d.get("ko", ""))
        lines = [str(x) for x in d.get("lines") or [] if str(x).strip()]
        if not lines:
            continue
        # 한 템플릿의 모든 문장을 각각 한 편으로 만듭니다 — 11개 템플릿이 30편이 됩니다.
        for li, line in enumerate(lines):
            rows.append(_row(
                key=f"{cat} — {ko} #{li + 1}" if li else f"{cat} — {ko}",
                question=f"‘{ko}’ 상황 — 정중한 영어 한 줄은?",
                note="✍️ 이메일 첫 문장부터 시작합니다" if li == 0 else "✍️ 이어지는 문장도 함께 익혀 보세요",
                opts=[], a=line, why=f"[{cat}] {ko} 상황에서 쓰는 표현입니다.",
                sentence_a=line, target_a="", tr="",
                tag=cat, title_head=ko, pair="",
                speak=("", line), speak_a=("", line)))
    return rows


def _load_drill() -> list[dict]:
    """전치사·연결어 드릴 — 빈칸에 들어갈 전치사/접속부사 고르기."""
    rows: list[dict] = []
    for source, fallback_tag in (("transitions", "연결어"), ("prepositions", "전치사")):
        for d in load_extra_list(source) or []:
            if not isinstance(d, dict):
                continue
            prompt, a = str(d.get("prompt", "")), str(d.get("a", ""))
            opts = [str(o) for o in d.get("opts") or []]
            if not prompt or not a or len(opts) < 2 or not _blank_mark(prompt):
                continue
            rows.append(_row(
                key=prompt, question=f"[{str(d.get('tag', '')) or fallback_tag}] 빈칸에 들어갈 말은?",
                sentence=prompt, target=_blank_mark(prompt),
                sentence_a=_blank_reveal(prompt, a), target_a=a,
                opts=opts, a=a, why=str(d.get("why", "")),
                tag=str(d.get("tag", "")) or fallback_tag, title_head=a,
                pair=a, speak=("", _blank_speak(prompt)), speak_a=("", _blank_reveal(prompt, a))))
    for i, d in enumerate(EXTRA_CONTENT.EXTRA_DRILL):
        prompt, a = str(d.get("prompt", "")), str(d.get("a", ""))
        opts = [str(o) for o in d.get("opts") or []]
        if not prompt or not a or len(opts) < 2:
            continue
        rows.append(_row(
            key=f"drill:extra:{i}", question=f"[{str(d.get('tag', '')) or '드릴'}] 빈칸에 들어갈 말은?",
            sentence=prompt, target=_blank_mark(prompt),
            sentence_a=_blank_reveal(prompt, a), target_a=a,
            opts=opts, a=a, why=str(d.get("why", "")),
            tag=str(d.get("tag", "")) or "드릴", title_head=a,
            pair=a, speak=("", _blank_speak(prompt)), speak_a=("", _blank_reveal(prompt, a))))
    return rows


def _load_strategy() -> list[dict]:
    """전략 리스트형 — 가이드의 절을 한 장짜리 공략 카드로."""
    rows: list[dict] = []
    for guide in load_extra_list("guides") or []:
        if not isinstance(guide, dict):
            continue
        gtitle = str(guide.get("title", ""))
        slug = str(guide.get("slug", ""))
        for sec in guide.get("sections") or []:
            if not isinstance(sec, dict):
                continue
            h = str(sec.get("h", ""))
            bullets = [str(x) for x in (sec.get("list") or []) if str(x).strip()][:4]
            if not h or not bullets:
                continue
            rows.append(_row(
                key=f"{slug} · {h}", term=h, meaning=gtitle,
                example=bullets[0], translation=bullets[1] if len(bullets) > 1 else "",
                sub=gtitle, bullets=bullets, tag="전략", title_head=h,
                speak=(re.sub(r"^\d+\.\s*", "", h), bullets[0])))
    return rows


def _load_wordparts() -> list[dict]:
    """어원 스토리 카드 — 어휘 파괴(MNEMONICS) + 접두사·어근(WORD_PARTS)."""
    rows: list[dict] = []
    mn = [d for d in (load_app_data_list("MNEMONICS") or []) if isinstance(d, dict)]
    roots = [str(d.get("root", "")) for d in mn]
    for i, d in enumerate(mn):
        word, root = str(d.get("word", "")), str(d.get("root", ""))
        tip, ex = str(d.get("tip", "")), str(d.get("ex", ""))
        if not word or not root:
            continue
        dist = _pick_distractors([r for r in roots if r != root], "", 3, i)
        rows.append(_row(
            key=word, question=f"‘{word}’는 어떤 조각으로 만들어졌을까?",
            sentence=ex, target=word if word in ex else "",
            opts=_shuffled_opts(root, dist, f"mnemonic-{i}"), a=root, why=tip,
            pair=f"{word} ← {root}", tag="어원", title_head=word,
            speak=(word, ex), speak_a=(word, "")))
    wp = [d for d in (load_app_data_list("WORD_PARTS") or []) if isinstance(d, dict)]
    wp += [d for d in EXTRA_CONTENT.EXTRA_WORD_PARTS if isinstance(d, dict)]
    parts = [str(d.get("part", "")) for d in wp]
    for i, d in enumerate(wp):
        part, mean = str(d.get("part", "")), str(d.get("mean", ""))
        words, ex = str(d.get("words", "")), str(d.get("ex", ""))
        if not part:
            continue
        first_word = words.split("·")[0].strip()
        dist = _pick_distractors([p for p in parts if p != part], "", 3, i)
        rows.append(_row(
            key=f"{part} ({str(d.get('type', ''))})",
            question=f"‘{words}’에 공통으로 들어간 조각은?",
            sentence=ex, target=first_word if first_word and first_word in ex else "",
            opts=_shuffled_opts(part, dist, f"wordpart-{i}"), a=part,
            why=f"{part} = {mean} · {words}", pair=f"{part} = {mean}",
            tag="어원", title_head=part, speak=("", ex), speak_a=("", "")))
    # 어원 스토리(stories) — 단어가 만들어진 과정을 한 편씩. 이미 다룬 단어는 건너뜁니다.
    known = {str(d.get("word", "")).lower() for d in mn}
    story_roots = [str(d.get("root", "")) for d in (load_extra_list("stories") or [])
                   if isinstance(d, dict) and str(d.get("root", ""))]
    for i, d in enumerate(load_extra_list("stories") or []):
        if not isinstance(d, dict):
            continue
        word, root = str(d.get("word", "")), str(d.get("root", ""))
        if not word or not root or word.lower() in known:
            continue
        known.add(word.lower())
        dist = _pick_distractors([r for r in story_roots if r != root], "", 3, i)
        rows.append(_row(
            key=f"story:{word}", question=f"‘{word}’는 어떻게 만들어졌을까?",
            sentence=str(d.get("ex", "")), target=word,
            opts=_shuffled_opts(root, dist, f"story-{i}"), a=root,
            why=str(d.get("tip", "")), pair=f"{word} ← {root}",
            tag="어원 스토리", title_head=word,
            speak=(word, str(d.get("ex", ""))), speak_a=(word, "")))
    return rows


def _load_sprint() -> list[dict]:
    """30일 스프린트 DAY 카드 — 하루 학습 분량을 연재형으로."""
    unit_info = load_unit_info()
    rows: list[dict] = []
    for d in load_extra_list("sprint") or []:
        if not isinstance(d, dict):
            continue
        try:
            day, unit = int(d.get("day", 0)), int(d.get("unit", 0))
        except (TypeError, ValueError):
            continue
        focus = str(d.get("focus", ""))
        info = unit_info.get(unit, {})
        unit_label = f"UNIT {unit} {info.get('icon', '')} {info.get('title', '')}".strip()
        words = load_unit_words(unit) or []
        bullets = [focus]
        if words and len(words[0]) > 5:
            word = words[0]
            bullets.extend([f"오늘의 단어: {word[0]} — {word[3]}", str(word[4]), str(word[5])])
        rows.append(_row(
            key=f"DAY {day}", term=f"DAY {day}", meaning=unit_label,
            example=focus, translation=focus,
            sub=unit_label, bullets=bullets,
            tag="스프린트", title_head=f"DAY {day}",
            speak=(f"Day {day}", "")))
    return rows


def _load_conversation() -> list[dict]:
    """상황 회화 — 회화 교재 36과의 연습 문제를 문제→정답 카드로.

    사이트의 회화 교재(초급·중급·고급 36과 · 연습 288문항)를 그대로 읽습니다.
    질문은 한국어, 보기·정답은 영어 문장이라 그대로 4지선다가 됩니다.
    """
    rows: list[dict] = []
    for book in load_conversation_books():
        level = str(book.get("level", ""))
        for ch in book.get("chapters") or []:
            if not isinstance(ch, dict):
                continue
            no, title = ch.get("no", ""), str(ch.get("title", ""))
            tag = f"{level} {no}과 {title}".strip()
            for pi, p in enumerate(ch.get("practice") or []):
                if not isinstance(p, dict):
                    continue
                q, a, why = str(p.get("q", "")), str(p.get("a", "")), str(p.get("why", ""))
                opts = [str(o) for o in p.get("opts") or []]
                if not q or not a or len(opts) < 2:
                    continue
                rows.append(_row(
                    key=f"conv:{book.get('id', '')}:{no}:{pi}",
                    question=q, note="상황에 맞는 표현을 골라 보세요",
                    opts=opts, a=a, why=why, tag=tag,
                    sentence_a=a, target_a="",
                    term=f"{level} {no}과", meaning=a, title_head=tag,
                    pair="", speak=("", ""), speak_a=("", a)))
    return rows


_READING_STOP = {
    "the", "and", "for", "with", "that", "this", "from", "your", "will", "would",
    "have", "has", "are", "was", "were", "once", "when", "about", "into", "than",
    "then", "them", "they", "their", "there", "here", "such", "only", "also", "more",
    "most", "not", "but", "all", "any", "can", "may", "must", "should", "which",
    "what", "who", "why", "how", "its", "our", "you", "use", "used", "using",
}


def _reading_tokens(text: str) -> list[str]:
    """해설에서 근거 단어·숫자만 뽑습니다(한국어 조사·일반 동사 제외)."""
    found = re.findall(r"\$?\d[\d,.]*|[A-Za-z][A-Za-z'-]{2,}", str(text or ""))
    return [t for t in found if t.lower().strip(".,") not in _READING_STOP]


def _reading_excerpt(passages: list[dict], why: str, answer: str = "",
                     question: str = "", limit: int = 220) -> str:
    """문제의 해설 근거가 실제로 보이는 지문만 골라 보여 줍니다.

    복수 지문을 200자로 자르면 뒤쪽 지문(배송 표·일정표 등)의 근거가 화면에서
    사라져 문제를 풀 수 없게 됩니다. 해설의 영어 단어·숫자와 가장 많이 겹치는
    지문을 고르고, 길면 근거 주변만 잘라 냅니다.
    """
    rows = [(str(p.get("label", "")), re.sub(r"\s+", " ", str(p.get("text", ""))).strip())
            for p in passages if isinstance(p, dict) and str(p.get("text", "")).strip()]
    if not rows:
        return ""
    full = " ".join(text for _label, text in rows)
    tokens = set(_reading_tokens(why)) | set(_reading_tokens(answer))
    # 해설이 한국어뿐인 문제(예: "면허가 만료되어…")는 발문의 한국어와 지문 라벨을
    # 맞춰 근거 지문을 고릅니다 — "지원자가" ↔ "지원자 이메일"처럼 활용형도 허용합니다.
    ko_stop = {"무엇", "어떤", "언제", "누구", "어디", "다음", "대한", "관한", "것은",
               "하는", "있는", "옳은", "알맞은", "가장", "몇", "사람은"}
    ko = [t for t in re.findall(r"[가-힣]{2,}", question) if t not in ko_stop]

    def score(label: str, text: str) -> int:
        english = sum(1 for t in tokens if t.lower().strip(".,") in text.lower())
        label_words = re.findall(r"[가-힣]{2,}", label)
        korean = sum(1 for t in ko if any(w in t or t in w for w in label_words))
        return english * 10 + korean

    scores = [(score(label, text), label, text) for label, text in rows]
    best, label, text = max(scores, key=lambda x: x[0])
    if not best:
        label, text = "", full
    prefix = f"{label}: " if label and len(rows) > 1 else ""
    room = max(60, limit - len(prefix))
    if len(text) <= room:
        return prefix + text
    lowered = text.lower()
    positions = [lowered.find(t.lower().strip(".,")) for t in tokens]
    positions = [p for p in positions if p >= 0]
    pos = min(positions) if positions else 0
    start = max(0, pos - 60)
    start = text.rfind(" ", 0, start) + 1 if start else 0
    end = min(len(text), start + room)
    end = text.rfind(" ", 0, end) if end < len(text) and " " in text[start:end] else end
    snippet = text[start:end].strip()
    return prefix + ("…" if start else "") + snippet + ("…" if end < len(text) else "")


def _load_reading() -> list[dict]:
    """1분 독해 — Part 7 지문과 Part 6 장문 공란을 지문→문제→정답으로."""
    rows: list[dict] = []
    for i, d in enumerate(load_extra_list("part7") or []):
        if not isinstance(d, dict):
            continue
        passages = [p for p in d.get("passages") or []
                    if isinstance(p, dict) and str(p.get("text", "")).strip()]
        if not passages:
            continue
        title = str(d.get("title", "")) or "Part 7 지문"
        for qi, q in enumerate(d.get("qs") or []):
            if not isinstance(q, dict):
                continue
            opts = [str(o) for o in q.get("opts") or []]
            a = str(q.get("a", ""))
            if not q.get("q") or not a or len(opts) < 2:
                continue
            excerpt = _reading_excerpt(passages, str(q.get("why", "")), a, str(q.get("q", "")))
            # 화면에는 어느 지문인지 라벨을 붙이지만, 영어 음성은 라벨을 빼고 읽습니다.
            spoken = re.sub(r"^지문[^:]*:\s*", "", excerpt)
            # 한국어 정답을 영어 음성으로 읽지 않습니다 — 영어 해설이 있으면 그 문장을 읽습니다.
            why = str(q.get("why", ""))
            answer_audio = a if re.search(r"[A-Za-z0-9]", a) else (why if re.search(r"[A-Za-z]", why) else "")
            rows.append(_row(
                key=f"reading:{i}:{qi}", question=str(q.get("q")), sentence=excerpt,
                opts=opts, a=a, why=str(q.get("why", "")), tag=str(d.get("type", "Part 7")),
                term=title, meaning=a, title_head=title, pair="",
                # 지문·정답을 영어 음성으로 읽어 줍니다 — 무음 영상은 메뉴 32 QC에서 제외됩니다.
                speak=(spoken, ""), speak_a=(answer_audio, "")))
    for i, d in enumerate(load_extra_list("part6") or []):
        if not isinstance(d, dict):
            continue
        text = str(d.get("text", ""))
        title = str(d.get("title", "")) or "Part 6 장문"
        sentences = [s.strip() for s in re.split(r"(?<=[.?!])\s+", text) if s.strip()]
        for b in d.get("blanks") or []:
            if not isinstance(b, dict):
                continue
            n, a = b.get("n", ""), str(b.get("a", ""))
            opts = [str(o) for o in b.get("opts") or []]
            mark = f"__({n})__"
            sentence = next((s for s in sentences if mark in s), text)
            if not a or len(opts) < 2 or mark not in sentence:
                continue
            rows.append(_row(
                key=f"part6:{i}:{n}", question=f"빈칸 ({n})에 들어갈 말은?",
                sentence=sentence.replace(mark, BLANK), target=BLANK,
                sentence_a=sentence.replace(mark, a), target_a=a,
                opts=opts, a=a, why=str(b.get("why", "")), tag="Part 6",
                term=title, meaning=a, title_head=title, pair=a,
                speak=("", _blank_speak(sentence)),
                speak_a=("", _blank_reveal(sentence, a))))
    return rows


def _load_lc() -> list[dict]:
    """LC 실전 — Part 3·4 대화·담화를 듣고 푸는 문제(스크립트는 음성으로만)."""
    rows: list[dict] = []
    for i, d in enumerate(load_extra_list("part34") or []):
        if not isinstance(d, dict):
            continue
        script = " ".join(str(x) for x in d.get("lines") or [] if str(x).strip())
        title = str(d.get("title", "")) or "LC 실전"
        for qi, q in enumerate(d.get("qs") or []):
            if not isinstance(q, dict):
                continue
            opts = [str(o) for o in q.get("opts") or []]
            a = str(q.get("a", ""))
            if not script or not q.get("q") or not a or len(opts) < 2:
                continue
            rows.append(_row(
                key=f"lc:{i}:{qi}", question=str(q.get("q")),
                note="🎧 대화·안내를 듣고 문제를 푸세요",
                opts=opts, a=a, why=str(q.get("why", "")), tag=str(d.get("kind", "LC")),
                term=title, meaning=a, title_head=title, pair="",
                speak=("", script), speak_a=("", "")))
    for i, d in enumerate(load_app_data_list("LC_TRAINING") or []):
        if not isinstance(d, dict):
            continue
        audio, a = str(d.get("audio", "")), str(d.get("a", ""))
        opts = [str(o) for o in d.get("opts") or []]
        if not audio or not a or len(opts) < 2:
            continue
        tag = str(d.get("tag", "")) or "LC 훈련"
        rows.append(_row(
            key=f"lc-training:{i}", question="이 질문에 알맞은 응답은?",
            note="🎧 질문을 듣고 알맞은 응답을 고르세요",
            opts=opts, a=a, why=str(d.get("why", "")), tr=str(d.get("ko", "")),
            tag=tag, term=tag, meaning=a, title_head=tag, pair="",
            speak=("", audio), speak_a=("", "")))
    return rows


def _load_collocations() -> list[dict]:
    """콜로케이션 — 뜻에 맞는 결합 표현을 고르는 퀴즈."""
    data = [d for d in (load_app_data_list("COLLOCATIONS") or []) if isinstance(d, dict)]
    data += [d for d in EXTRA_CONTENT.EXTRA_COLLOCATIONS if isinstance(d, dict)]
    pool = [str(d.get("phrase", "")) for d in data if str(d.get("phrase", ""))]
    rows: list[dict] = []
    for i, d in enumerate(data):
        phrase, ko = str(d.get("phrase", "")), str(d.get("ko", ""))
        ex, exko = str(d.get("ex", "")), str(d.get("exKo", ""))
        if not phrase or not ko or not ex:
            continue
        dist = _pick_distractors([p for p in pool if p != phrase], phrase, 3, i)
        opts = _shuffled_opts(phrase, dist, f"collo-{i}")
        blanked = _blank_word(ex, phrase.split()[0]) if phrase.split() else ""
        rows.append(_row(
            key=f"collo:{i}", question=f"‘{ko}’에 알맞은 콜로케이션은?",
            sentence=blanked or ex, target=BLANK if blanked else "",
            sentence_a=ex, target_a=phrase,
            opts=opts, a=phrase, why=f"{phrase} = {ko}", tr=exko, tag="콜로케이션",
            term=ko, meaning=phrase, title_head=f"{ko} 콜로케이션", pair=phrase,
            speak=("", ex), speak_a=("", ex)))
    return rows


def _load_speaking() -> list[dict]:
    """10초 말하기 — Speaking/Writing 프레임과 낭독·작문 드릴을 한 장 카드로."""
    rows: list[dict] = []
    for i, d in enumerate(load_extra_list("speakTemplates") or []):
        if not isinstance(d, dict):
            continue
        lines = [str(x) for x in d.get("lines") or [] if str(x).strip()]
        if not lines:
            continue
        # 긴 낭독문은 문장 단위로 나눠 카드에서 잘리지 않게 합니다.
        sentences = [s.strip() for s in re.split(r"(?<=[.?!])\s+", " ".join(lines)) if s.strip()]
        rows.append(_row(
            key=f"speak:tpl:{i}", term=str(d.get("ko", "")), sub=str(d.get("type", "")),
            meaning=str(d.get("type", "")), bullets=sentences[:4], tag="말하기",
            speak=(lines[0], lines[1] if len(lines) > 1 else "")))
    for i, d in enumerate(load_extra_list("writeTemplates") or []):
        if not isinstance(d, dict):
            continue
        steps = [str(x) for x in d.get("structure") or [] if str(x).strip()]
        sample = str(d.get("sample", ""))
        if not steps and not sample:
            continue
        bullets = steps[:3] + ([f"예시: {sample}"] if sample else [])
        rows.append(_row(
            key=f"speak:write:{i}", term=str(d.get("ko", "")), sub=str(d.get("type", "")),
            meaning=str(d.get("type", "")), bullets=bullets, tag="쓰기",
            speak=(sample, "")))
    for i, d in enumerate(load_extra_list("speakDrills") or []):
        if not isinstance(d, dict):
            continue
        text = str(d.get("text", ""))
        if not text:
            continue
        sentences = [s.strip() for s in re.split(r"(?<=[.?!])\s+", text) if s.strip()]
        rows.append(_row(
            key=f"speak:drill:{i}", term=str(d.get("ko", "")), sub=str(d.get("type", "")),
            meaning=str(d.get("type", "")), bullets=sentences[:3] + [str(d.get("tip", ""))], tag="낭독",
            speak=(text, "")))
    for i, d in enumerate(EXTRA_CONTENT.EXTRA_SPEAK_DRILLS):
        text = str(d.get("text", ""))
        sentences = [s.strip() for s in re.split(r"(?<=[.?!])\s+", text) if s.strip()]
        rows.append(_row(
            key=f"speak:extra:{i}", term=str(d.get("ko", "")), sub=str(d.get("type", "")),
            meaning=str(d.get("type", "")), bullets=sentences[:3] + [str(d.get("tip", ""))],
            tag="낭독", speak=(text, "")))
    for i, d in enumerate(load_extra_list("writeDrills") or []):
        if not isinstance(d, dict):
            continue
        sample = str(d.get("sample", ""))
        given = ", ".join(str(x) for x in d.get("given") or [])
        if not sample:
            continue
        rows.append(_row(
            key=f"speak:wd:{i}", term=str(d.get("ko", "")), sub=str(d.get("type", "")),
            meaning=str(d.get("type", "")),
            bullets=[f"주어진 단어: {given}", f"예시: {sample}"], tag="쓰기",
            speak=(sample, "")))
    return rows


def _load_word_families() -> list[dict]:
    """단어 가족 — 어근 하나로 명사·동사·형용사·부사를 함께 익히는 카드."""
    data = [d for d in (load_app_data_list("WORD_FAMILIES") or []) if isinstance(d, dict)]
    data += [d for d in EXTRA_CONTENT.EXTRA_WORD_FAMILIES if isinstance(d, dict)]
    rows: list[dict] = []
    for i, d in enumerate(data):
        root = str(d.get("root", ""))
        forms = [str(x) for x in d.get("forms") or [] if str(x).strip()]
        if not root or not forms:
            continue
        rows.append(_row(
            key=f"wordfam:{i}", term=root, sub="단어 가족", meaning=", ".join(forms),
            bullets=forms + ([str(d.get("ex", ""))] if d.get("ex") else []), tag="단어 가족",
            speak=(str(d.get("ex", "")), "")))
    return rows


KIND_LOADERS = {
    "confusables": _load_confusables,
    "grammar": _load_grammar_blanks,
    "numbers": _load_numbers,
    "traps": _load_traps,
    "minimal": _load_minimal,
    "dictation": _load_dictation,
    "bizmail": _load_bizmail,
    "drill": _load_drill,
    "strategy": _load_strategy,
    "wordparts": _load_wordparts,
    "sprint": _load_sprint,
    "conv": _load_conversation,
    "reading": _load_reading,
    "lc": _load_lc,
    "collo": _load_collocations,
    "speak": _load_speaking,
    "wordfam": _load_word_families,
}


def load_kind_rows(kind: str) -> list[dict]:
    """새 포맷 콘텐츠를 통일된 행 모양으로 로드합니다(없으면 빈 목록)."""
    fn = KIND_LOADERS.get(kind)
    if fn is None:
        return []
    try:
        rows = fn()
    except Exception as exc:   # 데이터가 깨져도 게시 도구 전체가 죽지 않게 합니다
        warn(f"{kind} 데이터를 읽지 못했습니다({exc}).")
        return []
    # 같은 항목이 사이트 데이터와 시즌 2 보강에 함께 있어도 한 번만 씁니다.
    seen: set[str] = set()
    out: list[dict] = []
    for row in rows:
        key = normalize_word(kind_row_key(row))
        if key and key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


# 새 포맷 레지스트리 — 슬라이드 칩·제목·설명·해시태그·중복 기록 키가 여기서 한 번에 나옵니다.
# layout: quiz2 = 「문제 → 정답」 2장, list1 = 한 장짜리 카드.
KIND_SPECS: dict[str, dict] = {
    "confusables": {
        "label": "혼동 어휘", "chip": "TOEIC 혼동 어휘 퀴즈", "layout": "quiz2",
        "category": "TOEIC 혼동 어휘", "desc_label": "TOEIC 혼동 어휘 퀴즈", "unit_word": "문제",
        "tags": ("혼동어휘", "헷갈리는영어"), "match": "혼동 어휘", "link": "/units/confusion.html",
        "footer": "헷갈리는 단어 쌍을 예문과 함께 — 사이트에서 무료로 → {link}",
    },
    "grammar": {
        "label": "문법 빈칸", "chip": "TOEIC 문법 빈칸 퀴즈", "layout": "quiz2",
        "category": "TOEIC 문법 빈칸", "desc_label": "TOEIC 문법 빈칸 퀴즈", "unit_word": "문제",
        "tags": ("TOEIC문법", "문법퀴즈"), "match": "문법 빈칸", "link": "/grammar/",
        "footer": "문법 교재 3단계와 연습 문제 — 사이트에서 무료로 → {link}",
    },
    "numbers": {
        "label": "숫자 듣기", "chip": "TOEIC 숫자 듣기 퀴즈", "layout": "quiz2",
        "category": "TOEIC 숫자 듣기", "desc_label": "TOEIC 숫자 듣기 퀴즈", "unit_word": "문제",
        "tags": ("TOEIC듣기", "숫자함정"), "match": "숫자 듣기", "link": "/guides/listening-numbers.html",
        "footer": "가격·날짜·전화번호 듣기 훈련 — 사이트에서 무료로 → {link}",
    },
    "traps": {
        "label": "Part 2 함정", "chip": "TOEIC Part 2 함정", "layout": "quiz2",
        "category": "TOEIC Part 2 함정", "desc_label": "TOEIC Part 2 함정 응답", "unit_word": "문제",
        "tags": ("TOEICPart2", "LC함정"), "match": "Part 2 함정", "link": "/guides/part-2-traps.html",
        "footer": "Part 2 함정 유형과 대응 전략 — 사이트에서 무료로 → {link}",
    },
    "minimal": {
        "label": "발음 비교", "chip": "TOEIC 발음 비교", "layout": "quiz2",
        "category": "TOEIC 발음 비교", "desc_label": "TOEIC 최소대립쌍 발음 비교", "unit_word": "문제",
        "tags": ("영어발음", "최소대립쌍"), "match": "발음 비교", "link": "/",
        "footer": "최소대립쌍 발음 비교 — 홈에서 무료로 → {link}",
    },
    "dictation": {
        "label": "받아쓰기", "chip": "TOEIC 받아쓰기 챌린지", "layout": "quiz2",
        "category": "TOEIC 받아쓰기", "desc_label": "TOEIC 받아쓰기 챌린지", "unit_word": "문장",
        "tags": ("영어받아쓰기", "TOEIC듣기"), "match": "받아쓰기", "link": "/",
        "footer": "받아쓰기 챌린지 — 홈에서 무료로 → {link}",
    },
    "bizmail": {
        "label": "비즈니스 이메일", "chip": "비즈니스 이메일 한 줄", "layout": "quiz2",
        "category": "비즈니스 이메일", "desc_label": "비즈니스 이메일 한 줄", "unit_word": "표현",
        "tags": ("비즈니스영어", "영어이메일"), "match": "비즈니스 이메일", "link": "/",
        "footer": "상황별 이메일 템플릿은 홈에서 무료로 → {link}",
    },
    "drill": {
        "label": "전치사·연결어", "chip": "TOEIC 전치사·연결어", "layout": "quiz2",
        "category": "TOEIC 전치사·연결어", "desc_label": "TOEIC 전치사·연결어 드릴", "unit_word": "문제",
        "tags": ("TOEIC전치사", "영어연결어"), "match": "전치사·연결어", "link": "/grammar/cheatsheet.html",
        "footer": "전치사·연결어 구분법 — 사이트에서 무료로 → {link}",
    },
    "strategy": {
        "label": "전략 가이드", "chip": "TOEIC 공략", "layout": "list1",
        "category": "TOEIC 공략", "desc_label": "TOEIC 공략", "unit_word": "개",
        "tags": ("TOEIC공략", "TOEIC팁"), "match": "TOEIC 공략", "link": "/guides/",
        "footer": "전략·공략 가이드 전문은 사이트에서 → {link}",
    },
    "wordparts": {
        "label": "어원", "chip": "TOEIC 어원 카드", "layout": "quiz2",
        "category": "TOEIC 어원", "desc_label": "TOEIC 어원 스토리 카드", "unit_word": "개",
        "tags": ("영어어원", "어원학습"), "match": "어원", "link": "/",
        "footer": "접두사·어근 어휘 카드는 홈에서 무료로 → {link}",
    },
    "sprint": {
        "label": "30일 스프린트", "chip": "30일 스프린트", "layout": "list1",
        "category": "TOEIC 30일 스프린트", "desc_label": "TOEIC 30일 스프린트", "unit_word": "개",
        "tags": ("TOEIC스프린트", "30일챌린지"), "match": "30일 스프린트", "link": "/",
        "footer": "30일 완주 커리큘럼은 홈의 「오늘의 학습」에서 → {link}",
    },
    "conv": {
        "label": "상황 회화", "chip": "TOEIC 상황 회화", "layout": "quiz2",
        "category": "TOEIC 상황 회화", "desc_label": "TOEIC 상황 회화", "unit_word": "문제",
        "tags": ("TOEIC회화", "영어회화"), "match": "상황 회화", "link": "/conversation/",
        "footer": "회화 교재 3단계 36과와 발음까지 — 사이트에서 무료로 → {link}",
    },
    "reading": {
        "label": "1분 독해", "chip": "TOEIC 1분 독해", "layout": "quiz2",
        "category": "TOEIC 1분 독해", "desc_label": "TOEIC 1분 독해", "unit_word": "문제",
        "tags": ("TOEIC독해", "Part7"), "match": "1분 독해", "link": "/guides/part-7-double-passage.html",
        "footer": "Part 7 복수 지문 공략과 지문 모음 — 사이트에서 무료로 → {link}",
    },
    "lc": {
        "label": "LC 실전", "chip": "TOEIC LC 실전", "layout": "quiz2",
        "category": "TOEIC LC 실전", "desc_label": "TOEIC LC 실전", "unit_word": "문제",
        "tags": ("TOEICLC", "토익듣기"), "match": "LC 실전", "link": "/guides/part-2-traps.html",
        "footer": "Part 2·3·4 듣기 전략 — 사이트에서 무료로 → {link}",
    },
    "collo": {
        "label": "콜로케이션", "chip": "TOEIC 콜로케이션", "layout": "quiz2",
        "category": "TOEIC 콜로케이션", "desc_label": "TOEIC 콜로케이션", "unit_word": "문제",
        "tags": ("TOEIC콜로케이션", "영어표현"), "match": "콜로케이션", "link": "/units/",
        "footer": "함께 쓰는 표현은 단어장에서 더 볼 수 있습니다 → {link}",
    },
    "speak": {
        "label": "10초 말하기", "chip": "TOEIC 말하기 프레임", "layout": "list1",
        "category": "TOEIC 말하기", "desc_label": "TOEIC 말하기 프레임", "unit_word": "개",
        "tags": ("TOEIC스피킹", "영어말하기"), "match": "10초 말하기", "link": "/conversation/",
        "footer": "상황별 회화 표현과 발음 — 사이트에서 무료로 → {link}",
    },
    "wordfam": {
        "label": "단어 가족", "chip": "TOEIC 단어 가족", "layout": "list1",
        "category": "TOEIC 단어 가족", "desc_label": "TOEIC 단어 가족", "unit_word": "개",
        "tags": ("TOEIC어휘", "단어가족"), "match": "단어 가족", "link": "/units/",
        "footer": "품사별 단어 가족은 단어장에서 더 볼 수 있습니다 → {link}",
    },
}


# 시리즈 해시태그 — 같은 시리즈 영상을 YouTube 에서 묶어 보기 위한 공통 태그입니다.
KIND_SERIES: dict[str, str] = {
    "confusables": "매일10초토익",
    "grammar": "토익문법3초",
    "numbers": "TOEICLC실전",
    "traps": "TOEICLC실전",
    "minimal": "영어발음",
    "dictation": "영어받아쓰기",
    "bizmail": "비즈니스영어",
    "drill": "토익문법3초",
    "strategy": "TOEIC공략",
    "wordparts": "어원으로외우기",
    "sprint": "30일스프린트",
    "conv": "회화한문장",
    "reading": "1분독해",
    "lc": "TOEICLC실전",
    "collo": "매일10초토익",
    "speak": "10초말하기",
    "wordfam": "단어가족",
}


def load_unit_info() -> dict:
    """UNITS 메타데이터(id -> {title, level, icon}) 파싱.

    UNITS 배열은 data/app-data.js 로 옮겨졌고, 예전에는 index.html 안에 있었습니다.
    두 곳을 모두 확인해 사이트 구조가 바뀌어도 유닛명·아이콘을 잃지 않습니다.
    """
    for candidate in (ROOT / "data" / "app-data.js", ROOT / "index.html"):
        if not candidate.exists():
            continue
        m = UNITS_BLOCK_RE.search(candidate.read_text(encoding="utf-8"))
        if not m:
            continue
        info = {}
        for em in UNIT_ENTRY_RE.finditer(m.group(1)):
            info[int(em.group(1))] = {"title": em.group(2), "level": em.group(3), "icon": em.group(4)}
        if info:
            return info
    return {}


# --------------------------------------------------------------------------- #
# 중복 게시 방지 — 사용한 단어·게시한 영상 기록 (posted.json)
# --------------------------------------------------------------------------- #
POSTED_VERSION = 1
# 숙어 숏폼은 유닛 번호가 없어 posted.json 의 words 키로 이 이름을 씁니다.
IDIOM_BUCKET = "idioms"
# 빈도순 기출 어휘 숏폼도 유닛 번호가 없어 별도 키를 씁니다.
FREQUENCY_BUCKET = "frequency"
# 동의어 치환 퀴즈 숏폼의 키입니다.
PARAPHRASE_BUCKET = "paraphrase"


def normalize_word(value: str) -> str:
    """단어 비교용 키(소문자·공백 정리)."""
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def load_posted() -> dict:
    """사용한 단어와 게시한 영상 기록을 읽습니다. 없으면 빈 기록을 돌려줍니다."""
    data: dict = {"version": POSTED_VERSION, "words": {}, "videos": {}, "kind_history": []}
    if not POSTED_FILE.exists():
        return data
    try:
        loaded = json.loads(POSTED_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        warn(f"중복 방지 기록을 읽지 못했습니다({exc}) — 빈 기록으로 시작합니다.")
        return data
    if not isinstance(loaded, dict):
        return data
    words = loaded.get("words")
    if isinstance(words, dict):
        data["words"] = {str(k): [str(x) for x in v] for k, v in words.items() if isinstance(v, list)}
    videos = loaded.get("videos")
    if isinstance(videos, dict):
        data["videos"] = {str(k): v for k, v in videos.items() if isinstance(v, dict)}
    history = loaded.get("kind_history")
    if isinstance(history, list):
        data["kind_history"] = [str(x) for x in history if str(x)]
    return data


def save_posted(data: dict) -> None:
    data["version"] = POSTED_VERSION
    data["updated_at"] = now_iso()
    POSTED_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


KIND_HISTORY_MAX = 20   # 최근 생성 종류 기록 길이 — 추천 회전에 씁니다


def record_content_created(bucket: int | str | None) -> None:
    """생성을 마친 콘텐츠 종류(UNIT 번호 포함)를 최근 이력 맨 앞에 기록합니다.

    새 포맷 종류 추천(메뉴 9·10)과 콘텐츠 자동 준비(kind=auto)가 이 이력을 보고
    최근에 만든 종류를 뒤로 미룹니다. 예전에는 '남은 콘텐츠가 가장 많은 종류'만 봐서
    데이터가 가장 많은 문법 빈칸이 매번 추천됐습니다 — 이 기록이 있으면 종류가
    돌려가며 추천됩니다.
    """
    if bucket is None:
        return
    key = str(bucket)
    data = load_posted()
    hist = [key] + [x for x in data.get("kind_history", []) if x != key]
    data["kind_history"] = hist[:KIND_HISTORY_MAX]
    save_posted(data)


def bootstrap_kind_history() -> list[str]:
    """이전에 만든 영상 메타(*.json)의 수정 시각 순으로 종류 이력을 복원합니다.

    kind_history 가 비어 있는 첫 실행에서 과거 생성물을 훑어 이력을 채웁니다.
    이렇게 하면 업그레이드 직후에도 추천이 과거에 만든 종류를 피해 돌아갑니다.
    """
    out: list[str] = []
    if not SHORTS_DIR.exists():
        return out
    for p in sorted(SHORTS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        kind = str(data.get("kind", "") or "") if isinstance(data, dict) else ""
        if kind and kind not in out:
            out.append(kind)
    return out[:KIND_HISTORY_MAX]


def recent_content_history() -> list[str]:
    """최근에 만든 콘텐츠 종류 키(최신이 앞) — 추천 종류 회전에 씁니다."""
    data = load_posted()
    hist = [str(x) for x in data.get("kind_history", []) if str(x)]
    if hist:
        return hist
    hist = bootstrap_kind_history()
    if hist:
        data["kind_history"] = hist
        save_posted(data)
    return hist


def rotation_rank(key: str, hist: list[str]) -> int:
    """회전 순위 — 아직 안 만든 종류(-1)가 먼저, 그 뒤로 오래 안 만든 순."""
    try:
        return hist.index(key)
    except ValueError:
        return -1


def posted_label(key: str) -> str:
    """posted.json 의 words 키를 사람이 읽는 이름으로 (숫자면 UNIT n)."""
    key = str(key)
    if key.isdigit():
        return f"UNIT {key}"
    if key == IDIOM_BUCKET:
        return "숙어"
    if key == FREQUENCY_BUCKET:
        return "빈도 어휘"
    if key == PARAPHRASE_BUCKET:
        return "동의어 치환"
    if key in KIND_SPECS:
        return KIND_SPECS[key]["label"]
    return key


def posted_words_for_unit(unit_no: int | str) -> set[str]:
    """해당 유닛(또는 숙어 같은 키)에서 이미 사용한 단어 키 집합."""
    return {normalize_word(w) for w in load_posted()["words"].get(str(unit_no), [])}


def mark_words_posted(unit_no: int | str | None, words: list[str]) -> int:
    """단어를 사용 기록에 추가하고 새로 추가된 개수를 돌려줍니다."""
    if unit_no is None or not words:
        return 0
    data = load_posted()
    bucket = data["words"].setdefault(str(unit_no), [])
    known = {normalize_word(x) for x in bucket}
    added = 0
    for word in words:
        key = normalize_word(word)
        if key and key not in known:
            bucket.append(key)
            known.add(key)
            added += 1
    if added:
        save_posted(data)
    return added


def video_fingerprint(video: Path) -> str:
    """영상 파일 내용 해시(같은 파일 재게시 판별용)."""
    digest = hashlib.sha256()
    with video.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def posted_platforms(video: Path) -> dict:
    """이 영상(내용 기준)을 이미 게시한 플랫폼 딕셔너리."""
    try:
        record = load_posted()["videos"].get(video_fingerprint(video))
    except OSError:
        return {}
    if not record:
        return {}
    platforms = record.get("platforms")
    return platforms if isinstance(platforms, dict) else {}


def filter_posted_platforms(video: Path, platforms: list[str]) -> tuple[list[str], list[str]]:
    """이미 게시한 플랫폼을 제외한 (남은 플랫폼, 건너뛸 플랫폼)을 돌려줍니다."""
    done = posted_platforms(video)
    if not done:
        return list(platforms), []
    remaining = [p for p in platforms if p not in done]
    skipped = [p for p in platforms if p in done]
    return remaining, skipped


def mark_video_posted(video: Path, platform: str, url: str = "") -> None:
    """영상 내용 해시와 함께 플랫폼별 게시 기록을 남깁니다."""
    try:
        fingerprint = video_fingerprint(video)
    except OSError:
        return
    try:
        rel = str(video.relative_to(PROMO))
    except ValueError:
        rel = str(video)
    data = load_posted()
    record = data["videos"].setdefault(fingerprint, {"path": rel, "platforms": {}})
    record.setdefault("platforms", {})
    entry = record["platforms"].setdefault(platform, {"count": 0})
    entry["count"] = int(entry.get("count", 0)) + 1
    entry["last_posted_at"] = now_iso()
    if url:
        entry["last_url"] = url
    record["path"] = rel
    record["last_posted_at"] = entry["last_posted_at"]
    save_posted(data)


def show_posted_menu() -> None:
    """사용한 단어·게시한 영상(중복 방지) 기록을 출력합니다."""
    data = load_posted()
    words = data["words"]
    videos = data["videos"]
    log(f"\n🔁 중복 게시 방지 기록 · {POSTED_FILE.name}")
    if not words and not videos:
        log("  아직 기록이 없습니다. 쇼츠를 생성하거나 게시하면 자동으로 쌓입니다.")
        return
    total_words = sum(len(v) for v in words.values())
    log(f"  사용한 단어 {total_words}개 · 게시한 영상 {len(videos)}개")
    for unit in sorted(words, key=lambda u: int(u) if str(u).isdigit() else 0):
        items = words[unit]
        if not items:
            continue
        preview = ", ".join(items[:8]) + (" …" if len(items) > 8 else "")
        log(f"  {posted_label(unit)}: {len(items)}개 — {preview}")
    for record in sorted(videos.values(), key=lambda r: r.get("last_posted_at", ""), reverse=True)[:10]:
        platforms = ", ".join(sorted((record.get("platforms") or {}).keys())) or "-"
        log(f"  영상: {record.get('path', '')} · {platforms} · {record.get('last_posted_at', '')}")


def reset_posted(target: str = "all") -> None:
    """중복 방지 기록을 초기화합니다(target=all · UNIT 번호 · idioms · frequency · paraphrase · 새 포맷 종류 이름)."""
    data = load_posted()
    target = str(target or "all").strip().lower()
    if target in ("all", "전체", "*"):
        save_posted({"words": {}, "videos": {}, "kind_history": []})
        ok("중복 방지 기록을 모두 초기화했습니다.")
        return
    if target in data["words"]:
        if not data["words"][target]:
            warn(f"{posted_label(target)} 의 기록이 없습니다.")
            return
        data["words"][target] = []
        save_posted(data)
        ok(f"{posted_label(target)} 기록을 초기화했습니다.")
        return
    if target in KIND_SPECS:
        data["words"][target] = []
        save_posted(data)
        ok(f"{KIND_SPECS[target]['label']} 기록을 초기화했습니다.")
        return
    if target.isdigit():
        warn(f"UNIT {target} 의 단어 기록이 없습니다.")
        return
    warn("초기화 대상은 all, UNIT 번호, idioms, frequency, paraphrase, 새 포맷 종류 이름"
         "(예: confusables · grammar · sprint)입니다.")


def content_inventory() -> list[dict]:
    """종류별 전체·사용·남은 수량 — posted.json 의 사용 기록과 데이터 파일을 대조합니다."""
    posted = load_posted()["words"]
    rows = []

    unit_total = unit_used = 0
    for i in range(1, 31):
        words = load_unit_words(i) or []
        unit_total += len(words)
        unit_used += min(len(posted.get(str(i), [])), len(words))
    rows.append({"key": "unit", "label": "단어", "total": unit_total, "used": unit_used})

    idioms = load_idioms() or []
    rows.append({"key": IDIOM_BUCKET, "label": "숙어", "total": len(idioms),
                 "used": min(len(posted.get(IDIOM_BUCKET, [])), len(idioms))})

    freq = load_frequency() or []
    rows.append({"key": FREQUENCY_BUCKET, "label": "빈도 어휘", "total": len(freq),
                 "used": min(len(posted.get(FREQUENCY_BUCKET, [])), len(freq))})

    paras = load_paraphrase() or []
    rows.append({"key": PARAPHRASE_BUCKET, "label": "동의어 치환", "total": len(paras),
                 "used": min(len(posted.get(PARAPHRASE_BUCKET, [])), len(paras))})

    for kind, spec in KIND_SPECS.items():
        kind_rows = load_kind_rows(kind)
        # 데이터가 줄어도 사용 수가 전체보다 커지지 않게 맞춥니다(단어 집계와 같은 규칙).
        rows.append({"key": kind, "label": spec["label"], "total": len(kind_rows),
                     "used": min(len(posted.get(kind, [])), len(kind_rows))})

    for r in rows:
        r["remaining"] = max(0, r["total"] - r["used"])
    return rows


def remain_bar(used: int, total: int, width: int = 8) -> str:
    """사용량 막대(■/□) — 남은 콘텐츠 비율을 한눈에 보여 줍니다."""
    if total <= 0:
        return "□" * width
    filled = int(round(width * min(1.0, used / total)))
    return "■" * filled + "□" * (width - filled)


def print_remaining(highlight: str | None = None) -> None:
    """생성·게시 뒤에 남은 콘텐츠를 한눈에 보여 줍니다(중복 방지 기록 기준)."""
    rows = content_inventory()
    log("\n📊 남은 콘텐츠 (중복 방지 기록 기준)")
    for r in rows:
        if highlight == r["key"]:
            mark = "   ← 이번"
        elif r["total"] and r["remaining"] == 0:
            mark = "   ← 소진(초기화 필요)"
        else:
            mark = ""
        bar = remain_bar(r["used"], r["total"])
        log(f"   · {r['label']:<7} {r['used']:>4} / {r['total']:<4} 사용 · 남음 {r['remaining']:<4} {bar}{mark}")
    total = sum(r["total"] for r in rows)
    remaining = sum(r["remaining"] for r in rows)
    log(f"   · {'합계':<7} {total - remaining:>4} / {total:<4} 사용 · 남음 {remaining}")
    if remaining == 0:
        warn("모든 콘텐츠를 사용했습니다 — 새 콘텐츠를 만들거나 --reset-posted 로 초기화하세요.")


def resolve_video(args) -> Path | None:
    if args.video:
        p = Path(args.video)
        if not p.is_absolute():
            p = PROMO / p
        if not p.exists():
            sys.exit(f"영상을 찾을 수 없습니다: {p}")
        return p
    if SHORTS_DIR.exists():
        vids = sorted(SHORTS_DIR.glob("*.mp4"), key=lambda f: f.stat().st_mtime, reverse=True)
        if vids:
            return vids[0]
    sys.exit(
        "영상이 없습니다. --video 로 지정하거나 assets/shorts/ 폴더에 mp4 를 넣어 주세요.\n"
        "예: python publish.py --video assets/shorts/unit01.mp4 --unit 1"
    )


def load_video_meta(video: Path) -> dict | None:
    """make_shorts.py 가 영상 옆에 남긴 메타(*.json)를 읽습니다. 없으면 None."""
    side = video.with_suffix(".json")
    if not side.exists():
        return None
    try:
        data = json.loads(side.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def sidecar_for(args) -> dict | None:
    """영상 메타를 찾습니다 — --video 가 있으면 그 영상, 없으면 최근 영상(resolve_video 와 같은 순서)."""
    raw = getattr(args, "video", None)
    if raw:
        p = Path(raw)
        return load_video_meta(p if p.is_absolute() else PROMO / p)
    if SHORTS_DIR.exists():
        vids = sorted(SHORTS_DIR.glob("*.mp4"), key=lambda f: f.stat().st_mtime, reverse=True)
        if vids:
            return load_video_meta(vids[0])
    return None


def find_unit_row(unit_no: int | None, term: str) -> list | None:
    """단어 데이터에서 같은 항목을 찾습니다(영상 메타에는 IPA가 없어 원본으로 보강)."""
    if not unit_no:
        return None
    key = normalize_word(term)
    for row in (load_unit_words(unit_no) or []):
        if normalize_word(row[0]) == key:
            return row
    return None


def vocab_entries(unit_no: int | None, items: list) -> list[dict]:
    """영상 메타 항목을 단어장 원본으로 보강한 설명용 목록으로 만듭니다.

    메타에는 IPA가 빠져 있을 수 있어 같은 단어를 data/unitNN.js 에서 다시 찾아 채웁니다.
    """
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        term = str(it.get("term", "")).strip()
        if not term:
            continue
        row = find_unit_row(unit_no, term)
        out.append({
            "term": (row[0] if row else term) or term,
            "ipa": ((row[1] if row else "") or it.get("ipa", "")) or "",
            "meaning": ((row[3] if row else "") or it.get("meaning", "")) or "",
            "example": ((row[4] if row else "") or it.get("example", "")) or "",
            "translation": ((row[5] if row else "") or it.get("translation", "")) or "",
        })
    return out


def brand_title(head: str, category: str) -> str:
    """게시 제목 공통 뼈대 — {핵심} | {종류 라벨} | toeic.monster.

    유닛·숙어·빈도·퀴즈 제목이 모두 이 구조를 써서, 목록에서 한 종류만 형식이 다르지 않습니다.
    """
    return f"{head} | {category} | toeic.monster"


def vocab_title(entries: list[dict], unit_no: int | None, unit_info: dict) -> str:
    """단어 영상 제목 — 첫 단어 + 나머지 개수 (숙어·빈도 영상 제목과 같은 형식)."""
    terms = [e["term"] for e in entries if e.get("term")]
    unit_label = f"UNIT {unit_no} {unit_info.get('title', '')}".strip() if unit_no else ""
    category = f"TOEIC 필수 어휘 {unit_label}".strip()
    if not terms:
        return f"{category} | toeic.monster"
    head = f"{terms[0]} 뜻과 예문" if len(terms) == 1 else f"{terms[0]} 외 단어 {len(terms) - 1}개"
    return brand_title(head, category)


def site_link(site_url: str, path: str = "", campaign: str = "shorts") -> str:
    """사이트 링크에 UTM 태그를 붙입니다 — 어떤 숏폼이 실제 사이트 방문을 만드는지 추적하기 위함.

    utm_campaign 은 콘텐츠 종류(unit/idioms/frequency/paraphrase)로 구분해,
    사이트 분석 도구에서 종류별 유입 효과를 바로 비교할 수 있습니다.
    """
    base = str(site_url or "https://toeic.monster/").rstrip("/")
    if path and path != "/":
        base += path if path.startswith("/") else "/" + path
    else:
        base += "/"
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}utm_source=shorts&utm_medium=social&utm_campaign={campaign}"


def fmt_ipa(ipa: str) -> str:
    """IPA 표기 — 원본이 /…/ 또는 […] 로 이미 감싸져 있으면 그대로, 아니면 [ ] 로 감쌉니다."""
    ipa = str(ipa or "").strip()
    if not ipa:
        return ""
    if ipa.startswith(("[", "/")):
        return f" {ipa}"
    return f" [{ipa}]"


def vocab_desc(entries: list[dict], site_url: str, unit_label: str = "") -> str:
    """단어 영상 설명 — 영상에 들어간 단어를 발음·뜻·예문과 함께 모두 적습니다.

    숏폼 설명은 검색 노출과 다시 보기 모두에 쓰이므로, 제목에 못 넣은 나머지 단어를
    여기서 살립니다(숙어·빈도·퀴즈 설명과 같은 형식).
    """
    rows = [e for e in entries if e.get("term")]
    head = f"TOEIC 필수 어휘 {len(rows)}개" if len(rows) > 1 else "TOEIC 필수 어휘"
    if unit_label:
        head += f" · {unit_label}"
    lines = [head, ""]
    for i, e in enumerate(rows, 1):
        ipa = fmt_ipa(e.get("ipa", ""))
        lines.append(f"{i}. {e['term']}{ipa} — {e.get('meaning', '')}")
        if e.get("example"):
            lines.append(f"   {e['example']}")
        if e.get("translation"):
            lines.append(f"   {e['translation']}")
    lines.append("")
    lines.append(f"발음·예문으로 외우는 TOEIC 보카 1,000 → {site_link(site_url, '', 'unit')}")
    return "\n".join(lines)


def idioms_title(items: list) -> str:
    """숙어 영상 제목 — 첫 표현 + 나머지 개수."""
    terms = [str(it.get("term", "")).strip() for it in items if str(it.get("term", "")).strip()]
    if not terms:
        return "TOEIC 빈출 숙어 | toeic.monster"
    head = f"{terms[0]} 뜻과 예문" if len(terms) == 1 else f"{terms[0]} 외 숙어 {len(terms) - 1}개"
    return brand_title(head, "TOEIC 빈출 숙어")


def idioms_desc(items: list, site_url: str) -> str:
    """숙어 영상 설명 — 영상에 들어간 표현을 뜻·예문과 함께 모두 적습니다.

    숏폼 설명은 검색 노출과 다시 보기 모두에 쓰이므로, 제목에 못 넣은 나머지 표현을 여기서 살립니다.
    """
    terms = [it for it in items if str(it.get("term", "")).strip()]
    lines = [f"TOEIC 빈출 숙어 {len(terms)}개" if len(terms) > 1 else "TOEIC 빈출 숙어", ""]
    for i, it in enumerate(terms, 1):
        lines.append(f"{i}. {it.get('term', '')} — {it.get('meaning', '')}")
        if it.get("example"):
            lines.append(f"   {it['example']}")
        if it.get("translation"):
            lines.append(f"   {it['translation']}")
    lines.append("")
    lines.append(f"빈출 구동사·숙어와 발음까지 → {site_link(site_url, '/units/idioms.html', 'idioms')}")
    return "\n".join(lines)


def freq_title(items: list) -> str:
    """빈도 어휘 영상 제목 — 첫 표제어 + 나머지 개수."""
    terms = [str(it.get("term", "")).strip() for it in items if str(it.get("term", "")).strip()]
    if not terms:
        return "TOEIC 빈출 어휘 | toeic.monster"
    head = f"{terms[0]} 뜻과 예문" if len(terms) == 1 else f"{terms[0]} 외 빈출 어휘 {len(terms) - 1}개"
    return brand_title(head, "TOEIC 빈출 어휘")


def freq_desc(items: list, site_url: str) -> str:
    """빈도 어휘 영상 설명 — 표제어를 발음·뜻·예문과 함께 모두 적습니다."""
    rows = [it for it in items if str(it.get("term", "")).strip()]
    lines = [f"TOEIC 빈출 어휘 {len(rows)}개" if len(rows) > 1 else "TOEIC 빈출 어휘", ""]
    for i, it in enumerate(rows, 1):
        ipa = fmt_ipa(it.get("ipa", ""))
        lines.append(f"{i}. {it.get('term', '')}{ipa} — {it.get('meaning', '')}")
        if it.get("example"):
            lines.append(f"   {it['example']}")
        if it.get("translation"):
            lines.append(f"   {it['translation']}")
    lines.append("")
    lines.append(f"빈출 어휘 200선과 발음까지 → {site_link(site_url, '/units/frequency.html', 'frequency')}")
    return "\n".join(lines)


def quiz_title(items: list) -> str:
    """동의어 치환 퀴즈 제목 — 첫 문제의 「표적어 ≈ 정답」과 나머지 문제 수."""
    first = next((it for it in items if str(it.get("term", "")).strip()), None)
    if not first:
        return "TOEIC 동의어 치환 퀴즈 | toeic.monster"
    head = f"{first.get('term', '')}와 뜻이 가장 가까운 표현은?"
    if len(items) == 1:
        return brand_title(head, "TOEIC 동의어 치환 퀴즈")
    return brand_title(f"{head} 외 동의어 치환 {len(items) - 1}문제", "TOEIC 동의어 치환 퀴즈")


def quiz_desc(items: list, site_url: str, kind: str = "paraphrase") -> str:
    """퀴즈 설명 — 영상에 들어간 문제를 보기·정답·해설까지 그대로 적습니다.

    숏폼은 정답을 영상 안에서만 보여 주므로, 설명란에도 같은 내용을 남겨 다시 보기를 돕습니다.
    동의어 치환과 새 포맷(혼동 어휘·문법 빈칸 등)이 같은 모양을 씁니다.
    """
    spec = KIND_SPECS.get(kind, {})
    label = spec.get("desc_label", "TOEIC 동의어 치환 퀴즈")
    unit_word = spec.get("unit_word", "문제")
    rows = [it for it in items if str(it.get("term", "")).strip()]
    lines = [f"{label} {len(rows)}{unit_word}" if len(rows) > 1 else label, ""]
    letters = "ABCD"
    for i, it in enumerate(rows, 1):
        question = str(it.get("question", "")).strip()
        example = str(it.get("example", "")).strip()
        if example:
            lines.append(f"Q{i}. {example}")
            if question:
                lines.append(f"   {question}")
        elif question:
            lines.append(f"Q{i}. {question}")
        else:
            lines.append(f"Q{i}.")
        if it.get("ko"):
            lines.append(f"   해석: {it['ko']}")
        opts = [str(o) for o in (it.get("options") or [])]
        if opts:
            lines.append("   " + " / ".join(f"{letters[j]}. {o}" for j, o in enumerate(opts[:4])))
        ans = str(it.get("meaning", ""))
        # 영상의 정답 위치(A~D)와 설명이 어긋나지 않도록 실제 보기 순서에서 정답 문자를 찾습니다.
        letter = f"{letters[opts.index(ans)]}. " if ans in opts[:4] else ""
        lines.append(f"   정답: {letter}{ans}")
        if it.get("translation"):
            lines.append(f"   해설: {it['translation']}")
        lines.append("")
    if kind in KIND_SPECS:
        link = site_link(site_url, str(spec.get("link", "/")), kind)
        lines.append(str(spec.get("footer", "")).format(link=link))
    else:
        lines.append(f"같은 유형 200문제 — 홈의 「동의어 치환 훈련」에서 → {site_link(site_url, '/', 'paraphrase')}")
    return "\n".join(lines)


def list_desc(items: list, site_url: str, kind: str) -> str:
    """리스트형(전략 가이드·스프린트) 설명 — 카드 내용을 목록으로 풀어 적습니다."""
    spec = KIND_SPECS.get(kind, {})
    label = spec.get("desc_label", kind)
    unit_word = spec.get("unit_word", "개")
    rows = [it for it in items if str(it.get("term", "")).strip()]
    lines = [f"{label} {len(rows)}{unit_word}" if len(rows) > 1 else label, ""]
    for i, it in enumerate(rows, 1):
        lines.append(f"{i}. {it.get('title_head') or it.get('term', '')}")
        if it.get("meaning"):
            lines.append(f"   {it['meaning']}")
        for b in (it.get("bullets") or [])[:4]:
            lines.append(f"   · {b}")
        lines.append("")
    link = site_link(site_url, str(spec.get("link", "/")), kind)
    lines.append(str(spec.get("footer", "")).format(link=link))
    return "\n".join(lines)


def kind_desc(items: list, site_url: str, kind: str) -> str:
    """새 포맷 설명 — 레이아웃에 맞춰 퀴즈형/리스트형 설명을 고릅니다."""
    layout = KIND_SPECS.get(kind, {}).get("layout", "quiz2")
    return list_desc(items, site_url, kind) if layout == "list1" else quiz_desc(items, site_url, kind)


def kind_title(kind: str, items: list) -> str:
    """새 포맷 제목 — 첫 항목의 제목 머리 + 나머지 개수."""
    spec = KIND_SPECS.get(kind, {})
    label = str(spec.get("category", kind))
    unit_word = str(spec.get("unit_word", "개"))
    rows = [it for it in items if str(it.get("term", "")).strip()]
    if not rows:
        return f"{label} | toeic.monster"
    first = rows[0]
    head = str(first.get("title_head") or first.get("term", "")).strip()
    # 과거 사이드카에도 정답이 들어 있을 수 있어 생성 시점이 아니라 게시 시점에 보호합니다.
    # 모든 영상이 같은 제목이면 피드에서 구분되지 않으므로, 정답을 숨기는 문구 안에서
    # 첫 항목을 기준으로 제목을 돌려 씁니다.
    seed = str(first.get("term") or first.get("tag") or first.get("question") or "")
    if kind == "numbers":
        variants = ("숫자를 듣고 맞혀 보세요", "가격·시간·번호, 들리나요?",
                    "LC 숫자 듣기 3초 퀴즈", "들리는 숫자를 골라 보세요")
        head = variants[sum(map(ord, seed)) % len(variants)]
    elif kind == "dictation":
        variants = ("들리는 문장을 써 보세요", "받아쓰기, 이 문장 들리나요?",
                    "귀로 듣고 그대로 써 보기", "3초 받아쓰기 챌린지")
        head = variants[sum(map(ord, seed)) % len(variants)]
    elif kind == "confusables":
        # 쌍 이름(affect / effect)은 보기에 둘 다 있어 정답을 좁힙니다 — 중립 문구를 씁니다.
        # 다만 모든 영상이 같은 문구면 피드에서 구분되지 않으므로(메뉴 33 이 잡아냅니다),
        # 첫 항목으로 고정 배정해 영상끼리 제목이 겹치지 않게 합니다.
        variants = ("혼동 어휘 빈칸에 들어갈 말은?", "혼동 어휘, 뜻으로 구분하기",
                    "헷갈리는 혼동 어휘 3초 퀴즈", "혼동 어휘, 예문으로 구분하기")
        head = variants[sum(map(ord, seed)) % len(variants)]
    elif kind == "grammar":
        # 문제 주제로 제목을 바꿔 영상끼리 구분되게 합니다(전부 같은 제목이면 클릭률이 떨어짐).
        topic = re.sub(r"^\d+\s*과\s*", "", str(first.get("tag") or "").strip()) or "문법"
        head = f"{topic} 3초 퀴즈"
    elif kind == "drill":
        # title_head 가 정답 단어(예: Despite)라 제목에 그대로 쓰면 정답이 드러납니다.
        topic = str(first.get("tag") or "").strip() or "전치사·연결어"
        head = "전치사 3초 퀴즈" if topic == "전치사" else f"{topic} 연결어 3초 퀴즈"
    elif kind == "traps":
        head = f"{head} 알맞은 응답은?"
    elif kind == "wordparts":
        head = f"{head} 어원 퀴즈"
    if len(rows) > 1:
        head = f"{head} 외 {len(rows) - 1}{unit_word}"
    return brand_title(head, label)


def kind_row_key(row: dict) -> str:
    """새 포맷 행의 중복 방지 키 — 행의 key(가이드 slug 포함)를 우선 씁니다.

    표시용 term 은 절 제목처럼 여러 가이드에서 겹칠 수 있어(예: "예문으로 확인하기" 가 8번),
    term 으로 중복을 판단하면 같은 제목의 다른 절이 영원히 "이미 사용됨" 으로 빠집니다(79개 중 10개).
    key 는 종류별로 유일합니다.
    """
    return str(row.get("key") or row.get("term") or "")


def kind_row_item(kind: str, row: dict) -> dict:
    """통일된 행 → 사이드카와 같은 설명용 항목."""
    return {
        "term": row.get("term", ""), "meaning": row.get("meaning", ""),
        "example": row.get("example", ""), "translation": row.get("translation", ""),
        "ko": row.get("ko", ""), "options": list(row.get("opts") or []),
        "question": row.get("question", ""), "tag": row.get("tag", ""),
        "title_head": row.get("title_head", ""), "sub": row.get("sub", ""),
        "bullets": list(row.get("bullets") or []), "note": row.get("note", ""),
    }


def build_meta(cfg: dict, args) -> dict:
    """제목/설명/해시태그 생성.

    우선순위: ① 영상 옆 메타(*.json · make_shorts.py 기록) → ② `--unit` 자동 생성
    → ③ `--idioms` 자동 생성 → ③' `--frequency` 자동 생성 → ④ 설정 기본값.
    ①을 먼저 보는 이유: 생성기가 기록한 항목이 실제로 영상에 들어 있어서, 남은 목록에서
    무작위로 고르는 예전 방식과 달리 제목·설명이 영상 내용과 어긋나지 않습니다.
    """
    title = args.title
    desc = args.desc
    unit_info = {}
    chosen_word: str | None = None
    word_bucket: int | str | None = None  # 중복 기록 버킷 — UNIT 번호 / idioms / frequency / paraphrase
    kind = ""  # 콘텐츠 종류 — 종류별 해시태그·UTM 캠페인에 사용
    site_url = cfg.get("site_url", "https://toeic.monster/")

    saved = sidecar_for(args)
    items = saved.get("items") if isinstance(saved, dict) else None
    if items:
        kind = str(saved.get("kind"))
        word_bucket = kind or None   # 남은 콘텐츠 표시에서 이번 종류를 강조하는 용도
        if kind == "idioms":
            title = title or idioms_title(items)
            desc = desc or idioms_desc(items, site_url)
        elif kind == "frequency":
            title = title or freq_title(items)
            desc = desc or freq_desc(items, site_url)
        elif kind == "paraphrase":
            title = title or quiz_title(items)
            desc = desc or quiz_desc(items, site_url)
        elif kind in KIND_SPECS:
            title = title or kind_title(kind, items)
            desc = desc or kind_desc(items, site_url, kind)
        else:
            unit_no = saved.get("unit") if isinstance(saved.get("unit"), int) else None
            unit_info = load_unit_info().get(unit_no, {}) if unit_no else {}
            entries = vocab_entries(unit_no, items)
            unit_label = f"UNIT {unit_no} {unit_info.get('title', '')}".strip()
            title = title or vocab_title(entries, unit_no, unit_info)
            desc = desc or vocab_desc(entries, site_url, unit_label)
    elif args.unit:
        kind = "unit"
        unit_info = load_unit_info().get(args.unit, {})
        words = load_unit_words(args.unit)
        if words:
            pool = words
            if not getattr(args, "allow_repeat", False):
                used = posted_words_for_unit(args.unit)
                remaining = [x for x in words if normalize_word(x[0]) not in used]
                if remaining:
                    if len(remaining) < len(words):
                        log(f"   중복 방지: UNIT {args.unit} 단어 {len(words) - len(remaining)}개 제외, "
                            f"{len(remaining)}개 중에서 선택")
                    pool = remaining
                elif used:
                    warn(f"UNIT {args.unit} 단어를 모두 사용했습니다 — --allow-repeat 또는 "
                         f"--reset-posted 로 초기화할 수 있습니다. 전체 단어에서 선택합니다.")
            w = random.choice(pool)
            chosen_word = w[0]
            word_bucket = args.unit
            entries = [{"term": w[0], "ipa": w[1], "meaning": w[3],
                        "example": w[4], "translation": w[5]}]
            unit_label = f"UNIT {args.unit} {unit_info.get('title', '')}".strip()
            if not title:
                title = vocab_title(entries, args.unit, unit_info)
            if not desc:
                desc = vocab_desc(entries, site_url, unit_label)
        elif not title:
            warn(f"UNIT {args.unit} 데이터를 읽지 못해 기본 제목을 사용합니다.")
    elif getattr(args, "idioms", False):
        kind = "idioms"
        # 영상 메타가 없는 오래된 영상이나 직접 만든 영상을 위한 폴백입니다.
        rows = load_idioms() or []
        pool = rows
        if rows and not getattr(args, "allow_repeat", False):
            used = posted_words_for_unit(IDIOM_BUCKET)
            remaining = [r for r in rows if normalize_word(r[0]) not in used]
            if remaining:
                pool = remaining
        if pool:
            r = random.choice(pool)
            one = {"term": r[0], "meaning": r[1], "example": r[2], "translation": r[3]}
            chosen_word, word_bucket = one["term"], IDIOM_BUCKET
            title = title or idioms_title([one])
            desc = desc or idioms_desc([one], site_url)
        elif not title:
            warn("숙어 데이터를 읽지 못해 기본 제목을 사용합니다.")
    elif getattr(args, "frequency", False):
        kind = "frequency"
        # 영상 메타가 없는 영상을 위한 폴백 — 빈도순 기출 어휘에서 남은 항목 중 하나를 고릅니다.
        rows = load_frequency() or []
        pool = rows
        if rows and not getattr(args, "allow_repeat", False):
            used = posted_words_for_unit(FREQUENCY_BUCKET)
            remaining = [r for r in rows if normalize_word(r[0]) not in used]
            if remaining:
                pool = remaining
        if pool:
            r = random.choice(pool)
            one = {"term": r[0], "ipa": r[1], "meaning": r[3], "example": r[4], "translation": r[5]}
            chosen_word, word_bucket = one["term"], FREQUENCY_BUCKET
            title = title or freq_title([one])
            desc = desc or freq_desc([one], site_url)
        elif not title:
            warn("빈도 어휘 데이터를 읽지 못해 기본 제목을 사용합니다.")
    elif getattr(args, "paraphrase", False):
        kind = "paraphrase"
        # 영상 메타가 없는 퀴즈 영상을 위한 폴백 — 동의어 치환에서 남은 항목 중 하나를 고릅니다.
        rows = load_paraphrase() or []
        pool = [r for r in rows if str(r.get("prompt", "")).strip()]
        if pool and not getattr(args, "allow_repeat", False):
            used = posted_words_for_unit(PARAPHRASE_BUCKET)
            remaining = [r for r in pool if normalize_word(parse_target(r["prompt"])) not in used]
            if remaining:
                pool = remaining
        if pool:
            r = random.choice(pool)
            one = quiz_item_from(r)
            chosen_word, word_bucket = one["term"], PARAPHRASE_BUCKET
            title = title or quiz_title([one])
            desc = desc or quiz_desc([one], site_url)
        elif not title:
            warn("동의어 치환 데이터를 읽지 못해 기본 제목을 사용합니다.")
    elif str(getattr(args, "kind", "") or "") in KIND_SPECS:
        kind = str(args.kind)
        # 영상 메타가 없는 새 포맷 영상을 위한 폴백 — 해당 종류에서 남은 항목 중 하나를 고릅니다.
        rows = load_kind_rows(kind) or []
        pool = rows
        if rows and not getattr(args, "allow_repeat", False):
            used = posted_words_for_unit(kind)
            remaining = [r for r in rows if normalize_word(kind_row_key(r)) not in used]
            if remaining:
                pool = remaining
        if pool:
            chosen = (min(pool, key=lambda r: int(re.search(r"\d+", str(r.get("term", ""))).group()))
                      if kind == "sprint" else random.choice(pool))
            one = kind_row_item(kind, chosen)
            chosen_word, word_bucket = one["term"], kind
            title = title or kind_title(kind, [one])
            desc = desc or kind_desc([one], site_url, kind)
        elif not title:
            warn(f"{KIND_SPECS[kind]['label']} 데이터를 읽지 못해 기본 제목을 사용합니다.")

    title = (title or cfg.get("default_title", "TOEIC 필수 어휘 | toeic.monster")).strip()[:100]
    desc = (desc or cfg.get("default_description", "")).strip()
    if desc and args.desc is None:
        desc += "\n\n무료 복습은 채널 프로필의 toeic.monster 링크에서 확인하세요."
    hashtags = " ".join("#" + h.strip().lstrip("#") for h in cfg.get("hashtags", []))
    # 종류별 해시태그 — 검색·추천 노출을 넓히기 위해 콘텐츠 성격을 추가합니다(중복 제외).
    kind_tags = {"unit": ("TOEIC단어", "영단어암기"),
                 "idioms": ("TOEIC숙어", "구동사"),
                 "frequency": ("TOEIC빈출", "기출어휘"),
                 "paraphrase": ("TOEIC퀴즈", "동의어"),
                 **{k: tuple(s["tags"]) + ((KIND_SERIES[k],) if k in KIND_SERIES else ())
                    for k, s in KIND_SPECS.items()}}
    existing_tags = {h.lower().lstrip("#") for h in hashtags.split() if h.startswith("#")}
    for tag in kind_tags.get(kind, ()):
        key = str(tag).strip().lstrip("#").lower()
        if key and key not in existing_tags:
            hashtags = (hashtags + " #" + tag.lstrip("#")).strip()
            existing_tags.add(key)
    if cfg.get("youtube", {}).get("include_shorts_tag", True) and "#Shorts" not in hashtags:
        hashtags += " #Shorts"
    return {"title": title, "desc": desc, "hashtags": hashtags, "unit": args.unit,
            "unit_info": unit_info, "word": chosen_word, "word_bucket": word_bucket}


def resolve_platforms(cfg: dict, arg: str | None) -> list[str]:
    if arg and arg != "auto":
        return [p.strip().lower() for p in arg.split(",") if p.strip()]
    enabled = []
    for key, short in (("youtube", "yt"), ("instagram", "ig"), ("tiktok", "tt")):
        if cfg.get(key, {}).get("enabled", True):
            enabled.append(short)
    return enabled


# --------------------------------------------------------------------------- #
# 예약 작업·게시 이력
# --------------------------------------------------------------------------- #
def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def relative_display(path: Path) -> str:
    """promo 폴더 기준 상대 경로로 보여 줍니다(폴더 밖이면 그대로).

    Path.is_relative_to 는 Python 3.9 부터라 3.8 에서는 쓸 수 없습니다 —
    README 가 안내하는 최소 버전(3.8)에서도 실행되도록 여기서 직접 확인합니다.
    """
    try:
        return str(path.relative_to(PROMO))
    except ValueError:
        return str(path)


def parse_schedule_time(value: str) -> datetime:
    """ISO 또는 YYYY-MM-DD HH:MM 형식의 로컬 시간을 파싱합니다."""
    raw = value.strip()
    if not raw:
        raise ValueError("시간을 입력해 주세요. (YYYY-MM-DD HH:MM)")
    # ISO 끝의 Z(UTC)는 Python 3.11 부터만 fromisoformat 이 읽습니다 — 3.8~3.10 에서도 받아 줍니다.
    if raw[-1] in ("Z", "z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError("시간 형식은 YYYY-MM-DD HH:MM 또는 ISO 형식이어야 합니다.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed


# YouTube 예약 게시(publishAt) — 업로드는 지금, 공개는 지정 시각.
# YouTube 는 publishAt 을 미래 시각으로 요구하고 그 전까지 영상을 비공개로 둡니다.
# 너무 촉박한 시각은 API 가 거부하므로, 보내기 전에 최소 여유를 둡니다.
PUBLISH_AT_MIN_LEAD = timedelta(minutes=10)


def parse_publish_at(value: str) -> datetime:
    """YouTube 예약 공개 시각(로컬)을 파싱하고 검증합니다.

    `YYYY-MM-DD HH:MM`(로컬) 또는 시간대가 있는 ISO 형식을 받습니다.
    과거·너무 이른 시각은 YouTube 가 거부할 수 있으므로 지금부터 10분 이후인지 먼저 확인합니다.
    """
    when = parse_schedule_time(value)
    now = datetime.now().astimezone()
    if when - now < PUBLISH_AT_MIN_LEAD:
        raise ValueError(
            "예약 공개 시각은 지금부터 10분 이후여야 합니다. "
            f"(입력 {when:%Y-%m-%d %H:%M} · 현재 {now:%Y-%m-%d %H:%M})"
        )
    return when


def publish_at_iso(when: datetime) -> str:
    """YouTube API 가 받는 RFC 3339 형식(초 단위·시간대 포함)으로 바꿉니다."""
    return when.astimezone().isoformat(timespec="seconds")


# 여러 영상을 한 번에 예약할 때 쓰는 순수 함수들 — 네트워크가 없어도
# promo/test_publish.py 에서 그대로 검증합니다.
PLAN_MODE_LABELS = {
    "native": "YouTube 예약 게시 (지금 업로드 · 지정 시각 공개 · PC 불필요)",
    "local": "로컬 예약 (그 시각에 이 PC 가 업로드)",
}


def plan_publish_times(start: datetime, count: int, interval_days: int = 1) -> list[str]:
    """여러 영상의 공개 시각을 start 부터 interval_days 간격으로 만듭니다(ISO).

    첫 영상은 start, 다음 영상은 start + interval_days … 입니다. 모든 시각이
    '지금부터 10분 이후'여야 하므로 호출 전에 start 를 `parse_publish_at` 로 검증합니다.
    """
    count = max(0, int(count))
    interval = max(1, int(interval_days))
    return [publish_at_iso(start + timedelta(days=interval * i)) for i in range(count)]


def resolve_plan_mode(platforms: list[str], requested: str | None = None) -> str:
    """예약 방식(native/local)을 정합니다.

    auto(기본)는 **YouTube 만 대상이면 native**(PC 가 꺼져 있어도 공개),
    Instagram·TikTok 이 섞여 있으면 local 입니다 — 그 플랫폼은 예약 공개를 지원하지 않습니다.
    """
    mode = str(requested or "auto").strip().lower()
    if mode not in ("native", "local"):
        mode = "auto"
    if mode == "auto":
        return "native" if platforms == ["yt"] else "local"
    return mode


def load_schedules() -> list[dict]:
    if not SCHEDULE_FILE.exists():
        return []
    try:
        data = json.loads(SCHEDULE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError) as exc:
        warn(f"예약 파일을 읽지 못했습니다: {exc}")
        return []


def save_schedules(items: list[dict]) -> None:
    SCHEDULE_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


NATIVE_STATUS_LABELS = {
    "scheduled": "예약됨 (YouTube 가 비공개로 보관 중)",
    "published": "공개됨",
    "missing": "YouTube 에서 찾을 수 없음 (삭제·비공개 전환)",
    "canceled": "취소됨 (영상 삭제)",
}


def load_native_schedules() -> list[dict]:
    """YouTube 예약 게시 장부를 읽습니다. 파일이 없거나 깨졌으면 빈 목록."""
    if not NATIVE_SCHEDULE_FILE.exists():
        return []
    try:
        data = json.loads(NATIVE_SCHEDULE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError) as exc:
        warn(f"YouTube 예약 장부를 읽지 못했습니다: {exc}")
        return []


def save_native_schedules(items: list[dict]) -> None:
    NATIVE_SCHEDULE_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def record_native_schedule(*, video_id: str, video: Path | str, title: str,
                           publish_at: str, unit: int | None = None) -> dict:
    """업로드에 성공한 YouTube 예약 게시를 장부에 남깁니다(같은 영상 ID 는 갱신).

    업로드는 이미 끝났으므로 실패해도 게시 자체에는 영향이 없습니다.
    장부는 `--schedules`(현황)와 `--verify-schedules`(공개 확인)의 기준입니다.
    """
    items = [i for i in load_native_schedules() if i.get("video_id") != video_id]
    item = {
        "id": uuid.uuid4().hex[:10],
        "created_at": now_iso(),
        "video_id": video_id,
        "video": str(video),
        "title": title,
        "unit": unit,
        "publish_at": publish_at,
        "status": "scheduled",
        "checked_at": "",
        "note": "",
    }
    items.append(item)
    try:
        save_native_schedules(items)
    except OSError as exc:
        warn(f"YouTube 예약 장부를 저장하지 못했습니다: {exc}")
    return item


def schedule_when(item: dict, key: str = "scheduled_at") -> datetime | None:
    """예약 항목의 시각을 읽습니다(형식이 깨졌으면 None)."""
    try:
        return parse_schedule_time(item.get(key) or "")
    except ValueError:
        return None


def humanize_when(when: datetime, now: datetime | None = None) -> str:
    """`2시간 5분 뒤` / `3일 1시간 지남` 처럼 남은·지난 시간을 사람 말로 보여 줍니다."""
    now = now or datetime.now().astimezone()
    seconds = int((when - now).total_seconds())
    suffix = "뒤" if seconds >= 0 else "지남"
    seconds = abs(seconds)
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    parts = []
    if days:
        parts.append(f"{days}일")
    if hours:
        parts.append(f"{hours}시간")
    if not days:
        parts.append(f"{minutes}분")
    return " ".join(parts) + f" {suffix}"


def display_schedule_overview() -> list[dict]:
    """로컬 예약과 YouTube 예약 게시를 한 화면에 보여 줍니다.

    반환값: 공개 시각이 지났는데 아직 확인하지 않은 YouTube 예약 항목
    (호출자가 이어서 `verify_native_schedules` 를 실행할 수 있습니다).
    """
    now = datetime.now().astimezone()
    local = [i for i in load_schedules() if i.get("status") == "scheduled"]
    native = load_native_schedules()
    native_pending = [i for i in native if i.get("status") == "scheduled"]
    native_finished = [i for i in native if i.get("status") != "scheduled"]

    log("\n⏰ 예약 현황")
    log("-" * 62)
    log("1) 로컬 예약 — 그 시각 이후 --run-due 가 실행될 때 이 PC 가 업로드")
    if not local:
        log("   없음")
    for item in sorted(local, key=lambda x: str(x.get("scheduled_at", ""))):
        when = schedule_when(item)
        if when is None:
            mark = "⚠️ 시각 읽기 실패"
        elif when <= now:
            mark = f"⏰ 도래 — {humanize_when(when, now)} · --run-due 필요"
        else:
            mark = humanize_when(when, now)
        log(f"   {item.get('id', '')} | {when.strftime('%Y-%m-%d %H:%M') if when else item.get('scheduled_at', '')}"
            f" | {item.get('platforms', '')} | {item.get('video', '')}")
        log(f"      └ {mark}")

    log("-" * 62)
    log("2) YouTube 예약 게시 — 지금 업로드됨, YouTube 가 그 시각에 공개 (PC 불필요)")
    if not native_pending:
        log("   없음")
    for item in sorted(native_pending, key=lambda x: str(x.get("publish_at", ""))):
        when = schedule_when(item, "publish_at")
        when_text = when.strftime("%Y-%m-%d %H:%M") if when else item.get("publish_at", "")
        if when is None:
            mark = "⚠️ 시각 읽기 실패 — --verify-schedules 로 확인"
        elif when <= now:
            mark = f"공개 시각이 {humanize_when(when, now)} — 확인 필요"
        else:
            mark = f"{humanize_when(when, now)} · 비공개로 대기"
        log(f"   {item.get('id', '')} | {when_text} | https://youtu.be/{item.get('video_id', '')}")
        log(f"      └ {item.get('title', '')[:60]}")
        log(f"      └ {mark}")
        if item.get("note"):
            log(f"      └ ⚠️ {item['note']}")

    if native_finished:
        log("-" * 62)
        log("최근 확인 결과")
        for item in native_finished[-5:]:
            label = NATIVE_STATUS_LABELS.get(item.get("status", ""), item.get("status", ""))
            log(f"   {item.get('publish_at', '')} | {label} | https://youtu.be/{item.get('video_id', '')}")
            if item.get("note"):
                log(f"      └ {item['note']}")

    due = [i for i in native_pending
           if (when := schedule_when(i, "publish_at")) is not None and when <= now]
    log("-" * 62)
    log(f"   로컬 예약 {len(local)}건 · YouTube 예약 {len(native_pending)}건"
        + (f" · 확인 필요 {len(due)}건" if due else ""))
    log("   · 로컬: python publish.py --run-due   · YouTube 공개 확인: python publish.py --verify-schedules")
    return due


def append_history(*, event: str, status: str, schedule_id: str = "", scheduled_at: str = "",
                   platform: str = "", video: str = "", unit: int | None = None,
                   title: str = "", url: str = "", message: str = "") -> None:
    """게시·예약 이벤트를 CSV에 누적합니다. 토큰·비밀번호는 기록하지 않습니다."""
    new_file = not HISTORY_FILE.exists() or HISTORY_FILE.stat().st_size == 0
    with HISTORY_FILE.open("a", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=HISTORY_FIELDS)
        if new_file:
            writer.writeheader()
        writer.writerow({
            "timestamp": now_iso(), "event": event, "status": status,
            "schedule_id": schedule_id, "scheduled_at": scheduled_at, "platform": platform,
            "video": video, "unit": "" if unit is None else unit, "title": title,
            "url": url, "message": message.replace("\n", " ")[:500],
        })


def display_schedules(items: list[dict]) -> None:
    if not items:
        log("예약된 게시가 없습니다.")
        return
    log("\n예약 목록")
    for item in items:
        status = item.get("status", "scheduled")
        log(f"  {item.get('id', '')} | {item.get('scheduled_at', '')} | {status} | "
            f"{item.get('video', '')} | {item.get('platforms', '')}")


def create_schedule(*, video: Path, unit: int | None, platforms: str, privacy: str,
                    scheduled_at: str, title: str = "", desc: str = "") -> dict:
    when = parse_schedule_time(scheduled_at)
    if when <= datetime.now().astimezone():
        raise ValueError("예약 시간은 현재 시간보다 이후여야 합니다.")
    item = {
        "id": uuid.uuid4().hex[:10],
        "created_at": now_iso(),
        "scheduled_at": when.isoformat(timespec="seconds"),
        "status": "scheduled",
        "video": str(video),
        "unit": unit,
        "platforms": platforms,
        "youtube_privacy": privacy,
        "title": title,
        "desc": desc,
    }
    items = load_schedules()
    items.append(item)
    save_schedules(items)
    append_history(event="schedule", status="scheduled", schedule_id=item["id"],
                   scheduled_at=item["scheduled_at"], platform=platforms,
                   video=str(video), unit=unit, title=title,
                   message="예약이 등록되었습니다.")
    return item


def cancel_schedule(schedule_id: str) -> bool:
    items = load_schedules()
    for item in items:
        if item.get("id") == schedule_id and item.get("status") == "scheduled":
            item["status"] = "cancelled"
            item["cancelled_at"] = now_iso()
            save_schedules(items)
            append_history(event="schedule", status="cancelled", schedule_id=schedule_id,
                           scheduled_at=item.get("scheduled_at", ""), platform=item.get("platforms", ""),
                           video=item.get("video", ""), unit=item.get("unit"), title=item.get("title", ""),
                           message="예약이 취소되었습니다.")
            return True
    return False


def due_schedules(items: list[dict] | None = None) -> list[dict]:
    """도래한 예약만 골라냅니다.

    scheduled_posts.json 을 손으로 고쳤거나 예전 형식이 남아 시각을 읽지 못하는 항목이
    있어도 **전체 자동 실행을 멈추지 않도록** 그 항목만 건너뛰고 알립니다.
    items 를 넘기면 그 목록을 그대로 쓰고(호출자가 상태를 저장해야 할 때), 없으면 파일을 읽습니다.
    """
    current = datetime.now().astimezone()
    due: list[dict] = []
    for item in (load_schedules() if items is None else items):
        if item.get("status") != "scheduled":
            continue
        try:
            when = parse_schedule_time(item.get("scheduled_at") or "")
        except ValueError as exc:
            warn(f"예약 {item.get('id') or '?'} 의 시각을 읽지 못했습니다 — 건너뜁니다 ({exc})")
            continue
        if when <= current:
            due.append(item)
    return due


def run_scheduled_item(item: dict, cfg: dict, *, dry_run: bool = False) -> bool:
    """예약 항목 하나를 게시하고 결과를 CSV에 남깁니다."""
    video = Path(item["video"])
    if not video.is_absolute():
        video = PROMO / video
    if not video.exists():
        message = f"영상을 찾을 수 없습니다: {video}"
        append_history(event="publish", status="failed", schedule_id=item.get("id", ""),
                       scheduled_at=item.get("scheduled_at", ""), platform=item.get("platforms", ""),
                       video=str(video), unit=item.get("unit"), title=item.get("title", ""), message=message)
        return False

    class Args:
        pass
    args = Args()
    args.unit = item.get("unit")
    args.title = item.get("title") or None
    args.desc = item.get("desc") or None
    args.allow_repeat = False
    args.manual_fallback = False  # 예약·백그라운드 실행은 브라우저를 열지 않습니다.
    args.video = str(video)       # 영상 옆 메타(*.json)를 이 영상 것으로 찾게 합니다
    meta = build_meta(cfg, args)
    platforms = resolve_platforms(cfg, item.get("platforms", "auto"))
    if not platforms:
        append_history(event="publish", status="failed", schedule_id=item.get("id", ""),
                       scheduled_at=item.get("scheduled_at", ""), platform="", video=str(video),
                       unit=item.get("unit"), title=meta["title"], message="활성 플랫폼이 없습니다.")
        return False
    if not dry_run:
        remaining, already = filter_posted_platforms(video, platforms)
        if already:
            warn(f"{video.name}: 이미 게시한 플랫폼 {', '.join(p.upper() for p in already)} — 건너뜁니다.")
        if not remaining:
            append_history(event="publish", status="skipped", schedule_id=item.get("id", ""),
                           scheduled_at=item.get("scheduled_at", ""), platform=item.get("platforms", ""),
                           video=str(video), unit=item.get("unit"), title=meta["title"],
                           message="중복 방지: 이미 게시한 영상/플랫폼")
            return True
        platforms = remaining

    global _yt_privacy_override
    _yt_privacy_override = item.get("youtube_privacy") or None
    all_ok = True
    for short in platforms:
        if short == "yt":
            url = upload_youtube(video, meta, cfg, dry_run)
        elif short == "ig":
            url = upload_instagram(video, meta, cfg, dry_run)
        elif short == "tt":
            url = upload_tiktok(video, meta, cfg, dry_run)
        else:
            url = None
        status = "dry-run" if url == "dry-run" else ("success" if url else "failed")
        all_ok = all_ok and bool(url)
        if url and url != "dry-run":
            mark_video_posted(video, short, url)
        append_history(event="publish", status=status, schedule_id=item.get("id", ""),
                       scheduled_at=item.get("scheduled_at", ""), platform=short,
                       video=str(video), unit=item.get("unit"), title=meta["title"], url=url or "",
                       message="예약 게시 실행" if url else "플랫폼 게시 실패 또는 건너뜀")
    if not dry_run and all_ok and meta.get("word"):
        mark_words_posted(meta.get("word_bucket") or item.get("unit"), [meta["word"]])
    return all_ok


def process_due_schedules(cfg: dict, *, dry_run: bool = False) -> int:
    items = load_schedules()
    due = due_schedules(items)
    count = 0
    for item in due:
        log(f"\n⏰ 예약 게시 실행: {item.get('id')} ({item.get('scheduled_at')})")
        success = run_scheduled_item(item, cfg, dry_run=dry_run)
        if not dry_run:
            item["status"] = "completed" if success else "failed"
            item["processed_at"] = now_iso()
        count += 1
    if due:
        save_schedules(items)
    return count


# --------------------------------------------------------------------------- #
# 설정 도우미 · 수동 게시 폴백
# --------------------------------------------------------------------------- #
MANUAL_UPLOAD_URLS = {
    "yt": "https://www.youtube.com/upload",
    "ig": "https://www.instagram.com/",
    "tt": "https://www.tiktok.com/tiktokstudio/upload",
}
PLATFORM_NAMES = {"yt": "YouTube Shorts", "ig": "Instagram Reels", "tt": "TikTok"}

YOUTUBE_SETUP_STEPS = [
    ("① Google Cloud 프로젝트 만들기", "https://console.cloud.google.com/projectcreate"),
    ("② YouTube Data API v3 사용 설정", "https://console.cloud.google.com/apis/library/youtube.googleapis.com"),
    ("③ OAuth 동의 화면 구성 (외부 / 테스트 사용자 추가)", "https://console.cloud.google.com/apis/credentials/consent"),
    ("④ OAuth 클라이언트 ID 만들기 (유형: 데스크톱 앱)", "https://console.cloud.google.com/apis/credentials"),
]
YOUTUBE_SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
# 업로드만으로는 videos.list(공개 상태 확인)·videos.delete(예약 취소)를 쓸 수 없습니다.
# 선택 기능(공개 확인·예약 취소)은 아래 넓은 범위로 **따로 로그인**한 토큰을 씁니다 —
# 기존 업로드 토큰을 건드리지 않아 이미 되던 업로드가 막히지 않습니다.
YOUTUBE_FULL_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]
YOUTUBE_FULL_TOKEN_NAME = "youtube_token_full.json"
# OAuth 동의 화면 > 대상(Audience) > 테스트 사용자
YOUTUBE_AUDIENCE_URL = "https://console.cloud.google.com/auth/audience"
YOUTUBE_CONSENT_URL = "https://console.cloud.google.com/apis/credentials/consent"


def copy_to_clipboard(text: str) -> bool:
    """캡션을 클립보드에 복사합니다(Windows/macOS/Linux)."""
    if not text:
        return False
    try:
        if sys.platform.startswith("win"):
            subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "[Console]::InputEncoding=[Text.Encoding]::UTF8; "
                 "Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
                input=text, text=True, encoding="utf-8", check=True)
            return True
        if sys.platform == "darwin":
            subprocess.run(["pbcopy"], input=text, text=True, check=True)
            return True
        for cmd in (["xclip", "-selection", "clipboard"],
                    ["xsel", "--clipboard", "--input"], ["wl-copy"]):
            try:
                subprocess.run(cmd, input=text, text=True, check=True)
                return True
            except (OSError, subprocess.CalledProcessError):
                continue
    except Exception:
        return False
    return False


def open_url(url: str) -> bool:
    """기본 브라우저로 URL을 엽니다."""
    try:
        import webbrowser
        opened = webbrowser.open(url)
    except Exception:
        opened = False
    if opened:
        ok(f"브라우저에서 열었습니다: {url}")
    else:
        warn(f"브라우저를 자동으로 열지 못했습니다 — 직접 접속하세요: {url}")
    return bool(opened)


def build_caption(meta: dict, max_len: int = 0) -> str:
    """설명 + 해시태그를 합친 캡션을 만듭니다.

    max_len 을 주면 플랫폼 제한(예: Instagram 2,200자)에 맞추고,
    해시태그는 검색 노출에 필수라 남기고 설명 본문을 줄입니다.
    """
    caption = meta.get("desc", "") or ""
    if meta.get("hashtags"):
        caption = f"{caption}\n\n{meta['hashtags']}" if caption else meta["hashtags"]
    if max_len and len(caption) > max_len:
        tags = meta.get("hashtags", "") or ""
        keep = tags if tags and len(tags) + 2 < max_len else ""
        room = max_len - len(keep) - (3 if keep else 0)  # 줄임표(…) 자리
        caption = caption[:max(0, room)].rstrip() + "…"
        if keep:
            caption += f"\n\n{keep}"
    return caption


def manual_publish(video: Path, meta: dict, short: str, cfg: dict, *, mark: bool = True) -> bool:
    """업로드 페이지를 열고 캡션을 복사해 수동 게시를 돕습니다."""
    name = PLATFORM_NAMES.get(short, short)
    caption = build_caption(meta, max_len=2200 if short == "ig" else 0)
    log("\n" + "=" * 62)
    log(f"📋 {name} 수동 게시 도우미")
    log("=" * 62)
    log(f"영상 파일 : {video}")
    log(f"제목      : {meta.get('title', '')}")
    if caption:
        log("캡션/해시태그:")
        for line in caption.splitlines():
            log(f"    {line}")
    if copy_to_clipboard(caption):
        ok("캡션을 클립보드에 복사했습니다 — 업로드 화면에서 Ctrl+V 로 붙여넣으세요.")
    else:
        warn("클립보드 복사에 실패했습니다. 위 캡션을 직접 복사하세요.")
    url = MANUAL_UPLOAD_URLS.get(short)
    if url:
        open_url(url)
    log("업로드 화면에서 위 영상 파일을 선택하고 → 캡션 붙여넣기 → 게시하세요.")
    if mark:
        mark_video_posted(video, short, "")
        append_history(event="publish", status="manual", platform=short, video=str(video),
                       unit=meta.get("unit"), title=meta.get("title", ""),
                       message="수동 게시 도우미 실행")
    return True


def resolve_client_secret(cfg: dict) -> Path | None:
    """client_secret 파일을 찾습니다. Google이 내려준 원본 파일 이름도 자동 인식합니다."""
    yt = cfg.get("youtube", {})
    configured = SECRETS_DIR / (yt.get("client_secret_file") or "client_secret.json")
    if configured.exists():
        return configured
    if SECRETS_DIR.exists():
        candidates = sorted(
            (p for p in SECRETS_DIR.glob("*.json")
             if "client_secret" in p.name.lower() and "token" not in p.name.lower()),
            key=lambda p: (p.name != "client_secret.json", p.name),
        )
        if candidates:
            return candidates[0]
    return None


def validate_client_secret(path: Path) -> tuple[bool, str]:
    """client_secret.json 형식을 검사합니다."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, f"JSON을 읽지 못했습니다: {exc}"
    if not isinstance(data, dict):
        return False, "최상위 값이 JSON 객체가 아닙니다."
    block = data.get("installed")
    if block is None:
        if isinstance(data.get("web"), dict):
            return True, ("'웹 애플리케이션(web)' 유형입니다. '데스크톱 앱(installed)' 유형으로 "
                          "다시 만드는 것을 권장합니다.")
        return False, ("'installed' 또는 'web' 키가 없습니다. OAuth 클라이언트 유형을 "
                       "'데스크톱 앱'으로 만들었는지 확인하세요.")
    if not isinstance(block, dict) or not block.get("client_id") or not block.get("client_secret"):
        return False, "client_id / client_secret 값이 비어 있습니다."
    return True, "정상적인 데스크톱 앱 OAuth 파일입니다."


def youtube_setup_guide() -> None:
    """YouTube OAuth 준비 순서를 안내합니다."""
    log("\n" + "=" * 62)
    log("📺 YouTube Shorts 설정 도우미")
    log("=" * 62)
    log("아래 순서대로 진행하면 5~10분이면 끝납니다.")
    for title, url in YOUTUBE_SETUP_STEPS:
        log(f"\n{title}")
        log(f"    {url}")
        if ask_yes_no("   이 페이지를 브라우저로 열까요?", True):
            open_url(url)
        if title.startswith("④"):
            log("    · 애플리케이션 유형: '데스크톱 앱' 선택")
            log("    · 만든 뒤 'JSON 다운로드' 클릭 → 그 파일을 아래 폴더에 그대로 넣으면 됩니다")
            log("      (파일 이름은 바꾸지 않아도 자동 인식합니다)")
    ok(f"저장 위치: {SECRETS_DIR}")
    if ask_yes_no("지금 secrets 폴더를 열까요?", True):
        SECRETS_DIR.mkdir(parents=True, exist_ok=True)
        open_path(SECRETS_DIR)
    log("\n중요:")
    log("  · OAuth 동의 화면의 '테스트 사용자'에 로그인할 Google 계정을 반드시 추가하세요.")
    log(f"    → {YOUTUBE_AUDIENCE_URL} → '+ ADD USERS'")
    log("    (빠뜨리면 '403 access_denied — 개발자가 승인한 테스터만' 오류가 나옵니다)")
    log("  · 앱 이름·지원 이메일·개발자 연락처도 비워두지 마세요.")
    log("  · '테스트' 상태에서는 refresh 토큰이 7일마다 만료됩니다.")
    log("    → 동의 화면 → 게시 상태 → '앱 게시' 로 바꾸면 만료되지 않습니다.")
    log("  · '확인되지 않은 앱' 경고가 뜨면 '고급' → '계속'을 누르세요.")
    log("  · YouTube 채널이 1개만 연결된 Google 계정을 권장합니다.")
    if ask_yes_no("지금 YouTube 로그인(브라우저 승인)을 진행할까요?", True):
        cfg = load_config()
        youtube_login(cfg)


def explain_youtube_auth_error(exc: Exception) -> None:
    """OAuth 승인 실패 원인을 한국어로 친절하게 안내합니다."""
    text = str(exc).lower()
    if "access_denied" in text or "accessdenied" in text:
        fail("Google이 승인을 거부했습니다 (403 access_denied).")
        log("")
        log("가장 흔한 원인: 방금 선택한 Google 계정이 OAuth 동의 화면의")
        log("'테스트 사용자' 목록에 없습니다.")
        log("")
        log("해결 순서")
        log(f"  1) 이 주소를 엽니다: {YOUTUBE_AUDIENCE_URL}")
        log("     (안 열리면 Google Cloud → API 및 서비스 → OAuth 동의 화면)")
        log("  2) '대상(Audience)' 섹션의 '테스트 사용자'에서 '+ ADD USERS' 클릭")
        log("  3) 로그인 화면에서 고른 Google 계정 주소를 그대로 입력하고 저장")
        log("  4) 1~2분 기다린 뒤 다시 실행: python publish.py --youtube-login")
        log("")
        log("확인 포인트")
        log("  · 브라우저에 계정이 여러 개면, 테스트 사용자로 등록한 계정을 골라야 합니다.")
        log("  · OAuth 동의 화면의 앱 이름·지원 이메일·개발자 연락처가 비어 있어도")
        log("    같은 오류가 나므로 함께 채워 주세요.")
        log("  · 회사/학교 계정은 관리자가 막아둔 경우가 있습니다 — 개인 Gmail을 쓰세요.")
        if ask_yes_no("지금 테스트 사용자 설정 페이지를 열까요?", True):
            open_url(YOUTUBE_AUDIENCE_URL)
            open_url(YOUTUBE_CONSENT_URL)
        return
    if "waiting for response from authorization server" in text:
        fail("시간이 초과되었습니다(5분) — 브라우저에서 승인을 끝내지 않았습니다.")
        log("   → 다시 실행하고, 브라우저 창에서 '계속 / 허용'까지 마쳐주세요:")
        log("     python publish.py --youtube-login")
        return
    if "invalid_client" in text:
        fail("OAuth 클라이언트 정보가 거부되었습니다 (invalid_client).")
        log("   → Google Cloud에서 만든 클라이언트가 삭제·재발급 되었는지 확인하고,")
        log("     최신 JSON을 .secrets 폴더에 다시 넣으세요.")
        return
    if "redirect_uri_mismatch" in text:
        fail("redirect_uri 불일치입니다. OAuth 클라이언트 유형을 '데스크톱 앱'으로 만드세요.")
        return
    fail(f"YouTube 로그인 실패: {exc}")
    log("   → python publish.py --youtube-guide 로 설정을 다시 점검하거나,")
    log(f"     OAuth 동의 화면({YOUTUBE_CONSENT_URL})을 확인하세요.")


def get_youtube_credentials(cfg: dict, *, interactive: bool = True, force: bool = False,
                            allow_non_tty: bool = False, scopes: list[str] | None = None,
                            token_name: str | None = None):
    """YouTube OAuth 자격증명을 준비해 돌려줍니다. 실패하면 None.

    scopes·token_name 을 주면 그 범위·파일로 따로 로그인합니다(업로드 토큰은 그대로 둡니다).
    """
    yt = cfg.get("youtube", {})
    scopes = scopes or YOUTUBE_SCOPES
    client_secret = resolve_client_secret(cfg)
    token_file = SECRETS_DIR / (token_name or yt.get("token_file") or "youtube_token.json")
    if client_secret is None:
        warn(f"YouTube OAuth 파일이 없습니다: {SECRETS_DIR / 'client_secret.json'}")
        log("   · Google에서 받은 client_secret*.json 파일을 .secrets 폴더에 넣으면 자동 인식합니다.")
        log("   · python publish.py --youtube-setup 으로 설정 안내를 실행하세요.")
        return None
    if client_secret.name != "client_secret.json":
        ok(f"OAuth 파일 인식: {client_secret.name}")
    valid, message = validate_client_secret(client_secret)
    if not valid:
        fail(f"{client_secret.name} 문제: {message}")
        return None
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        fail("google-api-python-client / google-auth-oauthlib 미설치 — pip install -r requirements.txt")
        return None

    creds = None
    if token_file.exists() and not force:
        try:
            creds = Credentials.from_authorized_user_file(str(token_file), scopes)
        except Exception:
            creds = None
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except Exception as exc:
            warn(f"YouTube 토큰 갱신 실패: {exc}")
            warn("OAuth 앱이 '테스트' 상태면 refresh 토큰이 7일마다 만료됩니다. "
                 "동의 화면을 '프로덕션'으로 게시하거나 다시 로그인하세요.")
            creds = None
    if not creds or not creds.valid:
        # 작업 스케줄러·파이프 실행에서는 브라우저 인증을 시도하지 않습니다(무한 대기 방지).
        # 단, --youtube-login 으로 사용자가 직접 요청한 경우(allow_non_tty)는 진행합니다.
        if interactive and not allow_non_tty and not sys.stdin.isatty():
            warn("비대화형 실행이라 브라우저 로그인을 건너뜁니다.")
            interactive = False
        if not interactive:
            warn("YouTube 로그인이 필요합니다 — python publish.py --youtube-login 을 실행하세요.")
            return None
        log("   YouTube 로그인: 브라우저에서 승인해 주세요 (최초 1회)")
        log("   ※ 로그인 화면에서 '테스트 사용자'로 등록한 Google 계정을 선택하세요.")
        try:
            flow = InstalledAppFlow.from_client_secrets_file(str(client_secret), scopes)
            creds = flow.run_local_server(
                port=0,
                prompt="consent",
                authorization_prompt_message=("브라우저가 자동으로 열리지 않으면 이 주소를 복사해 접속하세요:\n{url}\n"),
                success_message="인증이 완료되었습니다. 이 창을 닫고 터미널로 돌아가세요.",
                timeout_seconds=300,
            )
        except Exception as exc:
            explain_youtube_auth_error(exc)
            return None
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(creds.to_json(), encoding="utf-8")
    return creds


def youtube_login(cfg: dict, *, force: bool = False) -> bool:
    """브라우저 OAuth를 미리 수행하고 토큰을 저장합니다(업로드와 분리)."""
    creds = get_youtube_credentials(cfg, interactive=True, force=force, allow_non_tty=True)
    if not creds:
        return False
    ok("YouTube 인증 완료 — 토큰을 저장했습니다.")
    channel = describe_youtube_channel(creds)
    if channel:
        ok(f"연결된 채널: {channel}")
    else:
        warn("연결된 채널을 확인하지 못했습니다 — 이 Google 계정에 YouTube 채널이 있는지 확인하세요.")
    log("  · 업로드 테스트: python publish.py --video assets/shorts/unit01_shorts.mp4 "
        "--platforms yt --youtube-privacy unlisted")
    log("  · 토큰 만료 방지: Google Cloud → OAuth 동의 화면 → 게시 상태 → '앱 게시'")
    return True


def load_stored_youtube_credentials(cfg: dict, *, scopes: list[str] | None = None,
                                    token_name: str | None = None):
    """토큰 파일에서 자격증명을 읽습니다(만료 시 자동 갱신). 실패하면 None."""
    yt = cfg.get("youtube", {})
    scopes = scopes or YOUTUBE_SCOPES
    token_file = SECRETS_DIR / (token_name or yt.get("token_file") or "youtube_token.json")
    if not token_file.exists():
        return None
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
    except ImportError:
        return None
    try:
        creds = Credentials.from_authorized_user_file(str(token_file), scopes)
    except Exception:
        return None
    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except Exception:
            return None
        try:
            token_file.write_text(creds.to_json(), encoding="utf-8")
        except OSError:
            pass
    return creds if creds.valid else None


def describe_youtube_channel(creds) -> str | None:
    """로그인된 YouTube 채널 이름을 조회합니다(실패하면 None)."""
    try:
        from googleapiclient.discovery import build
        service = build("youtube", "v3", credentials=creds, cache_discovery=False)
        resp = service.channels().list(part="snippet,statistics", mine=True).execute()
        items = resp.get("items") or []
        if not items:
            return None
        snippet = items[0].get("snippet", {})
        subs = items[0].get("statistics", {}).get("subscriberCount", "비공개")
        return f"{snippet.get('title', '이름 없음')} (구독자 {subs})"
    except Exception:
        return None


def youtube_token_status(cfg: dict) -> tuple[bool, str]:
    """저장된 YouTube 토큰을 아직 쓸 수 있는지 확인합니다(필요하면 자동 갱신)."""
    yt = cfg.get("youtube", {})
    token_file = SECRETS_DIR / (yt.get("token_file") or "youtube_token.json")
    if not token_file.exists():
        return False, "토큰 없음 — 로그인이 필요합니다"
    if load_stored_youtube_credentials(cfg) is not None:
        return True, "유효"
    return False, ("만료되었거나 갱신에 실패했습니다 — python publish.py --youtube-login 으로 다시 로그인하세요.\n"
                   "   → OAuth 앱이 '테스트' 상태면 refresh 토큰이 7일마다 만료됩니다."
                   " Google Cloud → OAuth 동의 화면 → '앱 게시' 로 전환하세요.")


def youtube_check(cfg: dict) -> None:
    """YouTube 설정 상태를 점검합니다."""
    client_secret = resolve_client_secret(cfg)
    log("\n📺 YouTube 상태")
    if client_secret is None:
        fail(f"OAuth 파일 없음: {SECRETS_DIR / 'client_secret.json'}")
        log("   → Google에서 받은 client_secret*.json 을 .secrets 폴더에 넣으면 자동 인식합니다.")
        log("   → python publish.py --youtube-setup 으로 설정하세요.")
    else:
        valid, message = validate_client_secret(client_secret)
        (ok if valid else fail)(f"{client_secret.name}: {message}")
    token_ok, token_message = youtube_token_status(cfg)
    (ok if token_ok else warn)(f"토큰: {token_message}")
    if token_ok:
        channel = describe_youtube_channel(load_stored_youtube_credentials(cfg))
        if channel:
            ok(f"연결된 채널: {channel}")
        log("   게시 준비 완료 — python publish.py --video <mp4> --platforms yt 으로 업로드할 수 있습니다.")
    else:
        log("   → python publish.py --youtube-login 으로 로그인하세요.")
    # 업로드 토큰은 videos.list/delete 권한이 없습니다 — 예약 공개 확인·취소용 별도 토큰 상태.
    if load_full_youtube_credentials(cfg) is not None:
        ok("읽기·삭제 토큰: 있음 — --verify-schedules · --cancel-native 사용 가능")
    else:
        log("읽기·삭제 토큰: 없음 — 공개 확인·예약 취소는 python publish.py --youtube-login-full")
        log("   (업로드만 쓸 때는 없어도 됩니다. YouTube Studio 에서 직접 확인·취소할 수 있습니다.)")


def youtube_menu(cfg: dict) -> None:
    """현재 상태에 맞는 YouTube 다음 단계만 안내합니다."""
    secret = resolve_client_secret(cfg)
    secret_ok = False
    if secret is not None:
        secret_ok, _ = validate_client_secret(secret)
    token_ok, token_message = youtube_token_status(cfg) if secret_ok else (False, "로그인 전")

    log("\n" + "=" * 62)
    log("📺 YouTube Shorts 준비 상태")
    log("=" * 62)
    log(f"  1) OAuth 파일 : {'✅ 인식됨 — ' + secret.name if secret_ok else '❌ 없음 또는 형식 오류'}")
    log(f"  2) 로그인 토큰: {'✅ ' + token_message if token_ok else '⚠️  ' + token_message}")
    if token_ok:
        channel = describe_youtube_channel(load_stored_youtube_credentials(cfg))
        if channel:
            log(f"  3) 연결된 채널: {channel}")
    log("=" * 62)

    if secret_ok and token_ok:
        if ask_yes_no("이미 준비됐습니다. 다시 로그인할까요?", False):
            youtube_login(cfg, force=True)
        return
    if secret_ok:
        log("⚠️  로그인 전에 확인하세요")
        log("  · 승인 화면에서 '테스트 사용자'로 등록한 Google 계정을 선택해야 합니다.")
        log("  · 등록 안 된 계정을 고르면 403 access_denied 로 실패합니다.")
        log(f"  · 테스트 사용자 등록: {YOUTUBE_AUDIENCE_URL}")
        if ask_yes_no("테스트 사용자 설정 페이지를 먼저 열까요?", False):
            open_url(YOUTUBE_AUDIENCE_URL)
        if ask_yes_no("지금 브라우저로 YouTube 로그인을 진행할까요?", True):
            youtube_login(cfg)
        return
    if ask_yes_no("OAuth 파일이 아직 없습니다. 단계별 설정 안내를 열까요?", True):
        youtube_setup_guide()


# --------------------------------------------------------------------------- #
# YouTube Shorts (공식 Data API v3)
# --------------------------------------------------------------------------- #
def youtube_error_message(exc: Exception) -> str:
    """YouTube API 오류를 다음에 무엇을 할지 알 수 있는 한국어 메시지로 바꿉니다."""
    # googleapiclient 버전마다 reason 속성에 코드가 들어가기도, 메시지가 들어가기도 해서
    # 오류 전체 텍스트(reason 코드가 Details 에 항상 포함됨)에서 코드를 찾습니다.
    blob = f"{getattr(exc, 'reason', '')} {getattr(exc, 'content', '')} {exc}"
    detail = (str(exc).strip().splitlines() or [""])[0] or exc.__class__.__name__
    tips = {
        "uploadLimitExceeded": (
            "YouTube 채널의 업로드 한도를 초과했습니다. (uploadLimitExceeded)\n"
            "   · API 할당량이 아니라 채널 자체의 24시간 업로드 제한입니다 (새 채널·미인증 채널일수록 낮습니다).\n"
            "   · 약 하루가 지나면 풀리니, 내일 다시 게시하거나 예약 게시를 사용하세요.\n"
            "   · 급하면 수동 게시 폴백으로 브라우저에서 직접 올리세요."
        ),
        "quotaExceeded": (
            "YouTube API 일일 사용량(쿼터)을 초과했습니다. (quotaExceeded)\n"
            "   · 기본 할당량 10,000 units/일, 업로드 1건 = 1,600 units → 하루 약 6개입니다.\n"
            "   · 할당량은 태평양 표준시 자정에 초기화됩니다."
        ),
        "insufficientPermissions": (
            "이 토큰에는 이 작업에 필요한 권한이 없습니다. (insufficientPermissions)\n"
            "   · 업로드 토큰은 공개 상태 조회(videos.list)·영상 삭제(videos.delete)를 할 수 없습니다.\n"
            "   · python publish.py --youtube-login-full 로 읽기·삭제 권한을 따로 받으세요 (업로드 토큰은 그대로).\n"
            "   · 또는 config.json 의 youtube.api_key 로 공개된 영상만 확인할 수 있습니다."
        ),
    }
    for code, tip in tips.items():
        if code in blob:
            return tip
    return detail


def build_youtube_body(meta: dict, yt: dict, privacy: str,
                       publish_at: str | None = None) -> dict:
    """videos.insert 요청 본문을 만듭니다.

    publish_at(예약 공시 시각)이 있으면 **비공개로 업로드하고 그 시각에 공개**합니다.
    YouTube 규칙상 publishAt 은 privacyStatus=private 일 때만 쓸 수 있고, 공개 시점의
    공개 범위를 따로 고를 수 없습니다(항상 공개). 이 함수는 네트워크를 쓰지 않아
    단위 테스트(promo/test_publish.py)가 그대로 검증합니다.
    """
    desc = meta["desc"]
    if meta["hashtags"]:
        desc = f"{desc}\n\n{meta['hashtags']}" if desc else meta["hashtags"]

    # YouTube 태그 상한은 개수가 아니라 **전체 500자**입니다 — 넘으면 업로드가 거부됩니다.
    tags: list[str] = []
    used = 0
    for raw in list(yt.get("tags", [])) + [t.lstrip("#") for t in meta["hashtags"].split() if t.lstrip("#")]:
        tag = str(raw).strip()
        if not tag:
            continue
        need = len(tag) + (1 if tags else 0)
        if used + need > 500:
            break
        tags.append(tag)
        used += need
    status = {
        "privacyStatus": "private" if publish_at else privacy,
        "selfDeclaredMadeForKids": False,
    }
    if publish_at:
        status["publishAt"] = publish_at
    return {
        "snippet": {
            "title": str(meta["title"])[:100],   # YouTube 제목 상한(100자초과 시 업로드 거부)
            "description": desc,
            "tags": tags,
            "categoryId": str(yt.get("category_id", "27")),  # 27 = Education
            "defaultLanguage": "ko",
        },
        "status": status,
    }


def load_full_youtube_credentials(cfg: dict):
    """공개 상태 조회·예약 취소용(넓은 범위) 토큰. 없으면 None — 업로드 토큰과 별개입니다."""
    return load_stored_youtube_credentials(cfg, scopes=YOUTUBE_FULL_SCOPES,
                                           token_name=YOUTUBE_FULL_TOKEN_NAME)


def youtube_full_status(cfg: dict) -> tuple[bool, str]:
    """읽기·삭제 토큰의 상태를 사유까지 돌려줍니다 — 메뉴 32 준비 점검이 씁니다.

    load_full_youtube_credentials 는 실패를 None 하나로만 알려 줘서 화면에는
    "먼저 --youtube-login-full 을 실행하세요"만 남고 실제 원인(만료·갱신 거부·
    권한 부족)은 보이지 않았습니다. 여기서는 갱신 오류를 그대로 보여 줍니다.
    """
    token_file = SECRETS_DIR / YOUTUBE_FULL_TOKEN_NAME
    if not token_file.exists():
        return False, "없음 — python publish.py --youtube-login-full 로 로그인하세요"
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
    except ImportError:
        return False, "google-auth 미설치 — pip install -r requirements.txt"
    try:
        creds = Credentials.from_authorized_user_file(str(token_file), YOUTUBE_FULL_SCOPES)
    except Exception as exc:
        return False, f"토큰 파일을 읽지 못했습니다: {exc}"
    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except Exception as exc:
            detail = re.sub(r"\s+", " ", youtube_error_message(exc)).strip()
            if "invalid_grant" in detail:
                detail = "토큰이 만료·폐기되었습니다(invalid_grant)"
            if len(detail) > 110:
                detail = detail[:107] + "…"
            return False, f"갱신 실패 — {detail}"
        try:
            token_file.write_text(creds.to_json(), encoding="utf-8")
        except OSError:
            pass
    if creds.expired or not creds.valid:
        return False, "만료됨 — 다시 로그인하세요"
    missing = [scope for scope in YOUTUBE_FULL_SCOPES if scope not in (creds.scopes or [])]
    if missing:
        return False, "읽기·삭제 권한 없음 — --youtube-login-full 로 다시 로그인하세요"
    return True, "유효"


def ensure_full_youtube(cfg: dict, *, allow_login: bool = False) -> bool:
    """읽기·삭제 토큰을 준비합니다 — 실패 사유와 다음 행동을 함께 보여 줍니다.

    토큰이 없다고 조용히 끝내면 사용자는 "선택만 하고 메인 메뉴로 돌아갔다"고
    느낍니다. allow_login=True(메뉴 32 마법사처럼 사용자가 직접 고른 자리)일
    때만 브라우저 로그인을 제안합니다 — 테스트·자동 실행·파이프 입력에서
    로그인 창이 떠 대기하는 일을 막기 위해서입니다.
    """
    ready, reason = youtube_full_status(cfg)
    if ready:
        return True
    warn(f"읽기·삭제 토큰을 쓸 수 없습니다 — {reason}")
    log("   · 예약 직후 비공개·공개 시각 확인과 실패한 예약 정리에 필요합니다.")
    if "invalid_grant" in reason:
        log("   · OAuth 앱이 '테스트' 상태면 7일마다 만료됩니다 — Google Cloud → OAuth 동의 화면 → 앱 게시")
        log("     로 바꾸면 다시 로그인하지 않아도 오래 유지됩니다.")
    if allow_login and sys.stdin.isatty() and ask_yes_no(
            "지금 읽기·삭제 권한으로 로그인할까요? (브라우저 승인 1회)", True):
        if youtube_full_login(cfg) and youtube_full_status(cfg)[0]:
            return True
        warn("로그인했지만 토큰을 확인하지 못했습니다 — 메뉴 28 에서 다시 확인하세요.")
    else:
        log("   · 나중에: 메뉴 28 → 읽기·삭제 권한 로그인 또는 python publish.py --youtube-login-full")
    return False


def youtube_full_login(cfg: dict, *, force: bool = False) -> bool:
    """공개 확인·예약 취소에 필요한 넓은 범위로 로그인해 별도 토큰을 저장합니다."""
    creds = get_youtube_credentials(cfg, interactive=True, force=force, allow_non_tty=True,
                                    scopes=YOUTUBE_FULL_SCOPES,
                                    token_name=YOUTUBE_FULL_TOKEN_NAME)
    if not creds:
        return False
    ok("YouTube 읽기·삭제 권한 로그인 완료 — 토큰을 따로 저장했습니다.")
    log("  · 기존 업로드 토큰은 그대로라 게시·예약은 다시 로그인하지 않아도 됩니다.")
    log("  · 이제 python publish.py --verify-schedules / --cancel-native 예약ID 를 쓸 수 있습니다.")
    if YOUTUBE_FULL_SCOPES[1] not in (creds.scopes or []):
        warn("승인된 범위에 force-ssl 이 없습니다 — OAuth 동의 화면에서 범위를 추가한 뒤 다시 로그인하세요.")
    return True


def fetch_youtube_status(cfg: dict, video_ids: list[str]) -> tuple[dict[str, dict], bool] | None:
    """YouTube 영상의 실제 공개 상태를 조회합니다(저장된 토큰·API 키만 사용, 브라우저 로그인 없음).

    반환: ({video_id: {privacy, publish_at, upload_status, title}}, 비공개까지 보이는지)
      - 넓은 범위 토큰·업로드 토큰 → 모두 볼 수 있음(True)
      - API 키만 → 공개 영상만(False) — 이때는 '없음'을 삭제로 단정하면 안 됩니다.
    조회 자체가 실패하면 None — 호출자는 장부를 바꾸지 않아야 합니다.
    """
    if not video_ids:
        return {}, True
    try:
        from googleapiclient.discovery import build
    except ImportError:
        warn("google-api-python-client 미설치 — pip install -r requirements.txt")
        return None

    service = None
    private_visible = False
    for creds in (load_full_youtube_credentials(cfg), load_stored_youtube_credentials(cfg)):
        if creds is None:
            continue
        try:
            service = build("youtube", "v3", credentials=creds, cache_discovery=False)
            private_visible = True
            break
        except Exception as exc:
            warn(f"YouTube 연결 실패: {youtube_error_message(exc)}")
    api_key = str(cfg.get("youtube", {}).get("api_key") or "")
    key_usable = bool(api_key) and not api_key.startswith("YOUR_")
    if service is None and key_usable:
        try:
            service = build("youtube", "v3", developerKey=api_key, cache_discovery=False)
            private_visible = False
        except Exception as exc:
            warn(f"YouTube API 키 연결 실패: {youtube_error_message(exc)}")
    if service is None:
        warn("YouTube 공개 상태를 확인하려면 읽기 권한이 필요합니다:")
        log("   · python publish.py --youtube-login-full  (읽기·삭제 권한으로 따로 로그인)")
        log("   · 또는 config.json 의 youtube.api_key (공개된 영상만 확인 가능)")
        return None

    def query() -> dict[str, dict]:
        found: dict[str, dict] = {}
        for i in range(0, len(video_ids), 50):
            resp = service.videos().list(part="status,snippet",
                                         id=",".join(video_ids[i:i + 50])).execute()
            for item in resp.get("items") or []:
                status = item.get("status", {})
                found[item.get("id", "")] = {
                    "privacy": (status.get("privacyStatus") or "").lower(),
                    "publish_at": status.get("publishAt", ""),
                    "upload_status": status.get("uploadStatus", ""),
                    "title": item.get("snippet", {}).get("title", ""),
                }
        return found

    try:
        return query(), private_visible
    except Exception as exc:
        message = youtube_error_message(exc)
        # 업로드 범위 토큰으로는 videos.list 가 403 입니다 — API 키로 공개 영상만 다시 시도합니다.
        if private_visible and key_usable and "insufficient" in str(exc).lower():
            try:
                service = build("youtube", "v3", developerKey=api_key, cache_discovery=False)
                warn("업로드 토큰으로는 공개 상태를 볼 수 없어 API 키로 공개된 영상만 확인합니다.")
                return query(), False
            except Exception:
                pass
        warn(f"YouTube 상태를 확인하지 못했습니다: {message}")
        return None


# 예약 시각이 지나도 YouTube 가 곧바로 공개하지 않는 경우가 있어, 확인 지연을 이만큼 허용합니다.
VERIFY_GRACE = timedelta(minutes=15)


def verify_native_schedules(cfg: dict, *, dry_run: bool = False,
                            fetcher=None, now: datetime | None = None) -> int:
    """YouTube 예약 게시가 실제로 공개됐는지 확인해 장부·이력에 반영합니다.

    - public/unlisted → published
    - videos.list 에 없음 → missing (삭제·다른 계정 이동 등)
    - private + 예약 시각 경과(15분 초과) → 그대로 두고 경고(YouTube 처리 지연 가능)
    반환: 상태를 바꾼 건수. dry_run 이면 출력만 하고 저장하지 않습니다.
    """
    items = load_native_schedules()
    pending = [i for i in items if i.get("status") == "scheduled"]
    if not pending:
        log("확인할 YouTube 예약 게시가 없습니다.")
        return 0
    now = now or datetime.now().astimezone()
    ids = [str(i.get("video_id") or "") for i in pending if i.get("video_id")]
    log(f"\n🔎 YouTube 예약 게시 확인 — {len(ids)}건")
    raw = (fetcher or fetch_youtube_status)(cfg, ids)
    if raw is None:
        warn("상태를 가져오지 못해 장부를 그대로 두었습니다.")
        return 0
    # fetcher 는 (상태, 비공개까지 보이는지) 또는 테스트용 dict 를 돌려줍니다.
    statuses, private_visible = raw if isinstance(raw, tuple) else (raw, True)

    changed = 0
    for item in pending:
        vid = str(item.get("video_id") or "")
        info = statuses.get(vid)
        when = schedule_when(item, "publish_at")
        label = f"{vid} · {item.get('title', '')[:40]}"
        privacy = (info or {}).get("privacy", "")
        if info is None and not private_visible:
            # API 키만으로는 비공개(예약 대기) 영상이 목록에 나오지 않습니다.
            warn(f"  {label}: API 키로는 예약 대기 영상을 볼 수 없습니다 — "
                 "--youtube-login-full 로 읽기 권한을 추가하면 확인됩니다.")
            continue
        if info is None:
            note = "YouTube 에서 찾을 수 없음(삭제·비공개 전환)"
            warn(f"  {label}: {note}")
            if not dry_run:
                item.update(status="missing", checked_at=now_iso(), note=note)
                append_history(event="verify-schedule", status="missing", platform="yt",
                               video=str(item.get("video", "")), title=item.get("title", ""),
                               url=f"https://youtu.be/{vid}", message=note)
            changed += 1
        elif privacy in ("public", "unlisted"):
            note = "공개 확인" if privacy == "public" else "일부 공개로 확인"
            ok(f"  {label}: {note}")
            if not dry_run:
                item.update(status="published", checked_at=now_iso(), note=note,
                            actual_privacy=privacy)
                append_history(event="verify-schedule", status="published", platform="yt",
                               video=str(item.get("video", "")), title=item.get("title", ""),
                               url=f"https://youtu.be/{vid}", message=note)
            changed += 1
        elif when is not None and now - when > VERIFY_GRACE:
            warn(f"  {label}: 예약 시각이 {humanize_when(when, now)}지만 아직 "
                 f"{privacy or '비공개'} — YouTube 처리 지연일 수 있습니다(다음에 다시 확인).")
            if dry_run:
                item["note"] = " 예약 시각 경과 후에도 비공개 — 재확인 필요"
            else:
                item["checked_at"] = now_iso()
                item["note"] = "예약 시각 경과 후에도 비공개 — 재확인 필요"
        else:
            scheduled_at = (info or {}).get("publish_at") or item.get("publish_at", "")
            log(f"  {label}: 예약됨(비공개) — {scheduled_at} 공개 예정")

    if dry_run:
        log(f"\n미리보기입니다 — {changed}건이 바뀔 예정이었습니다(저장하지 않음).")
        return changed
    if changed:
        save_native_schedules(items)
    log(f"\n확인 완료 — {changed}건 갱신 · 장부 {NATIVE_SCHEDULE_FILE.name}")
    return changed


def cancel_native_schedule(identifier: str, cfg: dict) -> bool:
    """YouTube 예약 게시를 취소합니다 — 예약된 영상을 YouTube 에서 삭제합니다.

    삭제는 읽기·삭제 권한(force-ssl)이 필요해 `--youtube-login-full` 토큰을 씁니다.
    그 토큰이 없으면 YouTube Studio 안내만 하고 장부는 그대로 둡니다.
    """
    key = (identifier or "").strip()
    if not key:
        warn("취소할 예약 ID(또는 영상 ID)를 입력하세요.")
        return False
    items = load_native_schedules()
    matched = [i for i in items if key in (i.get("id"), i.get("video_id"))]
    if not matched:
        warn(f"YouTube 예약 장부에 없는 ID 입니다: {key}")
        log("   · 현황: python publish.py --schedules")
        return False
    item = matched[0]
    vid = str(item.get("video_id") or "")
    if item.get("status") != "scheduled":
        warn(f"이미 '{NATIVE_STATUS_LABELS.get(item.get('status'), item.get('status'))}' 상태입니다: {vid}")
        return False
    creds = load_full_youtube_credentials(cfg)
    if creds is None:
        warn("예약 취소는 YouTube 영상 삭제 권한이 필요합니다.")
        log("   · python publish.py --youtube-login-full  (읽기·삭제 권한으로 로그인)")
        log("   · 또는 YouTube Studio → 콘텐츠 → 예약됨 에서 직접 취소·삭제")
        return False
    try:
        from googleapiclient.discovery import build
        service = build("youtube", "v3", credentials=creds, cache_discovery=False)
        service.videos().delete(id=vid).execute()
    except Exception as exc:
        message = youtube_error_message(exc)
        if "404" in message or "notFound" in message:
            warn(f"이미 YouTube 에 없는 영상입니다 — 장부만 정리합니다: {vid}")
        else:
            fail(f"YouTube 영상 삭제 실패: {message}")
            log("   · YouTube Studio 에서 직접 삭제한 뒤 다시 실행하면 장부가 정리됩니다.")
            return False
    item.update(status="canceled", checked_at=now_iso(), note="사용자 취소(영상 삭제)")
    save_native_schedules(items)
    append_history(event="cancel-schedule", status="canceled", platform="yt",
                   video=str(item.get("video", "")), title=item.get("title", ""),
                   url=f"https://youtu.be/{vid}", message="YouTube 예약 게시 취소(영상 삭제)")
    ok(f"예약을 취소하고 영상을 삭제했습니다: https://youtu.be/{vid}")
    return True


def upload_youtube(video: Path, meta: dict, cfg: dict, dry_run: bool,
                   publish_at: str | None = None) -> str | None:
    """YouTube Shorts 업로드.

    publish_at 이 있으면 YouTube 자체 예약 게시를 씁니다 — 지금 업로드(비공개)하고
    지정 시각에 YouTube 가 공개하므로, 이 PC 가 꺼져 있어도 정시에 공개됩니다.
    """
    yt = cfg.get("youtube", {})
    if not yt.get("enabled", True):
        return None
    if dry_run:
        if publish_at:
            log(f"   [YouTube Shorts] 예약 게시 예정 (dry-run) — {publish_at} 에 공개")
        else:
            log("   [YouTube Shorts] 업로드 예정 (dry-run)")
        return "dry-run"
    try:
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
    except ImportError:
        fail("google-api-python-client 미설치 — pip install -r requirements.txt")
        return None
    creds = get_youtube_credentials(cfg, interactive=True)
    if not creds:
        return None

    youtube = build("youtube", "v3", credentials=creds)
    body = build_youtube_body(meta, yt, args_youtube_privacy(yt), publish_at)
    media = MediaFileUpload(str(video), mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    log("   YouTube 업로드 시작..." + (f" (예약 공개 {publish_at})" if publish_at else ""))
    response = None
    try:
        while response is None:
            status, response = request.next_chunk()
            if status:
                log(f"   업로드 진행률: {int(status.progress() * 100)}%")
    except Exception as exc:   # 업로드 오류가 나도 게시 도구 전체가 죽지 않게 합니다 (IG·TikTok과 동일)
        fail(f"YouTube 업로드 실패: {youtube_error_message(exc)}")
        return None
    video_id = response.get("id")
    if publish_at:
        # YouTube 가 publishAt 을 받아들였는지 응답으로 확인합니다 —
        # 거부·무시되면 영상이 바로 공개될 수 있어 여기서 반드시 확인합니다.
        status = response.get("status", {}) or {}
        got_privacy = status.get("privacyStatus", "")
        got_at = status.get("publishAt", "")
        if got_privacy == "private" and got_at:
            ok(f"   YouTube 예약 접수 확인 — 비공개 · {got_at} 공개 예정")
        else:
            warn(f"   ⚠️ 예약 접수가 확인되지 않았습니다 (privacyStatus={got_privacy or '?'}, "
                 f"publishAt={got_at or '없음'}) — YouTube Studio 에서 공개 상태를 확인하세요.")
    return f"https://youtu.be/{video_id}"


def args_youtube_privacy(yt: dict) -> str:
    if _yt_privacy_override:
        return _yt_privacy_override
    return yt.get("privacy", "public")


# --------------------------------------------------------------------------- #
# 게시된 영상 메타 갱신 — 새 설명 형식(모든 단어·퀴즈 정답 위치) 반영
# --------------------------------------------------------------------------- #
YT_URL_RE = re.compile(r"youtu\.be/([\w-]+)")


def yt_refresh_targets(video: Path | None = None) -> list[dict]:
    """게시 이력에서 YouTube 영상 id·로컬 경로를 모읍니다(같은 영상은 마지막 게시 기준)."""
    found: dict[str, dict] = {}
    for r in read_history_rows():
        if r.get("event") != "publish":
            continue
        m = YT_URL_RE.search(r.get("url", ""))
        if not m:
            continue
        path = Path(r.get("video", "") or "")
        if not path.is_absolute():
            path = PROMO / path
        if video is not None and path.resolve() != video.resolve():
            continue
        found[m.group(1)] = {"video_id": m.group(1), "video": path, "title": r.get("title", "")}
    return list(found.values())[::-1]  # 최근 게시한 영상이 먼저 오도록


def refresh_youtube_descriptions(cfg: dict, *, video: Path | None = None,
                                 apply: bool = False, keep_title: bool = False) -> None:
    """게시된 YouTube 영상의 제목·설명을 최신 형식으로 다시 만듭니다.

    make_shorts.py 가 남긴 메타(*.json)로 새 형식 설명(모든 단어·퀴즈 정답 위치 포함)을
    만들어 YouTube videos.update 로 교체합니다. 태그·카테고리·언어 설정은 그대로 두고
    설명(과 선택적으로 제목)만 바꿉니다. 이미 공개된 영상이라 조심스럽게 바꾸도록
    기본은 미리보기이고, apply=True 일 때만 실제로 수정합니다.
    """
    targets = yt_refresh_targets(video)
    if not targets:
        warn("게시 이력에서 YouTube 영상을 찾지 못했습니다. (--history 로 확인)")
        return
    plans: list[dict] = []
    skipped: list[str] = []
    for t in targets:
        saved = load_video_meta(t["video"])
        if not saved:
            # 메타가 없으면 영상에 무엇이 들어갔는지 몰라 설명을 지어내면 어긋납니다 — 건너뜁니다.
            # (예전 영상은 메타가 없어 수십 줄이 쌓이므로 마지막에 묶어서 알립니다.)
            skipped.append(f"{t['video'].name} ({t['video_id']})")
            continue
        m_args = argparse.Namespace(video=str(t["video"]), unit=None, title=None, desc=None,
                                    platforms="auto", dry_run=True, youtube_privacy=None,
                                    allow_repeat=False)
        meta = build_meta(cfg, m_args)
        desc = meta["desc"]
        if meta.get("hashtags"):
            desc = f"{desc}\n\n{meta['hashtags']}" if desc else meta["hashtags"]
        plans.append({**t, "meta": meta, "new_desc": desc})
    if skipped:
        preview = ", ".join(skipped[:3]) + (f" … 외 {len(skipped) - 3}건" if len(skipped) > 3 else "")
        warn(f"메타 없음 — 건너뜁니다({len(skipped)}건): {preview}")
        log("   · 제목·설명은 영상 옆 메타(*.json)로 만들므로, 그 파일 없이는 영상 내용을 알 수 없습니다.")
    if not plans:
        warn("메타가 있는 영상이 없어 갱신할 수 없습니다.")
        return

    log(f"\n🎬 게시된 영상 설명 갱신 대상 {len(plans)}건 (새 형식: 모든 단어·정답 위치)")
    for i, p in enumerate(plans, 1):
        log(f"  {i}. {p['video'].name} · https://youtu.be/{p['video_id']}")
        if keep_title:
            log(f"     제목: 유지 — {p['title'][:60]}")
        else:
            log(f"     제목(신): {p['meta']['title']}")
        log(f"     설명(신): {len(p['new_desc']):,}자 — {p['new_desc'].splitlines()[0]}")
    if len(plans) == 1:
        log("\n--- 새 설명 전체 ---")
        log(plans[0]["new_desc"])
        log("--- 여기까지 ---")
    if not apply:
        log("\n미리보기입니다. 적용하려면 --apply 를 붙이거나 메뉴 30 번을 사용하세요.")
        return

    try:
        from googleapiclient.discovery import build
    except ImportError:
        fail("google-api-python-client 미설치 — pip install -r requirements.txt")
        return
    creds = get_youtube_credentials(cfg, interactive=True)
    if not creds:
        return
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    done = 0
    for p in plans:
        vid = p["video_id"]
        try:
            resp = youtube.videos().list(part="snippet", id=vid).execute()
            found = resp.get("items") or []
            if not found:
                warn(f"YouTube 에서 영상을 찾지 못했습니다(삭제·비공개?): {vid}")
                continue
            old = found[0].get("snippet", {})
            # videos.update 는 snippet 을 통째로 바꾸므로 기존 태그·언어를 그대로 되돌려 넣습니다.
            snippet = {
                "title": old.get("title", "") if keep_title else p["meta"]["title"],
                "description": p["new_desc"],
                "categoryId": old.get("categoryId") or "27",
                "tags": old.get("tags", []),
            }
            for key in ("defaultLanguage", "defaultAudioLanguage"):
                if old.get(key):
                    snippet[key] = old[key]
            youtube.videos().update(part="snippet", body={"id": vid, "snippet": snippet}).execute()
            done += 1
            ok(f"갱신 완료: {p['video'].name} → https://youtu.be/{vid}")
            append_history(event="refresh-desc", status="success", platform="yt",
                           video=str(p["video"]), title=snippet["title"],
                           url=f"https://youtu.be/{vid}",
                           message="제목·설명 갱신" + (" (제목 유지)" if keep_title else ""))
        except Exception as exc:  # 영상마다 기록만 남기고 다음 영상은 계속 진행합니다.
            warn(f"갱신 실패: {vid} — {exc}")
            append_history(event="refresh-desc", status="failed", platform="yt",
                           video=str(p["video"]), title=p["meta"]["title"],
                           url=f"https://youtu.be/{vid}", message=str(exc)[:200])
    ok(f"YouTube 설명 갱신 완료: {done}/{len(plans)}건")


# --------------------------------------------------------------------------- #
# Instagram Reels (instagrapi)
# --------------------------------------------------------------------------- #
def instagram_login(cl, ig: dict) -> None:
    """instagrapi 로그인. 2FA·챌린지 코드를 처리합니다."""
    username = str(ig.get("username") or "")
    password = str(ig.get("password") or "")
    verification_code = str(ig.get("verification_code") or "").strip()
    totp_secret = str(ig.get("totp_secret") or "").strip()
    proxy = str(ig.get("proxy") or "").strip()
    if proxy:
        try:
            cl.set_proxy(proxy)
            log(f"   Instagram 프록시 사용: {proxy}")
        except Exception as exc:
            warn(f"프록시 설정 실패(무시하고 진행): {exc}")

    def challenge_code_handler(_username: str, choice) -> str:
        label = getattr(choice, "value", choice)
        warn(f"Instagram 인증 챌린지가 필요합니다 ({label}).")
        return input("Instagram 인증 코드 입력: ").strip()

    try:
        cl.challenge_code_handler = challenge_code_handler
        cl.delay_range = [1, 3]
    except Exception:
        pass

    if verification_code:
        log("   config.json 의 instagram.verification_code 로 2단계 인증합니다.")
        cl.login(username, password, verification_code=verification_code)
        return
    if totp_secret:
        try:
            from pyotp import TOTP
        except ImportError:
            warn("2단계 인증 자동 입력에는 pyotp 가 필요합니다: pip install pyotp")
        else:
            log("   totp_secret 으로 2단계 인증 코드를 생성합니다.")
            cl.login(username, password, verification_code=TOTP(totp_secret).now())
            return
    try:
        cl.login(username, password)
    except Exception as exc:
        text = str(exc).lower()
        if any(key in text for key in ("two-factor", "2fa", "verification", "challenge", "code")):
            warn("Instagram 2단계 인증으로 보입니다.")
            code = input("Instagram 인증 코드(2FA) 입력: ").strip()
            if not code:
                raise
            cl.login(username, password, verification_code=code)
        else:
            raise


def upload_instagram(video: Path, meta: dict, cfg: dict, dry_run: bool) -> str | None:
    ig = cfg.get("instagram", {})
    if not ig.get("enabled", True):
        return None
    username = ig.get("username") or ""
    password = ig.get("password") or ""
    if dry_run:
        account = username if username and not str(username).startswith("YOUR_") else "설정된 계정"
        log(f"   [Instagram Reels] @{account} 계정에 업로드 예정 (dry-run)")
        return "dry-run"
    if not username or not password:
        warn("Instagram 설정 필요: config.json 의 instagram.username / password 를 입력하세요. (README 참고)")
        return None

    try:
        from instagrapi import Client
    except ImportError:
        fail("instagrapi 미설치 — pip install -r requirements.txt")
        return None

    session_file = SECRETS_DIR / (ig.get("session_file") or "ig_session.json")
    cl = Client()
    try:
        if session_file.exists():
            cl.load_settings(session_file)
        instagram_login(cl, ig)
        session_file.parent.mkdir(parents=True, exist_ok=True)
        cl.dump_settings(session_file)
    except Exception as e:
        fail(f"Instagram 로그인 실패: {e}")
        warn("자동 로그인이 막히면 업로드 페이지를 여는 수동 게시 폴백을 사용하세요.")
        return None

    # Instagram 캡션은 2,200자 제한이 있어 초과하면 해시태그를 남기고 자릅니다.
    caption = build_caption(meta, max_len=2200)
    try:
        log("   Instagram Reels 업로드 시작...")
        media = cl.clip_upload(str(video), caption=caption)
        return f"https://www.instagram.com/reel/{media.pk}/"
    except Exception as e:
        fail(f"Instagram 업로드 실패: {e}")
        return None


# --------------------------------------------------------------------------- #
# TikTok (선택 사항 — 비공식, 불안정)
# --------------------------------------------------------------------------- #
def upload_tiktok(video: Path, meta: dict, cfg: dict, dry_run: bool) -> str | None:
    tt = cfg.get("tiktok", {})
    if not tt.get("enabled", False):
        return None
    if dry_run:
        log("   [TikTok] 업로드 예정 (dry-run)")
        return "dry-run"
    warn(
        "TikTok 자동 업로드는 공식 API 승인이 어려워 비공식 라이브러리를 사용합니다.\n"
        "   라이브러리 버전에 따라 API가 자주 바뀌어 실패할 수 있습니다. "
        "config.json 의 tiktok.enabled=true + ms_token 설정 후 재시도하세요."
    )
    ms_token = (tt.get("ms_token") or "").strip()
    if not ms_token:
        warn("TikTok ms_token 이 config.json 에 없어 건너뜁니다.")
        return None
    try:
        from TikTokApi import TikTokApi
    except ImportError:
        warn("TikTokApi 미설치 — pip install TikTokApi playwright 후 "
             "'playwright install chromium' 을 실행하세요 (TikTok은 선택 기능)")
        return None
    try:
        api = TikTokApi()
        session = api.create_sessions(ms_tokens=[ms_token], num_sessions=1, headless=True)[0]
        result = session.upload_video(str(video), title=meta["title"] + "\n" + meta["hashtags"])
        return str(result)
    except Exception as e:
        fail(f"TikTok 업로드 실패(선택 기능, 무시 가능): {e}")
        return None


# --------------------------------------------------------------------------- #
# 터미널 원클릭 메뉴
# --------------------------------------------------------------------------- #
# 마지막 입력이 EOF(파이프 끝) 였는지 — 메뉴 루프가 무한 반복되지 않게 하는 플래그입니다.
_INPUT_EOF = False


def ask_menu(prompt: str, default: str | None = None) -> str:
    global _INPUT_EOF
    # 기본값이 없는 자리(choose_option 의 번호 선택 등)에 빈 대괄호([])가 붙지 않게 합니다.
    # 0 처럼 falsy 인 기본값도 표시되어야 하므로 None·빈 문자열만 제외합니다.
    suffix = f" [{default}]" if default is not None and default != "" else ""
    try:
        value = input(f"{prompt}{suffix}: ").strip()
    except EOFError:
        # 비대화형 실행(작업 스케줄러·파이프 입력)에서는 기본값으로 진행합니다.
        _INPUT_EOF = True
        log(f"{prompt}: 입력 없음 — 기본값 {default or '없음'} 사용")
        return default or ""
    return value if value else (default or "")


def ask_yes_no(prompt: str, default: bool = True) -> bool:
    global _INPUT_EOF
    default_text = "Y/n" if default else "y/N"
    try:
        value = input(f"{prompt} [{default_text}]: ").strip().lower()
    except EOFError:
        # 입력이 끝난 뒤에도 기본값으로 계속 물으면 반복 메뉴가 끝나지 않습니다 — 메뉴 루프가
        # 이 플래그를 보고 종료할 수 있게 ask_menu 와 같은 표시를 남깁니다.
        _INPUT_EOF = True
        log(f"{prompt}: 입력 없음 — 기본값 {'예' if default else '아니오'} 사용")
        return default
    if not value:
        return default
    return value in ("y", "yes", "예", "ㅇ")


def ask_int(prompt: str, default: int, minimum: int, maximum: int) -> int:
    while True:
        raw = ask_menu(prompt, str(default))
        try:
            value = int(raw)
        except ValueError:
            warn("숫자로 입력해 주세요.")
            continue
        if minimum <= value <= maximum:
            return value
        warn(f"{minimum}~{maximum} 범위로 입력해 주세요.")


def choose_option(prompt: str, options: list[tuple[str, str]], default: str = "") -> str:
    """번호로 항목을 고르는 번호 선택 도우미 — 번호·이름·키워드를 받고 Enter 는 기본값.

    테마·패턴·스타일·공개 범위·하위 메뉴 등 모든 선택 자리에서 씁니다.
    """
    values = [value for value, _label in options]
    labels = dict(options)
    if default not in values:
        default = values[0] if values else ""
    shown = f"{default} — {labels.get(default, '')}" if default else "—"
    log(f"\n{prompt} (Enter: {shown})")
    for i, (value, label) in enumerate(options, 1):
        mark = "  ← 현재" if value == default else ""
        log(f"  {i:2d}. {value:<10} — {label}{mark}")
    while True:
        raw = ask_menu("번호 선택", "").strip().lower()
        if not raw:
            return default
        if raw.isdigit():
            idx = int(raw)
            if 1 <= idx <= len(values):
                return values[idx - 1]
            warn(f"1~{len(values)} 사이 번호를 입력해 주세요.")
            continue
        if raw in values:
            return raw
        # 항목 이름·설명 키워드로도 찾습니다 (예: "문법" → grammar, "sprint" → 30일 스프린트).
        hits = [v for v, _label in options if raw in v.lower() or raw in _label.lower()]
        if len(hits) == 1:
            return hits[0]
        if hits:
            warn("여러 항목이 일치합니다: " + " · ".join(f"{v}({labels.get(v, '')})" for v in hits[:5]))
            continue
        warn(f"번호(1~{len(values)}) · 항목 이름 · 설명 키워드로 입력해 주세요.")


def choose_theme(default: str = "blue") -> str:
    """배경 테마를 번호로 고릅니다."""
    return choose_option("배경 테마", make_theme_choices(), default.lower())


def choose_pattern(default: str = "auto") -> str:
    """배경 패턴을 번호로 고릅니다."""
    return choose_option("배경 패턴", make_pattern_choices(), default.lower())


def choose_style(default: str = "classic") -> str:
    """카드 스타일을 번호로 고릅니다."""
    styles = make_short_choices()[1]
    return choose_option("카드 스타일",
                         [(s, STYLE_HINTS.get(s, s)) for s in styles], default.lower())


def choose_privacy(default: str = "unlisted") -> str:
    """YouTube 공개 범위를 번호로 고릅니다."""
    value = choose_option("YouTube 공개 범위", PRIVACY_CHOICES, default.lower())
    return value if value in ("public", "unlisted", "private") else "unlisted"


def ask_tts_engine(default: str = DEFAULT_TTS_ENGINE) -> str:
    """쇼츠 낭독에 쓸 TTS 엔진을 번호로 고릅니다 (auto / piper / windows)."""
    current = normalize_tts_engine(default)
    log(f"  (설치 상태: piper-tts {'설치됨' if piper_available() else '미설치'} · "
        f"내려받은 로컬 음성 {len(list_piper_voices())}개 · Windows 내장 음성 {len(list_windows_voices())}개)")
    picked = choose_option("쇼츠 낭독 TTS 엔진", list(TTS_ENGINES), current)
    return normalize_tts_engine(picked)


def _voice_for_engine(engine: str, current: str, male: bool = False) -> str:
    """엔진에 맞지 않는 목소리 이름이면 그 엔진의 기본값으로 대체해 돌려줍니다."""
    if engine == "piper" and not piper_voice_path(current):
        return piper_default_voice(male=male) or current
    if engine == "windows" and current and not _looks_like_windows_voice(current):
        return default_voice2() if male else default_voice()
    return current


def ask_voice(prompt: str, default: str, allow_none: bool = False, engine: str = "auto") -> str:
    """목소리를 번호로 고르거나 음성 이름을 직접 입력합니다.

    engine(auto/piper/windows) 에 따라 보여 주는 후보 목록이 달라집니다.
    auto 는 내려받은 로컬(Piper) 음성이 있으면 그 목록을, 없으면 이 PC에 설치된 Windows 음성을 보여 줍니다.
    allow_none=True 이면 '0. 없음' 항목이 생기고, 고르면 빈 문자열을 돌려줍니다(한 목소리만 사용).
    """
    engine = normalize_tts_engine(engine)
    choices = tts_voice_choices(engine)
    shown = voice_label(default, engine) if default else ("없음" if allow_none else "—")
    log(f"\n{prompt} (엔터: {shown})")
    if allow_none:
        log("  0. 없음 — 한 목소리만 사용")
    for i, (name, label) in enumerate(choices, 1):
        log(f"  {i}. {name} — {label}")
    if not choices:
        warn("내려받은 Piper 음성이 없습니다 — 메뉴 31 에서 내려받거나 엔진을 windows 로 두세요.")
    elif engine != "piper" and not list_windows_voices():
        warn("설치된 Windows 음성을 확인하지 못해 기본 후보를 보여 줍니다 — 설치된 음성 이름을 직접 입력해도 됩니다.")
    log("  번호를 고르거나 음성 이름을 직접 입력하세요.")
    raw = ask_menu("목소리 번호/이름", default or ("0" if allow_none else "")).strip()
    if allow_none and (raw == "0" or raw.lower() in ("none", "off", "-", "없음")):
        return ""
    if raw.isdigit():
        idx = int(raw)
        if 1 <= idx <= len(choices):
            return choices[idx - 1][0]
    return raw or default


def choose_unit(default: int = 1) -> int:
    while True:
        raw = ask_menu("UNIT 번호(1~30)", str(default))
        try:
            unit = int(raw)
        except ValueError:
            warn("숫자로 입력해 주세요.")
            continue
        if 1 <= unit <= 30:
            return unit
        warn("UNIT은 1부터 30까지입니다.")


def choose_platforms_menu(cfg: dict, default: str = "") -> str:
    """게시 플랫폼을 번호로 복수 선택합니다 (예: 1,3 — 이름 yt,ig 도 그대로 씁니다)."""
    enabled = resolve_platforms(cfg, "auto")
    options = [("yt", "YouTube Shorts"), ("ig", "Instagram Reels"), ("tt", "TikTok (선택 기능)")]
    default = (default or ",".join(enabled) or "yt").strip()
    log("\n게시 플랫폼 — 번호를 쉼표로 복수 선택 (예: 1,3 · 이름 yt,ig 도 가능)")
    for i, (short, label) in enumerate(options, 1):
        state = "활성" if short in enabled else "비활성/설정 필요"
        mark = "  ← 현재" if short in default.split(",") else ""
        log(f"  {i}. {short} — {label} ({state}){mark}")
    value = ask_menu("선택", default)
    names = [short for short, _ in options]
    chosen: list[str] = []
    for token in re.split(r"[,\s]+", str(value).strip().lower()):
        if not token:
            continue
        if token.isdigit() and 1 <= int(token) <= len(options):
            picked = options[int(token) - 1][0]
        elif token in names:
            picked = token
        else:
            warn(f"알 수 없는 플랫폼을 제외합니다: {token}")
            continue
        if picked not in chosen:
            chosen.append(picked)
    return ",".join(chosen) or "yt"


def ask_publish_at(prompt: str = "공개 시각(YYYY-MM-DD HH:MM)",
                   default: str | None = None) -> datetime | None:
    """YouTube 예약 공개 시각을 받습니다. 기본값이 없으면 빈 입력이 취소(None)입니다.

    과거·10분 이내 시각은 YouTube 가 거부하므로, 통과할 때까지 그 자리에서 다시 묻습니다.
    """
    while True:
        raw = ask_menu(prompt, default)
        if not raw:
            log("예약을 취소했습니다.")
            return None
        try:
            return parse_publish_at(raw)
        except ValueError as exc:
            warn(str(exc))


def choose_publish_timing(platforms: str) -> tuple[str, datetime | None] | None:
    """게시 시점을 고릅니다 — (플랫폼, 예약 시각). 예약을 취소하면 None.

    YouTube 예약 게시는 YouTube 전용이라, 다른 플랫폼을 함께 골랐으면 이번에는
    YouTube 만 예약하도록 플랫폼을 좁힙니다(나머지는 나중에 따로 게시).
    """
    names = [p.strip() for p in platforms.split(",") if p.strip()]
    if "yt" not in names:
        return platforms, None
    mode = choose_option(
        "게시 시점",
        [("now", "지금 바로 게시"),
         ("native", "YouTube 예약 게시 — 지금 업로드하고 지정 시각에 공개 (PC 불필요)")],
        "now",
    )
    if mode != "native":
        return platforms, None
    if names != ["yt"]:
        warn("YouTube 예약 게시는 YouTube 전용입니다 — 이번에는 YouTube 만 예약하고 "
             "나머지 플랫폼은 선택에서 뺍니다(따로 게시하세요).")
        platforms = "yt"
    when = ask_publish_at()
    if when is None:
        return None
    return platforms, when


def newest_video_since(started: float) -> Path | None:
    """방금 돌린 생성기가 만든 영상 — 시작 시각 이후에 만들어진 mp4 중 가장 최근.

    숙어 영상은 파일명이 첫 표현을 따라 미리 알 수 없어서, 생성을 마친 뒤 이렇게 찾습니다.
    (단순 '폴더에서 가장 최근 파일'은 다른 영상이 새로 생겼을 때 잘못 집을 수 있습니다.)
    """
    if not SHORTS_DIR.exists():
        return None
    fresh = [f for f in SHORTS_DIR.glob("*.mp4") if f.stat().st_mtime >= started - 1]
    return max(fresh, key=lambda f: f.stat().st_mtime) if fresh else None


def list_videos_menu() -> list[Path]:
    return sorted(SHORTS_DIR.glob("*.mp4"), key=lambda f: f.stat().st_mtime, reverse=True) if SHORTS_DIR.exists() else []


def choose_video_menu() -> Path | None:
    videos = list_videos_menu()
    if not videos:
        warn("assets/shorts 폴더에 mp4 영상이 없습니다.")
        return None
    log("\n게시할 영상")
    for i, video in enumerate(videos, 1):
        size = video.stat().st_size / (1024 * 1024)
        log(f"  {i}. {video.name} ({size:.1f}MB)")
    while True:
        raw = ask_menu("번호", "1")
        try:
            idx = int(raw)
        except ValueError:
            warn(f"1~{len(videos)} 사이 번호를 입력해 주세요.")
            continue
        # 0 이나 음수를 그대로 인덱스로 쓰면 목록의 마지막·앞 항목이 조용히 선택됩니다.
        if 1 <= idx <= len(videos):
            return videos[idx - 1]
        warn(f"1~{len(videos)} 사이 번호를 입력해 주세요.")


def run_batch_menu(cfg: dict) -> None:
    """메뉴 12: 여러 영상을 선택해 같은 UNIT·플랫폼으로 순차 게시합니다."""
    videos = list_videos_menu()
    if not videos:
        warn("assets/shorts 폴더에 mp4 영상이 없습니다.")
        return
    log("\n일괄 게시할 영상 (쉼표 구분, 범위 가능 — 예: 1,3,5 또는 1-3)")
    for i, video in enumerate(videos, 1):
        size = video.stat().st_size / (1024 * 1024)
        log(f"  {i}. {video.name} ({size:.1f}MB)")
    raw = ask_menu("번호", "1")
    selected: list[int] = []
    for token in raw.replace(" ", "").split(","):
        if not token:
            continue
        if "-" in token:
            a, _, b = token.partition("-")
            try:
                selected.extend(range(int(a), int(b) + 1))
            except ValueError:
                continue
        else:
            try:
                selected.append(int(token))
            except ValueError:
                continue
    picked = [videos[i - 1] for i in dict.fromkeys(selected) if 1 <= i <= len(videos)]
    if not picked:
        warn("선택한 영상이 없습니다.")
        return
    for video in picked:
        saved = load_video_meta(video)
        log(f"  · {video.name}" + (f" — {describe_saved_meta(saved)} (제목·설명 자동)"
                               if saved else " — 메타 없음"))
    # 메타가 있는 영상은 제목·설명이 자동 생성되므로 UNIT 을 묻지 않습니다(메뉴 11 과 같은 규칙).
    if any(not load_video_meta(v) for v in picked):
        unit = choose_unit()
    else:
        unit = None
        log("선택한 영상 모두에 메타가 있어 제목·설명이 자동 생성됩니다.")
    platforms = choose_platforms_menu(cfg)
    allow_repeat = ask_yes_no("이미 게시한 영상도 다시 게시할까요?", False)
    if not allow_repeat:
        skipped = [v for v in picked if posted_platforms(v)]
        if skipped:
            for video in skipped:
                warn(f"{video.name}: 이미 게시된 영상이라 건너뜁니다.")
            picked = [v for v in picked if v not in skipped]
            if not picked:
                warn("새로 게시할 영상이 없습니다. (중복 허용을 선택하면 다시 게시할 수 있습니다.)")
                return
    # 건너뛴 영상을 뺀 뒤에 물어야 예약 안내의 개수가 실제 업로드 수와 같습니다.
    timing = choose_publish_timing(platforms)
    if timing is None:
        return
    platforms, first_when = timing
    interval = ask_int("예약 공개 간격(일)", 1, 1, 30) if first_when else 1
    if first_when:
        log(f"  · {len(picked)}개를 {first_when:%Y-%m-%d %H:%M} 부터 {interval}일 간격으로 공개합니다."
            " (지금 업로드 · PC 불필요)")
    dry_run = ask_yes_no("dry-run으로 미리 확인할까요?", True)
    if not dry_run:
        log("⚠️ 실제 게시를 진행합니다. 각 플랫폼에 콘텐츠가 업로드됩니다.")
        if first_when:
            log(f"   YouTube 예약 게시 — 지금 업로드하고 {first_when:%Y-%m-%d %H:%M} 부터 "
                f"{interval}일 간격으로 공개합니다.")
        if not ask_yes_no(f"{len(picked)}개 영상을 정말 게시할까요?", False):
            log("일괄 게시를 취소했습니다.")
            return
    for index, video in enumerate(picked):
        log(f"\n▶ {video.name} 게시 시작")
        v_args = argparse.Namespace(
            video=str(video), unit=unit, title=None, desc=None,
            platforms=platforms, dry_run=dry_run, youtube_privacy=None,
            allow_repeat=allow_repeat,
            publish_at=(publish_at_iso(first_when + timedelta(days=interval * index))
                        if first_when else None),
            # 예약 게시는 업로드가 이미 끝난 뒤라 브라우저 폴백이 의미 없습니다.
            manual_fallback=False if first_when else None,
        )
        publish_single(cfg, v_args, video)
    ok(f"일괄 게시 처리 완료: {len(picked)}개 영상")


# ------------------------------------------------------- 콘텐츠 자동 준비 ----
AUTO_KINDS = ("unit", "idioms", "frequency", "paraphrase", *KIND_SPECS)


def next_unit_with_remaining() -> int | None:
    """남은 단어가 가장 많은 UNIT 을 돌려줍니다(모두 소진되면 None)."""
    best, best_n = None, -1
    for i in range(1, 31):
        words = load_unit_words(i) or []
        used = posted_words_for_unit(i)
        n = len([w for w in words if normalize_word(w[0]) not in used])
        if n > best_n:
            best, best_n = i, n
    return best if best_n > 0 else None


def voice_accent(name: str) -> str:
    """목소리의 영어 억양 — "US"(미국식) / "GB"(영국식) / 모르면 빈 문자열."""
    text = str(name or "").strip()
    if text.startswith("en_US-") or text.startswith("en-US-"):
        return "US"
    if text.startswith("en_GB-") or text.startswith("en-GB-"):
        return "GB"
    for voice, culture, _gender in list_windows_voices():
        if voice != text:
            continue
        culture = culture.lower()
        if culture.startswith("en-us"):
            return "US"
        if culture.startswith("en-gb"):
            return "GB"
    return ""


def us_uk_accents(saved: dict | None) -> list[str]:
    """영상 메타에 기록된 목소리의 영어 억양 — ["GB", "US"] 처럼 정렬해 돌려줍니다."""
    voices = [str(v) for v in ((saved or {}).get("voices") or [])]
    return sorted({voice_accent(v) for v in voices if voice_accent(v)})


def missing_us_uk(saved: dict | None) -> bool:
    """미국식·영국식이 한 영상에 함께 있지 않으면 True — 업로드 전 필수 조건입니다."""
    return not {"US", "GB"} <= set(us_uk_accents(saved))


def _accent_voices(engine: str) -> tuple[list[str], list[str]]:
    """엔진에서 쓸 수 있는 (미국식 목소리, 영국식 목소리) 목록."""
    if normalize_tts_engine(engine) == "piper":
        voices = list_piper_voices()
    else:
        voices = [name for name, culture, _gender in list_windows_voices()
                  if culture.lower().startswith("en")]
    return ([v for v in voices if voice_accent(v) == "US"],
            [v for v in voices if voice_accent(v) == "GB"])


def us_uk_voice_pair(engine: str = "auto", index: int = 0) -> tuple[str, str, str]:
    """미국식 1회 + 영국식 1회 목소리 쌍 — (미국식, 영국식, 실제 엔진).

    요청 엔진에 두 억양이 모두 없으면 Windows 내장 → Piper 순서로 찾습니다.
    index 로 미국식×영국식 조합을 순서대로 돌려, 영상마다 두 목소리가 함께 바뀝니다.
    찾지 못하면 ("", "", 요청 엔진) 을 돌려줍니다.
    """
    requested = resolve_tts_engine(engine, "")
    for candidate in (requested, "windows", "piper"):
        us, gb = _accent_voices(candidate)
        if us and gb:
            # 모든 조합을 한 번씩 쓰고 다시 처음으로 — 이웃한 영상은 항상 다른 조합입니다.
            step = int(index) % (len(us) * len(gb))
            return us[step % len(us)], gb[step // len(us)], candidate
    return "", "", requested


# 영상마다 배경색을 자동으로 조금씩 돌리는 색상 회전(도).
# 테마가 같아도(예: blue) 영상마다 다른 색감이 나므로 10편이 서로 구분됩니다.
LOOK_HUE_STEPS = (0, 18, -18, 36, -36, 54, -54, 72, -72, 90)


# 영상마다 목소리 조합을 바꾸려면 같은 억양 음성이 최소 2개씩 필요합니다.
MIN_ACCENT_VOICES = 2


def accent_voice_counts(engine: str) -> tuple[int, int]:
    """엔진에서 쓸 수 있는 (미국식, 영국식) 음성 개수 — 메뉴 31 상태 표시용."""
    us, gb = _accent_voices(resolve_tts_engine(engine, ""))
    return len(us), len(gb)


def check_accent_voice_supply(engine: str) -> bool:
    """미국식·영국식 음성이 각각 2개 이상 있는지 점검하고, 부족하면 경고합니다.

    1개씩만 있어도 낭독은 되지만(두 억양이 한 영상에 들어감) 모든 영상이 같은
    목소리 쌍이 되므로, 영상마다 목소리를 바꾸려면 각각 2개 이상이 필요합니다.
    메뉴 31(TTS 설정)에서 현재 엔진 기준으로 확인합니다.
    """
    effective = resolve_tts_engine(engine, "")
    us, gb = _accent_voices(effective)
    log(f"  목소리 여유: 미국식 {len(us)}개 · 영국식 {len(gb)}개 "
        f"→ 조합 {len(us) * len(gb)}가지")
    hint = ("메뉴 31 에서 Piper 음성(en_US·en_GB)을 추가로 내려받으세요."
            if effective == "piper" else
            "Windows 설정 → 시간 및 언어 → 음성에서 영어(미국)·영어(영국) 음성을 추가하세요.")
    missing = [name for name, voices in (("미국식", us), ("영국식", gb)) if not voices]
    if missing:
        warn(f"{'·'.join(missing)} 음성이 없습니다 — 미국식·영국식이 한 영상에 함께 들어가야 "
             f"하므로 메뉴 32 제작이 중단됩니다. {hint}")
        return False
    if len(us) < MIN_ACCENT_VOICES or len(gb) < MIN_ACCENT_VOICES:
        short = [f"{name} {len(voices)}개" for name, voices in (("미국식", us), ("영국식", gb))
                 if len(voices) < MIN_ACCENT_VOICES]
        warn(f"{' · '.join(short)} — 영상마다 목소리가 바뀌려면 미국식·영국식 음성이 "
             f"각각 {MIN_ACCENT_VOICES}개 이상 필요합니다(지금은 모든 영상이 같은 목소리 쌍). {hint}")
        return False
    ok(f"미국식·영국식 음성 {len(us)}·{len(gb)}개 — 영상마다 목소리 조합이 바뀝니다"
       f"(조합 {len(us) * len(gb)}가지)")
    return True


def varied_looks(cfg: dict, count: int, tts: bool | None = None) -> list[dict]:
    """영상마다 겹치지 않는 배경 테마·배경색·무늬와 미국식·영국식 목소리 쌍을 만듭니다."""
    promo = cfg.get("promo", {})
    count = max(1, int(count))
    themes = [name for name, _label in make_theme_choices()]
    patterns = [name for name, _label in make_pattern_choices()
                if name not in ("auto", "none")]
    if not themes:
        themes = ["blue"]
    if not patterns:
        patterns = ["circles"]
    default_theme = str(promo.get("default_theme", "blue")).lower()
    rest = [name for name in themes if name != default_theme]
    random.shuffle(rest)
    ordered = ([default_theme] if default_theme in themes else []) + rest
    random.shuffle(patterns)
    tts_on = bool(promo.get("default_tts", False)) if tts is None else bool(tts)
    # 이미 만든 영상 수만큼 목소리 조합을 돌려, 다음 배치도 같은 목소리로 시작하지 않게 합니다.
    try:
        voice_offset = len(list(SHORTS_DIR.glob("*.mp4")))
    except OSError:
        voice_offset = 0
    looks: list[dict] = []
    for index in range(count):
        look = {"theme": ordered[index % len(ordered)],
                "pattern": patterns[index % len(patterns)],
                "hue": LOOK_HUE_STEPS[index % len(LOOK_HUE_STEPS)],
                "style": str(promo.get("default_style", "classic")).lower()}
        if tts_on:
            us, gb, engine = us_uk_voice_pair(tts_engine_of(cfg), voice_offset + index)
            if us and gb:
                look.update(tts=True, engine=engine, voice=us, voice2=gb)
            else:
                look.update(tts=True, engine=resolve_tts_engine(tts_engine_of(cfg), ""),
                            voice=str(promo.get("default_voice") or default_voice()),
                            voice2=str(promo.get("default_voice2") or default_voice2()))
        else:
            look["tts"] = False
        looks.append(look)
    return looks


def build_shorts_command(cfg: dict, kind: str, words: int,
                         look: dict | None = None) -> list[str] | None:
    """make_shorts.py 실행 명령 — look 이 있으면 배경·목소리를 영상별로 덮어씁니다."""
    promo = cfg.get("promo", {})
    look = look or {}
    theme = str(look.get("theme") or promo.get("default_theme", "blue")).lower()
    style = str(look.get("style") or promo.get("default_style", "classic")).lower()
    pattern = str(look.get("pattern") or promo.get("default_pattern", "auto")).lower() or "auto"
    command = [sys.executable, str(PROMO / "make_shorts.py"),
               "--words", str(words), "--bg", theme, "--style", style, "--pattern", pattern]
    # 배경색 자동 변경 — 같은 테마에서도 영상마다 색상 회전을 다르게 줍니다.
    try:
        hue = int(look.get("hue") or 0)
    except (TypeError, ValueError):
        hue = 0
    if hue:
        command.extend(["--hue-shift", str(hue)])
    if kind == "idioms":
        command.append("--idioms")
    elif kind == "frequency":
        command.append("--frequency")
    elif kind == "paraphrase":
        command.append("--paraphrase")
    elif kind in KIND_SPECS:
        command.extend(["--kind", kind])
    else:
        unit = next_unit_with_remaining()
        if unit is None:
            return None
        command.extend(["--unit", str(unit)])
    tts_on = bool(look["tts"]) if "tts" in look else bool(promo.get("default_tts", False))
    if tts_on:
        command.append("--tts")
        command.extend(["--engine", str(look.get("engine") or tts_engine_of(cfg))])
        voice = str(look.get("voice") or promo.get("default_voice") or default_voice())
        if voice:
            command.extend(["--voice", voice])
        voice2 = str(look.get("voice2") or promo.get("default_voice2", default_voice2()) or "")
        if voice2:
            command.extend(["--voice2", voice2])
        else:
            command.append("--single-voice")
    else:
        command.append("--no-tts")
    return command


def run_auto_plan(cfg: dict, count: int, kind: str = "auto", *, start_at: str | None = None,
                  interval_days: int = 1, words: int | None = None,
                  platforms: str | None = None, privacy: str | None = None,
                  mode: str | None = None, dry_run: bool = False,
                  vary_looks: bool = False, looks: list[dict] | None = None) -> list[Path]:
    """N일치 쇼츠를 자동 생성하고, 시작 시각이 있으면 예약 게시까지 등록합니다.

    kind=auto 는 종류를 돌려가며 섞어 만듭니다(남은 콘텐츠가 많은 종류 우선).
    테마·스타일·목소리는 설정을 따르며 항목 수 기본은 1개입니다.
    mode: auto(기본 — YouTube 만 대상이면 native, 섞여 있으면 local) / native / local
    """
    promo = cfg.get("promo", {})
    if words is None:
        try:
            words = int(promo.get("default_focus_words", 1) or 1)
        except (TypeError, ValueError):
            words = 1
    words = min(10, max(1, words))
    count = min(10, max(1, count))
    interval_days = max(1, interval_days)

    # 예약 조건이 잘못된 경우 영상 생성과 콘텐츠 사용 기록부터 남기지 않습니다.
    if start_at:
        platform_list = resolve_platforms(cfg, platforms)
        if not platform_list or any(p not in ("yt", "ig", "tt") for p in platform_list):
            fail("예약 플랫폼은 yt, ig, tt 중에서 지정해야 합니다.")
            return []
        platforms = ",".join(platform_list)
        plan_mode = resolve_plan_mode(platform_list, mode)
        if plan_mode == "native" and platform_list != ["yt"]:
            fail("YouTube 예약 게시는 YouTube 전용입니다 — --platforms yt 로 실행하거나 "
                 "--plan-mode local(로컬 예약)을 쓰세요.")
            return []
        try:
            first = parse_publish_at(start_at) if plan_mode == "native" else parse_schedule_time(start_at)
            if plan_mode == "local" and first <= datetime.now().astimezone():
                raise ValueError("예약 시간은 현재 시간보다 이후여야 합니다.")
        except ValueError as exc:
            fail(f"첫 예약 일시가 올바르지 않습니다: {exc}")
            return []

    log("\n" + "=" * 62)
    label = ", ".join(KIND_LABELS.get(k, k) for k in (kind,) if k != "auto") if kind != "auto" else "자동(남은 콘텐츠 많은 순)"
    log(f"🗓️ 콘텐츠 자동 준비 — {count}개 · {label} · 항목 {words}개씩")
    log("=" * 62)

    videos: list[Path] = []
    planned: dict[str, int] = {}
    # vary_looks: 영상마다 배경 테마·무늬·목소리를 겹치지 않게 돌려 씁니다(메뉴 32).
    # 메뉴에서 미리 보여 준 목록을 넘기면 같은 값으로 만들고, 없을 때만 새로 뽑습니다.
    plan_looks = list(looks) if looks else (varied_looks(cfg, count) if vary_looks else [])
    for n in range(count):
        pick = kind
        if kind == "auto":
            inv = {r["key"]: r for r in content_inventory()}

            def remaining(k: str, inv=inv) -> int:
                # 생성기가 사용 기록을 바로 저장하므로 최신 재고에서 다시 빼지 않습니다.
                return max(0, int(inv.get(k, {}).get("remaining", 0)))

            # 스프린트는 하루 1장이라 3문항 묶음(메뉴 32)에서는 고르지 않습니다.
            candidates = [k for k in AUTO_KINDS if remaining(k) > 0
                          and not (k == "sprint" and words > 1)
                          and (promo.get("default_tts", False)
                               or k not in ("numbers", "minimal", "dictation", "lc"))]
            if not candidates:
                warn("남은 콘텐츠가 없어 중단합니다 — 새 콘텐츠를 추가하거나 --reset-posted 로 초기화하세요.")
                break
            # 이번 배치에서 아직 안 만든 종류 → 최근에 안 만든 종류(회전) → 남은 콘텐츠 많은 쪽.
            # 회전 기록이 없으면 예전처럼 남은 콘텐츠 많은 쪽부터 골라, 한 종류에 몰리지 않습니다.
            hist = recent_content_history()
            pick = min(candidates,
                       key=lambda k: (planned.get(k, 0), rotation_rank(k, hist), -remaining(k)))
        planned[pick] = planned.get(pick, 0) + 1
        look = plan_looks[n] if n < len(plan_looks) else None
        command = (build_shorts_command(cfg, pick, words, look) if look is not None
                   else build_shorts_command(cfg, pick, words))
        if command is None:
            warn("남은 단어가 있는 UNIT 이 없어 중단합니다.")
            break
        # 같은 UNIT을 여러 번 생성해도 앞선 영상과 메타가 덮어써지지 않아야 합니다.
        video = SHORTS_DIR / f"plan_{uuid.uuid4().hex}.mp4"
        command.extend(["--out", str(video)])
        log(f"\n▶ [{n + 1}/{count}] {KIND_LABELS.get(pick, pick)} 쇼츠 생성")
        if look is not None:
            voice = " + ".join(v for v in (look.get("voice"), look.get("voice2")) if v)
            log(f"   배경 {look['theme']} · 무늬 {look['pattern']} · 목소리 {voice or '설정값'}")
        if not run_menu_command(command):
            fail(f"{n + 1}번째 쇼츠 생성에 실패해 중단합니다.")
            break
        if not video.is_file():
            fail("생성된 영상을 찾지 못했습니다.")
            break
        videos.append(video)
        ok(f"생성 완료: {video.name}")

    if not videos:
        warn("만들어진 영상이 없습니다.")
        return []

    if not start_at:
        log("\n생성만 완료했습니다. 예약 게시하려면:")
        log('  python publish.py --auto-plan N --plan-start "YYYY-MM-DD HH:MM"')
        log("  또는 메뉴 23번에서 '예약 등록', 영상 하나씩은 메뉴 20번을 쓸 수 있습니다.")
        return videos

    privacy = (privacy or str(promo.get("default_privacy", "unlisted"))).lower()
    if privacy not in ("public", "unlisted", "private"):
        privacy = "unlisted"
    try:
        # 렌더링에 시간이 걸릴 수 있으므로 등록 직전에도 시각을 확인합니다.
        first = parse_publish_at(start_at) if plan_mode == "native" else parse_schedule_time(start_at)
        if plan_mode == "local" and first <= datetime.now().astimezone():
            raise ValueError("예약 시간은 현재 시간보다 이후여야 합니다.")
    except ValueError as exc:
        fail(f"영상 생성 후 첫 예약 일시가 올바르지 않습니다: {exc}")
        return videos
    ok(f"\n예약 게시 등록 — {len(videos)}건 · 플랫폼 {', '.join(platform_list)}"
       f" · {PLAN_MODE_LABELS[plan_mode]}")
    if plan_mode == "native":
        # 지금 업로드하고 YouTube 가 지정 시각에 공개 — PC 가 꺼져 있어도 됩니다.
        log("  · 업로드 쿼터(1건 1,600 units)는 지금 사용합니다. `--quota` 로 잔량을 확인하세요.")
        times = plan_publish_times(first, len(videos), interval_days)
        for i, video in enumerate(videos):
            when_iso = times[i]
            v_args = argparse.Namespace(
                video=str(video), unit=None, title=None, desc=None, platforms="yt",
                dry_run=dry_run, youtube_privacy=None, allow_repeat=False,
                manual_fallback=False, publish_at=when_iso,
            )
            publish_single(cfg, v_args, video)
        if dry_run:
            log("\n미리보기입니다 — 실제로 예약하려면 --dry-run 을 빼고 실행하세요.")
        else:
            log("\n공개 확인·취소: python publish.py --schedules · --verify-schedules · --cancel-native")
        return videos
    for i, video in enumerate(videos):
        when = (first + timedelta(days=interval_days * i)).strftime("%Y-%m-%d %H:%M")
        if dry_run:
            log(f"  · (미리보기) 로컬 예약 {when} · {video.name}")
            continue
        try:
            item = create_schedule(video=video, unit=None, platforms=platforms,
                                   privacy=privacy, scheduled_at=when)
        except ValueError as exc:
            warn(f"{video.name}: 예약 실패 — {exc}")
            continue
        ok(f"  · {item['id']} · {item['scheduled_at']} · {video.name}")
    if dry_run:
        log("\n미리보기입니다 — 예약을 저장하지 않았습니다(--dry-run).")
        return videos
    log("\n예약 시각에 '7. 예약 게시 실행' 또는 --run-due 를 실행하면 게시됩니다.")
    log("(Windows 작업 스케줄러 — 메뉴 27번 — 에 등록하면 자동으로 확인합니다.)")
    return videos


def auto_plan_menu(cfg: dict) -> None:
    """메뉴 23: 하루치(또는 N일치) 콘텐츠를 자동으로 만들고 예약 게시까지 등록합니다."""
    promo = cfg.get("promo", {})
    try:
        default_words = min(10, max(1, int(promo.get("default_focus_words", 1) or 1)))
    except (TypeError, ValueError):
        default_words = 1
    count = ask_int("준비할 영상 수(1~10)", 3, 1, 10)
    kind = choose_option("콘텐츠 종류",
                         [("auto", "자동 — 남은 콘텐츠 많은 순으로 섞기"),
                          ("unit", "UNIT 단어"), ("idioms", "숙어"),
                          ("frequency", "빈도순 기출 어휘"), ("paraphrase", "동의어 치환 퀴즈")]
                         + [(k, s["label"]) for k, s in KIND_SPECS.items()],
                         "auto")
    words = ask_int("영상에 넣을 항목 수(1~10, 집중형 권장 1)", default_words, 1, 10)
    mode = choose_option("진행 방식", [("s", "예약 게시 등록"), ("g", "생성만")], "s")
    if mode == "g":
        run_auto_plan(cfg, count, kind, words=words)
        return
    platforms = choose_platforms_menu(cfg)
    names = [p.strip() for p in platforms.split(",") if p.strip()]
    # YouTube 만 대상이면 PC 가 꺼져 있어도 공개되는 YouTube 예약 게시를 기본으로 권합니다.
    schedule_mode = choose_option(
        "예약 방식",
        [("native", PLAN_MODE_LABELS["native"]),
         ("local", PLAN_MODE_LABELS["local"] + " — yt·ig·tt")],
        "native" if names == ["yt"] else "local",
    )
    if schedule_mode == "native" and names != ["yt"]:
        warn("YouTube 예약 게시는 YouTube 전용입니다 — 이번에는 YouTube 만 예약합니다.")
        platforms = "yt"
    default_start = (datetime.now().astimezone() + timedelta(days=1)).strftime("%Y-%m-%d") + " 19:00"
    if schedule_mode == "native":
        log("  · 지금 각 영상을 비공개로 업로드하고, 지정 시각에 YouTube 가 공개합니다.")
        log("  · 업로드 쿼터(1건 1,600 units)는 지금 사용합니다.")
        when = ask_publish_at("첫 공개 시각(YYYY-MM-DD HH:MM)", default_start)
        if when is None:
            return
        start = when.strftime("%Y-%m-%d %H:%M")
    else:
        start = ask_menu("첫 예약 일시(YYYY-MM-DD HH:MM)", default_start)
    interval = ask_int("게시 간격(일)", 1, 1, 30)
    default_privacy = str(promo.get("default_privacy", "unlisted")).lower()
    if default_privacy not in ("public", "unlisted", "private"):
        default_privacy = "unlisted"
    privacy = choose_privacy(default_privacy) if schedule_mode == "local" else default_privacy
    dry_run = ask_yes_no("먼저 미리보기(dry-run)로 확인할까요?", True)
    if not dry_run and schedule_mode == "native" and bool(promo.get("confirm_real_upload", True)):
        log(f"⚠️ 지금 {count}개 영상을 YouTube 에 업로드하고 {start} 부터 예약 공개합니다.")
        log("   업로드 쿼터를 지금 사용하며, 취소는 영상 삭제(YouTube Studio 또는 --cancel-native)입니다.")
        if not ask_yes_no("정말 진행할까요?", False):
            log("예약 게시를 취소했습니다.")
            return
    run_auto_plan(cfg, count, kind, start_at=start, interval_days=interval,
                  words=words, platforms=platforms, privacy=privacy,
                  mode=schedule_mode, dry_run=dry_run)


# 오답 보기로 쓰면 안 되는 형태 — 실제로 없는 단어·비문(데이터에서 발견된 것 + 구조 규칙).
IMPLAUSIBLE_OPTIONS = {
    "furnituring", "furnitures", "a furniture", "a copies", "copies two",
    "musts", "musting", "carefuly", "their's", "hardness", "a informations",
}
_DETERMINERS = {"their", "our", "your", "his", "her", "its", "my", "it", "he", "she", "they"}
_MASS_NOUNS = {"means", "series", "species", "news", "analysis", "basis", "headquarters"}


def implausible_option(opt: str) -> str:
    """오답 보기가 실제로 쓰이지 않는 형태인지 — 이유 문자열(쓸 수 있으면 빈 문자열)."""
    text = " ".join(str(opt or "").split())
    low = text.lower()
    if not low:
        return "빈 보기"
    if low in IMPLAUSIBLE_OPTIONS:
        return "실제로 쓰지 않는 형태"
    # 숫자 보기는 정상입니다 — 가격·시각·날짜·전화번호 문제(숫자 듣기·LC·독해)가
    # 모두 여기에 해당하므로 숫자 포함만으로 결격 처리하지 않습니다.
    tokens = low.split()
    if (len(tokens) == 2 and tokens[0] in ("a", "an") and tokens[1].endswith("s")
            and tokens[1] not in _MASS_NOUNS):
        return "관사 + 복수형"
    if low.endswith("'s") and low[:-2] in _DETERMINERS:
        return "소유격 중복"
    return ""


# 표제어가 예문에서 굴절형으로 쓰이는 경우 — '이 단어가 예문에 없다'는 오탐을 줄입니다.
_IRREGULAR_FORMS = {
    "be": ("is", "are", "was", "were", "been", "being"),
    "run": ("ran",), "come": ("came",), "get": ("got", "gotten"),
    "break": ("broke", "broken"), "take": ("took", "taken"), "make": ("made",),
    "go": ("went", "gone"), "do": ("did", "done"), "have": ("has", "had"),
    "give": ("gave", "given"), "find": ("found",), "hold": ("held",),
    "bring": ("brought",), "buy": ("bought",), "think": ("thought",),
    "tell": ("told",), "send": ("sent",), "spend": ("spent",),
    "meet": ("met",), "pay": ("paid",), "keep": ("kept",), "leave": ("left",),
    "feel": ("felt",), "lose": ("lost",), "win": ("won",), "sit": ("sat",),
    "stand": ("stood",), "understand": ("understood",), "write": ("wrote", "written"),
    "speak": ("spoke", "spoken"), "choose": ("chose", "chosen"),
    "begin": ("began", "begun"), "fall": ("fell", "fallen"), "grow": ("grew", "grown"),
    "know": ("knew", "known"), "show": ("shown",), "drive": ("drove", "driven"),
    "rise": ("rose", "risen"), "cut": ("cut",), "let": ("let",), "set": ("set",),
    "put": ("put",), "read": ("read",), "cost": ("cost",), "deal": ("dealt",),
    "mean": ("meant",), "build": ("built",), "catch": ("caught",),
    "teach": ("taught",), "fight": ("fought",), "seek": ("sought",),
    "sell": ("sold",), "oversee": ("oversaw", "overseen"),
}


def _word_forms(word: str) -> set:
    """영어 단어의 흔한 굴절형 — 복수·3인칭·과거·진행·비교급·불규칙."""
    w = word.lower()
    forms = {w}
    if not w.isalpha():
        return forms
    forms |= {w + "s", w + "es", w + "ed", w + "ing", w + "er", w + "est"}
    if w.endswith("e"):
        forms |= {w + "d", w[:-1] + "ing"}
    if w.endswith("y") and len(w) > 1:
        forms |= {w[:-1] + "ies", w[:-1] + "ied"}
    if len(w) > 2 and w[-1] not in "aeiou" and w[-2] in "aeiou" and w[-3] not in "aeiou":
        forms |= {w + w[-1] + "ed", w + w[-1] + "ing"}   # stop → stopped · planning
    forms |= set(_IRREGULAR_FORMS.get(w, ()))
    return forms


def term_in_sentence(text: str, term: str) -> bool:
    """예문 안에 표제어(또는 그 굴절형)가 있는지 — 구두점·띄어쓰기는 무시합니다.

    숙어는 구성 단어가 모두 나와야 합니다(apply for → applied for,
    run into → ran into). 판단할 수 없는 한두 글자 표제어는 통과시킵니다.
    """
    words = set(re.findall(r"[a-z]+", str(text or "").lower().replace("’", "'")))
    parts = re.findall(r"[a-z]+", str(term or "").lower().replace("’", "'"))
    if not parts or all(len(p) < 2 for p in parts):
        return True
    for word in parts:
        if len(word) < 2:
            continue
        if not (_word_forms(word) & words):
            return False
    return True


def sidecar_item_problems(items: list, *, require_options: bool = True,
                          plausible_options: bool = True) -> list[str]:
    """영상 메타의 문항을 자동 점검합니다 — 검토 없이 게시해도 되는 최소 조건.

    보기 4개(중복 없음)·정답이 보기에 포함·해설·문제 본문이 모두 있어야 합니다.
    require_options=False 는 받아쓰기·비즈니스 이메일처럼 보기 없이
    「문제 → 정답」으로만 구성되는 카드에 씁니다(정답·본문·해설은 그대로 확인).
    plausible_options=False 는 문법 문제처럼 일부러 틀린 형태를 오답 보기로 쓰는
    경우입니다 — 보기 개수·정답·해설은 그대로 확인하고 형태만 봐줍니다.
    """
    problems: list[str] = []
    for i, it in enumerate(items, 1):
        opts = [str(o).strip() for o in (it.get("options") or []) if str(o).strip()]
        answer = str(it.get("meaning") or "").strip()
        body = str(it.get("example") or "").strip() or str(it.get("question") or "").strip()
        if require_options:
            if len(opts) != 4 or len(set(opts)) != 4:
                problems.append(f"{i}번 보기 4개 아님")
            elif answer not in opts:
                problems.append(f"{i}번 정답 불일치")
            if plausible_options:
                for opt in opts:
                    reason = implausible_option(opt)
                    if reason:
                        problems.append(f"{i}번 보기 '{opt}' {reason}")
        elif not answer:
            problems.append(f"{i}번 정답 없음")
        if not str(it.get("translation") or "").strip():
            problems.append(f"{i}번 해설 없음")
        if not body:
            problems.append(f"{i}번 문제 없음")
    return problems


def sidecar_content_problems(items: list, kind: str) -> list[str]:
    """단어·숙어·빈도 카드의 필수 내용을 점검합니다 — 빈 뜻·예문·해석은 카드가 비어 보입니다."""
    if kind not in ("unit", "idioms", "frequency"):
        return []
    problems: list[str] = []
    fields = (("term", "표제어"), ("meaning", "뜻"), ("example", "예문"), ("translation", "해석"))
    for i, it in enumerate(items, 1):
        if not isinstance(it, dict):
            problems.append(f"{i}번 항목 형식 오류")
            continue
        for key, label in fields:
            if not str(it.get(key) or "").strip():
                problems.append(f"{i}번 {label} 없음")
        translation = str(it.get("translation") or "")
        if translation.strip() and not re.search(r"[\uac00-\ud7a3]", translation):
            problems.append(f"{i}번 해석이 한국어가 아님")
    return problems


def sidecar_content_warnings(items: list, kind: str) -> list[str]:
    """카드 내용의 품질 경고 — 막지는 않지만 학습 효과가 떨어지는 항목을 알려 줍니다."""
    warnings: list[str] = []
    if kind in ("unit", "idioms", "frequency"):
        for i, it in enumerate(items, 1):
            term = str(it.get("term") or "").strip()
            example = str(it.get("example") or "").strip()
            if term and example and not term_in_sentence(example, term):
                warnings.append(f"{i}번 표제어가 예문에 없음")
    seen: set = set()
    for i, it in enumerate(items, 1):
        term = str(it.get("term") or "").strip().lower()
        if term and term in seen:
            warnings.append(f"{i}번 표제어 중복")
        seen.add(term)
        example = str(it.get("example") or "").strip()
        if len(example) > 160:
            warnings.append(f"{i}번 예문 {len(example)}자 — 화면 넘침 위험")
    return list(dict.fromkeys(warnings))


# --------------------------------------------------- 쇼츠 품질 검증 ----
# 메뉴 32 는 만든 직후, 메뉴 33 은 폴더 전체를 이 기준으로 점검합니다.
# 점검은 업로드·수정을 하지 않으며, 통과하지 못한 영상은 예약에서 제외합니다.
SHORTS_QC_REPORT = PROMO / "reports" / "shorts_qc.json"
QC_REQUIRED_ITEMS = 3       # 메뉴 32 기본 문항(카드) 수
QC_AUDIO_MIN_DB = -55.0     # 이보다 조용하면 사실상 무음으로 봅니다
QC_MIN_FILE_MB = 0.05       # 0바이트·껍데기 파일을 거릅니다


def _media_exe() -> str:
    """ffmpeg 실행 경로 — imageio-ffmpeg 로 설치한 바이너리를 우선 씁니다."""
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def probe_mean_volume(video: Path) -> float | None:
    """오디오 평균 음량(dB) — ffmpeg volumedetect. 실패하면 None."""
    try:
        r = subprocess.run([_media_exe(), "-hide_banner", "-nostats", "-i", str(video),
                            "-af", "volumedetect", "-f", "null", "-"],
                           capture_output=True, text=True)
        m = re.search(r"mean_volume:\s*(-?[\d.]+)\s*dB", r.stderr or "")
        return float(m.group(1)) if m else None
    except Exception:
        return None


def qc_shorts_video(video: Path, *, expect_items: int | None = None,
                    strict: bool = False) -> dict:
    """영상 한 편의 콘텐츠 품질을 점검합니다(파일 수정·업로드 없음).

    strict=True(메뉴 32 — 방금 만든 영상)는 미국식+영국식 음성과 오디오,
    요청한 문항 수를 모두 요구합니다. strict=False(메뉴 33 — 폴더 전체)는
    메타·규격을 중심으로 보고 음성·배경은 경고로 남깁니다.
    """
    row = {"video": video, "title": "", "score": 0, "grade": "F",
           "checks": [], "blockers": [], "warnings": [], "info": {}, "meta": {},
           "kind": "", "item_count": 0, "theme": "", "pattern": "", "hue": 0,
           "voices": [], "accents": [], "terms": []}

    def check(label, weight, ok, detail="", hard=False, blocker=""):
        row["checks"].append({"label": label, "weight": weight, "ok": bool(ok),
                              "detail": detail, "hard": bool(hard)})
        if ok:
            return
        message = blocker or (f"{label} — {detail}" if detail and detail != label else (detail or label))
        if hard:
            row["blockers"].append(message)
        else:
            row["warnings"].append(message)

    try:
        size_mb = video.stat().st_size / (1024 * 1024)
    except OSError:
        size_mb = 0.0
    check("영상 파일", 5, size_mb >= QC_MIN_FILE_MB, f"{size_mb:.1f}MB",
          hard=True, blocker="영상 파일 없음")

    try:
        saved = load_video_meta(video) or {}
    except (OSError, ValueError):
        saved = {}
    row["meta"] = saved
    items = [it for it in (saved.get("items") or []) if isinstance(it, dict)]
    kind = str(saved.get("kind") or "")
    row.update(kind=kind, item_count=len(items),
               theme=str(saved.get("theme") or ""),
               pattern=str(saved.get("pattern") or ""),
               hue=int(saved.get("hue") or 0),
               voices=[str(v) for v in (saved.get("voices") or [])],
               terms=[str(it.get("term") or "").strip().lower()
                      for it in items if str(it.get("term") or "").strip()])
    row["accents"] = sorted({voice_accent(v) for v in row["voices"] if voice_accent(v)})

    check("메타", 15, bool(items), "메타 없음" if not items else f"항목 {len(items)}개",
          hard=True, blocker="메타 없음")

    if expect_items is not None:
        check("문항 수", 10, len(items) == expect_items, f"{len(items)}개",
              hard=True, blocker=f"문항 {len(items)}개 (요청 {expect_items}개)")

    quiz_like = kind == "paraphrase" or KIND_SPECS.get(kind, {}).get("layout") == "quiz2"
    # 받아쓰기·비즈니스 이메일은 보기 없이 문제→정답 두 장으로 만듭니다.
    no_options = kind in ("dictation", "bizmail")
    content_problems = (sidecar_item_problems(
        items, require_options=not no_options, plausible_options=kind != "grammar")
        if quiz_like else [])
    content_problems += sidecar_content_problems(items, kind)
    if not quiz_like:
        for i, it in enumerate(items, 1):
            if not str(it.get("term") or "").strip():
                content_problems.append(f"{i}번 표제어 없음")
            elif not str(it.get("meaning") or "").strip():
                content_problems.append(f"{i}번 뜻 없음")
    check("문항·내용", 20, not content_problems,
          ", ".join(dict.fromkeys(content_problems))[:120],
          hard=True, blocker="문항·내용 점검 실패")
    # 내용 경고는 예약을 막지 않습니다 — 굴절형·길이처럼 판단이 갈리는 항목입니다.
    row["warnings"].extend(sidecar_content_warnings(items, kind))

    accents = set(row["accents"])
    accents_ok = {"US", "GB"} <= accents
    check("미국식+영국식 음성", 15, accents_ok,
          "US+GB" if accents_ok else ("음성 정보 없음" if not accents else "+".join(sorted(accents))),
          hard=strict, blocker="미국식+영국식 음성 아님")

    info = probe_video_info(video)
    row["info"] = info
    has_audio = info.get("has_audio")
    if has_audio is False:
        check("오디오", 10, False, "오디오 없음", hard=strict, blocker="오디오 없음")
    else:
        mean_db = probe_mean_volume(video) if has_audio else None
        if mean_db is not None and mean_db <= QC_AUDIO_MIN_DB:
            check("오디오", 10, False, f"{mean_db:.0f}dB", hard=strict, blocker="오디오 무음")
        else:
            check("오디오", 10, True, f"{mean_db:.0f}dB" if mean_db is not None else "확인 불가")

    ratio = (info["width"] / info["height"]) if info.get("height") else 0.0
    check("9:16 규격", 10, 0.52 <= ratio <= 0.60,
          f"{info.get('width', 0)}x{info.get('height', 0)}", hard=True, blocker="9:16 아님")
    duration = float(info.get("duration") or 0.0)
    check("길이", 5, 0 < duration <= 180, f"{duration:.0f}초",
          hard=True, blocker="길이 확인 불가")

    background_ok = bool(row["theme"]) and bool(row["pattern"])
    check("배경 테마·무늬", 10, background_ok,
          f"{row['theme']} / {row['pattern']} / {row['hue']:+d}°" if background_ok else "배경 정보 없음")

    try:
        already = "yt" in posted_platforms(video)
    except (OSError, ValueError):
        already = False
    check("게시 이력", 5, not already, "이미 게시", hard=True, blocker="이미 게시")

    if kind in KIND_SPECS or kind == "paraphrase":
        try:
            row["title"] = kind_title(kind, items)
        except (KeyError, TypeError, IndexError):
            row["title"] = ""
    else:
        row["title"] = " · ".join(str(it.get("term") or "") for it in items[:3])

    total = sum(c["weight"] for c in row["checks"])
    passed = sum(c["weight"] for c in row["checks"] if c["ok"])
    row["score"] = round(100 * passed / total) if total else 0
    if row["blockers"]:
        row["grade"] = "F"
    elif row["score"] >= 90:
        row["grade"] = "A"
    elif row["score"] >= 80:
        row["grade"] = "B"
    elif row["score"] >= 70:
        row["grade"] = "C"
    else:
        row["grade"] = "D"
    return row


def verify_shorts_batch(videos: list[Path], *, expect_items: int | None = None,
                        strict: bool = False) -> dict:
    """여러 영상을 한 묶음으로 점검합니다 — 배경·제목이 겹치는 영상도 걸러냅니다."""
    rows = [qc_shorts_video(video, expect_items=expect_items, strict=strict)
            for video in videos]
    seen_colors: dict[tuple, str] = {}
    seen_patterns: dict[str, str] = {}
    seen_titles: dict[str, str] = {}
    seen_terms: dict[str, str] = {}
    for row in rows:
        color = (row["theme"], row["hue"])
        if color in seen_colors and seen_colors[color] != row["video"].name:
            row["warnings"].append(f"배경색 중복 — {seen_colors[color]}")
        else:
            seen_colors[color] = row["video"].name
        if row["pattern"] in seen_patterns:
            row["warnings"].append(f"배경 무늬 중복 — {seen_patterns[row['pattern']]}")
        else:
            seen_patterns[row["pattern"]] = row["video"].name
        title = row["title"].strip()
        if title:
            if title in seen_titles:
                message = f"제목 중복 — {seen_titles[title]}"
                (row["blockers"] if strict else row["warnings"]).append(message)
            else:
                seen_titles[title] = row["video"].name
        # 같은 표제어가 여러 영상에 나오면 한 배치 전체의 학습 효과가 떨어집니다.
        # 메뉴 32(strict)는 예약에서 빼고, 메뉴 33(전체 점검)은 경고로만 남깁니다.
        # 한 영상 안에서 겹치는 경우는 "다른 영상과 중복"이 아니므로 사유를 구분합니다.
        local_terms: set[str] = set()
        for term in row.get("terms") or []:
            if term in local_terms:
                message = "같은 영상에 표제어 중복"
                (row["blockers"] if strict else row["warnings"]).append(message)
                continue
            local_terms.add(term)
            if term in seen_terms:
                message = f"표제어 중복 — {seen_terms[term]}"
                (row["blockers"] if strict else row["warnings"]).append(message)
            else:
                seen_terms[term] = row["video"].name
    kinds: dict[str, int] = {}
    for row in rows:
        if row["kind"]:
            kinds[row["kind"]] = kinds.get(row["kind"], 0) + 1
    batch_warnings: list[str] = []
    if len(rows) >= 6 and kinds:
        label, most = max(kinds.items(), key=lambda kv: kv[1])
        if most >= max(6, len(rows) - 1):
            batch_warnings.append(f"한 종류({KIND_LABELS.get(label, label)})가 {most}편 — 구성이 단조롭습니다")
    for row in rows:
        if row["blockers"]:
            row["grade"] = "F"
    return {"total": len(rows), "rows": rows,
            "passed": [row["video"] for row in rows if not row["blockers"]],
            "blocked": [(row["video"], row["blockers"]) for row in rows if row["blockers"]],
            "average": round(sum(row["score"] for row in rows) / len(rows)) if rows else 0,
            "expect_items": expect_items, "strict": strict,
            "kinds": kinds, "warnings": batch_warnings}


def print_shorts_qc(result: dict) -> None:
    """품질 검증 결과 — 영상별 점수·등급과 제외 사유를 보기 좋게 출력합니다."""
    log("\n🔬 쇼츠 콘텐츠 품질 검증 — 업로드·수정 없이 자동 점검합니다")
    log(f"   · 점검 {result['total']}편 · 통과 {len(result['passed'])}편"
        f" · 제외 {len(result['blocked'])}편 · 평균 {result['average']}점")
    mix = " · ".join(f"{KIND_LABELS.get(k, k)} {n}" for k, n in
                     sorted((result.get("kinds") or {}).items(), key=lambda kv: -kv[1]))
    if mix:
        log(f"   · 구성: {mix}")
    for message in result.get("warnings") or []:
        warn(message)
    content_warnings = sum(len(row["warnings"]) for row in result["rows"])
    if content_warnings:
        log(f"   · 경고 {content_warnings}건 — 예약을 막지는 않습니다(메뉴 33에서 다시 확인)")
    for row in result["rows"][:12]:
        mark = "⛔" if row["blockers"] else "✅"
        voices = "+".join(row["accents"]) or "-"
        log(f"    {mark} {row['grade']} {row['score']:3d}점 · {row['video'].name}"
            f" · {row['item_count']}문항 · 음성 {voices}"
            f" · {row['theme'] or '-'}/{row['pattern'] or '-'}"
            f" · {float(row['info'].get('duration') or 0):.0f}초")
        if row["blockers"]:
            log(f"       ⛔ {', '.join(row['blockers'])[:140]}")
        elif row["warnings"]:
            log(f"       ⚠️ {', '.join(row['warnings'])[:140]}")
    if len(result["rows"]) > 12:
        log(f"    … 외 {len(result['rows']) - 12}편")
    if result["blocked"]:
        reasons: dict[str, int] = {}
        for _video, items in result["blocked"]:
            for reason in items:
                key = reason.split(" — ", 1)[0]
                reasons[key] = reasons.get(key, 0) + 1
        log("\n   ⛔ 제외 사유")
        for reason, count in sorted(reasons.items(), key=lambda kv: -kv[1])[:6]:
            log(f"    - {reason}: {count}편")
    log("   · 기준: 메타·문항·9:16·길이(≤180초)·오디오·미국식+영국식 음성·배경 정보·중복")
    if result["blocked"]:
        log("   · 제외된 영상은 파일을 그대로 두고 예약에서만 뺍니다 — 메뉴 33에서 다시 확인할 수 있습니다.")


def write_shorts_qc_report(result: dict) -> Path | None:
    """품질 검증 결과를 JSON 리포트로 남깁니다 — 제작 품질 추이를 확인할 수 있습니다."""
    payload = {
        "generated_at": now_iso(),
        "total": result["total"],
        "passed": len(result["passed"]),
        "blocked": len(result["blocked"]),
        "average": result["average"],
        "kind_mix": dict(result.get("kinds") or {}),
        "batch_warnings": list(result.get("warnings") or []),
        "expect_items": result["expect_items"],
        "rows": [{
            "video": row["video"].name, "grade": row["grade"], "score": row["score"],
            "title": row["title"], "kind": row["kind"], "item_count": row["item_count"],
            "theme": row["theme"], "pattern": row["pattern"], "hue": row["hue"],
            "voices": row["voices"], "accents": row["accents"],
            "duration": round(float(row["info"].get("duration") or 0), 2),
            "blockers": row["blockers"], "warnings": row["warnings"],
        } for row in result["rows"]],
    }
    try:
        SHORTS_QC_REPORT.parent.mkdir(parents=True, exist_ok=True)
        SHORTS_QC_REPORT.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                                    encoding="utf-8")
        return SHORTS_QC_REPORT
    except OSError as exc:
        warn(f"품질 검증 리포트를 저장하지 못했습니다: {exc}")
        return None


def audit_shorts(cfg: dict) -> dict:
    """게시 준비 상태를 영상별로 점검합니다 — 업로드·수정 없이 읽기만 합니다.

    반환: {"total", "ready": [{video, info, title, score, grade, warnings}],
           "blocked": [(video, [사유])], "average"}
    메뉴 32·33 이 같은 품질 기준을 씁니다.
    """
    videos = list_videos_menu()
    batch = verify_shorts_batch(videos, strict=False)
    ready = [{"video": row["video"], "info": row["info"], "title": row["title"],
              "score": row["score"], "grade": row["grade"], "warnings": row["warnings"]}
             for row in batch["rows"] if not row["blockers"]]
    blocked = [(row["video"], row["blockers"]) for row in batch["rows"] if row["blockers"]]
    return {"total": len(videos), "ready": ready, "blocked": blocked,
            "average": batch["average"]}


def quality_audit_menu(cfg: dict) -> None:
    """메뉴 33: 폴더 전체의 게시 준비 상태를 점검합니다(업로드·수정 없음)."""
    result = audit_shorts(cfg)
    ready, blocked = result["ready"], result["blocked"]
    log("\n🔍 제작 품질 점검 — 업로드·수정 없이 읽기만 합니다")
    log(f"   · 폴더 {result['total']}편 · 예약 가능 {len(ready)}편 · 제외 {len(blocked)}편"
        f" · 평균 {result.get('average', 0)}점")
    if ready:
        log("\n  ✅ 예약 가능 (최신순 최대 10편)")
        for row in ready[:10]:
            warnings = len(row.get("warnings") or [])
            log(f"    - {row.get('grade', '-')} {row.get('score', 0):3d}점 · {row['video'].name}"
                f" · {row['info']['duration']:.0f}초 · {row['title'][:40]}"
                + (f" · 경고 {warnings}" if warnings else ""))
        if len(ready) > 10:
            log(f"    - … 외 {len(ready) - 10}편")
        counts: dict[str, int] = {}
        for row in ready[:10]:
            if row["title"]:
                counts[row["title"]] = counts.get(row["title"], 0) + 1
        if any(n > 1 for n in counts.values()):
            warn("같은 제목의 영상이 있습니다 — 자동 예약 시 구분이 어렵습니다")
    if blocked:
        reasons: dict[str, int] = {}
        for _video, items in blocked:
            for reason in items:
                reasons[reason] = reasons.get(reason, 0) + 1
        log("\n  ⛔ 제외 사유")
        for reason, count in sorted(reasons.items(), key=lambda kv: -kv[1])[:6]:
            log(f"    - {reason}: {count}편")
    log("\n  · 문제가 있는 영상은 목록에서만 빠지고 파일은 그대로 남습니다.")
    log("  · 바로 예약하려면 메뉴 32 → 10편 자동 예약을 실행하세요.")


# 자동 예약 기본 슬롯 — 하루 2편을 모두 오전 8시대에 올립니다(같은 분에 겹치지 않게 15분 차이).
QUICK_SCHEDULE_SLOTS = ("08:00", "08:15")


def quick_ten_schedule_menu(cfg: dict, count: int = 10, *,
                            videos: list[Path] | None = None) -> None:
    """최신 영상을 자동으로 최대 10편 골라 매일 오전 8시대에 2편씩 예약합니다.

    폴더의 영상 수십 개를 눈으로 고르지 않도록 게시 가능한 영상만 최신순으로 자동
    선택하고, 요약(3편 + 총 개수)만 보여 줍니다. 날짜·시각도 묻지 않고 내일부터
    08:00·08:15 로 예약합니다. 이미 올렸거나 문항·규격이 맞지 않는 영상은 빠지며,
    미국식·영국식 음성이 한 영상에 함께 기록되지 않은 영상도 예약하지 않습니다.
    """
    count = max(1, min(10, int(count)))
    if not cfg.get("youtube", {}).get("enabled", True):
        warn("YouTube가 비활성화되어 있습니다 — 메뉴 25에서 설정하세요.")
        return
    videos = list(videos) if videos is not None else list_videos_menu()
    if not videos:
        warn("assets/shorts 폴더에 mp4 영상이 없습니다.")
        return
    log(f"\n📅 자동 예약 — 최신 영상에서 최대 {count}편을 자동으로 골라 하루 2편씩 예약합니다")
    rows = []
    skipped = 0
    fingerprints = set()
    titles: set[str] = set()
    for video in videos:
        if len(rows) >= count:
            break
        try:
            fingerprint = video_fingerprint(video)
            meta_fingerprint = video_fingerprint(video.with_suffix(".json"))
            if fingerprint in fingerprints:
                raise ValueError("선택한 다른 영상과 내용이 같습니다")
            if "yt" in posted_platforms(video):
                raise ValueError("이미 YouTube 게시 이력에 있습니다")
            saved = load_video_meta(video)
            if not saved or not saved.get("items"):
                raise ValueError("영상 메타가 없거나 비어 있습니다")
            # 미국식·영국식이 한 영상에 모두 들어간 것만 올립니다 — 한쪽 억양만 있으면 제외합니다.
            if missing_us_uk(saved):
                raise ValueError("미국식+영국식 음성이 함께 있지 않습니다")
            # 검토 없이 예약해도 되도록 문항 자체를 자동 점검합니다(보기 4개·정답 1개·해설).
            # 리스트형(전략·스프린트·말하기·단어 가족)은 보기가 없으므로 문항 검사 대상이 아닙니다.
            kind_name = str(saved.get("kind") or "")
            spec = KIND_SPECS.get(kind_name, {})
            quiz_like = kind_name == "paraphrase" or spec.get("layout") == "quiz2"
            if quiz_like:
                problems = sidecar_item_problems(
                    saved["items"], require_options=kind_name not in ("dictation", "bizmail"),
                    plausible_options=kind_name != "grammar")
                if problems:
                    raise ValueError("문항 점검 실패 — " + ", ".join(problems[:2]))
            content_problems = sidecar_content_problems(saved["items"], kind_name)
            if content_problems:
                raise ValueError("내용 점검 실패 — " + ", ".join(content_problems[:2]))
            args = argparse.Namespace(video=str(video), unit=None, title=None, desc=None,
                                      platforms="yt", dry_run=True, youtube_privacy=None,
                                      allow_repeat=False)
            meta = build_meta(cfg, args)
            # 같은 제목이 연달아 올라가면 피드에서 구분되지 않습니다 — 한 배치에서는 한 번만 씁니다.
            title = str(meta.get("title") or "")
            if title in titles:
                raise ValueError("이미 고른 영상과 제목이 같습니다")
            info = probe_video_info(video)
            if not info["height"] or not 0.52 <= info["width"] / info["height"] <= 0.60 or not 0 < info["duration"] <= 180:
                raise ValueError("영상 규격 또는 길이를 확인할 수 없거나 Shorts 범위를 벗어났습니다")
            fingerprints.add(fingerprint)
            titles.add(title)
            rows.append({"video": video, "meta": meta, "fingerprint": fingerprint,
                         "meta_fingerprint": meta_fingerprint, "info": info})
        except (OSError, ValueError):
            # 게시할 수 없는 영상은 조용히 건너뛰고 다음 후보를 봅니다(사용자가 고르지 않음).
            skipped += 1
            continue
    if not rows:
        warn("지금 예약할 수 있는 영상이 없습니다 — 모두 게시했거나 메타·규격이 맞지 않습니다.")
        log("   · 새로 만들려면 메뉴 32 → '새로 만들고 개별 검토 후 예약' 또는 메뉴 23 을 쓰세요.")
        return
    log(f"  · 대상 {len(videos)}편 중 {len(rows)}편 자동 선택 · 제외 {skipped}편")
    for row in rows[:3]:
        log(f"    - {row['video'].name} · {row['info']['duration']:.0f}초 · {row['meta']['title']}")
    if len(rows) > 3:
        log(f"    - … 외 {len(rows) - 3}편 (같은 규칙으로 예약)")
    # 이 함수는 예약만 담당하므로 로그인 창을 띄우지 않습니다(테스트·자동 실행 포함).
    if not load_full_youtube_credentials(cfg):
        warn("실제 예약 상태 확인을 위해 먼저 python publish.py --youtube-login-full 을 실행하세요.")
        warn("예약을 진행하지 않았습니다 — 영상만 만들려면 메뉴 32 → '예약 없이 제작만'을 고르세요.")
        return
    # 날짜·시각 모두 자동 — 내일부터 매일 오전 8시대(08:00·08:15)에 두 편씩 공개합니다.
    first_day = (datetime.now().astimezone() + timedelta(days=1)).date()
    slots = " · ".join(QUICK_SCHEDULE_SLOTS)
    times = [publish_at_iso(datetime.fromisoformat(
        f"{first_day + timedelta(days=i // 2)}T{QUICK_SCHEDULE_SLOTS[i % len(QUICK_SCHEDULE_SLOTS)]}"
    ).astimezone()) for i in range(len(rows))]
    log(f"\n📋 예약 계획 — {first_day:%m/%d}부터 매일 {slots} · {len(rows)}편")
    for row, when in zip(rows[:3], times[:3]):
        log(f"  · {when[11:16]} | {row['video'].name} | {row['info']['duration']:.0f}초 | "
            f"{row['meta']['title'][:46]}")
    if len(rows) > 3:
        log(f"  · … 외 {len(rows) - 3}편")
    log("문항(보기 4개·정답·해설)·규격·중복을 자동 점검해 통과한 영상만 골랐습니다.")
    log("업로드 한도·API 할당량은 YouTube 응답에 따라 달라지며, 실패·확인 불가 시 즉시 중단합니다.")
    # 지난 이력으로 한도를 먼저 알려 줍니다 — 한도로 전부 거절되는 헛수고를 줄입니다.
    quota = youtube_quota_status()
    now_local = datetime.now().astimezone()
    unlock = quota.get("channel_unlock_at")
    if unlock and unlock > now_local:
        warn(f"채널 24시간 업로드 한도가 아직 남아 있을 수 있습니다 — 추정 해제 "
             f"{unlock.astimezone():%m/%d %H:%M} · 최근 24시간 {quota['recent_24h']}건 업로드")
    if quota["remaining"] <= 0:
        warn(f"API 업로드 한도도 소진으로 추정됩니다 — 초기화 {quota['reset_at'].astimezone():%m/%d %H:%M}")
        if not ask_yes_no("그래도 지금 업로드를 시도할까요?", False):
            log("업로드를 취소했습니다. 한도가 풀린 뒤 메뉴 32를 다시 실행하세요.")
            return
    # 설정에서 확인 질문을 끄면(config promo.confirm_real_upload=false) 완전 원클릭으로 진행합니다.
    if bool(cfg.get("promo", {}).get("confirm_real_upload", True)) and not ask_yes_no(
            f"{len(rows)}편을 지금 업로드하고 {first_day:%m/%d}부터 매일 {slots} 에 공개할까요?",
            False):
        log("예약을 취소했습니다.")
        return

    completed = []
    for row, when in zip(rows, times):
        video = row["video"]
        try:
            parse_publish_at(when)
            if (video_fingerprint(video) != row["fingerprint"] or
                    video_fingerprint(video.with_suffix(".json")) != row["meta_fingerprint"]):
                raise ValueError("확인 후 영상 또는 메타가 변경되었습니다")
            args = argparse.Namespace(video=str(video), unit=None, title=row["meta"]["title"],
                                      desc=row["meta"]["desc"], platforms="yt", dry_run=False,
                                      youtube_privacy=None, allow_repeat=False,
                                      manual_fallback=False, publish_at=when)
            result = publish_single(cfg, args, video)
            url = result.get("yt")
            if not url or url in ("manual", "dry-run"):
                raise ValueError("업로드 실패 또는 중복")
            video_id = url.rsplit("/", 1)[-1]
            checked = fetch_youtube_status(cfg, [video_id])
            actual = checked[0].get(video_id) if checked and checked[1] else None
            if (not actual or actual.get("privacy") != "private" or not actual.get("publish_at")
                    or parse_schedule_time(actual["publish_at"]) != parse_schedule_time(when)):
                raise ValueError(f"업로드된 영상의 예약 상태를 확인하지 못했습니다: {url}")
            completed.append((video, when, url))
        except Exception as exc:
            fail(f"{video.name}: {exc} — 이후 업로드를 중단합니다.")
            quota = youtube_quota_status()
            hint = []
            if quota.get("channel_unlock_at"):
                hint.append(f"채널 한도 해제 추정 {quota['channel_unlock_at'].astimezone():%m/%d %H:%M}")
            hint.append(f"API 쿼터 초기화 {quota['reset_at'].astimezone():%m/%d %H:%M}")
            warn(" · ".join(hint) + " — 그 뒤 다시 실행하세요.")
            warn("해당 영상의 실제 상태를 YouTube Studio에서 확인한 뒤 재시도하세요.")
            break
    log(f"\n📋 예약 확인: {len(completed)}편 / 선택 {len(rows)}편")
    for video, when, url in completed:
        log(f"  · {when} | {video.name} | {url}")
    for row, when in zip(rows[len(completed):], times[len(completed):]):
        log(f"  · 미처리 또는 확인 필요: {when} | {row['video'].name}")


def varied_ten_schedule_menu(cfg: dict, count: int = 10, *, schedule: bool = True) -> None:
    """메뉴 32-1: 영상마다 배경·무늬·목소리를 다르게 만들어 10편을 자동 예약합니다.

    schedule=False 면 품질 검증까지만 하고 예약하지 않습니다 — 읽기·삭제 토큰이
    없거나 지금은 올리지 않으려는 사용자가 마법사를 빠져나가지 않고 제작만 할 수
    있게 하려는 것입니다.
    """
    promo = cfg.get("promo", {})
    if schedule and not cfg.get("youtube", {}).get("enabled", True):
        warn("YouTube가 비활성화되어 있습니다 — 메뉴 25에서 설정하세요.")
        return
    count = max(1, min(10, int(count)))
    # 영상 한 편에 넣을 문제(카드) 수 — 기본 3문제. 짧게 만들려면 1~2로 줄입니다.
    try:
        default_items = min(5, max(1, int(promo.get("default_focus_words", QC_REQUIRED_ITEMS)
                                        or QC_REQUIRED_ITEMS)))
    except (TypeError, ValueError):
        default_items = QC_REQUIRED_ITEMS
    words = ask_int("영상당 문제(카드) 수(1~5, 권장 3)", max(default_items, QC_REQUIRED_ITEMS), 1, 5)
    looks = varied_looks(cfg, count, tts=True)
    header = "새로 제작 + 자동 예약" if schedule else "새로 제작 (예약 없이)"
    log(f"\n🎬 {header} — {count}편 · 영상마다 배경·배경색·무늬·목소리를 다르게 만듭니다")
    log(f"  · 영상당 {words}문제(카드) · 미국식+영국식 각각 낭독 · 생성 직후 품질 검증")
    for i, look in enumerate(looks[:5], 1):
        voice = " + ".join(v for v in (look.get("voice"), look.get("voice2")) if v)
        log(f"  {i:2d}. 테마 {look['theme']:<9} · 색상 {look.get('hue', 0):+3d}°"
            f" · 무늬 {look['pattern']:<9} · 목소리 {voice or '설정값'}")
    if len(looks) > 5:
        log(f"  … 외 {len(looks) - 5}편 (같은 규칙으로 서로 겹치지 않게)")
    # 10편을 채울 콘텐츠가 남아 있는지 먼저 보여 줍니다 — 절반만 만들어지는 일을 줄입니다.
    inventory = content_inventory()
    usable = sorted((r for r in inventory if r["remaining"] > 0),
                    key=lambda r: -r["remaining"])
    if usable:
        mix = " · ".join(f"{r['label']} {r['remaining']}" for r in usable[:5])
        log(f"  · 남은 콘텐츠: {mix}")
    total_remaining = sum(r["remaining"] for r in inventory)
    if total_remaining <= 0:
        warn("남은 콘텐츠가 없습니다 — 메뉴 29에서 수량을 확인하고 새 콘텐츠를 추가하세요.")
    elif total_remaining < count:
        warn(f"남은 콘텐츠가 {total_remaining}개뿐입니다 — {count}편을 다 채우지 못할 수 있습니다.")
    if not all(look.get("voice") and look.get("voice2") for look in looks):
        warn("미국식·영국식 음성을 모두 찾지 못했습니다 — 메뉴 31에서 Piper 음성 또는 "
             "Windows 영어 음성을 확인하세요.")
    # 10편을 만든 뒤에야 로그인·쿼터 문제를 알게 되면 시간을 버립니다 — 먼저 확인합니다.
    if schedule:
        if not load_full_youtube_credentials(cfg):
            warn("실제 예약 상태 확인을 위해 먼저 python publish.py --youtube-login-full 을 실행하세요.")
            warn("예약 없이 제작만 하려면 메뉴 32 에서 '예약 없이 제작만'을 고르세요.")
            return
        quota = youtube_quota_status()
        if int(quota.get("remaining", 0)) <= 0:
            warn("API 업로드 한도가 소진된 것으로 보입니다 — "
                 f"초기화 {quota['reset_at'].astimezone():%m/%d %H:%M}. "
                 "10편을 만든 뒤 업로드하지 못할 수 있습니다.")
            if not ask_yes_no("그래도 지금 만들까요?", False):
                return
        log("  · 생성한 영상은 문항·규격·오디오·미국식+영국식 음성·배경 중복을 자동 검증하고, "
            "통과한 것만 내일부터 매일 08:00·08:15 에 2편씩 공개합니다.")
    else:
        log("  · 생성한 영상은 문항·규격·오디오·미국식+영국식 음성·배경 중복을 자동 검증합니다. "
            "예약은 하지 않고 파일만 남깁니다.")
    if not ask_yes_no(f"{count}편을 새로 만들까요? 사용 이력이 기록됩니다", True):
        log("생성을 취소했습니다.")
        return
    videos = run_auto_plan(cfg, count, "auto", words=words, vary_looks=True, looks=looks)
    if not videos:
        return
    if len(videos) < count:
        warn(f"{count}편 중 {len(videos)}편만 만들어졌습니다 — 만들어진 영상만 검증합니다.")
    # ── 콘텐츠 품질 검증 — 방금 만든 영상만 엄격 기준으로 점검합니다. ──
    batch = verify_shorts_batch(videos, expect_items=words, strict=True)
    print_shorts_qc(batch)
    report = write_shorts_qc_report(batch)
    if report:
        log(f"   · 검증 리포트 저장: {relative_display(report)}")
    passed = list(batch["passed"])
    if not passed:
        fail("품질 검증을 통과한 영상이 없습니다 — 메뉴 33에서 원인을 확인한 뒤 다시 제작하세요.")
        return
    if len(passed) < len(videos):
        warn(f"{len(videos)}편 중 {len(passed)}편만 품질 기준을 통과했습니다 — 통과한 영상만 예약합니다.")
    if not schedule:
        log(f"\n📁 예약 없이 제작만 마쳤습니다 — 통과 {len(passed)}편은 assets/shorts 에 있습니다.")
        log("   · 나중에 예약: 메뉴 32 → '10편 자동 예약(이미 만든 영상)' 또는 메뉴 12·20")
        return
    quick_ten_schedule_menu(cfg, len(passed), videos=passed)


def weekly_wizard_menu(cfg: dict) -> None:
    """영상별 명시적 승인 후에만 YouTube 예약 업로드합니다."""
    log("\n📅 주간 제작 마법사 — 생성 → 개별 검토 → 승인 → YouTube 예약")
    log("생성만 해도 콘텐츠 사용 이력이 기록됩니다. 승인하지 않은 영상도 파일은 유지됩니다.")
    if not cfg.get("youtube", {}).get("enabled", True):
        warn("YouTube가 비활성화되어 있습니다 — 메뉴 25에서 설정하세요.")
        return
    count = ask_int("만들 영상 수(1~10)", 7, 1, 10)
    kind = choose_option("콘텐츠 종류", [("auto", "자동 배합"), ("unit", "UNIT 단어"),
                         ("idioms", "숙어"), ("frequency", "빈도 어휘"),
                         ("paraphrase", "동의어 치환")]
                         + [(k, s["label"]) for k, s in KIND_SPECS.items()], "auto")
    words = ask_int("영상당 항목 수(스프린트는 항상 1)", 1, 1, 10)
    if not ask_yes_no(f"{count}편을 생성할까요? 사용 이력이 기록됩니다", False):
        log("생성을 취소했습니다.")
        return
    videos = run_auto_plan(cfg, count, kind, words=words, vary_looks=True)
    if not videos:
        return
    if len(videos) < count:
        warn(f"{count}편 중 {len(videos)}편만 생성되었습니다. 만들어진 영상만 검토합니다.")

    approved = []
    for index, video in enumerate(videos, 1):
        log(f"\n──── 검토 {index}/{len(videos)}: {video.name} ────")
        try:
            fingerprint = video_fingerprint(video)
            meta_fingerprint = video_fingerprint(video.with_suffix(".json"))
        except OSError as exc:
            warn(f"영상 또는 메타를 읽을 수 없어 제외합니다: {exc}")
            continue
        saved = load_video_meta(video)
        if not saved or not saved.get("items"):
            warn("영상 메타가 없거나 비어 있어 검토할 수 없습니다. 이 영상은 제외합니다.")
            continue
        accents = us_uk_accents(saved)
        if not {"US", "GB"} <= set(accents):
            warn("미국식·영국식 음성이 함께 기록되지 않아 예약 대상에서 제외합니다 — "
                 + ("음성 정보 없음" if not accents else "+".join(accents)))
            continue
        args = argparse.Namespace(video=str(video), unit=None, title=None, desc=None,
                                  platforms="yt", dry_run=True, youtube_privacy=None,
                                  allow_repeat=False)
        meta = build_meta(cfg, args)
        info = probe_video_info(video)
        log(f"제목: {meta['title']}")
        log(f"영상: {relative_display(video)} · {info['width']}x{info['height']} · {info['duration']:.1f}초")
        log(f"음성: {'+'.join(accents)}")
        log("설명·문제·정답:\n" + meta["desc"])
        log("해시태그: " + meta["hashtags"])
        if ask_yes_no("이 영상을 기본 플레이어로 열까요?", True):
            open_path(video)
        if ask_yes_no("영상·음성·정답·자막을 확인했고 예약 대상으로 승인할까요?", False):
            try:
                if (video_fingerprint(video) != fingerprint or
                        video_fingerprint(video.with_suffix(".json")) != meta_fingerprint):
                    warn("검토 중 영상 또는 메타가 변경되어 제외합니다.")
                    continue
            except OSError as exc:
                warn(f"영상 또는 메타를 읽을 수 없어 제외합니다: {exc}")
                continue
            approved.append({"video": video, "meta": meta, "fingerprint": fingerprint,
                             "meta_fingerprint": meta_fingerprint})
        else:
            log("승인하지 않아 예약 대상에서 제외했습니다. 파일은 유지됩니다.")
    if not approved:
        log("승인된 영상이 없어 예약하지 않습니다.")
        return

    default_start = (datetime.now().astimezone() + timedelta(days=1)).strftime("%Y-%m-%d") + " 19:00"
    first = ask_publish_at("첫 공개 시각(YYYY-MM-DD HH:MM)", default_start)
    if first is None:
        return
    interval = ask_int("공개 간격(일)", 1, 1, 30)
    times = plan_publish_times(first, len(approved), interval)
    log("\n📋 예약 계획 — YouTube에 지금 비공개 업로드, 지정된 날짜에 공개")
    for row, when in zip(approved, times):
        log(f"  · {when} | {row['meta']['title']} | {row['video'].name}")
    print_quota_status()
    log("YouTube 쿼터·채널 업로드 제한을 확인하세요. 실패 시 이후 영상은 예약하지 않습니다.")
    if not ask_yes_no(f"승인한 {len(approved)}편을 지금 YouTube에 업로드해 예약할까요?", False):
        log("예약을 취소했습니다. 생성된 파일은 유지됩니다.")
        return

    completed = []
    for row, when in zip(approved, times):
        video = row["video"]
        try:
            parse_publish_at(when)  # 검토·업로드 시간이 오래 걸린 경우 재확인
            if (video_fingerprint(video) != row["fingerprint"] or
                    video_fingerprint(video.with_suffix(".json")) != row["meta_fingerprint"]):
                raise ValueError("검토 후 영상 또는 메타가 변경되었습니다")
            args = argparse.Namespace(video=str(video), unit=None, title=row["meta"]["title"],
                                      desc=row["meta"]["desc"], platforms="yt", dry_run=False,
                                      youtube_privacy=None, allow_repeat=False,
                                      manual_fallback=False, publish_at=when)
            result = publish_single(cfg, args, video)
        except Exception as exc:
            fail(f"{video.name}: 예약 중단 — {exc}")
            warn("업로드 상태가 불확실할 수 있습니다. 재시도 전 YouTube Studio에서 확인하세요.")
            break
        url = result.get("yt")
        if not url or url in ("manual", "dry-run"):
            fail(f"{video.name}: 업로드 실패 또는 중복으로 중단합니다.")
            break
        completed.append((video, when, url))
    log(f"\n📋 처리 결과: 업로드 {len(completed)}편 / 승인 {len(approved)}편")
    for video, when, url in completed:
        log(f"  · 업로드됨: {video.name} · {when} · {url}")
    for row, when in zip(approved[len(completed):], times[len(completed):]):
        log(f"  · 미처리 또는 확인 필요: {row['video'].name} · {when}")
    log("업로드 접수와 실제 예약 공개 상태는 다를 수 있습니다. YouTube Studio 또는 메뉴 21에서 확인하세요.")
    log("영상 파일은 유지됩니다. 중단된 항목은 YouTube Studio에서 업로드 여부 확인 후 메뉴 12에서 재예약하세요.")


def shorts_wizard_menu(cfg: dict) -> None:
    """메뉴 32 — 준비물을 먼저 점검하고, 방식을 골라 실행한 뒤 이 화면으로 돌아옵니다.

    예전에는 읽기·삭제 토큰이 없거나 만료되면 방식을 고르는 도중 아무 설명 없이
    메인 메뉴로 돌아가 "선택만 하고 끝난" 것처럼 보였습니다. 지금은 ① 준비 상태와
    사유를 먼저 보여 주고 ② 그 자리에서 로그인하거나 예약 없이 제작만 하도록
    이어서 물은 뒤 ③ 작업이 끝나면 메뉴 32 에 그대로 남아 연달아 실행할 수 있습니다.
    """
    global _INPUT_EOF
    _INPUT_EOF = False
    first = True
    while True:
        if not first and _INPUT_EOF:
            return
        first = False
        log("\n" + "=" * 62)
        log("📅 쇼츠 제작·품질 검증·예약 마법사 (메뉴 32)")
        log("=" * 62)
        log("\n🔎 제작 전 점검")
        check_accent_voice_supply(tts_engine_of(cfg))
        yt_ok, yt_reason = youtube_full_status(cfg)
        (ok if yt_ok else warn)(
            "읽기·삭제 토큰: 유효 — 예약 직후 공개 상태까지 확인합니다" if yt_ok
            else f"읽기·삭제 토큰: {yt_reason}")
        quota = youtube_quota_status()
        log(f"  업로드 여유: 오늘 {quota['remaining']}건 남음(추정) · "
            f"쿼터 초기화 {quota['reset_at'].astimezone():%m/%d %H:%M} · "
            f"최근 24시간 {quota['recent_24h']}건")
        log("  · 영상마다 배경 테마·색상·무늬와 미국식+영국식 목소리를 다르게 만듭니다.")
        mode = choose_option(
            "쇼츠 마법사",
            [("vary", "10편 새로 제작 → 품질 검증 → 자동 예약 — 3문제·배경/색상/무늬/목소리 모두 다르게 (권장)"),
             ("quick", "10편 자동 예약 — 이미 만든 최신 영상, 하루 2편"),
             ("weekly", "새로 만들고 개별 검토 후 예약 — 3문제·배경/색상/무늬/목소리도 다르게"),
             ("make", "예약 없이 제작만 — 10편 새로 만들고 품질 검증까지 (나중에 예약)"),
             ("back", "메인 메뉴로 돌아가기")], "vary")
        if mode == "back":
            return
        schedule = mode != "make"
        if mode in ("vary", "quick") and not yt_ok:
            log("\n  · 이 방식은 업로드 직후 예약 상태를 조회하므로 읽기·삭제 토큰이 필요합니다.")
            yt_ok = ensure_full_youtube(cfg, allow_login=True)
            if not yt_ok:
                # 메인 메뉴로 내보내지 않고, 이 자리에서 예약 없이 제작할지 묻습니다.
                if not ask_yes_no("예약 없이 제작만 할까요? (품질 검증까지 진행)", True):
                    continue
                mode, schedule = "vary", False
        if _INPUT_EOF:
            return
        if mode == "quick":
            quick_ten_schedule_menu(cfg)
        elif mode == "weekly":
            weekly_wizard_menu(cfg)
        else:
            varied_ten_schedule_menu(cfg, schedule=schedule)
        if _INPUT_EOF:
            return
        if not ask_yes_no("메뉴 32로 돌아갈까요? (아니오 = 메인 메뉴)", True):
            return


def probe_video_info(video: Path) -> dict:
    """ffprobe로 해상도·길이·크기·프레임·오디오 유무를 가져옵니다. (실패 시 안전한 기본값)"""
    info = {"width": 0, "height": 0, "duration": 0.0, "size_mb": 0.0,
            "fps": 0.0, "has_audio": None}
    try:
        info["size_mb"] = video.stat().st_size / (1024 * 1024)
    except OSError:
        pass
    try:
        r = subprocess.run(["ffprobe", "-v", "error",
                            "-show_entries", "stream=codec_type,width,height,r_frame_rate"
                                              ":format=duration",
                            "-of", "json", str(video)], capture_output=True, text=True)
        data = json.loads(r.stdout)
        streams = data.get("streams") or []
        video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        if video_stream:
            info["width"] = int(video_stream.get("width") or 0)
            info["height"] = int(video_stream.get("height") or 0)
            rate = str(video_stream.get("r_frame_rate") or "")
            if "/" in rate:
                num, _, den = rate.partition("/")
                try:
                    info["fps"] = float(num) / float(den or 1)
                except (TypeError, ValueError, ZeroDivisionError):
                    info["fps"] = 0.0
        info["has_audio"] = any(s.get("codec_type") == "audio" for s in streams)
        if data.get("format", {}).get("duration"):
            info["duration"] = float(data["format"]["duration"])
    except Exception:
        pass
    return info


def describe_saved_meta(saved: dict) -> str:
    """영상 메타를 메뉴 안내용 한 줄로 만듭니다(예: 숙어 · 항목 5개)."""
    kind = str(saved.get("kind"))
    where = ("숙어" if kind == "idioms"
             else "빈도 어휘" if kind == "frequency"
             else "동의어 치환" if kind == "paraphrase"
             else KIND_SPECS[kind]["label"] if kind in KIND_SPECS
             else f"UNIT {saved.get('unit')}")
    return f"{where} · 항목 {len(saved.get('items') or [])}개"


def verify_video_menu(cfg: dict) -> None:
    """메뉴 13: 배포 전 영상을 재생·점검하고 게시 메타를 확인한 뒤 게시를 진행합니다."""
    video = choose_video_menu()
    if video is None:
        return
    saved = load_video_meta(video)
    if saved:
        unit = saved.get("unit") if isinstance(saved.get("unit"), int) else None
        log(f"영상 메타 사용: {describe_saved_meta(saved)} (제목·설명 자동)")
    else:
        unit = choose_unit()
    v_args = argparse.Namespace(video=str(video), unit=unit, title=None, desc=None,
                                platforms="auto", dry_run=True, youtube_privacy=None,
                                allow_repeat=False)
    meta = build_meta(cfg, v_args)
    info = probe_video_info(video)
    ratio = (info["width"] / info["height"]) if info["height"] else 0.0
    is_9x16 = 0.52 <= ratio <= 0.60
    is_short = 0 < info["duration"] <= 180
    log("\n" + "=" * 62)
    log("🔍 배포 전 검증")
    log("=" * 62)
    log(f"영상  : {video.name}")
    log(f"크기  : {info['size_mb']:.1f}MB")
    ratio_text = f"{info['width']}x{info['height']}"
    if info["width"]:
        ratio_text += f" ({info['width'] / info['height']:.3f}:1)" if info["height"] else ""
    log(f"해상도: {ratio_text} · " + ("9:16 세로(Shorts) ✓" if is_9x16 else "⚠️ 9:16 세로가 아닙니다"))
    dur_text = f"{info['duration']:.1f}초" if info["duration"] else "측정 불가"
    duration_status = ("측정 불가 — 직접 확인" if not info["duration"] else
                       "3분 이내 ✓" if is_short else "⚠️ 3분 초과 — YouTube Shorts 대상 아님")
    log(f"길이  : {dur_text} · {duration_status}")
    if info["duration"] > 60:
        warn("1분 초과 Shorts에 저작권 클레임이 있으면 차단될 수 있습니다 — 음원 권리 확인")
    log(f"제목  : {meta['title']}")
    if meta["desc"]:
        first = meta["desc"].splitlines()[0]
        log(f"설명  : {first}" + (" …" if len(meta["desc"]) > len(first) else ""))
    if meta["hashtags"]:
        log(f"해시태그: {meta['hashtags']}")
    log("-" * 62)
    if ask_yes_no("영상을 기본 플레이어로 열어 직접 확인할까요?", True):
        open_path(video)
    if not ask_yes_no("이 영상으로 게시를 진행할까요?", False):
        log("검증만 하고 종료합니다.")
        return
    platforms = choose_platforms_menu(cfg)
    timing = choose_publish_timing(platforms)
    if timing is None:
        return
    platforms, when = timing
    # YouTube 예약 게시는 항상 '비공개 업로드 → 지정 시각 공개' 라 공개 범위를 묻지 않습니다.
    privacy = None if when else choose_privacy(
        str(cfg.get("promo", {}).get("default_privacy", "unlisted")))
    dry_run = ask_yes_no("먼저 dry-run으로 확인할까요?", True)
    if not dry_run:
        log("⚠️ 실제 게시를 진행합니다. 각 플랫폼에 콘텐츠가 업로드됩니다.")
        if when:
            log(f"   YouTube 예약 게시 — 지금 업로드하고 {when:%Y-%m-%d %H:%M} 에 공개합니다.")
        if not ask_yes_no("정말 게시할까요?", False):
            log("게시를 취소했습니다.")
            return
    v_args.platforms = platforms
    v_args.youtube_privacy = privacy
    v_args.dry_run = dry_run
    v_args.publish_at = publish_at_iso(when) if when else None
    publish_single(cfg, v_args, video)


def run_menu_command(command: list[str]) -> bool:
    log("\n$ " + " ".join(f'"{x}"' if " " in x else x for x in command))
    result = subprocess.run(command, cwd=str(PROMO))
    return result.returncode == 0


def history_limit_of(cfg: dict | None, default: int = 10) -> int:
    """보여 줄 최근 이력 건수 — config 의 promo.history_limit (1~100, 기본 10)."""
    raw = (cfg or {}).get("promo", {}).get("history_limit", default)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return min(100, max(1, value))


def show_history_menu(cfg: dict | None = None) -> None:
    rows = read_history_rows()
    if not rows:
        log("게시 이력이 아직 없습니다.")
        return
    limit = history_limit_of(cfg)
    log(f"\n게시 이력 {len(rows)}건 (최근 {min(limit, len(rows))}건) · {HISTORY_FILE.name}")
    for row in rows[-limit:][::-1]:
        log(f"  {row.get('timestamp', '')} | {row.get('event', '')} | {row.get('status', '')} | "
            f"{row.get('platform', '')} | {row.get('title', '')[:45]}")
    log(f"전체 CSV 열기: {HISTORY_FILE}")


def read_history_rows() -> list[dict]:
    if not HISTORY_FILE.exists():
        return []
    with HISTORY_FILE.open("r", newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


# --------------------------------------------------------------------------- #
# YouTube 업로드 가능 시간 — API 쿼터·채널 24시간 제한 추정
# --------------------------------------------------------------------------- #
# YouTube Data API v3 기본 할당량은 10,000 units/일, 영상 업로드 1건 = 1,600 units 이므로
# 하루 약 6건까지 올릴 수 있고, 할당량은 태평양 시간 자정에 초기화됩니다.
YT_UPLOAD_QUOTA_UNITS = 1600
YT_DAILY_QUOTA_UNITS = 10_000
YT_UPLOADS_PER_DAY = YT_DAILY_QUOTA_UNITS // YT_UPLOAD_QUOTA_UNITS   # 6건
CHANNEL_UPLOAD_WINDOW = timedelta(hours=24)   # 채널 업로드 한도는 24시간 기준


def format_duration(delta: timedelta) -> str:
    """남은 시간을 '2시간 5분 3초' 처럼 읽기 쉽게 만듭니다."""
    secs = int(delta.total_seconds())
    if secs <= 0:
        return "0초"
    days, secs = divmod(secs, 86400)
    hours, secs = divmod(secs, 3600)
    mins, secs = divmod(secs, 60)
    parts = [f"{days}일" if days else "", f"{hours}시간" if hours else "",
             f"{mins}분" if mins else "", f"{secs}초" if (secs or not (days or hours or mins)) else ""]
    return " ".join(p for p in parts if p)


def _nth_sunday(year: int, month: int, n: int) -> datetime:
    """해당 월의 n번째 일요일(UTC 자정 기준)을 돌려줍니다."""
    d = datetime(year, month, 1, tzinfo=timezone.utc)
    d += timedelta(days=(6 - d.weekday()) % 7)   # weekday(): 월=0 … 일=6
    return d + timedelta(days=7 * (n - 1))


def _pt_utc_offset_hours(at_utc: datetime) -> int:
    """태평양 시간 오프셋 — 2007년 이후 미국 일광절약 규칙(3월 둘째 일요일~11월 첫 일요일)."""
    year = at_utc.year
    dst_start = _nth_sunday(year, 3, 2) + timedelta(hours=10)   # 02:00 PST = 10:00 UTC
    dst_end = _nth_sunday(year, 11, 1) + timedelta(hours=9)   # 02:00 PDT = 09:00 UTC
    return -7 if dst_start <= at_utc < dst_end else -8


def youtube_quota_window(now: datetime | None = None) -> tuple[datetime, datetime]:
    """이번 쿼터 주기(태평양 시간 자정 ~ 다음 자정)를 로컬 시간으로 돌려줍니다."""
    now = now or datetime.now().astimezone()
    now_utc = now.astimezone(timezone.utc)
    pt_today = (now_utc + timedelta(hours=_pt_utc_offset_hours(now_utc))).date()

    def pt_midnight_utc(day: date) -> datetime:
        # 태평양 시간 자정(D 00:00)은 오프셋에 따라 UTC 08:00(PST) 또는 07:00(PDT) 입니다.
        noon = datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc)
        return datetime(day.year, day.month, day.day, tzinfo=timezone.utc) - timedelta(
            hours=_pt_utc_offset_hours(noon))

    start, end = pt_midnight_utc(pt_today), pt_midnight_utc(pt_today + timedelta(days=1))
    if now_utc >= end:      # 자정 직후 경계 보정
        start, end = end, pt_midnight_utc(pt_today + timedelta(days=2))
    elif now_utc < start:   # 일광절약 전환 시각 근처 보정
        start, end = pt_midnight_utc(pt_today - timedelta(days=1)), start
    return start.astimezone(now.tzinfo), end.astimezone(now.tzinfo)


def youtube_quota_status(now: datetime | None = None) -> dict:
    """게시 이력(publish_history.csv)의 YouTube 업로드로 쿼터 사용량을 추정합니다.

    업로드 성공만 셉니다(dry-run·수동 게시는 API 업로드가 아니고, 실패 건은 사용량이
    확정되지 않음) — 정확한 사용량은 Google Cloud 콘솔의 할당량 페이지가 기준입니다.
    """
    now = now or datetime.now().astimezone()
    uploads: list[datetime] = []
    for row in read_history_rows():
        if row.get("event") != "publish" or row.get("platform") != "yt":
            continue
        if row.get("status") != "success":
            continue
        try:
            when = datetime.fromisoformat(row.get("timestamp", ""))
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.astimezone()
        uploads.append(when)
    start, end = youtube_quota_window(now)
    used = sum(1 for when in uploads if start <= when < end)
    last = max(uploads) if uploads else None
    return {
        "used": used,
        "max": YT_UPLOADS_PER_DAY,
        "remaining": max(0, YT_UPLOADS_PER_DAY - used),
        "units_used": used * YT_UPLOAD_QUOTA_UNITS,
        "units_total": YT_DAILY_QUOTA_UNITS,
        "reset_at": end,
        "last_upload": last,
        "recent_24h": sum(1 for when in uploads if now - when <= CHANNEL_UPLOAD_WINDOW),
        "channel_unlock_at": (last + CHANNEL_UPLOAD_WINDOW) if last else None,
    }


def print_quota_status(now: datetime | None = None) -> dict:
    """업로드 가능 시간 — API 쿼터 잔량·초기화까지 남은 시간·채널 24시간 제한을 표시합니다."""
    now = now or datetime.now().astimezone()
    st = youtube_quota_status(now)

    def fmt(when: datetime) -> str:
        return when.astimezone().strftime("%Y-%m-%d %H:%M")

    log("\n⏱ YouTube 업로드 가능 시간 (게시 이력 기준 추정)")
    log(f"   · API 쿼터(추정): 오늘 업로드 {st['used']}건 · 기준 {st['max']}건/일 "
        f"({st['units_used']:,} / {st['units_total']:,} units) · 남음 {st['remaining']}건")
    if st["remaining"] > 0:
        log(f"   · 지금 업로드 가능 — {st['remaining']}건 더 올릴 수 있습니다")
    else:
        warn("오늘 API 쿼터를 모두 사용했습니다 — 초기화까지 기다리세요.")
    log(f"   · 쿼터 초기화: {fmt(st['reset_at'])} ({format_duration(st['reset_at'] - now)} 남음)")
    if st["last_upload"]:
        log(f"   · 마지막 업로드: {fmt(st['last_upload'])} · 최근 24시간 {st['recent_24h']}건")
        unlock = st["channel_unlock_at"]
        if unlock > now:
            log(f"   · 채널 24시간 제한 해제 추정: {fmt(unlock)} "
                f"({format_duration(unlock - now)} 남음) — 새 채널이면 더 늦을 수 있습니다")
        else:
            log("   · 채널 24시간 제한은 지난 시점입니다 — 실제 한도는 업로드 시도로 확인됩니다")
    else:
        log("   · 아직 게시한 영상이 없어 채널 제한 정보가 없습니다")
    return st


def schedule_report_rows(rows: list[dict], local: list[dict], native: list[dict],
                         now: datetime | None = None) -> list[dict]:
    """예약별 최근 플랫폼 결과를 묶습니다. dry-run은 실제 게시 결과가 아닙니다."""
    now = now or datetime.now().astimezone()
    report = []
    for item in local:
        sid = str(item.get("id") or "")
        attempts = [r for r in rows if sid and r.get("schedule_id") == sid
                    and r.get("event") == "publish" and r.get("status") != "dry-run"]
        latest = {}
        for row in attempts:
            for platform in str(row.get("platform") or "").split(","):
                if platform.strip():
                    latest[platform.strip()] = row.get("status", "")
        values = set(latest.values())
        when = schedule_when(item)
        status = str(item.get("status") or "scheduled")
        if "failed" in values and ("success" in values or "skipped" in values):
            status = "부분 성공"
        elif status == "failed" or "failed" in values:
            status = "실패"
        elif status == "scheduled" and when is None:
            status = "시각 오류"
        elif status == "scheduled" and when <= now:
            status = "실행 지연"
        details = ", ".join(f"{p}: {s}" for p, s in latest.items()) or "게시 결과 없음"
        messages = "; ".join(str(r.get("message")) for r in attempts if r.get("status") == "failed" and r.get("message"))
        report.append({"kind": "로컬", "id": sid, "when": item.get("scheduled_at", ""),
                       "status": status, "video": item.get("video", ""),
                       "details": details + (" — " + messages if messages else "")})
    for item in native:
        when = schedule_when(item, "publish_at")
        status = str(item.get("status") or "scheduled")
        if status == "scheduled" and when is None:
            status = "시각 오류"
        elif status == "scheduled" and when <= now:
            status = "공개 확인 필요"
        report.append({"kind": "YouTube", "id": item.get("id", ""), "when": item.get("publish_at", ""),
                       "status": status, "video": item.get("video", ""),
                       "details": item.get("note", "") or "장부 기준 · 실제 공개 여부는 별도 확인"})
    return report


def write_history_report(open_after: bool = True) -> Path | None:
    """게시 이력과 예약별 실패·부분 성공을 HTML 리포트로 만듭니다."""
    rows = read_history_rows()
    schedules = schedule_report_rows(rows, load_schedules(), load_native_schedules())
    if not rows and not schedules:
        warn("게시 이력과 예약이 아직 없어 리포트를 만들 수 없습니다.")
        return None
    publishes = [r for r in rows if r.get("event") == "publish"]
    status_count: dict[str, int] = {}
    platform_count: dict[str, int] = {}
    for r in publishes:
        status = r.get("status", "") or ""
        status_count[status] = status_count.get(status, 0) + 1
        platform = r.get("platform", "") or ""
        if platform:
            platform_count[platform] = platform_count.get(platform, 0) + 1
    # 조회수는 이력 CSV 에 없어 performance.json (성과 수집 결과)에서 가져옵니다.
    total_views = None
    try:
        perf = json.loads(PERF_FILE.read_text(encoding="utf-8"))
        perf_items = perf.get("items", [])
        if perf_items:
            total_views = sum(int(i.get("view_count", 0) or 0) for i in perf_items)
    except (OSError, json.JSONDecodeError, AttributeError):
        pass
    names = {"yt": "YouTube Shorts", "ig": "Instagram Reels", "tt": "TikTok"}
    cards = "".join(
        f'<div class="card"><b>{v}</b><span>{k}</span></div>'
        for k, v in [("총 게시", len(publishes)),
                     ("성공", status_count.get("success", 0)),
                     ("실패", status_count.get("failed", 0)),
                     ("dry-run", status_count.get("dry-run", 0)),
                     ("수집 조회수", f"{total_views:,}" if total_views is not None else "미수집")])
    plat = "".join(
        f"<li>{names.get(k, k)}: {v}건</li>" for k, v in sorted(platform_count.items()))
    table_rows = "".join(
        f"<tr><td>{esc_html(r.get('timestamp', ''))}</td>"
        f"<td>{esc_html(names.get(r.get('platform', ''), r.get('platform', '')))}</td>"
        f"<td>{esc_html(r.get('status', ''))}</td>"
        f"<td>{esc_html(r.get('title', ''))[:50]}</td>"
        f"<td>{link_cell(esc_html(r.get('url', '')))}</td></tr>"
        for r in publishes[-100:][::-1])
    schedule_table = "".join(
        f"<tr><td>{esc_html(r['kind'])}</td><td>{esc_html(r['id'])}</td>"
        f"<td>{esc_html(r['when'])}</td><td>{esc_html(r['status'])}</td>"
        f"<td>{esc_html(r['video'])}</td><td>{esc_html(r['details'])}</td></tr>"
        for r in schedules)
    attention = sum(r["status"] in ("부분 성공", "실패", "시각 오류", "실행 지연", "공개 확인 필요", "missing")
                    for r in schedules)
    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>게시 이력 리포트 · toeic.monster</title>
<style>
  body {{ font-family: 'Malgun Gothic', sans-serif; background: #0b1220; color: #e6edf7; margin: 0; padding: 32px; }}
  h1 {{ font-size: 22px; }} .sub {{ color: #8fa3c0; font-size: 13px; margin-bottom: 24px; }}
  .cards {{ display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 18px; }}
  .card {{ background: #16233a; border: 1px solid #24344f; border-radius: 12px; padding: 14px 20px; min-width: 100px; }}
  .card b {{ display: block; font-size: 24px; color: #7dd3fc; }} .card span {{ font-size: 12px; color: #8fa3c0; }}
  ul {{ color: #aebfd8; font-size: 13px; margin-bottom: 24px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid #24344f; }}
  th {{ color: #8fa3c0; font-size: 12px; }} a {{ color: #7dd3fc; }}
</style>
</head>
<body>
<h1>📊 게시 이력 리포트</h1>
<div class="sub">생성: {now_iso()} · 총 {len(rows)}건 이벤트 중 게시 {len(publishes)}건</div>
<div class="cards">{cards}</div>
<ul>{plat}</ul>
<h2>예약 현황 · 확인 필요 {attention}건</h2>
<p>부분 성공은 동일 예약의 플랫폼별 최신 실제 실행 결과입니다. 미리보기는 제외하며 YouTube 공개 여부는 별도 확인이 필요합니다.</p>
<table><thead><tr><th>방식</th><th>예약 ID</th><th>시각</th><th>상태</th><th>영상</th><th>상세</th></tr></thead><tbody>{schedule_table}</tbody></table>
<h2>최근 게시 이력</h2>
<table><thead><tr><th>시각</th><th>플랫폼</th><th>상태</th><th>제목</th><th>링크</th></tr></thead><tbody>{table_rows}</tbody></table>
</body></html>"""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORT_DIR / "publish_report.html"
    out.write_text(html, encoding="utf-8")
    ok(f"게시 이력 리포트 생성: {out}")
    if open_after:
        open_path(out)
    return out


def esc_html(value: str) -> str:
    return (str(value).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def link_cell(url: str) -> str:
    """리포트 표의 링크 칸 — URL 이 없으면 빈 칸입니다.

    f-string 안에 따옴표를 겹쳐 쓰면 Python 3.12 이상에서만 문법이 통과하므로
    (README 는 3.8 이상을 안내합니다) 밖에서 만들어 넣습니다.
    """
    if not url:
        return ""
    return f'<a href="{url}" target="_blank" rel="noopener">링크</a>'


# --------------------------------------------------------------------------- #
# 게시 성과 추적
# --------------------------------------------------------------------------- #
def fetch_youtube_stats(cfg: dict, video_ids: list[str]) -> list[dict]:
    """YouTube Data API 로 영상 조회수·좋아요를 수집합니다 (공개 데이터라 API key 사용)."""
    yt = cfg.get("youtube", {})
    api_key = str(yt.get("api_key") or "").strip()
    try:
        from googleapiclient.discovery import build
    except ImportError:
        warn("google-api-python-client 미설치 — pip install -r requirements.txt")
        return []
    if api_key:
        service = build("youtube", "v3", developerKey=api_key)
    else:
        # OAuth 토큰 폴백 (업로드 스코프 토큰은 읽기가 제한될 수 있어 실패 시 안내)
        try:
            from google.oauth2.credentials import Credentials
            from google.auth.transport.requests import Request
        except ImportError:
            warn("google-auth 미설치 — pip install -r requirements.txt")
            return []
        token_file = SECRETS_DIR / (yt.get("token_file") or "youtube_token.json")
        if not token_file.exists():
            warn("YouTube 성과 수집에 필요: config.json 의 youtube.api_key 를 설정하거나 OAuth 토큰을 준비하세요.")
            return []
        try:
            creds = Credentials.from_authorized_user_file(str(token_file))
            if creds.expired and creds.refresh_token:
                creds.refresh(Request())
            service = build("youtube", "v3", credentials=creds)
        except Exception as exc:
            warn(f"YouTube OAuth 토큰을 사용할 수 없습니다: {exc} — youtube.api_key 설정을 권장합니다.")
            return []
    items: list[dict] = []
    for i in range(0, len(video_ids), 50):
        resp = service.videos().list(part="statistics,snippet",
                                     id=",".join(video_ids[i:i + 50])).execute()
        for item in resp.get("items", []):
            st = item.get("statistics", {})
            items.append({
                "platform": "yt",
                "video_id": item.get("id", ""),
                "title": item.get("snippet", {}).get("title", ""),
                "view_count": int(st.get("viewCount", 0) or 0),
                "like_count": int(st.get("likeCount", 0) or 0),
                "comment_count": int(st.get("commentCount", 0) or 0),
                "published_at": item.get("snippet", {}).get("publishedAt", ""),
            })
    return items


def fetch_instagram_stats(cfg: dict, media_pks: list[str]) -> list[dict]:
    """instagrapi 로 게시한 Reels 의 성과를 수집합니다."""
    ig = cfg.get("instagram", {})
    username = str(ig.get("username") or "")
    password = str(ig.get("password") or "")
    if not username or not password or str(username).startswith("YOUR_"):
        warn("Instagram 성과 수집은 config.json 의 username/password 가 필요합니다.")
        return []
    try:
        from instagrapi import Client
    except ImportError:
        warn("instagrapi 미설치 — pip install -r requirements.txt")
        return []
    cl = Client()
    session_file = SECRETS_DIR / (ig.get("session_file") or "ig_session.json")
    if session_file.exists():
        try:
            cl.load_settings(session_file)
        except Exception:
            pass
    try:
        cl.login(username, password)
        if session_file.exists():
            cl.dump_settings(session_file)
    except Exception as exc:
        warn(f"Instagram 로그인 실패 — 성과 수집 불가: {exc}")
        return []
    items: list[dict] = []
    for pk in media_pks:
        try:
            info = cl.media_info(pk)
            caption = getattr(info, "caption_text", "") or ""
            items.append({
                "platform": "ig",
                "media_id": pk,
                "title": caption[:80],
                "view_count": int(getattr(info, "view_count", 0) or 0),
                "like_count": int(getattr(info, "like_count", 0) or 0),
                "comment_count": int(getattr(info, "comment_count", 0) or 0),
                "published_at": str(getattr(info, "taken_at", "") or ""),
            })
        except Exception as exc:
            warn(f"IG 미디어 {pk} 성과 수집 실패: {exc}")
    return items


def display_performance(items: list[dict]) -> None:
    if not items:
        log("수집된 성과가 없습니다.")
        return
    names = {"yt": "YouTube Shorts", "ig": "Instagram Reels"}
    log("\n📈 최근 게시 성과")
    log(f"  {'플랫폼':<16}{'제목':<42}{'조회수':>9}{'좋아요':>8}{'댓글':>7}")
    for item in items:
        log(f"  {names.get(item['platform'], item['platform']):<16}{item['title'][:40]:<42}"
            f"{item['view_count']:>9,}{item['like_count']:>8,}{item['comment_count']:>7,}")
    total_views = sum(i["view_count"] for i in items)
    total_likes = sum(i["like_count"] for i in items)
    log(f"  합계: 조회수 {total_views:,} · 좋아요 {total_likes:,} (게시물 {len(items)}건)")


# ------------------------------------------------------- 성과 인사이트 ----
KIND_LABELS = {"unit": "단어", "idioms": "숙어", "frequency": "빈도 어휘",
               "paraphrase": "동의어 치환",
               **{k: s["label"] for k, s in KIND_SPECS.items()}, "other": "기타"}


def classify_title(title: str) -> str:
    """게시 제목에서 콘텐츠 종류를 판별합니다(성과 인사이트용)."""
    t = str(title or "")
    if "동의어 치환" in t:
        return "paraphrase"
    if "빈출 숙어" in t or "TOEIC 숙어" in t:
        return "idioms"
    if "빈출 어휘" in t:
        return "frequency"
    if "필수 어휘" in t:
        return "unit"
    for k, spec in KIND_SPECS.items():
        if str(spec.get("match", "")) in t:
            return k
    return "other"


def _published_hour(value: str) -> int | None:
    """게시 일시에서 로컬 시간대 기준 '시'를 뽑습니다(형식이 이상하면 None)."""
    raw = str(value or "").replace("Z", "+00:00").replace(" ", "T")
    try:
        return datetime.fromisoformat(raw).astimezone().hour
    except ValueError:
        return None


def performance_insights(items: list[dict]) -> dict:
    """누적 조회수를 종류·게시 시각별로 요약합니다(인과 비교가 아닙니다)."""
    by_kind: dict[str, list[dict]] = {}
    for it in items:
        by_kind.setdefault(classify_title(it.get("title", "")), []).append(it)
    kind_stats = []
    for k, rows in by_kind.items():
        views = [int(r.get("view_count", 0) or 0) for r in rows]
        likes = sum(int(r.get("like_count", 0) or 0) for r in rows)
        kind_stats.append({"kind": k, "label": KIND_LABELS.get(k, k), "count": len(rows),
                           "total_views": sum(views), "avg_views": sum(views) / len(rows),
                           "avg_likes": likes / len(rows)})
    kind_stats.sort(key=lambda r: r["avg_views"], reverse=True)

    hours: dict[int, list[int]] = {}
    for it in items:
        h = _published_hour(it.get("published_at", ""))
        if h is not None:
            hours.setdefault(h, []).append(int(it.get("view_count", 0) or 0))
    hour_stats = sorted(({"hour": h, "count": len(v), "avg_views": sum(v) / len(v)}
                         for h, v in hours.items()),
                        key=lambda r: r["avg_views"], reverse=True)[:3]

    top = sorted(items, key=lambda x: int(x.get("view_count", 0) or 0), reverse=True)[:5]
    return {"kind_stats": kind_stats, "hour_stats": hour_stats, "top": top}


def show_performance_insights() -> None:
    """터미널에 성과 인사이트를 요약해 보여 줍니다."""
    if not PERF_FILE.exists():
        warn("성과 데이터가 없습니다. 먼저 '게시 성과 수집'을 실행하세요.")
        return
    try:
        data = json.loads(PERF_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        warn(f"성과 파일을 읽지 못했습니다: {exc}")
        return
    items = data.get("items", [])
    if not items:
        warn("수집된 성과가 없습니다.")
        return
    ins = performance_insights(items)
    log("\n💡 성과 인사이트")
    log("  종류별 평균 조회수:")
    for row in ins["kind_stats"]:
        log(f"   · {row['label']:<7} {row['count']:>3}건 · 평균 조회 {row['avg_views']:>9,.0f}"
            f" · 평균 좋아요 {row['avg_likes']:>7,.0f}")
    log("  ⚠️ 누적 조회수는 게시 후 경과 시간·표본·플랫폼이 달라 인과 비교나 추천 근거가 아닙니다.")
    log("  Studio에서 같은 공개 후 48시간/7일의 시청 선택률·유지율·참여 조회수를 비교하세요.")
    if ins["hour_stats"]:
        hours = " · ".join(f"{h['hour']}시({h['count']}건, 평균 {h['avg_views']:,.0f})" for h in ins["hour_stats"])
        log(f"  🕐 게시 시간별 누적 조회 현황(최적 시간 아님): {hours}")
    log("  🏆 조회수 TOP:")
    for i, it in enumerate(ins["top"], 1):
        log(f"   {i}. {str(it.get('title', ''))[:44]} — {int(it.get('view_count', 0) or 0):,}")


def collect_performance(cfg: dict) -> dict:
    """게시 이력의 URL에서 영상 성과를 수집해 performance.json 으로 저장합니다."""
    rows = [r for r in read_history_rows()
            if r.get("event") == "publish" and r.get("status") == "success" and r.get("url")]
    yt_ids, ig_pks = [], []
    for r in rows:
        url = r.get("url", "")
        m = re.search(r"youtu\.be/([\w-]+)", url)
        if m:
            yt_ids.append(m.group(1))
        m = re.search(r"/reel/(\d+)/?", url)
        if m:
            ig_pks.append(m.group(1))
    items: list[dict] = []
    if yt_ids:
        items += fetch_youtube_stats(cfg, yt_ids)
    if ig_pks:
        items += fetch_instagram_stats(cfg, ig_pks)
    data = {"updated_at": now_iso(), "items": items}
    PERF_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    display_performance(items)
    ok(f"성과 저장: {PERF_FILE}")
    return data


def write_performance_report(open_after: bool = True) -> Path | None:
    """performance.json 을 HTML 보고서로 만듭니다."""
    if not PERF_FILE.exists():
        warn("성과 데이터가 없습니다. 먼저 '게시 성과 수집'을 실행하세요.")
        return None
    try:
        data = json.loads(PERF_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        warn(f"성과 파일을 읽지 못했습니다: {exc}")
        return None
    items = data.get("items", [])
    names = {"yt": "YouTube Shorts", "ig": "Instagram Reels"}
    total_views = sum(i.get("view_count", 0) for i in items)
    total_likes = sum(i.get("like_count", 0) for i in items)
    by_platform: dict[str, list[dict]] = {}
    for item in items:
        by_platform.setdefault(item.get("platform", ""), []).append(item)
    plat_html = "".join(
        f"<li>{names.get(k, k)}: {len(v)}건 · 조회 {sum(i.get('view_count', 0) for i in v):,}"
        f" · 좋아요 {sum(i.get('like_count', 0) for i in v):,}</li>"
        for k, v in by_platform.items())
    table_rows = "".join(
        f"<tr><td>{esc_html(names.get(i.get('platform', ''), i.get('platform', '')))}</td>"
        f"<td>{esc_html(i.get('title', ''))[:50]}</td>"
        f"<td>{i.get('view_count', 0):,}</td><td>{i.get('like_count', 0):,}</td>"
        f"<td>{i.get('comment_count', 0):,}</td><td>{esc_html(i.get('published_at', ''))}</td></tr>"
        for i in sorted(items, key=lambda x: x.get("view_count", 0), reverse=True))
    # ── 인사이트: 종류별 성과 · 좋은 게시 시간대 · 추천 ──
    ins = performance_insights(items)
    kind_rows = "".join(
        f"<tr><td>{esc_html(r['label'])}</td><td>{r['count']}건</td>"
        f"<td>{r['avg_views']:,.0f}</td><td>{r['avg_likes']:,.0f}</td><td>{r['total_views']:,}</td></tr>"
        for r in ins["kind_stats"])
    hour_html = " · ".join(f"{h['hour']}시 ({h['count']}건, 평균 {h['avg_views']:,.0f})" for h in ins["hour_stats"]) or "데이터 부족"
    recommend = ("누적 조회수는 공개 후 경과 시간·표본·플랫폼이 달라 직접 비교할 수 없습니다. "
                 "Studio에서 동일한 공개 후 48시간/7일의 시청 선택률·유지율·참여 조회수를 비교하세요.")
    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>게시 성과 보고서 · toeic.monster</title>
<style>
  body {{ font-family: 'Malgun Gothic', sans-serif; background: #0b1220; color: #e6edf7; margin: 0; padding: 32px; }}
  h1 {{ font-size: 22px; }} .sub {{ color: #8fa3c0; font-size: 13px; margin-bottom: 24px; }}
  .cards {{ display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 18px; }}
  .card {{ background: #16233a; border: 1px solid #24344f; border-radius: 12px; padding: 14px 20px; min-width: 120px; }}
  .card b {{ display: block; font-size: 24px; color: #7dd3fc; }} .card span {{ font-size: 12px; color: #8fa3c0; }}
  ul {{ color: #aebfd8; font-size: 13px; margin-bottom: 24px; }}
  h2 {{ font-size: 16px; margin: 28px 0 10px; }}
  .tip {{ background: #123047; border: 1px solid #1d4e6b; border-radius: 10px; padding: 12px 16px;
         color: #a5e3ff; font-size: 13px; margin-bottom: 14px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid #24344f; }}
  th {{ color: #8fa3c0; font-size: 12px; }}
</style>
</head>
<body>
<h1>📈 게시 성과 보고서</h1>
<div class="sub">수집 시각: {esc_html(data.get('updated_at', ''))}</div>
<div class="cards">
  <div class="card"><b>{len(items):,}</b><span>수집 게시물</span></div>
  <div class="card"><b>{total_views:,}</b><span>총 조회수</span></div>
  <div class="card"><b>{total_likes:,}</b><span>총 좋아요</span></div>
</div>
<ul>{plat_html}</ul>
<h2>💡 인사이트</h2>
<div class="tip">⚠️ 해석 주의: {esc_html(recommend)}</div>
<table><thead><tr><th>콘텐츠 종류</th><th>게시 수</th><th>평균 조회수</th><th>평균 좋아요</th><th>총 조회수</th></tr></thead><tbody>{kind_rows}</tbody></table>
<p class="sub">🕐 게시 시간별 누적 조회 현황(최적 시간 아님): {esc_html(hour_html)}</p>
<h2>📋 전체 게시물</h2>
<table><thead><tr><th>플랫폼</th><th>제목</th><th>조회수</th><th>좋아요</th><th>댓글</th><th>게시일</th></tr></thead><tbody>{table_rows}</tbody></table>
</body></html>"""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORT_DIR / "performance_report.html"
    out.write_text(html, encoding="utf-8")
    ok(f"성과 보고서 생성: {out}")
    if open_after:
        open_path(out)
    return out


# --------------------------------------------------------------------------- #
# Windows 작업 스케줄러
# --------------------------------------------------------------------------- #
def install_scheduled_task(interval_min: int = 10, dry_run_only: bool = True) -> None:
    """promo_center.bat --run-due 를 매 N분 실행하도록 Windows 작업 스케줄러에 등록합니다."""
    if not sys.platform.startswith("win"):
        warn("Windows 작업 스케줄러 등록은 Windows에서만 가능합니다.")
        return
    bat = PROMO / "promo_center.bat"
    if not bat.exists():
        fail(f"{bat} 을 찾을 수 없습니다.")
        return
    # --no-pause: BAT 가 마지막 "아무 키나 누르세요" 를 건너뛰어 자동 실행이 멈추지 않습니다.
    task_args = "--run-due --dry-run --no-pause" if dry_run_only else "--run-due --no-pause"
    tr = f'"{bat}" {task_args}'
    r = subprocess.run(["schtasks", "/Create", "/TN", SCHED_TASK_NAME, "/TR", tr,
                        "/SC", "MINUTE", "/MO", str(interval_min), "/F"],
                       capture_output=True, text=True, errors="replace")
    if r.returncode == 0:
        ok(f"작업 스케줄러 등록 완료: {SCHED_TASK_NAME} (매 {interval_min}분, {task_args})")
        log("도래한 예약을 자동으로 확인하지만 기본이 dry-run이라 실제 게시는 직접 확인 후 진행됩니다.")
    else:
        fail("작업 스케줄러 등록 실패: " + (r.stderr.strip() or r.stdout.strip()))


def remove_scheduled_task() -> None:
    r = subprocess.run(["schtasks", "/Delete", "/TN", SCHED_TASK_NAME, "/F"],
                       capture_output=True, text=True, errors="replace")
    if r.returncode == 0:
        ok(f"작업 스케줄러 제거 완료: {SCHED_TASK_NAME}")
    else:
        fail("작업 스케줄러 제거 실패: " + (r.stderr.strip() or r.stdout.strip()))


# --------------------------------------------------------------------------- #
# 쇼츠 생성기 선택지 (make_shorts 와의 순환 import 방지를 위해 런타임 import)
# --------------------------------------------------------------------------- #
# Windows 내장 TTS(SAPI) 목소리 후보 — (목소리 이름, 안내). --voice 값으로 그대로 전달됩니다.
# 아래 목록은 설치된 Windows 음성을 직접 나열하지 못할 때(비 Windows·PowerShell 없음) 쓰는 기본 후보입니다.
SHORTS_VOICES: list[tuple[str, str]] = [
    ("Microsoft Jenny Desktop", "여성 · 미국"),
    ("Microsoft Aria Desktop", "여성 · 미국"),
    ("Microsoft Zira Desktop", "여성 · 미국"),
    ("Microsoft Sonia Desktop", "여성 · 영국"),
    ("Microsoft Hazel Desktop", "여성 · 영국"),
    ("Microsoft Guy Desktop", "남성 · 미국"),
    ("Microsoft David Desktop", "남성 · 미국"),
    ("Microsoft Ryan Desktop", "남성 · 영국"),
    ("Microsoft Brian Desktop", "남성 · 영국"),
    ("Microsoft George Desktop", "남성 · 영국"),
]

_WINDOWS_VOICES: list[tuple[str, str, str]] | None = None


def list_windows_voices() -> list[tuple[str, str, str]]:
    """Windows에 설치된 내장 TTS(SAPI) 음성을 (이름, 로캘, 성별) 목록으로 돌려줍니다.

    Windows 가 아니거나 PowerShell·음성이 없으면 빈 목록을 돌려줍니다. 결과는 프로세스에 묶어 둡니다.
    """
    global _WINDOWS_VOICES
    if _WINDOWS_VOICES is not None:
        return _WINDOWS_VOICES
    voices: list[tuple[str, str, str]] = []
    powershell = None
    if sys.platform == "win32":
        powershell = shutil.which("powershell") or shutil.which("pwsh")
    if powershell:
        script = (
            "Add-Type -AssemblyName System.Speech\n"
            "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
            "try { $synth.GetInstalledVoices() | Where-Object { $_.Enabled } | ForEach-Object { "
            "$_.VoiceInfo.Name + '|' + $_.VoiceInfo.Culture.Name + '|' + $_.VoiceInfo.Gender } } "
            "finally { $synth.Dispose() }"
        )
        encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
        try:
            result = subprocess.run(
                [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                capture_output=True, text=True, timeout=30,
            )
        except Exception:
            result = None
        if result is not None and result.returncode == 0:
            for line in result.stdout.splitlines():
                name, sep1, rest = line.strip().partition("|")
                culture, sep2, gender = rest.partition("|")
                if sep1 and sep2 and name:
                    voices.append((name, culture, gender.strip()))
    _WINDOWS_VOICES = voices
    return voices


def windows_tts_available() -> bool:
    """쇼츠 낭독에 쓸 Windows 내장 TTS(SAPI)를 쓸 수 있는지 여부."""
    return sys.platform == "win32" and bool(list_windows_voices())


# --------------------------------------------------------------------------- #
# 로컬 TTS(Piper) 함수들
# --------------------------------------------------------------------------- #

def normalize_tts_engine(value=None) -> str:
    """엔진 이름을 auto/piper/windows 로 정규화합니다 (잘못된 값은 auto)."""
    name = str(value or "").strip().lower()
    if name in ("piper", "auto"):
        return name
    if name in ("windows", "sapi", "win"):
        return "windows"
    return DEFAULT_TTS_ENGINE


def tts_engine_of(cfg: dict) -> str:
    """config의 promo.tts_engine — 없으면 자동(auto)."""
    return normalize_tts_engine(cfg.get("promo", {}).get("tts_engine"))


def piper_available() -> bool:
    """piper-tts 패키지가 설치되어 있는지."""
    try:
        return importlib.util.find_spec("piper") is not None
    except Exception:
        return False


def list_piper_voices() -> list[str]:
    """assets/tts 에 내려받은 Piper 음성(.onnx) 이름 목록 — 없으면 빈 목록."""
    global _PIPER_VOICES
    if _PIPER_VOICES is None:
        try:
            _PIPER_VOICES = sorted(p.stem for p in PIPER_VOICE_DIR.glob("*.onnx"))
        except OSError:
            _PIPER_VOICES = []
    return _PIPER_VOICES


def piper_voice_path(name) -> "Path | None":
    """음성 이름에 해당하는 .onnx 파일 경로 (없으면 None)."""
    name = str(name or "").strip()
    if not name:
        return None
    path = PIPER_VOICE_DIR / f"{name}.onnx"
    return path if path.is_file() else None


def piper_ready() -> bool:
    """로컬 Piper 로 낭독할 수 있는지 (패키지 + 내려받은 음성)."""
    return piper_available() and bool(list_piper_voices())


def piper_default_voice(male: bool = False) -> str:
    """남성/여성용 Piper 기본 목소리 — 내려받은 목록에서 후보 순서대로 고릅니다."""
    voices = list_piper_voices()
    if not voices:
        return ""
    for prefix in PIPER_MALE_DEFAULTS if male else PIPER_FEMALE_DEFAULTS:
        for voice in voices:
            if voice.startswith(prefix):
                return voice
    # 기본 후보가 없으면 성별 분류 결과(이름 힌트 · F0 측정 캐시)에서 남/녀를 먼저 고릅니다.
    want = GENDER_MALE if male else GENDER_FEMALE
    for voice in voices:
        if piper_voice_gender(voice) == want:
            return voice
    tag = "male" if male else "female"
    for voice in voices:
        if tag in voice.lower():
            return voice
    return voices[-1] if male else voices[0]


def piper_voice_label(name: str) -> str:
    """Piper 음성 이름 → '영국 영어 · 여성 · low (16MB)' 같은 안내."""
    name = str(name or "").strip()
    size = ""
    path = piper_voice_path(name)
    if path is not None:
        try:
            size = f" · {path.stat().st_size / (1024 * 1024):.0f}MB"
        except OSError:
            pass
    m = re.match(r"^[a-z]{2}_([A-Z]{2})-(.+?)-([^-]+)$", name)
    if not m:
        return size.lstrip(" ·")
    region, short_name, quality = m.group(1), m.group(2), m.group(3)
    where = PIPER_LOCALE_LABELS.get(region, region)
    # 성별(이름 힌트 → F0 측정 캐시)이 판정되면 이름 대신 성별을, 아니면 데이터셋 이름을 씁니다.
    who = piper_voice_gender(name) or short_name
    return f"{where} · {who} · {quality}{size}"


# --------------------------------------------------------------------------- #
# Piper 음성 성별 분류 — 샘플을 합성해 기본 주파수(F0)를 재고, 이름·기본 설정 힌트와 함께 씁니다.
#   여성 대개 165Hz 이상 · 남성 대개 85~165Hz. 경계에 걸치는 음성(kathleen·kristin·ryan 등)은
#   이름·데이터셋·PIPER_*_DEFAULTS 힌트로 먼저 판정하고, 나머지는 F0 로 판정해 캐시에 저장합니다.
# --------------------------------------------------------------------------- #
GENDER_FEMALE = "여성"
GENDER_MALE = "남성"
GENDER_F0_FEMALE = 165.0
GENDER_PROBE_TEXT = "This is a voice test. The weather today is sunny and warm in the morning."
PIPER_GENDER_FILE = PIPER_VOICE_DIR / "voice_gender.json"
_PIPER_GENDERS: dict[str, dict] | None = None


def _load_gender_cache() -> dict[str, dict]:
    """assets/tts/voice_gender.json — 측정 결과(음성 → {f0, gender})를 저장해 둡니다."""
    global _PIPER_GENDERS
    if _PIPER_GENDERS is None:
        try:
            data = json.loads(PIPER_GENDER_FILE.read_text(encoding="utf-8"))
            _PIPER_GENDERS = {str(k): dict(v) for k, v in data.items()} if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _PIPER_GENDERS = {}
    return _PIPER_GENDERS


def save_gender_cache() -> None:
    """현재 성별 캐시를 파일로 저장합니다."""
    try:
        PIPER_GENDER_FILE.parent.mkdir(parents=True, exist_ok=True)
        PIPER_GENDER_FILE.write_text(
            json.dumps(_load_gender_cache(), ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as exc:
        warn(f"성별 캐시 저장 실패: {exc}")


def piper_gender_hint(name: str) -> str:
    """이름·기본 설정 목록에서 얻는 성별 힌트 (모르면 빈 문자열)."""
    low = str(name or "").strip().lower()
    if not low:
        return ""
    if "female" in low:      # 'male' 은 female 에도 포함되므로 먼저 본다
        return GENDER_FEMALE
    if "male" in low:
        return GENDER_MALE
    for prefix in PIPER_FEMALE_DEFAULTS:
        if low.startswith(prefix.lower()):
            return GENDER_FEMALE
    for prefix in PIPER_MALE_DEFAULTS:
        if low.startswith(prefix.lower()):
            return GENDER_MALE
    return ""


def piper_voice_gender(name: str) -> str:
    """Piper 음성의 성별 — '여성' / '남성' / 판정 못하면 빈 문자열.

    이름 힌트 → 측정 캐시(F0) 순으로 판정합니다. (측정 없이도 힌트 음성은 즉시 구분됩니다.)
    """
    text = str(name or "").strip()
    if not text:
        return ""
    return piper_gender_hint(text) or str(_load_gender_cache().get(text, {}).get("gender") or "")


def measure_piper_gender(voice: str) -> dict:
    """음성으로 샘플 문장을 합성해 F0 를 재고 성별을 판정합니다 (실패하면 빈 dict)."""
    try:
        import wave as _wave
        import numpy as np
        from make_shorts import tts_speak   # 런타임 import (make_shorts → publish 순환 방지)
    except Exception as exc:
        warn(f"성별 측정 준비 실패: {exc}")
        return {}
    tmp = PIPER_VOICE_DIR / "_gender_sample.wav"
    try:
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tts_speak(GENDER_PROBE_TEXT, voice, tmp, "auto")
        with _wave.open(str(tmp)) as w:
            sr, channels = w.getframerate(), w.getnchannels()
            audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)
        if channels > 1:
            audio = audio.reshape(-1, channels).mean(axis=1)
        peak = float(np.max(np.abs(audio))) or 1.0
        audio = audio / peak
        win, hop = int(sr * 0.046), int(sr * 0.02)
        lo, hi = int(sr / 400), int(sr / 70)          # 70~400Hz 범위에서 피크 찾기
        vals: list[float] = []
        for start in range(0, max(1, len(audio) - win), hop):
            frame = audio[start:start + win]
            if frame.size < 64 or float(np.sqrt(np.mean(frame ** 2))) < 0.01:
                continue                              # 너무 짧거나 무음인 프레임 제외
            fr = frame - float(frame.mean())
            n = 1 << (len(fr) - 1).bit_length()
            ac = np.fft.irfft(np.fft.rfft(fr, n) * np.conj(np.fft.rfft(fr, n)), n)[:len(fr)]
            if ac[0] <= 0:
                continue
            seg = ac[lo:hi]
            if seg.size == 0:
                continue
            k = int(np.argmax(seg)) + lo
            if ac[k] / ac[0] < 0.35:                  # 상관성이 약한 프레임은 버림
                continue
            vals.append(float(sr / k))
    except Exception as exc:
        warn(f"성별 측정 실패({voice}): {exc}")
        return {}
    finally:
        tmp.unlink(missing_ok=True)
    if not vals:
        warn(f"성별 측정 실패({voice}): 유효한 음성 구간을 찾지 못했습니다.")
        return {}
    vals.sort()
    mid = vals[len(vals) // 4: 3 * len(vals) // 4] or vals
    f0 = float(statistics.median(mid))
    gender = piper_gender_hint(voice) or (
        GENDER_FEMALE if f0 >= GENDER_F0_FEMALE else GENDER_MALE)
    return {"f0": round(f0, 1), "gender": gender}


def piper_model_card_gender(voice: str) -> str:
    """Piper 공식 MODEL_CARD(HuggingFace)에서 성별을 확인합니다.

    이름 힌트가 없는 음성은 F0(경계에 걸치는 음성은 오분류) 대신 공식 설명을 우선합니다.
    네트워크 실패·다중 화자(男女 병기) 문구면 빈 문자열을 돌려줘 F0 측정으로 넘어갑니다.
    """
    name = str(voice or "").strip()
    if "_" not in name or "-" not in name:
        return ""
    cfg_path = PIPER_VOICE_DIR / f"{name}.onnx.json"
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        dataset = str(cfg.get("dataset") or "")
        quality = str((cfg.get("audio") or {}).get("quality") or "")
    except (OSError, ValueError):
        return ""
    if not dataset or not quality:
        return ""
    top, lang = name.split("_", 1)[0], name.split("-")[0]
    url = (f"https://huggingface.co/rhasspy/piper-voices/raw/main/"
           f"{top}/{lang}/{dataset}/{quality}/MODEL_CARD")
    try:
        import urllib.request
        with urllib.request.urlopen(url, timeout=10) as resp:
            text = resp.read(4000).decode("utf-8", errors="replace")
    except Exception:
        return ""
    low = text.lower()
    female = low.count("female")
    male = low.count("male") - female       # 'male' 은 'female' 에도 포함됩니다
    if female and not male:
        return GENDER_FEMALE
    if male and not female:
        return GENDER_MALE
    return ""                               # 병기/기재 없음 → F0 측정으로


def refresh_gender_cache(voices: list[str] | None = None, force: bool = False) -> dict:
    """내려받은 음성의 성별을 측정해 캐시에 저장합니다 (이미 판정된 건 건너뜀)."""
    voices = list(voices if voices is not None else list_piper_voices())
    if not voices:
        warn("내려받은 Piper 음성이 없습니다.")
        return _load_gender_cache()
    cache = _load_gender_cache()
    todo = [v for v in voices
            if force or (not (cache.get(v) or {}).get("measured") and not piper_gender_hint(v))]
    if not todo:
        return cache
    log(f"성별 분류 시작 — {len(todo)}개 음성 (공식 MODEL_CARD 확인 → 없으면 F0 측정)…")
    for i, voice in enumerate(todo, 1):
        card = piper_model_card_gender(voice)
        info = {"gender": card, "source": "model-card"} if card else measure_piper_gender(voice)
        if not info:
            continue
        if not info.get("source"):
            info["source"] = "f0"
        info["measured"] = True
        cache[voice] = info
        f0 = f" · 평균 F0 {info['f0']}Hz" if info.get("f0") else ""
        log(f"  [{i}/{len(todo)}] {voice} → {info['gender']}{f0} ({info['source']})")
    save_gender_cache()
    ok(f"성별 캐시 저장: {PIPER_GENDER_FILE.name} ({len(cache)}개)")
    return cache


def gender_counts(voices: list[str]) -> tuple[int, int, int]:
    """(여성 수, 남성 수, 미판정 수) — 측정하지 않아도 이름 힌트는 즉시 반영됩니다."""
    female = sum(1 for v in voices if piper_voice_gender(v) == GENDER_FEMALE)
    male = sum(1 for v in voices if piper_voice_gender(v) == GENDER_MALE)
    return female, male, max(0, len(voices) - female - male)


def show_voice_gender_table() -> None:
    """내려받은 음성의 성별 표 — 필요하면 (재)측정합니다."""
    voices = list_piper_voices()
    if not voices:
        warn("내려받은 Piper 음성이 없습니다.")
        return
    refresh_gender_cache(voices)
    log(f"\n🎭 Piper 음성 성별 분류 (전체 {len(voices)}개)")
    for voice in voices:
        entry = _load_gender_cache().get(voice) or {}
        f0 = entry.get("f0")
        source = entry.get("source")
        extra = "".join(x for x in (f" · F0 {f0}Hz" if f0 else "",
                                     f" · {source}" if source else "") if x)
        log(f"  {piper_voice_gender(voice) or '미판정':<4} {voice:<40} "
            f"{piper_voice_label(voice)}{extra}")
    female, male, unknown = gender_counts(voices)
    log(f"\n  여성 {female} · 남성 {male} · 미판정 {unknown}")


def _looks_like_windows_voice(name: str) -> bool:
    """Windows 내장 SAPI 음성 이름처럼 보이는지 판별 (자동 엔진 선택용)."""
    name = str(name or "").strip()
    if name.startswith("Microsoft "):
        return True
    if re.match(r"^[a-z]{2}-[A-Z]{2}-", name):          # en-US-JennyNeural 같은 언어·성별 이름
        return True
    return any(name == voice for voice, _label in short_voice_choices())


def resolve_tts_engine(engine, voice: str = "") -> str:
    """실제로 쓸 TTS 엔진을 정합니다.

    auto 는 ① 음성 이름이 내려받은 Piper 음성이면 Piper, ② Windows 음성 이름이면 SAPI,
    ③ 목소리가 비어 있으면 내려받은 로컬 음성이 있으면 Piper 없으면 SAPI.
    """
    engine = normalize_tts_engine(engine)
    if engine != "auto":
        return engine
    if piper_voice_path(voice) and piper_available():
        return "piper"
    if voice and _looks_like_windows_voice(voice):
        return "windows"
    return "piper" if piper_ready() else "windows"


def tts_voice_choices(engine: str = "auto") -> list[tuple[str, str]]:
    """엔진별로 메뉴에 보여 줄 목소리 후보 — (이름, 안내)."""
    if engine == "windows":
        return short_voice_choices()
    piper = [(voice, piper_voice_label(voice)) for voice in list_piper_voices()]
    if piper:
        return piper
    # piper 를 골랐는데 음성이 없으면 빈 목록(안내 문구는 ask_voice 가 띄웁니다).
    return [] if engine == "piper" else short_voice_choices()


def short_voice_choices() -> list[tuple[str, str]]:
    """메뉴에 보여 줄 목소리 — Windows 에 설치된 내장 음성을 우선합니다.

    영어 음성을 먼저 보여 주고(낭독 문장이 영어), 설치 목록을 못 구하면 SHORTS_VOICES 를 씁니다.
    """
    installed = list_windows_voices()
    if not installed:
        return list(SHORTS_VOICES)
    english = [v for v in installed if v[1].lower().startswith("en")]
    others = [v for v in installed if not v[1].lower().startswith("en")]
    return [(name, f"{culture} · {'여성' if gender == 'Female' else '남성'}")
            for name, culture, gender in english + others]


def _pick_default_voice(gender: str, cultures: tuple[str, ...], fallback: str) -> str:
    """설치된 영어 Windows 음성에서 기본 목소리를 고릅니다. 없으면 폴백 이름을 씁니다."""
    english = [v for v in list_windows_voices() if v[2] == gender and v[1].lower().startswith("en")]
    for culture in cultures:
        for name, installed_culture, _gender in english:
            if installed_culture == culture:
                return name
    return english[0][0] if english else fallback


def default_voice() -> str:
    """첫 번째 기본 목소리 — Windows 에 설치된 영어 음성에서 자동으로 고릅니다(영국 여성 우선).

    모듈을 불러올 때가 아니라 필요할 때만 PowerShell 로 설치 목록을 읽습니다.
    (예전에는 import 시점에 매번 불러 `--list-remaining` 같은 명령도 1초쯤 느렸습니다.)
    설치 목록을 못 구하면 폴백 이름이 힌트로 쓰입니다.
    """
    return _pick_default_voice("Female", ("en-GB", "en-AU", "en-US"), "Microsoft Sonia Desktop")


def default_voice2() -> str:
    """두 번째 기본 목소리 — 미국 남성 우선(없으면 다른 로캘의 같은 성별)."""
    return _pick_default_voice("Male", ("en-US", "en-GB", "en-AU"), "Microsoft David Desktop")


def __getattr__(name: str) -> str:
    """옛 코드·외부 스크립트가 `publish.DEFAULT_VOICE` 이름을 그대로 써도 되게 합니다(지연 평가)."""
    if name == "DEFAULT_VOICE":
        return default_voice()
    if name == "DEFAULT_VOICE2":
        return default_voice2()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def voice_label(name: str, engine: str = "auto") -> str:
    """목소리 이름에 엔진·로캘·성별 안내를 붙여 돌려줍니다."""
    seen: list[str] = []
    for voice, label in tts_voice_choices(engine) + [(v, piper_voice_label(v)) for v in list_piper_voices()] \
            + short_voice_choices() + SHORTS_VOICES:
        if voice == name and voice not in seen:
            return f"{name} ({label})"
        seen.append(voice)
    return name


def make_short_choices() -> tuple[list[str], list[str]]:
    """배경 테마·카드 스타일 이름 목록 — 번호 선택을 위해 make_shorts 의 순서를 그대로 씁니다."""
    try:
        from make_shorts import THEMES, STYLE_NAMES  # type: ignore[import-not-found]
        return list(THEMES), list(STYLE_NAMES)
    except Exception:
        return (["blue", "purple", "green", "orange", "pink", "navy", "midnight", "sunset",
                 "mint", "wine", "teal", "sky", "forest", "lavender", "gold", "coral",
                 "steel", "plum", "ocean", "coffee", "neon", "graphite"],
                ["classic", "modern", "minimal"])


def make_theme_choices() -> list[tuple[str, str]]:
    """배경 테마 (이름, 설명) 목록 — 메뉴 번호는 이 순서 (make_shorts --list-bg 와 동일)."""
    try:
        from make_shorts import theme_choices  # type: ignore[import-not-found]
        return theme_choices()
    except Exception:
        return [(name, name) for name in make_short_choices()[0]]


def make_pattern_choices() -> list[tuple[str, str]]:
    """배경 패턴 (이름, 설명) 목록 — 메뉴 번호는 이 순서 (make_shorts --list-bg 와 동일)."""
    try:
        from make_shorts import pattern_choices  # type: ignore[import-not-found]
        return pattern_choices()
    except Exception:
        return [("auto", "자동 — 카드 스타일 기본값"), ("none", "무늬 없음"), ("circles", "은은한 원"),
                ("rings", "동심원 링"), ("dots", "점 패턴"), ("grid", "격자"), ("mesh", "점 격자"),
                ("diagonal", "사선 줄무늬"), ("stripes", "세로 줄무늬"), ("waves", "물결"),
                ("bokeh", "빛 번짐(보케)"), ("glow", "방사 광원"), ("triangles", "삼각형"),
                ("stars", "별빛"), ("confetti", "색종이")]


STYLE_HINTS = {
    "classic": "기본 카드 레이아웃",
    "modern": "글래스 카드 + 좌측 액센트 바",
    "minimal": "깔끔한 미니멀 (상단 제목 텍스트)",
}
PRIVACY_CHOICES: list[tuple[str, str]] = [
    ("public", "전체 공개 — 검색·추천 노출"),
    ("unlisted", "링크 공개 — 검색에는 안 나옴 (권장)"),
    ("private", "비공개 — 나만 보기"),
]


# --------------------------------------------------------------------------- #
# TTS 엔진·목소리 설정 메뉴 (메뉴 25 / 메뉴 31 공용)
# --------------------------------------------------------------------------- #
TTS_TEST_TEXT = "Come across means to meet unexpectedly. Please expedite the report."


def show_piper_voice_catalog() -> bool:
    """내려받을 수 있는 영어 Piper 음성 목록을 보여 줍니다 (네트워크 필요)."""
    try:
        # 목록에 섞인 비ASCII 음성 이름이 cp949 콘솔에서 UnicodeEncodeError 로 깨지지 않게 UTF-8 로 읽습니다.
        r = subprocess.run([sys.executable, "-m", "piper.download_voices"],
                           capture_output=True, text=True, timeout=120,
                           encoding="utf-8", errors="replace",
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except (OSError, subprocess.SubprocessError) as exc:
        fail(f"음성 목록 조회 실패: {exc}")
        return False
    names = [line.strip() for line in (r.stdout or "").splitlines() if line.strip().startswith("en_")]
    if not names:
        warn("영어 음성 목록을 받아오지 못했습니다 — 인터넷 연결을 확인하세요.")
        return False
    log(f"\n사용 가능한 영어 Piper 음성 {len(names)}개 (영어 외 다른 언어는 목록에서 제외)")
    for i, name in enumerate(names, 1):
        log(f"  {i}. {name} — {piper_voice_label(name)}")
    return True


def run_piper_download(name: str) -> bool:
    """Piper 음성 하나를 assets/tts 로 내려받습니다."""
    try:
        PIPER_VOICE_DIR.mkdir(parents=True, exist_ok=True)
        r = subprocess.run([sys.executable, "-m", "piper.download_voices", name,
                            "--download-dir", str(PIPER_VOICE_DIR)],
                           capture_output=True, text=True, timeout=600,
                           encoding="utf-8", errors="replace",
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except (OSError, subprocess.SubprocessError) as exc:
        fail(f"Piper 음성 내려받기 실패: {exc}")
        return False
    global _PIPER_VOICES
    _PIPER_VOICES = None   # 내려받은 직후 목록 새로고침
    if r.returncode != 0 or piper_voice_path(name) is None:
        lines = [ln.strip() for ln in
                 ((r.stderr or "") + "\n" + (r.stdout or "")).splitlines() if ln.strip()]
        detail = lines[-1] if lines else ""
        fail(f"Piper 음성 내려받기 실패: {name}{(' — ' + detail) if detail else ''}")
        return False
    ok(f"내려받았습니다: {name} ({piper_voice_label(name)}) → {PIPER_VOICE_DIR}")
    return True


def run_voice_preview(voice: str, text: str = "") -> bool:
    """음성 하나로 짧은 영어 문장을 합성해 곧바로 재생합니다 (미리 듣기).

    내려받은 Piper 음성이면 Piper 로, Windows 내장 음성이면 SAPI 로 합성합니다.
    """
    voice = str(voice or "").strip()
    if not voice:
        return False
    text = (text or TTS_TEST_TEXT).strip() or TTS_TEST_TEXT
    engine = "piper" if piper_voice_path(voice) else "windows"
    try:
        from make_shorts import tts_speak  # 런타임 import (make_shorts → publish 순환 import 방지)
    except Exception as exc:
        fail(f"쇼츠 생성기를 불러오지 못했습니다: {exc}")
        return False
    out = PIPER_VOICE_DIR / "tts_preview.wav"
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        tts_speak(text, voice, out, engine)
    except Exception as exc:
        fail(f"미리 듣기 실패({voice} · {engine}): {exc}")
        return False
    ok(f"🎧 미리 듣기: {voice_label(voice, engine)}")
    try:
        import winsound
        winsound.PlaySound(str(out), winsound.SND_FILENAME)
    except Exception:
        open_path(out)   # 재생이 안 되면 기본 앱으로 엽니다
    return True


def preview_voice_menu() -> None:
    """내려받은 Piper 음성을 골라 샘플 문장으로 바로 들어봅니다 (메뉴 31 · 내려받기 공용)."""
    voices = list_piper_voices()
    if not voices:
        warn("내려받은 Piper 음성이 없습니다 — 먼저 음성을 내려받아 주세요.")
        return
    log("\n🎧 미리 듣기 — 내려받은 음성을 골라 샘플을 들어봅니다 (돌아가려면 Enter)")
    log("  필터: f(여성만) · m(남성만) · all(전체) — 성별은 1회 측정 후 저장됩니다")
    text = ask_menu("샘플 문장 (영어, Enter: 기본 예문)", TTS_TEST_TEXT) or TTS_TEST_TEXT
    shown = list(voices)

    def show_list() -> None:
        log(f"\n  대상 {len(shown)}개 / 전체 {len(voices)}개")
        for i, voice in enumerate(shown, 1):
            log(f"  {i:2d}. {voice} — {piper_voice_label(voice)}")

    show_list()
    while True:
        raw = ask_menu("\n미리 듣기 — 번호/음성 이름 (필터 f·m·all)", "").strip()
        if not raw:
            return
        low = raw.lower()
        if low in ("f", "female", "여", "여성", "m", "male", "남", "남성"):
            want = GENDER_FEMALE if low in ("f", "female", "여", "여성") else GENDER_MALE
            refresh_gender_cache()   # 아직 측정하지 않은 음성이 있으면 지금 한 번에 측정합니다
            filtered = [v for v in voices if piper_voice_gender(v) == want]
            if not filtered:
                warn(f"{want} 음성이 없습니다.")
            else:
                shown = filtered
            show_list()
            continue
        if low in ("all", "전체", "a", "*"):
            shown = list(voices)
            show_list()
            continue
        voice: str | None = None
        if raw.isdigit():
            idx = int(raw)
            voice = shown[idx - 1] if 1 <= idx <= len(shown) else None
        else:
            low = raw.lower()
            hits = [v for v in shown if v.lower() == low] or \
                   [v for v in shown if v.lower().startswith(low)] or \
                   [v for v in shown if low in v.lower()]
            if len(hits) > 1:
                warn("여러 음성이 맞습니다: " + ", ".join(hits[:5]) + (" …" if len(hits) > 5 else ""))
                continue
            voice = hits[0] if hits else None
        if voice is None:
            warn("내려받은 음성 중에서 찾지 못했습니다 — 목록의 번호나 이름을 확인해 주세요.")
            continue
        run_voice_preview(voice, text)


def download_piper_voice_menu() -> bool:
    """Piper 음성을 하나 내려받습니다. 성공하면 True."""
    if not piper_available():
        warn("piper-tts 가 설치되어 있지 않습니다 — pip install piper-tts 를 먼저 실행하세요.")
        return False
    log("\nPiper 음성 내려받기 — promo/assets/tts 에 저장됩니다 (한 음성당 약 20~65MB, 네트워크 필요)")
    log("  예: en_US-amy-medium · en_US-ryan-medium · en_GB-southern_english_female-low")
    while True:
        name = ask_menu("음성 이름 (list: 영어 목록, preview: 미리 듣기, Enter: 건너뛰기)", "").strip()
        if not name:
            return False
        if name.lower() in ("list", "목록", "l"):
            show_piper_voice_catalog()
            continue
        if name.lower() in ("preview", "미리듣기", "미리 듣기"):
            preview_voice_menu()
            continue
        if run_piper_download(name):
            if ask_yes_no("방금 내려받은 음성으로 미리 들어볼까요?", True):
                run_voice_preview(name)
            return True
        if not ask_yes_no("다른 이름으로 다시 내려받을까요?", False):
            return False


def run_tts_test(engine: str, voice: str) -> None:
    """선택한 목소리로 짧은 영어 문장을 합성해 저장하고 재생합니다."""
    engine = resolve_tts_engine(engine, voice)
    if not voice:
        warn("선택된 목소리가 없어 테스트할 수 없습니다.")
        return
    try:
        from make_shorts import tts_speak  # 런타임 import (make_shorts → publish 순환 import 방지)
    except Exception as exc:
        fail(f"쇼츠 생성기를 불러오지 못했습니다: {exc}")
        return
    out = PIPER_VOICE_DIR / "tts_test.wav"
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        tts_speak(TTS_TEST_TEXT, voice, out, engine)
    except Exception as exc:
        fail(f"TTS 테스트 실패({voice} · {engine}): {exc}")
        return
    ok(f"테스트 음성 저장: {out}")
    try:
        import winsound
        winsound.PlaySound(str(out), winsound.SND_FILENAME)
    except Exception:
        open_path(out)   # 재생이 안 되면 기본 앱으로 엽니다


def tts_settings_flow(cfg: dict, *, full: bool = False) -> dict:
    """TTS 엔진·낭독 사용 여부·목소리를 입력받아 cfg 에 담습니다.

    full=True 면 메뉴 31 처럼 음성 내려받기와 테스트 재생까지 묻습니다(메뉴 25 에서는 생략).
    """
    promo = cfg.setdefault("promo", {})
    engine = ask_tts_engine(str(promo.get("tts_engine", DEFAULT_TTS_ENGINE) or DEFAULT_TTS_ENGINE))
    promo["tts_engine"] = engine
    promo["default_tts"] = ask_yes_no("쇼츠 영어 낭독(TTS) 사용", bool(promo.get("default_tts", True)))
    if full and engine in ("auto", "piper"):
        if not list_piper_voices() and ask_yes_no("Piper 음성을 내려받을까요?", piper_available()):
            download_piper_voice_menu()
        elif list_piper_voices() and ask_yes_no("Piper 음성을 더 내려받을까요?", False):
            download_piper_voice_menu()
    # 엔진에 맞지 않는 예전 목소리 이름이 있으면 그 엔진의 기본값을 제안합니다.
    promo["default_voice"] = ask_voice(
        "첫 번째 TTS 목소리",
        _voice_for_engine(engine, str(promo.get("default_voice", "") or "")), engine=engine)
    promo["default_voice2"] = ask_voice(
        "두 번째 TTS 목소리 (미국식·영국식 쌍으로 자동 보정)",
        _voice_for_engine(engine, str(promo.get("default_voice2", "") or ""), male=True),
        allow_none=True, engine=engine)
    if promo.get("default_voice2") and promo["default_voice2"] == promo.get("default_voice"):
        promo["default_voice2"] = ""
        warn("두 목소리가 같아 두 번째 목소리를 비웠습니다(한 목소리로 낭독).")
    if full and promo.get("default_tts"):
        if ask_yes_no("선택한 목소리로 테스트 음성을 들어볼까요?", True):
            run_tts_test(engine, str(promo.get("default_voice", "") or ""))
        have = list_piper_voices()
        if have and ask_yes_no(f"내려받은 다른 음성으로 미리 듣기({len(have)}개)?", False):
            preview_voice_menu()
    return cfg


def tts_voice_menu(cfg: dict) -> dict:
    """메뉴 31 — 로컬 TTS(Piper) 엔진과 낭독 목소리를 설정합니다."""
    log("\n" + "=" * 62)
    log("🔊 TTS 엔진·목소리 설정")
    log("=" * 62)
    promo = cfg.get("promo", {})
    current_engine = tts_engine_of(cfg)
    effective = resolve_tts_engine(current_engine, str(promo.get("default_voice", "") or ""))
    log(f"  현재 엔진: {current_engine} → 실제 낭독: {effective} "
        f"({'로컬 오프라인' if effective == 'piper' else 'Windows 내장'})")
    log(f"  낭독(TTS): {'켜짐' if promo.get('default_tts', True) else '꺼짐'} · "
        f"목소리 {voice_label(str(promo.get('default_voice', '') or ''), current_engine)}"
        f"{(' + ' + voice_label(str(promo.get('default_voice2', '') or ''), current_engine)) if promo.get('default_voice2') else ''}")
    log(f"  설치 상태: piper-tts {'설치됨' if piper_available() else '미설치'} · "
        f"내려받은 로컬 음성 {len(list_piper_voices())}개 · Windows 내장 음성 {len(list_windows_voices())}개")
    us_count, gb_count = accent_voice_counts(current_engine)
    log(f"  영상별 목소리 교체: 미국식 {us_count}개 · 영국식 {gb_count}개 "
        f"→ 조합 {us_count * gb_count}가지 (각각 {MIN_ACCENT_VOICES}개 이상 권장)")
    if list_piper_voices():
        female, male, unknown = gender_counts(list_piper_voices())
        log(f"  성별 분류: 여성 {female} · 남성 {male}"
            + (f" · 미판정 {unknown}" if unknown else "")
            + " (--voice-gender 로 전체 측정·표시)")
    tts_settings_flow(cfg, full=True)
    save_config(cfg)
    ok(f"TTS 설정을 저장했습니다: {CONFIG_FILE}")
    # 내려받기·목소리 변경 뒤 상태를 다시 점검 — 부족하면 다음 제작 전에 알립니다.
    log("\n🔎 영상별 목소리 교체 점검")
    check_accent_voice_supply(tts_engine_of(cfg))
    return cfg


def validate_content_data() -> tuple[list[str], list[str]]:
    """콘텐츠 데이터 무결성 점검 — 각 종류가 게시에 필요한 필드를 갖췄는지 확인합니다.

    잘못된 행(보기 부족·정답 누락 등)은 생성기에서 조용히 건너뛰므로, 여기서 미리
    개수를 보여 주면 '왜 안 만들어지나' 를 찾기 쉽습니다. (오류 목록, 안내 목록) 을 돌려줍니다.
    """
    problems: list[str] = []
    notes: list[str] = []
    for key, spec in KIND_SPECS.items():
        rows = load_kind_rows(key)
        if not rows:
            problems.append(f"{spec['label']}({key}) 데이터를 읽지 못했습니다 — data/ 폴더의 소스를 확인하세요.")
            continue
        missing = [r for r in rows if not str(r.get("term", "")).strip() or not str(r.get("meaning", "")).strip()]
        if missing:
            problems.append(f"{spec['label']}: {len(missing)}행이 표제어·정답이 비어 있습니다.")
        # 보기(선택지)가 있는 행만 4지선다 규칙을 검사합니다 — 받아쓰기·비즈니스 이메일처럼
        # 의도적으로 '보기 없는 쓰기형' 은 정답 문장만 있으면 정상입니다.
        choice_rows = [r for r in rows if r.get("opts")]
        bad_opts = [r for r in choice_rows
                    if len(r.get("opts") or []) < 2 or str(r.get("a", "")) not in (r.get("opts") or [])]
        if bad_opts:
            problems.append(f"{spec['label']}: {len(bad_opts)}문항이 보기 부족 또는 정답이 보기 밖입니다.")
        used = len(load_posted()["words"].get(key, []))
        if used >= len(rows):
            notes.append(f"{spec['label']}: 남은 항목 0개 — 중복 방지 기록 초기화가 필요합니다.")
    return problems, notes


def show_config_status(cfg: dict) -> None:
    log("\n🔐 설정·환경 상태")
    log(f"  설정 파일: {'config.json' if config_is_real() else 'config.example.json (예제)'}")
    promo_cfg = cfg.get("promo", {})
    engine = tts_engine_of(cfg)
    voice1 = str(promo_cfg.get("default_voice", "") or "")
    voice2 = str(promo_cfg.get("default_voice2", "") or "")
    log(f"  🔊 낭독 TTS: 엔진 {engine} → 실제 {resolve_tts_engine(engine, voice1)} · "
        f"{voice_label(voice1, engine)}{(' + ' + voice_label(voice2, engine)) if voice2 else ' (한 목소리)'}"
        f" · {'사용' if promo_cfg.get('default_tts', True) else '사용 안 함'}")
    errors, warnings = config_issues(cfg)
    for name, installed, purpose in dependency_status():
        log(f"  {'✅' if installed else '⬜'} {name}: {'준비됨' if installed else '미설치'} · {purpose}")
    # 콘텐츠 데이터 점검 — 종류별로 데이터가 읽히는지, 얼마나 남았는지 함께 확인합니다.
    rows = content_inventory()
    total_items = sum(r["total"] for r in rows)
    total_left = sum(r["remaining"] for r in rows)
    log(f"  📦 콘텐츠 데이터: {len(rows)}종 · 전체 {total_items}개 · 남음 {total_left}개")
    data_problems, data_notes = validate_content_data()
    empty = [r["label"] for r in rows if r["total"] == 0]
    if empty:
        warnings.append("데이터가 비어 있는 종류: " + ", ".join(empty)
                        + " — data/ 폴더의 소스 파일을 확인하세요.")
    exhausted = [f"{r['label']}({r['used']}/{r['total']})" for r in rows
                 if r["total"] and r["remaining"] == 0]
    if exhausted:
        warnings.append("모두 사용한 종류: " + ", ".join(exhausted)
                        + " — 중복 방지 기록 초기화(메뉴 16)로 다시 쓸 수 있습니다.")
    warnings.extend(data_problems)
    warnings.extend(data_notes)
    for message in errors:
        fail(message)
    for message in warnings:
        warn(message)
    log("  민감한 토큰·비밀번호는 화면에 출력하지 않습니다.")


def configure_menu(cfg: dict) -> dict:
    """대화형으로 자주 쓰는 설정만 수정하고 저장합니다."""
    log("\n⚙️ 기본 설정 편집")
    log("Enter를 누르면 현재 값을 유지합니다. 비밀번호는 입력 중 표시하지 않습니다.")
    cfg["site_url"] = ask_menu("사이트 URL", str(cfg.get("site_url", "https://toeic.monster/")))
    cfg["default_title"] = ask_menu("기본 제목", str(cfg.get("default_title", "TOEIC 필수 어휘 | toeic.monster")))
    cfg["default_description"] = ask_menu("기본 설명", str(cfg.get("default_description", "")))
    promo = cfg.setdefault("promo", {})
    promo["default_unit"] = ask_int("기본 UNIT(1~30)", int(promo.get("default_unit", 1) or 1), 1, 30)
    promo["default_focus_words"] = ask_int("기본 영상 항목 수(1~10, 집중형 권장 1)",
                                           int(promo.get("default_focus_words", 1) or 1), 1, 10)
    themes, styles = make_short_choices()
    promo["default_theme"] = choose_theme(str(promo.get("default_theme", "blue")))
    if promo["default_theme"] not in themes:
        promo["default_theme"] = "blue"
    promo["default_pattern"] = choose_pattern(str(promo.get("default_pattern", "auto")))
    if promo["default_pattern"] not in [name for name, _ in make_pattern_choices()]:
        promo["default_pattern"] = "auto"
    promo["default_style"] = choose_style(str(promo.get("default_style", "classic")))
    if promo["default_style"] not in styles:
        promo["default_style"] = "classic"
    # Enter 를 눌렀을 때 바로 실행할 기본 메뉴 번호
    current_menu = str(promo.get("default_menu", "") or "").strip() or "11"
    if current_menu not in MENU_TITLES:
        current_menu = "11"
    picked_menu = ask_menu(f"기본 메뉴 번호(Enter 기본값, 1~{len(MENU_ITEMS)})", current_menu).strip()
    if picked_menu and picked_menu not in MENU_TITLES:
        warn(f"{picked_menu} 는 없는 메뉴 번호입니다 — {current_menu}. {MENU_TITLES[current_menu]} 을 유지합니다.")
    promo["default_menu"] = picked_menu if picked_menu in MENU_TITLES else current_menu
    promo["menu_number_version"] = MENU_NUMBER_VERSION
    log(f"  ↳ Enter 기본 메뉴: {promo['default_menu']}. {MENU_TITLES[promo['default_menu']]}")
    # TTS 엔진·목소리 (메뉴 31 와 같은 흐름 — 내려받기·테스트는 메뉴 31 에서만, 설정 저장은 메뉴 25 과 공용)
    tts_settings_flow(cfg, full=False)
    promo["confirm_real_upload"] = ask_yes_no("실제 게시 전 확인 질문 사용", bool(promo.get("confirm_real_upload", True)))
    yt = cfg.setdefault("youtube", {})
    yt["enabled"] = ask_yes_no("YouTube 사용", bool(yt.get("enabled", True)))
    yt["privacy"] = choose_privacy(str(yt.get("privacy", "public")))
    ig = cfg.setdefault("instagram", {})
    ig["enabled"] = ask_yes_no("Instagram 사용", bool(ig.get("enabled", True)))
    ig["username"] = ask_menu("Instagram username", str(ig.get("username", "")))
    if ask_yes_no("Instagram 비밀번호를 변경할까요?", False):
        ig["password"] = getpass.getpass("Instagram password (입력 내용 숨김): ")
    tt = cfg.setdefault("tiktok", {})
    tt["enabled"] = ask_yes_no("TikTok 사용(선택 기능)", bool(tt.get("enabled", False)))
    if tt["enabled"] and ask_yes_no("TikTok ms_token을 변경할까요?", False):
        tt["ms_token"] = getpass.getpass("TikTok ms_token (입력 내용 숨김): ")
    save_config(cfg)
    ok(f"설정을 저장했습니다: {CONFIG_FILE}")
    return cfg


def open_path(path: Path) -> None:
    """Windows/macOS/Linux 기본 프로그램으로 파일 또는 폴더를 엽니다."""
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", str(path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
        ok(f"열었습니다: {path}")
    except OSError as exc:
        warn(f"자동으로 열지 못했습니다: {exc}")


# --------------------------------------------------------------------------- #
# 원클릭 메뉴 — 표시·선택 도우미 (메뉴 32개를 그룹/키워드/복수 선택으로 다룸)
# --------------------------------------------------------------------------- #
# (번호, 제목, 검색 별칭) — 목록 출력·키워드 검색·오입력 제안이 여기서 한 번에 나옵니다.
MENU_ITEMS: list[tuple[str, str, tuple[str, ...]]] = [
    # 🎬 쇼츠 만들기 (1~4)
    ("1",  "쇼츠 생성",                    ("단어", "유닛", "unit", "생성", "make", "shorts")),
    ("2",  "숙어 쇼츠 생성",                ("숙어", "idiom", "생성", "make")),
    ("3",  "빈도 어휘 쇼츠 생성",           ("빈도", "frequency", "어휘", "생성", "make")),
    ("4",  "동의어 치환 퀴즈 생성",         ("퀴즈", "paraphrase", "동의어", "생성", "quiz", "make")),
    # 🚀 만들고 바로 게시 (5~8)
    ("5",  "쇼츠 생성 후 게시",             ("생성+게시", "원스톱", "generate")),
    ("6",  "숙어 쇼츠 생성 후 게시",         ("숙어", "idiom", "생성+게시")),
    ("7",  "빈도 어휘 쇼츠 생성 후 게시",     ("빈도", "frequency", "생성+게시")),
    ("8",  "동의어 치환 퀴즈 생성 후 게시",   ("퀴즈", "paraphrase", "생성+게시")),
    # 🆕 새 포맷 만들기 (9~10)
    ("9",  "새 포맷 쇼츠 생성 (혼동 어휘·문법·듣기 등)", ("새포맷", "혼동", "문법", "듣기", "받아쓰기", "발음", "어원", "스프린트", "전략", "이메일", "함정", "생성", "make")),
    ("10", "새 포맷 쇼츠 생성 후 게시",     ("새포맷", "혼동", "문법", "듣기", "생성+게시")),
    # 📤 게시·이력·성과 (11~19)
    ("11", "기존 쇼츠 게시",               ("게시", "업로드", "upload", "publish", "youtube", "인스타")),
    ("12", "여러 영상 일괄 게시",           ("일괄", "배치", "batch")),
    ("13", "배포 전 검증",                 ("검증", "verify", "미리보기")),
    ("14", "수동 게시 도우미",              ("수동", "캡션", "manual", "폴백")),
    ("15", "중복 게시 방지 기록 보기",        ("중복", "기록", "posted", "목록")),
    ("16", "중복 게시 방지 기록 초기화",      ("중복", "초기화", "reset")),
    ("17", "게시 이력 CSV 보기",            ("이력", "history", "csv")),
    ("18", "게시 이력 HTML 리포트",          ("리포트", "report", "이력")),
    ("19", "게시 성과 수집·보고서",          ("성과", "조회수", "통계", "stats", "인사이트")),
    # 🗓 예약·자동 준비 (20~23)
    ("20", "예약 게시 등록",               ("예약", "schedule", "등록")),
    ("21", "예약 현황·점검",              ("예약", "취소", "schedule", "목록", "점검", "공개")),
    ("22", "예약 게시 실행(지금 확인)",      ("예약", "실행", "due", "run")),
    ("23", "콘텐츠 자동 준비",             ("자동", "auto", "예약", "준비", "auto-plan")),
    # ⚙️ 설정·점검·도구 (24~31)
    ("24", "계정·API 설정 상태 확인",        ("점검", "상태", "check", "설정확인")),
    ("25", "설정 편집",                    ("config", "설정", "edit")),
    ("26", "의존성·폴더 열기",              ("폴더", "열기", "open", "folder")),
    ("27", "Windows 작업 스케줄러 예약 실행 등록/해제", ("작업스케줄러", "task", "예약", "스케줄")),
    ("28", "YouTube 설정·로그인",           ("youtube", "구글", "oauth", "로그인", "설정")),
    ("29", "남은 콘텐츠 수량 보기",          ("잔여", "수량", "remaining", "남은")),
    ("30", "게시된 영상 YouTube 설명 갱신",   ("설명", "제목", "refresh", "youtube")),
    ("31", "TTS 엔진·목소리 설정 (내려받기·미리 듣기)", ("tts", "음성", "목소리", "piper", "미리듣기")),
    ("32", "쇼츠 제작·품질 검증·예약 마법사", ("주간", "일주일", "마법사", "weekly", "검토", "예약", "10편", "품질", "검증", "3문제")),
    ("33", "제작 품질 점검", ("품질", "점검", "audit", "검사", "제작", "준비", "상태")),
]
# 목록·검색·표시 순서를 항상 번호 순으로 맞춰 둡니다(번호를 고치면 여기까지 자동 정렬).
MENU_ITEMS.sort(key=lambda item: int(item[0]))
MENU_TITLES: dict[str, str] = {num: title for num, title, _alias in MENU_ITEMS}
# 메뉴 설명 — 검색 결과·선택 목록·도움말에서 무엇을 하는 메뉴인지 한 줄로 보여 줍니다.
MENU_DESC: dict[str, str] = {
    "1":  "UNIT 단어로 쇼츠 mp4 생성 (테마·단어 개수 지정)",
    "2":  "data/idioms.js 숙어 126선 + 시즌 2에서 골라 쇼츠 생성",
    "3":  "data/extra.js 의 빈출 어휘 200선에서 골라 쇼츠 생성",
    "4":  "동의어 치환 200문제에서 골라 문제·정답 2장 퀴즈 생성",
    "5":  "단어 쇼츠를 만들고 바로 게시까지 원스톱 진행",
    "6":  "숙어 쇼츠를 만들고 바로 게시까지 진행",
    "7":  "빈도 어휘 쇼츠를 만들고 바로 게시까지 진행",
    "8":  "퀴즈 쇼츠를 만들고 바로 게시까지 진행",
    "9":  "혼동 어휘·문법·회화·독해 등 새 포맷 17종 중에서 골라 생성",
    "10": "새 포맷 17종 중에서 골라 만들고 바로 게시",
    "11": "assets/shorts 의 mp4 를 YouTube/Instagram/TikTok 에 게시 (YouTube 예약 게시 선택 가능)",
    "12": "assets/shorts 의 영상을 골라 순서대로 일괄 게시 (YouTube 예약 게시 = 간격 예약)",
    "13": "영상 재생·Shorts 요건을 점검한 뒤 게시 — YouTube 예약 게시 가능",
    "14": "브라우저 업로드 페이지 열기 + 캡션 복사 (수동 게시 폴백)",
    "15": "사용한 단어·게시한 영상 기록(중복 방지) 확인",
    "16": "중복 방지 기록을 비워 이미 쓴 항목을 다시 쓰기 가능하게 함",
    "17": "최근 게시 이력(설정 promo.history_limit, 기본 10건)을 CSV 에서 확인",
    "18": "게시 이력 통계를 HTML 리포트로 생성",
    "19": "조회수 수집 · HTML 보고서 · 게시 시간대 인사이트",
    "20": "공개 시각 예약 — 로컬 예약(그 시각 업로드) 또는 YouTube 예약 게시(지금 업로드, 그 시각 공개)",
    "21": "예약 현황(로컬+YouTube) 확인 · 로컬 취소 · YouTube 공개 여부 점검",
    "22": "지금 시각까지 도래한 예약 게시를 실행",
    "23": "N일치 쇼츠를 자동 생성하고 YouTube 예약 게시/로컬 예약까지 등록",
    "24": "계정·API·의존성·폴더 상태 점검",
    "25": "기본값·계정·플랫폼 설정을 터미널에서 변경",
    "26": "쇼츠 폴더·비밀키 폴더·config.json 열기",
    "27": "Windows 작업 스케줄러에 예약 자동 확인 등록/해제",
    "28": "YouTube OAuth 설정·로그인·상태 점검",
    "29": "종류별 콘텐츠 사용/전체/남음 수량 표로 확인",
    "30": "게시된 YouTube 영상의 제목·설명을 새 형식으로 갱신",
    "31": "TTS 엔진·목소리 선택, Piper 음성 내려받기·미리 듣기",
    "32": "10편을 배경·배경색·무늬·목소리(미국식+영국식) 다르게 3문제씩 제작하고 품질 검증 후 예약 (준비물이 없으면 예약 없이 제작만)",
    "33": "폴더 전체 영상의 게시 준비 상태·제외 사유를 업로드 없이 점검",
}
MAX_RECENT_MENUS = 5   # 메뉴 상단에 보여 줄 최근 사용 메뉴 수
# 번호가 위에서 아래로 1 → 33 로 이어지도록 그룹을 순서대로 묶습니다.
MENU_GROUPS: list[tuple[str, list[str]]] = [
    ("🎬 쇼츠 만들기",          ["1", "2", "3", "4"]),
    ("🚀 만들고 바로 게시",      ["5", "6", "7", "8"]),
    ("🆕 새 포맷 만들기",        ["9", "10"]),
    ("📤 게시·이력·성과",       ["11", "12", "13", "14", "15", "16", "17", "18", "19"]),
    ("🗓 예약·자동 준비",        ["20", "21", "22", "23"]),
    ("⚙️ 설정·점검·도구",        ["24", "25", "26", "27", "28", "29", "30", "31"]),
    ("📅 자동 예약·제작",        ["32", "33"]),
]
# 메뉴 번호 체계 버전 — 2: 표시 순서와 번호를 1 → 31 로 재정렬 (2026-10).
# 이전 버전 config 의 default_menu 는 구 번호라, 처음 메뉴를 열 때 migrate_menu_numbers 가 새 번호로 바꿉니다.
MENU_NUMBER_VERSION = 2
# 구 번호 → 새 번호: 새 포맷 30·31 → 9·10, 그 뒤 메뉴는 각 2 씩 뒤로 (구 9~29 → 새 11~31).
OLD_MENU_NUMBERS: dict[str, str] = {"30": "9", "31": "10", **{str(n): str(n + 2) for n in range(9, 30)}}
QUIT_WORDS = {"0", "q", "quit", "exit", "n", "no", "종료", "나가기"}
HELP_WORDS = {"?", "h", "help", "도움", "도움말"}
# r(또는 최근) 를 누르면 마지막에 실행한 메뉴(순서 포함)를 그대로 반복합니다.
REPEAT_WORDS = {"r", "rr", "again", "반복", "다시", "최근"}
# 1-4 · 1~4 · 1..4 처럼 범위로 메뉴를 여러 개 고를 수 있습니다.
MENU_RANGE_RE = re.compile(r"^(\d{1,3})\s*(?:-|~|–|—|\.\.)\s*(\d{1,3})$")
# BAT·셸에서 `promo_center.bat 1-4` 처럼 번호를 바로 올려보낼 때 쓰는 형태입니다.
MENU_CLI_RE = re.compile(r"^\d+(?:\s*[-~,]\s*\d+)*$")
# 한 번에 순서대로 실행할 수 있는 최대 메뉴 수(실수로 긴 시퀀스가 실행되는 것을 막습니다).
MAX_MENU_STEPS = 10


def default_menu_number(cfg: dict) -> str:
    """Enter 를 눌렀을 때 실행할 기본 메뉴 번호 (config 의 promo.default_menu)."""
    raw = str(cfg.get("promo", {}).get("default_menu", "") or "").strip()
    return raw if raw in MENU_TITLES else "11"


def migrate_menu_numbers(cfg: dict) -> None:
    """재정렬 이전(2026-10)에 만든 config 를 새 메뉴 번호 체계로 맞추고, 변경 사실을 한 번 안내합니다.

    구 config 의 promo.default_menu 는 재정렬 전 번호라 새 번호로 바꿔 저장합니다.
    menu_number_version 이 기록되면 다음부터는 건너뜁니다.
    """
    promo = cfg.setdefault("promo", {})
    try:
        version = int(promo.get("menu_number_version", 1) or 1)
    except (TypeError, ValueError):
        version = 1
    if version >= MENU_NUMBER_VERSION:
        return
    old = str(promo.get("default_menu", "") or "").strip()
    new = OLD_MENU_NUMBERS.get(old, old)
    promo["menu_number_version"] = MENU_NUMBER_VERSION
    if new != old:
        promo["default_menu"] = new
    if config_is_real():
        save_config(cfg)
    log("\n⚠️ 메뉴 번호가 재정렬되었습니다 (2026-10) — 새 포맷 30·31 → 9·10, 그 뒤 메뉴는 각 2 씩 뒤로 (구 9~29 → 새 11~31)")
    log("   예) 기존 쇼츠 게시 9→11 · 설정 편집 23→25 · 작업 스케줄러 25→27 · TTS 설정 29→31")
    if new != old:
        log(f"   Enter 기본 메뉴를 구 {old} 에서 새 {new}. {MENU_TITLES.get(new, '')} (으)로 바꿨습니다.")
    log("   게시 메뉴(11~14 · 20 · 22)는 번호를 확인한 뒤 눌러 주세요 — 잘못 눌러도 실제 업로드 전에는 확인 질문이 있습니다.")
    log("   자세한 내용: promo/README.md 「메뉴 번호 변경 안내」")


def short_menu_label(num: str, max_cols: int = 30) -> str:
    """메뉴 제목을 안내 한 줄에 들어가도록 짧게 줄입니다 (한글 2칸 기준)."""
    title = MENU_TITLES.get(num, "")
    head = re.split(r"\s+—\s+| \(", title)[0].strip()
    width = 0
    out = ""
    for ch in head:
        step = 2 if ord(ch) > 0x2000 else 1
        if width + step > max_cols:
            return out + "…"
        out += ch
        width += step
    return out


def recommend_kind(remain: dict[str, int]) -> tuple[str, str]:
    """추천 새 포맷 종류 — 최근에 만든 종류는 뒤로 미루고, 남은 콘텐츠가 많은 쪽을 고릅니다.

    예전에는 '남은 콘텐츠가 가장 많은 종류'만 봐서, 데이터가 가장 많은 문법 빈칸이
    매번 Enter 추천으로 잡혔습니다(문법만 계속 만들어지는 문제). 최근 생성 이력
    (posted.json kind_history)을 함께 보므로 한 종류에 몰리지 않고 돌려가며 추천됩니다.
    """
    hist = recent_content_history()
    order = list(KIND_SPECS)
    cands = [k for k in order if remain.get(k, 0) > 0] or order
    best = min(cands, key=lambda k: (rotation_rank(k, hist), -remain.get(k, 0), order.index(k)))
    reason = "아직 안 만든 종류" if best not in hist else "가장 오래 안 만든 종류"
    return best, reason


def choose_kind_menu() -> str:
    """새 포맷 콘텐츠 종류 선택 — 종류별 남은 수량을 함께 보여 주고, 추천은 회전으로 바꿉니다.

    새 포맷 생성(메뉴 번호 9)과 생성 후 게시(메뉴 번호 10)가 같은 17종을 공유하므로 한 자리에서 고릅니다.
    """
    posted = load_posted()["words"]
    remain: dict[str, int] = {}
    options: list[tuple[str, str]] = []
    for key, spec in KIND_SPECS.items():
        total = len(load_kind_rows(key))
        left = max(0, total - len(posted.get(key, [])))
        remain[key] = left
        options.append((key, f"{spec['label']} — {spec['desc_label']} · 남음 {left}/{total}"
                             f" {remain_bar(total - left, total)}"))
    best, reason = recommend_kind(remain)
    recent = [KIND_SPECS[k]["label"] for k in recent_content_history() if k in KIND_SPECS][:5]
    if recent:
        log("최근 만듦: " + " · ".join(recent) + " (추천은 이 종류들을 뒤로 미룹니다)")
    picked = choose_option(
        f"새 포맷 콘텐츠 종류 (Enter = 추천: {KIND_SPECS[best]['label']} · 남음 {remain[best]} · {reason})",
        options, best)
    if remain.get(picked, 0) == 0:
        warn(f"{KIND_SPECS[picked]['label']} 은(는) 남은 콘텐츠가 0개입니다 — 이미 쓴 항목이 다시 쓰이거나 "
             "건너뛸 수 있습니다 (중복 게시 방지 기록 초기화 메뉴에서 기록을 비울 수 있습니다).")
    return picked


def favorite_menus(cfg: dict) -> list[str]:
    """config 에 저장된 즐겨찾기 메뉴 번호 목록 (유효한 번호만)."""
    raw = cfg.get("promo", {}).get("favorite_menus", []) or []
    return [str(n) for n in raw if str(n) in MENU_TITLES]


def recent_menus(cfg: dict) -> list[str]:
    """최근 실행한 메뉴 번호 목록 (최신이 앞, 최대 MAX_RECENT_MENUS 개)."""
    raw = cfg.get("promo", {}).get("recent_menus", []) or []
    return [str(n) for n in raw if str(n) in MENU_TITLES][:MAX_RECENT_MENUS]


def record_recent_menu(cfg: dict, num: str) -> None:
    """실행한 메뉴를 최근 사용 목록 맨 앞에 기록합니다(중복 제거 후 저장)."""
    if num not in MENU_TITLES:
        return
    promo = cfg.setdefault("promo", {})
    old = [str(n) for n in (promo.get("recent_menus") or [])]
    new = ([num] + [n for n in old if n != num])[:MAX_RECENT_MENUS]
    if new == old:
        return
    promo["recent_menus"] = new
    save_config(cfg)


def toggle_favorite_menu(cfg: dict, num: str) -> None:
    """즐겨찾기 메뉴를 추가/제거하고 config 에 저장합니다."""
    promo = cfg.setdefault("promo", {})
    favs = [str(n) for n in (promo.get("favorite_menus") or []) if str(n) in MENU_TITLES]
    if num in favs:
        favs.remove(num)
        ok(f"즐겨찾기에서 제거했습니다: {num}. {MENU_TITLES[num]}")
    else:
        favs.append(num)
        ok(f"즐겨찾기에 추가했습니다: {num}. {MENU_TITLES[num]}")
    promo["favorite_menus"] = favs
    save_config(cfg)


FAVORITE_RE = re.compile(r"^(?:f|fav|favorite|즐겨찾기|★)\s*(\d+)?$", re.IGNORECASE)


def handle_favorite_command(raw: str, cfg: dict, last_menu: str) -> bool:
    """즐겨찾기 입력(f · fav · 즐겨찾기 [번호])을 처리했으면 True 를 돌려줍니다.

    번호를 붙이지 않으면 마지막으로 실행한 메뉴(없으면 기본 메뉴)를 토글합니다.
    """
    m = FAVORITE_RE.match(str(raw or "").strip())
    if not m:
        return False
    target = m.group(1) or last_menu
    if target not in MENU_TITLES:
        warn(f"{target} 는 없는 메뉴 번호입니다 — 1~{len(MENU_ITEMS)} 사이로 입력하세요.")
        return True
    toggle_favorite_menu(cfg, target)
    return True


def print_interactive_menu(cfg: dict | None = None, with_desc: bool = False) -> None:
    """원클릭 메뉴를 그룹과 번호 함께 보여 줍니다.

    cfg 를 주면 즐겨찾기·최근 사용 메뉴를 상단에 표시하고, with_desc 이면 설명을 붙입니다.
    """
    log("\n" + "=" * 62)
    log("🎬 toeic.monster 홍보 원클릭 센터")
    log("=" * 62)
    if cfg is not None:
        favs = favorite_menus(cfg)
        recents = recent_menus(cfg)
        if favs:
            log("  ⭐ 즐겨찾기: " + " · ".join(f"{n}. {short_menu_label(n, 14)}" for n in favs))
        if recents:
            log("  🕘 최근 사용: " + " · ".join(f"{n}. {short_menu_label(n, 14)}" for n in recents))
    for group, numbers in MENU_GROUPS:
        log(f"  {group}")
        for num in numbers:
            title = MENU_TITLES.get(num, "")
            desc = MENU_DESC.get(num, "")
            log(f"   {num:>2}. {title} — {desc}" if with_desc and desc else f"   {num:>2}. {title}")
    log("    0. 종료")


def show_menu_summary(cfg: dict, unit: int, words: int, theme: str, style: str,
                       pattern: str, tts: bool, voice: str) -> None:
    """현재 기본값을 메뉴 위쪽에 한 줄로 요약해 보여 줍니다."""
    engine = tts_engine_of(cfg)
    tts_part = f"TTS {'켜짐' if tts else '꺼짐'}"
    if tts:
        tts_part += f" · {voice_label(voice, engine)}"
    log(f"  현재 기본값: UNIT {unit} · {words}개 · {theme}/{pattern}/{style} · {tts_part}")
    names = (("youtube", "YouTube", True), ("instagram", "Instagram", True),
             ("tiktok", "TikTok", False))
    plat = " · ".join(f"{label} {'✓' if cfg.get(key, {}).get('enabled', default) else '✗'}"
                      for key, label, default in names)
    confirm = "켜짐" if bool(cfg.get("promo", {}).get("confirm_real_upload", True)) else "꺼짐"
    log(f"  게시 대상: {plat} · 실제 게시 확인: {confirm}")


def show_menu_help(default: str) -> None:
    """? 를 눌렀을 때 보여 주는 사용법 — 메뉴 설명도 함께 보여 줍니다."""
    log("\n사용법")
    log("  5 · 17,18 · 1-4   번호 / 여러 개 / 범위를 입력해 실행 (한 번에 최대 "
        f"{MAX_MENU_STEPS}개까지)")
    log("  숙어 생성          여러 단어 검색 — 단어를 모두 포함한 메뉴 중에서 선택")
    log("  예약 · tts         키워드 검색 (제목·별칭·설명, 관련도 순으로 표시)")
    log("  f · f 11          즐겨찾기 추가/제거 — 메뉴 상단에 ⭐ 로 표시됩니다")
    log("  r                 마지막 실행을 그대로 반복 (메뉴·순서까지 재실행)")
    log(f"  Enter              기본값 [{default}] {short_menu_label(default)} 실행")
    log("  ?                 이 도움말 · q 또는 0  종료")
    log("\n예시")
    log("  1-4          — 단어·숙어·빈도·퀴즈 쇼츠를 한 번에 생성")
    log("  5            — 쇼츠를 만들고 바로 게시까지 원스톱으로 진행")
    log("  17,18        — 게시 이력 CSV 보고 → HTML 리포트 만들기")
    log("  23           — 남은 콘텐츠 순으로 N일치 자동 준비 + 예약 등록")
    log("\n메뉴 설명 (번호. 제목 — 무엇을 하는지)")
    for group, numbers in MENU_GROUPS:
        log(f"  {group}")
        for num in numbers:
            log(f"   {num:>2}. {MENU_TITLES.get(num, '')} — {MENU_DESC.get(num, '')}")
    log("")


def search_menu(query: str) -> list[str]:
    """제목·별칭·설명에서 키워드를 찾아 해당 메뉴 번호 목록을 돌려줍니다(관련도 순).

    여러 단어는 모두 포함하는 메뉴만 찾습니다(예: '숙어 생성' → 숙어 쇼츠 생성 후보).
    우선순위는 제목 일치 → 별칭 일치 → 설명 일치, 점수가 같으면 번호 순입니다.
    """
    tokens = [t for t in re.split(r"\s+", str(query or "").strip().lower()) if t]
    if not tokens:
        return []
    scored: list[tuple[int, int, str]] = []
    for num, title, aliases in MENU_ITEMS:
        parts = (title.lower(), " ".join(aliases).lower(), MENU_DESC.get(num, "").lower())
        score = -1
        for t in tokens:
            matched = next((rank for rank, part in enumerate(parts) if t in part), None)
            if matched is None:
                score = -1
                break
            score = max(score, matched)
        if score >= 0:
            scored.append((score, int(num), num))
    scored.sort()
    return [num for _score, _n, num in scored]


def suggest_menu(query: str) -> None:
    """키워드가 안 맞으면 비슷한 메뉴를 최대 3개 제안합니다."""
    q = query.strip().lower()
    pool = {f"{num} {title} {' '.join(aliases)}": num
            for num, title, aliases in MENU_ITEMS}
    close = difflib.get_close_matches(q, list(pool), n=3, cutoff=0.5)
    if not close:
        close = difflib.get_close_matches(q, list(pool), n=3, cutoff=0.3)
    if close:
        log("비슷한 메뉴:")
        for key in close:
            num = pool[key]
            log(f"   {num:>2}. {MENU_TITLES[num]} — {MENU_DESC.get(num, '')}")
    log("? 를 입력하면 전체 목록과 사용법이 나옵니다.")


def nearest_menu_number(token: str) -> str:
    """없는 번호를 입력했을 때 가장 가까운 메뉴 번호를 알려 줍니다."""
    try:
        want = int(token)
    except ValueError:
        return ""
    if want <= 0:
        return "1"
    return max(MENU_TITLES, key=lambda num: (-abs(int(num) - want), int(num)))


def add_menu_number(picked: list[str], num: str) -> bool:
    """번호가 유효하면 목록에 넣고, 아니면 안내 후 False 를 돌려줍니다."""
    if num in MENU_TITLES:
        if num not in picked:
            picked.append(num)
        return True
    near = nearest_menu_number(num)
    warn(f"{num} 는 없는 메뉴 번호입니다 (1~{len(MENU_ITEMS)}) — "
         f"가장 가까운 {near}. {MENU_TITLES.get(near, '')} 를 확인하세요.")
    return False


def parse_menu_input(raw: str, default: str) -> tuple[list[str], bool, bool]:
    """메뉴 입력(숫자·범위·키워드·복수)을 실행할 번호 목록으로 바꿉니다.

    쓸 수 있는 형태: 5 · 15,16 · 1-4 · 1~4 · 예약 · tts · 숙어 생성  (종료 q/0, 도움말 ?)
    반환값: (실행할 번호 목록, 종료 여부, 도움말 여부). 안내 문구는 여기서 바로 출력합니다.
    """
    text = str(raw or "").strip() or str(default or "").strip()
    low = text.lower()
    if low in QUIT_WORDS:
        return [], True, False
    if low in HELP_WORDS:
        return [], False, True
    picked: list[str] = []
    # 숫자·쉼표가 없는 순수 단어 입력은 여러 단어 검색부터 처리합니다 —
    # "숙어 생성" 처럼 띄어 쓴 검색어가 곧바로 여러 메뉴를 순서대로 잡는 일이 없도록.
    if not text[0].isdigit() and "," not in text:
        hits = search_menu(text)
        if len(hits) == 1:
            return hits, False, False
        if len(hits) > 1:
            log(f"'{text}' 와(과) 관련된 메뉴 {len(hits)}개 — 번호로 선택하세요")
            for num in hits:
                log(f"   {num:>2}. {MENU_TITLES[num]} — {MENU_DESC.get(num, '')}")
            choice = ask_menu("번호로 선택 (Enter: 취소)", "").strip()
            if choice.isdigit() and choice in hits:
                return [choice], False, False
            log("취소했습니다.")
            return [], False, False
        if not any(t.isdigit() for t in re.split(r"\s+", text)):
            warn(f"'{text}' 와(과) 맞는 메뉴가 없습니다.")
            suggest_menu(text)
            return [], False, False
        # 숫자가 섞여 있고 검색에 안 맞으면 아래 숫자·범위 처리로 넘깁니다
    for token in re.split(r"[,\s]+", text):
        if not token:
            continue
        rng = MENU_RANGE_RE.match(token)
        if rng:
            start, end = int(rng.group(1)), int(rng.group(2))
            if start > end:
                start, end = end, start
            for num in range(start, end + 1):
                if not add_menu_number(picked, str(num)):
                    return [], False, False
            continue
        if token.isdigit():
            if not add_menu_number(picked, token):
                return [], False, False
            continue
        hits = search_menu(token)
        if len(hits) == 1:
            if hits[0] not in picked:
                picked.append(hits[0])
        elif len(hits) > 1:
            log(f"'{token}' 와 관련된 메뉴 {len(hits)}개")
            for num in hits:
                log(f"   {num:>2}. {MENU_TITLES[num]} — {MENU_DESC.get(num, '')}")
            choice = ask_menu("번호로 선택 (Enter: 취소)", "").strip()
            if choice.isdigit() and choice in hits and choice not in picked:
                picked.append(choice)
            else:
                log("취소했습니다.")
                return [], False, False
        else:
            warn(f"'{token}' 와(과) 맞는 메뉴가 없습니다.")
            suggest_menu(token)
            return [], False, False
    if len(picked) > MAX_MENU_STEPS:
        warn(f"한 번에는 최대 {MAX_MENU_STEPS}개까지 순서대로 실행할 수 있습니다 "
             f"({len(picked)}개 입력) — 번호를 나눠서 입력하세요.")
        return [], False, False
    if not picked:
        return [], False, False
    return picked, False, False


def interactive_menu(initial: str | None = None) -> None:
    """인자 없이 실행했을 때 사용하는 안전한 원클릭 메뉴입니다.

    initial 을 주면 첫 입력으로 그대로 씁니다(--menu-run · BAT 의 `promo_center.bat 1-4`).
    """
    global _INPUT_EOF
    try:
        if not CONFIG_FILE.exists():
            init_config()
        cfg = load_config()
    except SystemExit as exc:
        fail(str(exc))
        return
    migrate_menu_numbers(cfg)   # 재정렬 이전 config 는 여기서 한 번 새 번호 체계로 맞춥니다
    promo_cfg = cfg.get("promo", {})
    try:
        default_unit = int(promo_cfg.get("default_unit", 1) or 1)
    except (TypeError, ValueError):
        default_unit = 1
    default_unit = min(30, max(1, default_unit))
    try:
        default_words = int(promo_cfg.get("default_focus_words", 1) or 1)
    except (TypeError, ValueError):
        default_words = 1
    default_words = min(10, max(1, default_words))
    default_theme = str(promo_cfg.get("default_theme", "blue")).lower()
    _themes, _styles = make_short_choices()
    if default_theme not in _themes:
        default_theme = "blue"
    default_style = str(promo_cfg.get("default_style", "classic")).lower()
    if default_style not in _styles:
        default_style = "classic"
    default_pattern = str(promo_cfg.get("default_pattern", "auto")).lower()
    _patterns = [name for name, _label in make_pattern_choices()]
    if default_pattern not in _patterns:
        default_pattern = "auto"
    default_privacy = str(promo_cfg.get("default_privacy", cfg.get("youtube", {}).get("privacy", "unlisted"))).lower()
    if default_privacy not in ("public", "unlisted", "private"):
        default_privacy = "unlisted"
    default_tts = bool(promo_cfg.get("default_tts", False))
    first_voice = str(promo_cfg.get("default_voice", default_voice()) or default_voice())
    # 빈 문자열이면 '두 번째 목소리 없음'을 뜻하므로 or default_voice2() 를 쓰지 않습니다.
    second_voice = str(promo_cfg.get("default_voice2", default_voice2()) or "")
    confirm_real_upload = bool(promo_cfg.get("confirm_real_upload", True))
    menu_default = default_menu_number(cfg)
    pending: list[str] = []   # 여러 메뉴를 쉼표·범위로 넣으면 남은 항목이 여기에 쌓입니다
    pending_total = 1
    pending_done = 0
    last_sequence: list[str] = []   # r 입력 시 그대로 반복할 마지막 실행 순서
    while True:
        print_interactive_menu(cfg)
        show_menu_summary(cfg, default_unit, default_words, default_theme, default_style,
                          default_pattern, default_tts, first_voice)
        print_quota_status()   # 업로드 가능 시간 — 쿼터 잔량·초기화까지 남은 시간
        log(f"  ▶ Enter = {menu_default}. {short_menu_label(menu_default)} — "
            f"{MENU_DESC.get(menu_default, '')}")
        log("  입력: 5(번호) · 숙어 생성(검색) · 17,18(여러 개) · 1-4(범위) · "
            "f(즐겨찾기) · r(반복) · ?(도움말) · q(종료)")
        if pending:
            action = pending.pop(0)
            pending_done += 1
            log(f"──── [{pending_done}/{pending_total}] {action}. {MENU_TITLES.get(action, '')} ────")
            menu_default = action
        else:
            if initial is not None:
                raw = initial
                initial = None
                log(f"명령줄에서 받아 실행합니다: {raw}")
            else:
                _INPUT_EOF = False
                raw = ask_menu("메뉴", menu_default)
                if _INPUT_EOF:
                    # 파이프 입력이 끝났는데 기본값으로 같은 메뉴를 반복하면 자동 실행이 무한 루프에 빠집니다.
                    log("표준 입력이 끝나 메뉴를 종료합니다 (자동 실행에는 --run-due 등 옵션을 쓰세요).")
                    return
            if handle_favorite_command(raw, cfg, menu_default):
                continue   # 즐겨찾기만 바꾸고 메뉴를 다시 표시합니다
            if str(raw or "").strip().lower() in REPEAT_WORDS:
                if not last_sequence:
                    warn("반복할 이전 실행이 없습니다 — 번호나 키워드로 메뉴를 입력하세요.")
                    continue
                resolved = list(last_sequence)
                log("지난 실행 반복: " + " → ".join(f"{n}. {MENU_TITLES.get(n, '')}" for n in resolved))
            else:
                resolved, quit_now, help_now = parse_menu_input(raw, menu_default)
                if quit_now:
                    log("종료합니다.")
                    return
                if help_now:
                    show_menu_help(menu_default)
                    continue
                if not resolved:
                    continue   # 검색·오류 안내는 parse_menu_input 에서 이미 출력했습니다
                if len(resolved) > 1:
                    log("실행 순서: " + " → ".join(f"{n}. {MENU_TITLES.get(n, '')}" for n in resolved))
                    if not ask_yes_no(f"{len(resolved)}개 메뉴를 순서대로 실행할까요?", True):
                        log("취소했습니다.")
                        continue
            pending_total, pending_done = len(resolved), 1
            last_sequence = list(resolved)
            action = resolved[0]
            menu_default = action
            pending = resolved[1:]
            if pending:
                log(f"──── [1/{pending_total}] {action}. {MENU_TITLES.get(action, '')} ────")
        record_recent_menu(cfg, action)   # 최근 사용 메뉴에 기록 (메뉴 상단에 표시)
        if action == "24":
            show_config_status(cfg)
            continue
        if action == "25":
            if not config_is_real():
                if not ask_yes_no("config.json을 새로 만들까요?", True):
                    continue
                init_config()
                cfg = load_config()
            cfg = configure_menu(cfg)
            promo_cfg = cfg.get("promo", {})
            try:
                default_unit = int(promo_cfg.get("default_unit", 1) or 1)
            except (TypeError, ValueError):
                default_unit = 1
            default_unit = min(30, max(1, default_unit))
            try:
                default_words = int(promo_cfg.get("default_focus_words", 1) or 1)
            except (TypeError, ValueError):
                default_words = 1
            default_words = min(10, max(1, default_words))
            default_theme = str(promo_cfg.get("default_theme", "blue")).lower()
            _themes, _styles = make_short_choices()
            if default_theme not in _themes:
                default_theme = "blue"
            default_style = str(promo_cfg.get("default_style", "classic")).lower()
            if default_style not in _styles:
                default_style = "classic"
            default_pattern = str(promo_cfg.get("default_pattern", "auto")).lower()
            _patterns = [name for name, _label in make_pattern_choices()]
            if default_pattern not in _patterns:
                default_pattern = "auto"
            default_privacy = str(promo_cfg.get("default_privacy", cfg.get("youtube", {}).get("privacy", "unlisted"))).lower()
            if default_privacy not in ("public", "unlisted", "private"):
                default_privacy = "unlisted"
            default_tts = bool(promo_cfg.get("default_tts", False))
            first_voice = str(promo_cfg.get("default_voice", default_voice()) or default_voice())
            second_voice = str(promo_cfg.get("default_voice2", default_voice2()) or "")
            confirm_real_upload = bool(promo_cfg.get("confirm_real_upload", True))
            continue
        if action == "26":
            target = choose_option("폴더·파일 열기",
                                   [("1", "쇼츠 폴더 (assets/shorts)"),
                                    ("2", "비밀키 폴더 (.secrets)"),
                                    ("3", "config.json"),
                                    ("4", "예약·이력 폴더 (promo)")], "1")
            paths = {"1": SHORTS_DIR, "2": SECRETS_DIR, "3": CONFIG_FILE, "4": PROMO}
            path = paths.get(target)
            if path:
                path.parent.mkdir(parents=True, exist_ok=True) if path.suffix else path.mkdir(parents=True, exist_ok=True)
                open_path(path)
            continue
        if action == "21":
            sub = choose_option("예약",
                                [("list", "예약 현황 — 로컬 예약과 YouTube 예약 게시를 한 번에"),
                                 ("cancel", "로컬 예약 취소"),
                                 ("verify", "YouTube 예약 게시 공개 여부 점검"),
                                 ("cancel-native", "YouTube 예약 취소 — 예약된 영상 삭제")], "list")
            if sub == "verify":
                verify_native_schedules(cfg)
                continue
            if sub == "cancel-native":
                display_schedule_overview()
                native_id = ask_menu("취소할 YouTube 예약 ID(또는 영상 ID)")
                if native_id and ask_yes_no("YouTube 에서 영상을 삭제할까요? 되돌릴 수 없습니다.", False):
                    cancel_native_schedule(native_id, cfg)
                continue
            if sub == "cancel":
                items = load_schedules()
                display_schedules(items)
                scheduled = [x for x in items if x.get("status") == "scheduled"]
                if scheduled and ask_yes_no("예약을 취소하시겠습니까?", False):
                    schedule_id = ask_menu("취소할 예약 ID")
                    if cancel_schedule(schedule_id):
                        ok("예약을 취소했습니다.")
                    else:
                        warn("예약 ID가 없거나 이미 처리된 예약입니다.")
                continue
            due = display_schedule_overview()
            if due and ask_yes_no("공개 시각이 지난 YouTube 예약을 지금 확인할까요?", True):
                verify_native_schedules(cfg)
            continue
        if action == "22":
            due = due_schedules()
            if not due:
                log("지금 실행할 예약 게시가 없습니다.")
                continue
            display_schedules(due)
            dry_run = ask_yes_no("dry-run으로 미리 실행할까요?", True)
            if not dry_run and not ask_yes_no("실제로 게시할까요?", False):
                log("예약 게시 실행을 취소했습니다.")
                continue
            processed = process_due_schedules(cfg, dry_run=dry_run)
            log(f"도래한 예약 {processed}건을 처리했습니다.")
            continue
        if action == "17":
            show_history_menu(cfg)
            continue
        if action == "27":
            sub = choose_option("작업 스케줄러",
                                [("r", "등록 — 주기적으로 예약 게시 자동 확인"),
                                 ("d", "해제 — 등록된 자동 확인 삭제")], "r")
            if sub == "r":
                interval = ask_int("확인 주기(분)", 10, 1, 60)
                dry = ask_yes_no("dry-run 모드로 등록(안전, 권장)", True)
                install_scheduled_task(interval_min=interval, dry_run_only=dry)
            elif sub in ("d", "해제", "삭제"):
                remove_scheduled_task()
            continue
        if action == "12":
            run_batch_menu(cfg)
            continue
        if action == "18":
            write_history_report()
            continue
        if action == "19":
            sub = choose_option("성과 메뉴",
                                [("c", "성과 수집 (YouTube/Instagram 조회수)"),
                                 ("r", "성과 보고서 (HTML)"),
                                 ("i", "인사이트 — 종류·시간대별 누적 조회 현황")], "c")
            if sub == "c":
                collect_performance(cfg)
            elif sub == "i":
                show_performance_insights()
            else:
                write_performance_report()
            continue
        if action == "13":
            verify_video_menu(cfg)
            continue
        if action == "15":
            show_posted_menu()
            continue
        if action == "29":
            print_remaining()
            continue
        if action == "23":
            auto_plan_menu(cfg)
            continue
        if action == "32":
            # 점검 → 방식 선택 → 실행을 한 화면에서 반복합니다. 준비물이 부족해도
            # 선택 도중 메인 메뉴로 빠지지 않고, 로그인·제작만을 그 자리에서 고릅니다.
            shorts_wizard_menu(cfg)
            continue
        if action == "33":
            quality_audit_menu(cfg)
            continue
        if action == "30":
            keep_title = not ask_yes_no("제목도 함께 갱신할까요?", True)
            only = ask_menu("대상 영상 파일명 일부 (Enter=전체)", "")
            video = None
            if only.strip():
                hits = [p for p in list_videos_menu() if only.strip().lower() in p.name.lower()]
                if not hits:
                    warn("일치하는 영상이 없습니다.")
                    continue
                if len(hits) > 1:
                    log("여러 개가 일치합니다: " + ", ".join(p.name for p in hits[:6]))
                    continue
                video = hits[0]
            refresh_youtube_descriptions(cfg, video=video, apply=False, keep_title=keep_title)
            if ask_yes_no("위 내용으로 YouTube 제목·설명을 실제 갱신할까요?", False):
                refresh_youtube_descriptions(cfg, video=video, apply=True, keep_title=keep_title)
            continue
        if action == "31":
            tts_voice_menu(cfg)
            promo_cfg = cfg.get("promo", {})
            default_tts = bool(promo_cfg.get("default_tts", True))
            first_voice = str(promo_cfg.get("default_voice", default_voice()) or default_voice())
            # 빈 문자열이면 '두 번째 목소리 없음'을 뜻합니다(오른쪽 or default_voice2() 를 쓰지 않음).
            second_voice = str(promo_cfg.get("default_voice2", default_voice2()) or "")
            continue
        if action == "16":
            pick = choose_option("초기화 대상",
                                 [("all", "전체 (모든 중복 방지 기록)"),
                                  ("unit", "특정 UNIT 번호만"),
                                  ("idioms", "숙어 기록"),
                                  ("frequency", "빈도 어휘 기록"),
                                  ("paraphrase", "동의어 치환 기록"),
                                  ("kinds", "새 포맷 17종 기록")], "all")
            if pick == "unit":
                target = str(ask_int("초기화할 UNIT 번호(1~30)", default_unit, 1, 30))
            elif pick == "kinds":
                if ask_yes_no("새 포맷 17종의 중복 방지 기록을 초기화할까요?", False):
                    for k in KIND_SPECS:
                        reset_posted(k)
                    ok("새 포맷 기록을 초기화했습니다.")
                continue
            else:
                target = pick
            if ask_yes_no(f"중복 방지 기록({target})을 초기화할까요?", False):
                reset_posted(target)
            continue
        if action == "28":
            youtube_menu(cfg)
            continue
        if action == "14":
            video = choose_video_menu()
            if video is None:
                continue
            saved = load_video_meta(video)
            if saved:
                log(f"영상 메타 사용: {describe_saved_meta(saved)} (제목·설명 자동)")
                unit = None
            else:
                unit_raw = ask_menu("자동 제목에 사용할 UNIT 번호(취소하려면 0)", str(default_unit))
                unit = None if unit_raw == "0" else (int(unit_raw) if unit_raw.isdigit() else default_unit)
            platforms = choose_platforms_menu(cfg)
            m_args = argparse.Namespace(video=str(video), unit=unit, title=None, desc=None,
                                        platforms=platforms, dry_run=True, youtube_privacy=None,
                                        allow_repeat=True, manual_fallback=False)
            meta = build_meta(cfg, m_args)
            for short in (p.strip() for p in platforms.split(",") if p.strip()):
                manual_publish(video, meta, short, cfg)
            if meta.get("word"):
                mark_words_posted(meta.get("word_bucket") or unit, [meta["word"]])
            continue
        if action not in ("1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "20", "23"):
            warn("메뉴 번호를 확인해 주세요.")
            continue

        if action == "20":
            unit = choose_unit(default_unit)
            video = choose_video_menu()
            if video is None:
                continue
            mode = choose_option(
                "예약 방식",
                [("local", "로컬 예약 — 그 시각에 이 PC 가 업로드 (PC 가 켜져 있어야 함)"),
                 ("native", "YouTube 예약 게시 — 지금 업로드하고 그 시각에 공개 (PC 가 꺼져 있어도 공개)")],
                "local",
            )
            if mode == "native":
                # YouTube 자체 예약 게시(publishAt) — 업로드 후 비공개로 두었다가 지정 시각에 공개합니다.
                log("\nYouTube 예약 게시")
                log("  · 지금 비공개로 업로드하고, 지정 시각에 YouTube 가 자동으로 공개합니다.")
                log("  · 공개 범위는 '공개'로 고정됩니다(YouTube 규칙) — 비공개·일부 공개 예약은 지원하지 않습니다.")
                log("  · 업로드 쿼터(1건 1,600 units)는 지금 사용합니다.")
                log("  · 공개 확인·취소까지 하려면 미리 python publish.py --youtube-login-full (읽기·삭제 권한)")
                when = ask_publish_at()
                if when is None:
                    continue
                dry_run = ask_yes_no("먼저 미리보기(dry-run)로 확인할까요?", True)
                if not dry_run and confirm_real_upload:
                    log(f"⚠️ 지금 YouTube 에 업로드하고 {when:%Y-%m-%d %H:%M} 에 공개합니다.")
                    if not ask_yes_no("정말 진행할까요?", False):
                        log("예약 게시를 취소했습니다.")
                        continue
                command = [sys.executable, str(PROMO / "publish.py"), "--non-interactive",
                           "--video", str(video), "--platforms", "yt",
                           "--publish-at", publish_at_iso(when), "--no-manual-fallback"]
                if unit:
                    command.extend(["--unit", str(unit)])
                if ask_yes_no("이미 게시한 영상도 다시 게시할까요?", False):
                    command.append("--allow-repeat")
                if dry_run:
                    command.append("--dry-run")
                if run_menu_command(command):
                    ok("원클릭 작업이 완료되었습니다.")
                continue
            platforms = choose_platforms_menu(cfg)
            privacy = choose_privacy(default_privacy)
            scheduled_at = ask_menu("예약 일시(YYYY-MM-DD HH:MM)")
            try:
                item = create_schedule(video=video, unit=unit, platforms=platforms,
                                       privacy=privacy, scheduled_at=scheduled_at)
            except ValueError as exc:
                warn(str(exc))
                continue
            ok(f"예약 등록 완료: {item['id']} · {item['scheduled_at']}")
            log("예약 시각에 이 명령을 실행해야 게시됩니다: python publish.py --run-due")
            continue

        # 2·6 숙어, 3·7 빈도 어휘, 4·8 동의어 치환 퀴즈, 9·10 새 포맷, 나머지(1·5) 단어 —
        # 같은 흐름을 종류만 바꿔 돕습니다.
        if action in ("9", "10"):
            kind = choose_kind_menu()
        else:
            kind = ("idioms" if action in ("2", "6")
                    else "frequency" if action in ("3", "7")
                    else "paraphrase" if action in ("4", "8") else "unit")
        # 기존 영상 게시(11)는 영상 메타가 있으면 UNIT을 묻지 않으므로, 여기서는 생성(1·5)만 묻습니다.
        unit = choose_unit(default_unit) if (kind == "unit" and action in ("1", "5")) else None
        video = None
        # 1~10 은 쇼츠를 만드는 흐름(생성만 / 생성 후 게시)입니다.
        if action in ("1", "2", "3", "4", "5", "6", "7", "8", "9", "10"):
            words = str(ask_int("영상에 넣을 항목 수(1~10, 집중형 권장 1)", default_words, 1, 10))
            theme = choose_theme(default_theme)
            pattern = choose_pattern(default_pattern)
            style = choose_style(default_style)
            # 선택한 배경 설정을 다음 기본값으로 저장할지 묻습니다(메뉴 25 과 같은 자리에 저장).
            if ((theme, pattern, style) != (default_theme, default_pattern, default_style)
                    and ask_yes_no("선택한 배경 테마·패턴·스타일을 다음부터 기본값으로 저장할까요?", False)):
                bg_now = cfg.setdefault("promo", {})
                bg_now["default_theme"] = theme
                bg_now["default_pattern"] = pattern
                bg_now["default_style"] = style
                save_config(cfg)
                default_theme, default_pattern, default_style = theme, pattern, style
                ok(f"배경 기본값을 저장했습니다: {CONFIG_FILE.name} · 테마 {theme} · 패턴 {pattern} · 스타일 {style}")
            command = [sys.executable, str(PROMO / "make_shorts.py"),
                       "--words", words, "--bg", theme, "--style", style, "--pattern", pattern]
            if kind == "idioms":
                command.append("--idioms")
            elif kind == "frequency":
                command.append("--frequency")
            elif kind == "paraphrase":
                command.append("--paraphrase")
            elif kind in KIND_SPECS:
                command.extend(["--kind", kind])
            else:
                command.extend(["--unit", str(unit)])
            tts_on = ask_yes_no("영어 TTS를 추가할까요?", default_tts)
            picked_voice = picked_voice2 = ""
            if tts_on:
                command.append("--tts")
                tts_engine = tts_engine_of(cfg)
                command.extend(["--engine", tts_engine])
                picked_voice = ask_voice("첫 번째 TTS 목소리", first_voice, engine=tts_engine)
                command.extend(["--voice", picked_voice])
                picked_voice2 = ask_voice("두 번째 TTS 목소리 (미국식·영국식 쌍으로 자동 보정)", second_voice, allow_none=True,
                                          engine=tts_engine)
                if picked_voice2:
                    command.extend(["--voice2", picked_voice2])
                else:
                    command.append("--single-voice")
            else:
                command.append("--no-tts")
            # 이번에 고른 TTS 설정을 다음부터 기본값으로 저장할지 묻습니다(메뉴 25·31 와 같은 자리에 저장).
            promo_now = cfg.setdefault("promo", {})
            tts_changed = bool(promo_now.get("default_tts", True)) != tts_on or (
                tts_on and (picked_voice != first_voice or picked_voice2 != second_voice))
            if tts_changed and ask_yes_no("선택한 TTS 설정을 다음부터 기본값으로 저장할까요?", True):
                engine_now = tts_engine_of(cfg)
                promo_now["default_tts"] = bool(tts_on)
                if tts_on:
                    promo_now["default_voice"] = picked_voice
                    promo_now["default_voice2"] = picked_voice2
                save_config(cfg)
                if tts_on:
                    first_label = voice_label(str(promo_now.get("default_voice", "") or ""), engine_now)
                    second_label = voice_label(str(promo_now.get("default_voice2", "") or ""), engine_now)
                    second_part = (f" + {second_label}" if promo_now.get("default_voice2")
                                   else " (한 목소리)")
                    ok(f"TTS 기본값을 저장했습니다: {CONFIG_FILE.name} · 엔진 {engine_now} · "
                       f"{first_label}{second_part}")
                else:
                    ok(f"TTS 기본값을 저장했습니다: {CONFIG_FILE.name} · 낭독(TTS) 끔")
                default_tts = bool(tts_on)
                first_voice = str(promo_now.get("default_voice", first_voice) or first_voice)
                second_voice = str(promo_now.get("default_voice2", second_voice) or "")
            if ask_yes_no("배경음악을 추가할까요?(파일 경로 필요)", False):
                music_path = ask_menu("배경음악 파일(mp3/wav) 경로")
                if music_path:
                    command.extend(["--music", music_path])
            if ask_yes_no("이미 사용한 항목도 다시 쓸까요?", False):
                command.append("--allow-repeat")
            started = time.time()
            if not run_menu_command(command):
                fail("쇼츠 생성에 실패해 게시를 중단합니다.")
                continue
            if kind == "unit":
                video = PROMO / "assets" / "shorts" / f"unit{unit:02d}_shorts.mp4"
            else:
                # 숙어·빈도·퀴즈 영상은 파일명이 첫 항목을 따르므로 시작 시각 이후 생성물을 찾습니다.
                video = newest_video_since(started)
                if video is None:
                    fail("생성된 영상을 찾지 못했습니다.")
                    continue
            if action in ("1", "2", "3", "4", "9"):
                ok(f"쇼츠 생성 완료: {video}")
                continue
        else:
            video = choose_video_menu()
            if video is None:
                continue
            saved = load_video_meta(video)
            if saved:
                # 영상에 기록된 메타로 제목·설명을 만들므로 UNIT 번호를 묻지 않습니다(숙어 영상도 같음).
                log(f"영상 메타 사용: {describe_saved_meta(saved)} (제목·설명 자동)")
                unit = None
            else:
                unit_raw = ask_menu("자동 제목에 사용할 UNIT 번호(취소하려면 0)", str(unit or default_unit))
                if unit_raw == "0":
                    unit = None
                else:
                    try:
                        unit = int(unit_raw)
                    except ValueError:
                        warn("잘못된 UNIT이라 기본값을 사용합니다.")
                        unit = default_unit

        platforms = choose_platforms_menu(cfg)
        timing = choose_publish_timing(platforms)
        if timing is None:
            continue
        platforms, when = timing
        # YouTube 예약 게시는 항상 '비공개 업로드 → 지정 시각 공개' 라 공개 범위를 묻지 않습니다.
        privacy = None if when else choose_privacy(default_privacy)
        dry_run = ask_yes_no("먼저 미리보기(dry-run)로 확인할까요?", True)
        command = [sys.executable, str(PROMO / "publish.py"), "--non-interactive", "--video", str(video),
                   "--platforms", platforms]
        if privacy:
            command.extend(["--youtube-privacy", privacy])
        if when:
            # 예약 게시는 업로드가 끝난 뒤라 브라우저 수동 폴백이 의미 없습니다.
            command.extend(["--publish-at", publish_at_iso(when), "--no-manual-fallback"])
        if kind == "idioms":
            command.append("--idioms")   # 영상 메타가 없을 때를 위한 폴백
        elif kind == "frequency":
            command.append("--frequency")
        elif kind == "paraphrase":
            command.append("--paraphrase")
        elif kind in KIND_SPECS:
            command.extend(["--kind", kind])
        elif unit:
            command.extend(["--unit", str(unit)])
        if ask_yes_no("이미 게시한 영상도 다시 게시할까요?", False):
            command.append("--allow-repeat")
        if dry_run:
            command.append("--dry-run")
        else:
            if confirm_real_upload:
                log("⚠️ 실제 게시를 진행합니다. 각 플랫폼에 콘텐츠가 업로드됩니다.")
                if when:
                    log(f"   YouTube 예약 게시 — 지금 업로드하고 {when:%Y-%m-%d %H:%M} 에 공개합니다.")
                if not ask_yes_no("정말 게시할까요?", False):
                    log("게시를 취소했습니다.")
                    continue
        if run_menu_command(command):
            ok("원클릭 작업이 완료되었습니다.")
        else:
            fail("게시 중 일부 작업이 실패했습니다. 위 로그를 확인하세요.")
        if not ask_yes_no("메인 메뉴로 돌아갈까요?", True):
            return


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def expand_bare_flags(tokens: list[str], parser: argparse.ArgumentParser) -> list[str]:
    """`publish.py check` 처럼 하이픈 없는 한 단어를 `--check` 로 바꿔 줍니다.

    BAT·셸에서 편하게 칠 수 있게 하기 위한 것으로, 첫 자리부터 차례로 붙어 있고
    실제로 등록된 옵션일 때만 바꾸며(예: `reset-posted idioms` → 값은 그대로),
    `-` 로 시작하는 토큰이 나오면 끝냅니다.

    첫 토큰이 `5` · `1-4` · `15,16` 처럼 메뉴 번호면 `--menu-run` 으로 바꿔 줍니다 —
    `promo_center.bat 1-4` 만 쳐도 쇼츠 4종을 차례로 만듭니다.
    """
    out: list[str] = []
    expanding = True   # 지금까지 나온 토큰이 '값 없는 플래그'뿐이면 다음 단어도 플래그일 수 있습니다
    for tok in tokens:
        if not expanding:
            out.append(tok)
            continue
        if not tok or tok.startswith("-"):
            action = parser._option_string_actions.get(tok)
            out.append(tok)
            # 값을 받는 옵션(--video 등)이면 그 다음 토큰은 값이므로 확장을 멈춥니다.
            # 값 없는 플래그(--no-pause · --dry-run 등) 다음은 계속 확장합니다.
            if action is None or getattr(action, "nargs", 0) != 0:
                expanding = False
            continue
        if MENU_CLI_RE.match(tok) and "--menu-run" not in out:
            out.extend(["--menu-run", tok])
            continue
        if f"--{tok}" in parser._option_string_actions:
            out.append(f"--{tok}")
            continue
        out.append(tok)
        expanding = False   # 알 수 없는 단어(위치 인자 값 등)가 나오면 그 뒤는 손대지 않습니다
    return out


def main() -> None:
    global _yt_privacy_override
    ap = argparse.ArgumentParser(
        description="toeic.monster 홍보 영상 원클릭 배포 (YouTube Shorts / Instagram Reels / TikTok)"
    )
    ap.add_argument("--video", help="업로드할 영상 (기본: assets/shorts/ 의 가장 최근 mp4)")
    ap.add_argument("--unit", type=int, help="자동 제목 생성용 유닛 번호 (1~30)")
    ap.add_argument("--frequency", action="store_true",
                    help="빈도순 기출 어휘 200선(data/extra.js frequency) 영상 제목·설명")
    ap.add_argument("--idioms", action="store_true",
                    help="숙어 영상용 제목·설명 자동 생성 (data/idioms.js 기준)")
    ap.add_argument("--paraphrase", action="store_true",
                    help="동의어 치환 퀴즈 영상용 제목·설명 자동 생성 (data/extra.js paraphrase 기준)")
    ap.add_argument("--kind", choices=sorted(KIND_SPECS),
                    help="새 포맷 영상용 제목·설명 자동 생성 — confusables·grammar·numbers·traps·minimal·"
                         "dictation·bizmail·drill·strategy·wordparts·sprint (생성 시 --kind 와 같은 이름)")
    ap.add_argument("--title", help="제목 직접 지정 (기본: 자동 생성)")
    ap.add_argument("--desc", help="설명 직접 지정")
    ap.add_argument("--platforms", default="auto", help="yt,ig,tt (기본: config 에서 enabled 인 플랫폼)")
    ap.add_argument("--youtube-privacy", choices=["public", "unlisted", "private"], help="YouTube 공개 범위")
    ap.add_argument("--publish-at", metavar="TIME",
                    help="YouTube 예약 게시 — 지금 업로드하고 TIME(YYYY-MM-DD HH:MM)에 공개. "
                         "PC 가 꺼져 있어도 정시에 공개되며, 업로드 쿼터는 지금 사용합니다. "
                         "--batch 와 함께 쓰면 --plan-days 간격으로 이어서 예약합니다")
    ap.add_argument("--schedules", action="store_true",
                    help="예약 현황 — 로컬 예약(그 시각 업로드)과 YouTube 예약 게시를 한 번에")
    ap.add_argument("--verify-schedules", action="store_true",
                    help="YouTube 예약 게시가 실제로 공개됐는지 확인해 장부·이력에 반영")
    ap.add_argument("--dry-run", action="store_true", help="실제 업로드 없이 계획만 출력")
    ap.add_argument("--allow-repeat", action="store_true",
                    help="이미 사용한 단어·게시한 영상도 다시 사용 (중복 방지 무시)")
    ap.add_argument("--manual-fallback", dest="manual_fallback", action="store_true", default=None,
                    help="자동 게시 실패 시 수동 게시 도우미 실행 (기본: config 값)")
    ap.add_argument("--no-manual-fallback", dest="manual_fallback", action="store_false",
                    help="수동 게시 폴백 사용 안 함")
    ap.add_argument("--menu", action="store_true", help="터미널 원클릭 메뉴 실행")
    ap.add_argument("--menu-run", metavar="메뉴",
                    help="메뉴를 바로 실행 — 번호·범위·키워드 모두 가능 (예: --menu-run 5 · 1-4 · 예약)")
    ap.add_argument("--menu-list", action="store_true",
                    help="번호 순(1~33)으로 원클릭 메뉴 목록만 출력하고 종료")
    ap.add_argument("--non-interactive", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--no-pause", "--nopause", action="store_true", help=argparse.SUPPRESS)
    # ↑ BAT 전달용 안전 플래그: publish.py 는 무시하고, promo_center.bat 가 마지막
    #   "아무 키나 누르세요" 를 생략하는 데 씁니다 (--run-due 자동 실행 대응).
    ap.add_argument("--schedule", action="store_true", help="지정한 게시 정보를 예약으로 저장")
    ap.add_argument("--schedule-time", help="예약 시각: YYYY-MM-DD HH:MM 또는 ISO 형식")
    ap.add_argument("--run-due", action="store_true", help="현재 시각까지 도래한 예약 게시 실행")
    ap.add_argument("--list-schedules", action="store_true", help="예약 목록 출력")
    ap.add_argument("--cancel-schedule", metavar="ID", help="예약 ID 취소")
    ap.add_argument("--history", action="store_true", help="최근 게시 이력 CSV 출력")
    ap.add_argument("--refresh-desc", action="store_true",
                    help="게시된 YouTube 영상 제목·설명을 새 형식으로 갱신 (기본 미리보기)")
    ap.add_argument("--apply", action="store_true",
                    help="--refresh-desc 를 실제로 적용 (없으면 미리보기만)")
    ap.add_argument("--keep-title", action="store_true",
                    help="--refresh-desc 에서 제목은 두고 설명만 갱신")
    ap.add_argument("--list-posted", action="store_true",
                    help="사용한 단어·게시한 영상 기록 출력 (중복 방지)")
    ap.add_argument("--list-remaining", action="store_true",
                    help="종류별 남은 콘텐츠 수량만 출력 (단어·숙어·빈도·퀴즈·새 포맷 17종)")
    ap.add_argument("--quota", action="store_true",
                    help="YouTube 업로드 가능 시간 — API 쿼터 잔량·초기화까지 남은 시간·채널 24시간 제한 표시")
    ap.add_argument("--voice-gender", action="store_true",
                    help="내려받은 Piper 음성의 성별(여성/남성)을 측정해 표시 — 메뉴 31·미리듣기 필터(f/m)에서도 씁니다")
    ap.add_argument("--reset-posted", nargs="?", const="all", metavar="UNIT|idioms|kind|all",
                    help="중복 방지 기록 초기화 (기본 all, UNIT 번호·idioms·frequency·paraphrase·새 포맷 종류 이름 지정 가능)")
    ap.add_argument("--init-config", action="store_true", help="config.example.json에서 config.json 생성")
    ap.add_argument("--check", action="store_true", help="설정·의존성·폴더 상태 점검")
    ap.add_argument("--edit-config", action="store_true", help="터미널에서 설정 편집")
    ap.add_argument("--open-shorts", action="store_true", help="쇼츠 폴더 열기")
    ap.add_argument("--batch", nargs="?", const=5, type=int, metavar="N",
                    help="assets/shorts/ 의 최신 N개 영상을 순차 게시 (기본 5)")
    ap.add_argument("--report", action="store_true", help="게시 이력 HTML 리포트 생성")
    ap.add_argument("--stats", action="store_true", help="게시 성과 수집 (YouTube/Instagram)")
    ap.add_argument("--stats-report", action="store_true", help="수집된 성과를 HTML 보고서로 생성")
    ap.add_argument("--stats-insights", action="store_true",
                    help="성과 인사이트 — 종류·게시 시간대별 누적 조회 현황")
    ap.add_argument("--auto-plan", type=int, metavar="N",
                    help="N일치 쇼츠를 자동 생성하고 (--plan-start 지정 시) 예약 게시까지 등록")
    ap.add_argument("--plan-kind", default="auto",
                    choices=["auto", "unit", "idioms", "frequency", "paraphrase", *KIND_SPECS],
                    help="--auto-plan 콘텐츠 종류 (기본 auto — 남은 콘텐츠가 많은 순)")
    ap.add_argument("--plan-start", help="--auto-plan 첫 예약 일시: YYYY-MM-DD HH:MM (생략하면 생성만)")
    ap.add_argument("--plan-mode", choices=["auto", "native", "local"], default="auto",
                    help="--auto-plan 예약 방식 — auto(기본): YouTube 만 대상이면 YouTube 예약 게시, "
                         "섞여 있으면 로컬 예약 · native: 지금 업로드 후 지정 시각 공개(PC 불필요, YouTube 전용) "
                         "· local: 그 시각에 이 PC 가 업로드")
    ap.add_argument("--plan-days", type=int, default=1,
                    help="예약 간격(일) (기본 1) — --auto-plan · --batch 예약에 함께 적용")
    ap.add_argument("--plan-words", type=int, help="영상당 항목 수 (설정 default_focus_words, 기본 1; 스프린트는 항상 1)")
    ap.add_argument("--install-task", nargs="?", const=10, type=int, metavar="MIN",
                    help="Windows 작업 스케줄러에 매 MIN분 예약 확인 등록 (기본 10 · 안전을 위해 dry-run 전용 — "
                         "실제 게시까지 자동화하려면 메뉴 27 에서 dry-run 을 끄고 등록)")
    ap.add_argument("--remove-task", action="store_true", help="Windows 작업 스케줄러 등록 해제")
    ap.add_argument("--verify", action="store_true",
                    help="배포 전 영상 검증 실행 (재생·Shorts 요건 점검 후 게시)")
    ap.add_argument("--audit", action="store_true",
                    help="폴더 전체 영상의 게시 준비 상태·제외 사유 점검 (업로드·수정 없음)")
    ap.add_argument("--youtube-setup", action="store_true",
                    help="YouTube 상태 진단 후 필요한 단계만 진행 (OAuth 파일 없으면 설정 안내)")
    ap.add_argument("--youtube-guide", action="store_true",
                    help="YouTube OAuth 설정 도우미 (안내·검증·로그인)")
    ap.add_argument("--youtube-login", action="store_true", help="YouTube 브라우저 로그인 후 토큰 저장")
    ap.add_argument("--youtube-login-full", action="store_true",
                    help="읽기·삭제 권한까지 포함해 따로 로그인 (공개 확인·예약 취소용, 업로드 토큰은 그대로)")
    ap.add_argument("--cancel-native", metavar="ID",
                    help="YouTube 예약 게시 취소 — 예약된 YouTube 영상을 삭제하고 장부를 정리 (읽기·삭제 권한 필요)")
    ap.add_argument("--youtube-relogin", action="store_true", help="기존 토큰 무시하고 YouTube 재로그인")
    ap.add_argument("--youtube-check", action="store_true", help="YouTube 설정 상태만 점검")
    ap.add_argument("--manual", action="store_true",
                    help="자동 업로드 대신 수동 게시 도우미만 실행 (업로드 페이지 열기 + 캡션 복사)")
    args = ap.parse_args(expand_bare_flags(sys.argv[1:], ap))
    if args.init_config:
        init_config()
        return
    if args.voice_gender:
        show_voice_gender_table()
        return
    if args.quota:
        print_quota_status()
        return
    if args.menu_list:
        print_interactive_menu(with_desc=True)
        log("  예) promo_center.bat 1-4  ·  promo_center.bat 5  ·  promo_center.bat (메뉴 열기)")
        return
    if args.menu_run is not None:
        interactive_menu(initial=args.menu_run)
        return
    if (args.menu or len(sys.argv) == 1) and not args.non_interactive:
        interactive_menu()
        return
    _yt_privacy_override = args.youtube_privacy

    if args.edit_config and not CONFIG_FILE.exists():
        init_config()
    cfg = load_config()
    if args.check or args.edit_config or args.open_shorts:
        if args.edit_config and not config_is_real():
            init_config()
            cfg = load_config()
        if args.edit_config:
            configure_menu(cfg)
        if args.check:
            show_config_status(load_config())
        if args.open_shorts:
            SHORTS_DIR.mkdir(parents=True, exist_ok=True)
            open_path(SHORTS_DIR)
        return
    if args.list_schedules:
        display_schedules(load_schedules())
        return
    if args.cancel_schedule:
        if cancel_schedule(args.cancel_schedule):
            ok(f"예약을 취소했습니다: {args.cancel_schedule}")
        else:
            fail(f"취소할 예약을 찾지 못했습니다: {args.cancel_schedule}")
        return
    if args.history:
        show_history_menu(cfg)
        return
    if args.refresh_desc:
        video = resolve_video(args) if args.video else None
        refresh_youtube_descriptions(cfg, video=video, apply=args.apply,
                                     keep_title=args.keep_title)
        return
    if args.list_posted:
        show_posted_menu()
        return
    if args.list_remaining:
        # 생성·게시 없이 남은 수량만 보는 용도 — 종류별 전체·사용·남음을 표로 보여 줍니다.
        print_remaining()
        return
    if args.reset_posted:
        reset_posted(args.reset_posted)
        return
    if args.youtube_check:
        youtube_check(cfg)
        return
    if args.youtube_guide:
        youtube_setup_guide()
        return
    if args.youtube_setup:
        youtube_menu(cfg)
        return
    if args.youtube_login or args.youtube_relogin:
        youtube_login(cfg, force=bool(args.youtube_relogin))
        return
    if args.youtube_login_full:
        youtube_full_login(cfg, force=args.youtube_relogin)
        return
    if args.cancel_native:
        cancel_native_schedule(args.cancel_native, cfg)
        return
    if args.manual:
        video = resolve_video(args)
        meta = build_meta(cfg, args)
        platforms = resolve_platforms(cfg, args.platforms)
        if not platforms:
            fail("활성화된 플랫폼이 없습니다. --platforms yt,ig,tt 로 지정하세요.")
            return
        for short in platforms:
            manual_publish(video, meta, short, cfg)
        if meta.get("word"):
            mark_words_posted(meta.get("word_bucket") or args.unit, [meta["word"]])
        return
    if args.report:
        write_history_report()
        return
    if args.stats:
        collect_performance(cfg)
        return
    if args.stats_report:
        write_performance_report()
        return
    if args.stats_insights:
        show_performance_insights()
        return
    if args.schedules:
        display_schedule_overview()
        return
    if args.verify_schedules:
        verify_native_schedules(cfg)
        return
    native_start: datetime | None = None
    if args.publish_at:
        # YouTube 예약 게시 — 업로드는 지금, 공개는 지정 시각(PC 가 꺼져 있어도 공개).
        if args.schedule:
            fail("--schedule(로컬 예약)과 --publish-at(YouTube 예약 게시)은 함께 쓸 수 없습니다 — 하나만 고르세요.")
            return
        if args.auto_plan is not None:
            fail("--auto-plan 은 --plan-start 와 --plan-mode native 로 예약하세요 "
                 "— --publish-at 은 영상 하나 또는 --batch 에 씁니다.")
            return
        try:
            native_start = parse_publish_at(args.publish_at)
        except ValueError as exc:
            fail(str(exc))
            return
        args.publish_at = publish_at_iso(native_start)
        if args.youtube_privacy:
            warn("YouTube 예약 게시는 지금 비공개로 올리고 지정 시각에 공개합니다"
                 " — --youtube-privacy 값은 쓰이지 않습니다.")
        others = [p for p in resolve_platforms(cfg, args.platforms) if p != "yt"]
        if others:
            fail(f"--publish-at 은 YouTube 전용입니다 (함께 선택됨: {', '.join(p.upper() for p in others)}). "
                 "--platforms yt 로 실행하세요 — 다른 플랫폼은 예약 공개를 지원하지 않습니다.")
            return
    if args.auto_plan is not None:
        run_auto_plan(cfg, args.auto_plan, args.plan_kind, start_at=args.plan_start,
                      interval_days=args.plan_days, words=args.plan_words,
                      mode=args.plan_mode, dry_run=args.dry_run)
        return
    if args.install_task:
        install_scheduled_task(interval_min=args.install_task)
        return
    if args.remove_task:
        remove_scheduled_task()
        return
    if args.audit:
        quality_audit_menu(cfg)
        return
    if args.verify:
        verify_video_menu(cfg)
        return
    if args.run_due:
        processed = process_due_schedules(cfg, dry_run=args.dry_run)
        ok(f"도래한 예약 {processed}건을 처리했습니다.")
        return
    if args.batch:
        videos = list_videos_menu()[:args.batch]
        if not videos:
            fail("assets/shorts 폴더에 게시할 mp4 영상이 없습니다.")
            sys.exit(1)
        log(f"\n일괄 게시: 최신 {len(videos)}개 영상 (dry-run={args.dry_run})")
        interval = max(1, args.plan_days)
        if native_start is not None:
            log(f"YouTube 예약 게시: 지금 업로드하고 {native_start:%Y-%m-%d %H:%M} 부터 "
                f"{interval}일 간격으로 공개합니다.")
        for index, video in enumerate(videos):
            # 영상마다 --video 를 바꿔야 옆에 있는 메타(*.json)로 제목·설명을 만듭니다.
            # (고정해 두면 모든 영상이 첫 영상의 제목·설명으로 올라갑니다.)
            args.video = str(video)
            if native_start is not None:
                # 영상마다 공개 시각을 간격만큼 뒤로 미뤄 한꺼번에 겹치지 않게 합니다.
                args.publish_at = publish_at_iso(
                    native_start + timedelta(days=interval * index))
            publish_single(cfg, args, video)
        return
    video = resolve_video(args)
    if args.schedule:
        if not args.schedule_time:
            fail("예약 저장에는 --schedule-time이 필요합니다.")
            return
        privacy = args.youtube_privacy or cfg.get("youtube", {}).get("privacy", "public")
        try:
            item = create_schedule(
                video=video, unit=args.unit, platforms=args.platforms,
                privacy=privacy, scheduled_at=args.schedule_time,
                title=args.title or "", desc=args.desc or "",
            )
        except ValueError as exc:
            fail(str(exc))
            return
        ok(f"예약 등록 완료: {item['id']} · {item['scheduled_at']}")
        return
    publish_single(cfg, args, video)


def publish_single(cfg: dict, args, video: Path) -> dict[str, str | None]:
    """영상 하나를 게시하고 플랫폼별 결과를 반환합니다. (--dry-run 지원)"""
    global _yt_privacy_override
    # 메뉴(12·13 등)는 publish_single 을 직접 부르므로, 화면에서 고른 공개 범위를
    # 여기서 반영해야 합니다. (main 은 이미 전역값을 넣어 두었습니다.)
    chosen_privacy = getattr(args, "youtube_privacy", None)
    if chosen_privacy:
        _yt_privacy_override = chosen_privacy
    meta = build_meta(cfg, args)
    platforms = resolve_platforms(cfg, args.platforms)
    # YouTube 예약 게시 시각(정규화된 ISO) — 있으면 업로드는 지금, 공개는 그 시각.
    publish_at = getattr(args, "publish_at", None)

    if not args.dry_run and not getattr(args, "allow_repeat", False) and platforms:
        remaining, already = filter_posted_platforms(video, platforms)
        if already:
            warn(f"{video.name}: 이미 게시한 플랫폼 {', '.join(p.upper() for p in already)} — 건너뜁니다.")
        if not remaining:
            warn("같은 숏폼을 다시 게시하지 않습니다. 정말 다시 올리려면 --allow-repeat 을 사용하세요.")
            return {}
        platforms = remaining

    fallback = getattr(args, "manual_fallback", None)
    if fallback is None:
        fallback = bool(cfg.get("promo", {}).get("manual_fallback", True))
        # 예약 게시는 업로드가 끝난 뒤라 자동으로 브라우저를 열면 오히려 헷갈립니다.
        # (설정과 무관하게 수동 폴백을 원하면 --manual-fallback 을 명시하세요.)
        if publish_at:
            fallback = False

    size_mb = video.stat().st_size / (1024 * 1024)
    log("=" * 62)
    log("🎬 toeic.monster 홍보 자동 배포" + ("  (dry-run 미리보기)" if args.dry_run else ""))
    log("=" * 62)
    log(f"영상  : {relative_display(video)} ({size_mb:.1f}MB)")
    log(f"제목  : {meta['title']}")
    if meta["desc"]:
        first = meta["desc"].splitlines()[0]
        log(f"설명  : {first}" + (" …" if len(meta["desc"]) > len(first) else ""))
    if meta["hashtags"]:
        log(f"해시태그: {meta['hashtags']}")
    log(f"플랫폼: {', '.join(p.upper() for p in platforms) or '(없음 — config 에서 enabled 확인)'}")
    if publish_at and "yt" in platforms:
        log(f"예약  : YouTube 예약 게시 — {publish_at} 에 공개 (지금은 비공개로 업로드)")
    log("-" * 62)

    if not platforms:
        fail("활성화된 플랫폼이 없습니다. config.json 에서 youtube/instagram/tiktok.enabled 를 확인하세요.")
        sys.exit(1)

    results = []
    for short in platforms:
        if short == "yt":
            url = upload_youtube(video, meta, cfg, args.dry_run, publish_at)
        elif short == "ig":
            url = upload_instagram(video, meta, cfg, args.dry_run)
        elif short == "tt":
            url = upload_tiktok(video, meta, cfg, args.dry_run)
        else:
            warn(f"알 수 없는 플랫폼: {short}")
            continue
        results.append((short, url))
        if url and url != "dry-run":
            mark_video_posted(video, short, url)
        if short == "yt" and publish_at:
            if url == "dry-run":
                message = f"YouTube 예약 게시 미리보기 — {publish_at} 공개"
            elif url:
                message = f"YouTube 예약 게시 — {publish_at} 공개"
            else:
                message = "YouTube 예약 게시 실패"
        else:
            message = "직접 게시 실행" if url else "플랫폼 게시 실패 또는 건너뜀"
        append_history(
            event="publish",
            status="dry-run" if url == "dry-run" else ("success" if url else "failed"),
            platform=short,
            video=str(video),
            unit=args.unit,
            title=meta["title"],
            url=url or "",
            scheduled_at=publish_at or "",
            message=message,
        )

    if publish_at and not args.dry_run:
        # 업로드는 이미 끝났습니다 — 장부 기록이 실패해도 게시에는 영향이 없습니다.
        yt_url = next((u for p, u in results if p == "yt" and u and u != "dry-run"), "")
        if yt_url:
            item = record_native_schedule(
                video_id=yt_url.rsplit("/", 1)[-1], video=video, title=meta["title"],
                publish_at=publish_at, unit=args.unit,
            )
            log(f"\n📌 예약 장부에 기록했습니다 ({item['id']}) — "
                "`python publish.py --schedules` 로 현황, `--verify-schedules` 로 공개 여부를 확인하세요.")

    if not args.dry_run and fallback:
        failed = [s for s, u in results if u is None]
        if failed:
            log("\n자동 게시가 안 되는 플랫폼은 수동 게시 도우미로 넘깁니다.")
        for index, (short, url) in enumerate(results):
            if url is None and manual_publish(video, meta, short, cfg):
                results[index] = (short, "manual")

    if not args.dry_run and any(url and url != "dry-run" for _short, url in results):
        if meta.get("word"):
            mark_words_posted(meta.get("word_bucket") or args.unit, [meta["word"]])
        log(f"🔁 중복 방지 기록 저장: {POSTED_FILE.name}")

    log("-" * 62)
    log("📋 결과")
    names = {"yt": "YouTube Shorts", "ig": "Instagram Reels", "tt": "TikTok"}
    for short, url in results:
        if url == "manual":
            log(f"  · {names[short]}: 수동 게시 도우미 실행 (브라우저에서 마무리하세요)")
        elif url and url != "dry-run":
            ok(f"{names[short]}: {url}")
        elif url == "dry-run":
            log(f"  · {names[short]}: 업로드 예정 (dry-run — 실제 업로드하려면 옵션 제거)")
        else:
            fail(f"{names[short]}: 건너뜀 (설정/오류 — 위 메시지 확인)")
    if args.dry_run:
        log("\n실제 예약 게시하려면 --dry-run 을 빼고 실행하세요." if publish_at
            else "\n실제 업로드하려면 --dry-run 을 빼고 실행하세요.")
        if getattr(args, "idioms", False):
            flag = " --idioms"
        elif getattr(args, "frequency", False):
            flag = " --frequency"
        elif getattr(args, "paraphrase", False):
            flag = " --paraphrase"
        elif str(getattr(args, "kind", "") or "") in KIND_SPECS:
            flag = f" --kind {args.kind}"
        elif args.unit:
            flag = f" --unit {args.unit}"
        else:
            # 영상 옆 메타(*.json)가 제목·설명을 만들므로 다시 돌릴 때 UNIT 이 필요 없습니다.
            flag = ""
        if publish_at:
            flag += f' --platforms yt --publish-at "{publish_at}"'
        log(f"예: python publish.py --video {relative_display(video)}{flag}")

    bucket = meta.get("word_bucket")
    highlight = "unit" if isinstance(bucket, int) else (str(bucket) if bucket else None)
    if not highlight:
        kind_arg = str(getattr(args, "kind", "") or "")
        highlight = (IDIOM_BUCKET if getattr(args, "idioms", False)
                     else FREQUENCY_BUCKET if getattr(args, "frequency", False)
                     else PARAPHRASE_BUCKET if getattr(args, "paraphrase", False)
                     else kind_arg if kind_arg in KIND_SPECS
                     else "unit" if getattr(args, "unit", None) else None)
    print_remaining(highlight)
    return dict(results)


_yt_privacy_override: str | None = None

if __name__ == "__main__":
    main()
