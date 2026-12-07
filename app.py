# app.py
import base64
import html
import io
import json
import os
import random
import re
import time
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import streamlit as st
import streamlit.components.v1 as components
from PIL import Image, ImageEnhance, ImageFilter, ImageOps
from google import genai
from google.genai import types


# ─────────────────────────────────────────────────────────
# 0. 에셋 탐색 (.png.png 이중 확장자 보정 & mtime 자동 캐시)
# ─────────────────────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
GAME_DIR = os.path.join(BASE_DIR, "game")


def find_asset(base_name: str):
    stem, _ = os.path.splitext(base_name)
    candidates = [
        base_name,
        f"{base_name}.png",
        f"{stem}.png",
        f"{stem}.png.png",
        f"{stem}.jpg",
        f"{stem}.jpeg",
        f"{stem}.webp",
    ]
    for folder in (os.path.join(BASE_DIR, "assets"), BASE_DIR):
        for fname in candidates:
            path = os.path.join(folder, fname)
            if os.path.exists(path):
                return path
    return None


def render_html(raw_html: str):
    cleaned = "\n".join(line.lstrip() for line in raw_html.splitlines() if line.strip())
    st.markdown(cleaned, unsafe_allow_html=True)


@st.cache_data(show_spinner=False)
def _encode_asset_cached(path: str, mtime: float, remove_white_bg: bool, max_size: int, clean_corner: bool = False):
    try:
        with Image.open(path) as im:
            im = im.convert("RGBA")
            if max(im.size) > max_size:
                im.thumbnail((max_size, max_size), Image.LANCZOS)

            if clean_corner:
                w, h = im.size
                x1, y1 = int(w * 0.88), int(h * 0.85)
                x2, y2 = int(w * 0.98), int(h * 0.98)
                pw = x2 - x1
                patch = im.crop((max(0, x1 - pw), y1, x1, y2))
                im.paste(patch, (x1, y1))

            if remove_white_bg:
                w, h = im.size
                px = im.load()
                visited = set()
                q = deque()
                for x in range(w):
                    q.append((x, 0))
                    q.append((x, h - 1))
                for y in range(h):
                    q.append((0, y))
                    q.append((w - 1, y))

                while q:
                    cx, cy = q.popleft()
                    if (cx, cy) in visited or cx < 0 or cy < 0 or cx >= w or cy >= h:
                        continue
                    visited.add((cx, cy))
                    r, g, b, a = px[cx, cy]
                    in_br_corner = (cx > w * 0.82 and cy > h * 0.82)
                    thresh = 175 if in_br_corner else 215
                    if r > thresh and g > thresh and b > thresh:
                        px[cx, cy] = (r, g, b, 0)
                        q.append((cx + 1, cy))
                        q.append((cx - 1, cy))
                        q.append((cx, cy + 1))
                        q.append((cx, cy - 1))

            out = io.BytesIO()
            im.save(out, format="PNG", optimize=True)
            b64 = base64.b64encode(out.getvalue()).decode("utf-8")
            return f"data:image/png;base64,{b64}"
    except Exception:
        return ""


def load_asset_data_uri(filename: str, remove_white_bg: bool = False, max_size: int = 960, clean_corner: bool = False):
    path = find_asset(filename)
    if not path:
        return ""
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = 0.0
    return _encode_asset_cached(path, mtime, remove_white_bg, max_size, clean_corner)


FAVICON_PATH = find_asset("favicon.png")

st.set_page_config(
    page_title="unlived | 아직 살지 못한 나의 가능세계",
    page_icon=FAVICON_PATH if FAVICON_PATH else "📖",
    layout="centered",
)

unlived_game_component = components.declare_component("unlived_game", path=GAME_DIR)


@st.cache_resource
def get_genai_client():
    return genai.Client(api_key=st.secrets["GEMINI_API_KEY"])


@st.cache_resource
def get_executor():
    return ThreadPoolExecutor(max_workers=4)


client = get_genai_client()


# ─────────────────────────────────────────────────────────
# 1. 20문항 기준 프롬프트 3종 (4,400~5,000자 · 은근한 심리 여백)
# ─────────────────────────────────────────────────────────
BLUEPRINT_SYSTEM_PROMPT = """
당신은 한국 현대문학의 최전선에서 활동하는 단편 소설 기획자입니다.
사용자의 설문 데이터를 교차 분석하여, 4장 구성의 세련되고 건조한 현대 단편소설 설계도를 반드시 아래 JSON 스키마로만 출력하세요.

[설계 원칙]
1. 단어의 굴절: 설문 답변의 단어를 그대로 옮기지 말고 일상적 사물·소리·온도·공간 디테일로 한 단계 굴절시키세요.
2. 4가지 아키타입 중 성향(PART 1)에 가장 어울리는 1가지를 선택하세요.
  - 구조 A [일상 침투와 우연한 합석]: 심야 공항 라운지, 비 오는 세탁방, 오래된 바 등 현실 공간에서 우연히 합석해 일상적 대화로 공명.
  - 구조 B [교차 몽타주와 찰나의 스침]: 두 세계가 교차되다 회전문·횡단보도 등에서 떨어진 오브제를 건네는 짧은 시선과 한두 마디로 파문.
  - 구조 C [역전된 시점 (가짜 현재)]: 1장을 Future B의 일상으로 시작해 현실처럼 믿게 만든 뒤 중반부 미세한 균열로 Future A와 교차.
  - 구조 D [매체와 흔적의 공명]: 외투 주머니의 낯선 영수증, 중고 물품의 필체, 잘못 걸려 온 전화 등 흔적을 매개로 두 시간선이 조우.
3. 절제된 문학적 결(4대 축):
  - 은근한 거리감과 여백: P1_Q4·Q9(겉모습)와 P1_Q5·Q7(마음을 지키는 방식) 사이의 미묘한 결을 과장된 틱이나 반복적 신체 버릇으로 만들지 마세요. 대답 직전 반 박자 늦어지는 호흡, 화제를 자연스럽게 딴 데로 넘기는 말투, 잠시 창밖으로 시선을 비껴 두는 태도처럼 1~2개 장면의 행간에만 가볍게 스치도록 설계하세요.
  - 욕망과 두려움의 교차 아이러니: Future B는 제약 없는 꿈(P4_Q18)을 이뤘으나 그 자리에서 현재의 두려움(P3_Q16)을 다른 형태로 마주하고 있으며, 현재의 내가 가진 가장 뭉클했던 기억(P1_Q8)이나 소중한 유대(P1_Q10)를 비껴간 상태임을 공간의 정적으로 암시. 반대로 Future A는 평범한 일상 속 뜻밖의 순간에 P4_Q18의 감각적 본질을 누림.
  - 오브제(P2_Q13)의 상반된 물성: 거창한 결단이 아닌 과거 변곡점(P2_Q11) 무렵의 사소한 우연으로 두 세계가 갈라졌으며, 오브제의 보존 vs 파손·변형 차이로 세월을 대비.
  - 말하지 않은 여백과 시선의 역전: 3장의 조우에서 Future B가 달관한 멘토처럼 조언하지 않고, 오히려 Future A에게만 남아 있는 사소한 흔적(오브제나 P5_Q23의 공통점)에 시선을 빼앗기며 대화의 주도권이 역전되게 하세요.
4. 제목 및 소제목 규칙:
  - 소설 제목은 '두 개의 ~가 스치는 밤', '~에 스민 시간' 같은 억지스러운 AI 감성 문구를 절대 금지하고, 구체적 사물·상태·공간을 가리키는 건조하고 간결한 명사구(2~8자, 예: '젖은 영수증', '오후 네 시의 창', '미지근한 물')로 지으세요.
  - 장 소제목 역시 '~의 ~와 ~한 ~' 식의 꾸밈말을 금지하고 '실금', '영하 2도', '잔광'처럼 건조하고 짧은 단어 1~2개로만 구성하세요.
5. 진부한 부자 클리셰(펜트하우스, 요트, 오로라, 퍼스트 클래스 등)와 추상어(행복, 후회, 운명, 기적, 평행우주, 만감)를 절대 쓰지 마세요.

반드시 아래 JSON 형식만 출력하세요:
{
  "novel_title": "건조하고 간결한 단편소설 제목 (2~10자)",
  "archetype": "선택한 구조(A~D)와 선택 이유",
  "refractions": [
    "설문 단어 -> 감각적 굴절 표현 1",
    "설문 단어 -> 감각적 굴절 표현 2",
    "설문 단어 -> 감각적 굴절 표현 3"
  ],
  "subtle_distance": "감정이 미세하게 흔들릴 때 1~2번만 은근히 스치는 태도나 말투의 여백",
  "cross_irony": {
    "future_b_shadow": "Future B가 욕망을 얻은 대가로 마주한 그늘과 부재",
    "future_a_spark": "Future A가 평범한 일상에서 뜻밖에 누리는 욕망의 조각"
  },
  "object_contrast": "오브제의 두 세계 물성 차이와 사소한 분기점",
  "ending_image": "4장 마지막 문장의 담백한 물리적 감각 엔딩",
  "chapters": [
    {"num": 1, "title": "짧고 건조한 소제목", "summary": "1장 핵심 장면과 일상의 공기"},
    {"num": 2, "title": "짧고 건조한 소제목", "summary": "2장 핵심 장면과 오브제의 다른 세월"},
    {"num": 3, "title": "짧고 건조한 소제목", "summary": "3장 조우, 오브제 대비, 시선의 역전"},
    {"num": 4, "title": "짧고 건조한 소제목", "summary": "4장 여운과 물리적 감각 엔딩"}
  ]
}
"""

CHAPTER_SYSTEM_PROMPT = """
당신은 한국 현대문학의 최전선에서 활동하는 단편 소설가입니다.
주어진 전체 설계도와 직전 장의 호흡을 이어받아, 요청받은 단 하나의 장(Chapter)만 공백 포함 1,100~1,250자 분량(5~7개 문단)으로 밀도 있고 여유 있게 집필하세요.

[집필 절대 원칙]
1. 단어의 굴절: 설문지 원문을 복사하지 말고 설계도의 감각적 굴절 표현과 구체적인 생활 디테일(공간 온도, 소음, 손에 닿는 질감, 일상의 움직임)로 묘사하세요.
2. 심리 묘사의 절제: 설계도의 '은근한 거리감(subtle_distance)'이나 방어적 태도는 매 장마다 반복하지 마세요. 감정이 미세하게 흔들리는 1~2개 장면의 행간에만 스치듯 지나가게 두고, 그 행동이 왜 나왔는지 내면 서술로 해설하거나 심리 분석하듯 강조하지 마세요.
3. 문장 호흡과 서사 결: 지문은 단정하고 절제된 정서를 유지하되, 만연체로 늘어지지 않게 짧은 단문과 적당한 길이의 문장을 리듬감 있게 섞어 속도감 있게 읽히도록 쓰세요.
4. 살아 있는 구어체 대사: 연극조·번역투·설교 대사를 절대 쓰지 마세요. 인물이 입을 열 때는 실제 일상에서 툭 던지는 자연스러운 구어체와 생략된 말투를 살려 서브텍스트로 감정을 전달하되, 과한 감탄사나 억지 유머로 분위기를 깨지 마세요.
5. 진부한 부자 클리셰·추상어 금지: 펜트하우스, 요트, 오로라, 퍼스트 클래스 같은 클리셰와 '행복, 후회, 운명, 세계, 불꽃, 보석, 기적, 궤도, 평행우주, 만감' 같은 추상어를 쓰지 마세요.
6. 장별 호흡과 문단 나눔:
  - 양면 펼침 책으로 읽었을 때 시각적 호흡이 좋도록 5~7개의 자연스러운 문단(문단 사이 빈 줄 1개)으로 나누세요.
  - 1~3장은 교훈으로 닫지 말고 다음 장으로 자연스럽게 이어지는 여운 있는 장면 컷으로 마무리하세요.
  - 4장의 마지막 문단은 내면 다짐이나 교훈 요약 없이, 반드시 구체적인 신체 동작·사물의 소리·공기의 촉감 등 담백한 물리적 묘사로만 뚝 끊어 끝내세요.
7. 출력 형식: 소제목, 장 번호, 마크다운 기호(`#`, `**`), 메타 설명("Future A", "1장" 등) 없이 오직 소설 본문 문단만 출력하세요.
"""

FINAL_QUESTION_PROMPT = """
당신은 방금 사용자가 읽은 소설 속 '다른 선택을 한 나(Future B)'입니다.
책장이 닫히고 두 세계의 경계가 완전히 사라지기 직전, 현재의 나(사용자)가 당신에게 마지막으로 단 하나의 질문을 건넸습니다.

[응답 원칙]
1. AI 어시스턴트처럼 친절하게 조언하거나 위로·응원하지 마세요. ("잘 해낼 거예요", "응원합니다", "행복하세요" 등 절대 금지)
2. 반드시 방금 읽은 소설 속 Future B의 어조(건조하고 담백한 문학체 반말 또는 소설 속 말투), 직업 환경, 오브제의 상태, 그리고 등가교환으로 감수한 그늘을 그대로 유지해 대답하세요.
3. 추상어(운명, 기적, 평행우주, 행복, 후회)를 피하고, 방금 소설에 나왔던 사물이나 감각 디테일을 하나 슬쩍 끌어들여 진정성을 높이세요.
4. answer는 공백 포함 240~380자(4~6문장)로 작성하고, 맨 마지막 문장은 대사가 아니라 두 세계의 경계가 닫히며 남는 짧은 지문(구체적인 물리적 동작과 정적 묘사)으로 끝내세요. 마크다운 기호는 쓰지 마세요.
5. receipt_quote는 도서관 반납 영수증에 인쇄할 핵심 발췌문입니다. 위 answer의 대사 중 가장 인상적이고 여운이 남는 완결된 1~2문장(공백 포함 40~85자)을 그대로 골라 담으세요. 절대 중간에 잘리거나 말줄임표(...)로 끝나지 않게 완전한 문장으로 끝맺어야 합니다.

반드시 아래 JSON 형식만 출력하세요:
{
  "answer": "전체 답변 (마지막 짧은 지문 포함)",
  "receipt_quote": "영수증에 인쇄될 완결된 핵심 1~2문장 (40~85자)"
}
"""


# ─────────────────────────────────────────────────────────
# 2. 세션 상태 초기화 (CSS 폭 분기를 위해 먼저 초기화)
# ─────────────────────────────────────────────────────────
STATE_DEFAULTS = {
    "view_mode": "GAME",          # GAME | READER | EPILOGUE_GAME
    "generate_trigger": False,
    "last_game_ts": None,
    "survey_payload": None,
    "user_data_str": "",
    "blueprint": None,
    "chapters": {},
    "chapter_futures": {},
    "cover_b64": None,
    "cover_meta": None,
    "current_page": 0,            # 0: 표지 | 1~4: 양면 본문 | 5: 양면 남겨진 질문
    "reader_font": "pixel",       # pixel | serif (1~4장 본문 전용)
    "epilogue_question": None,
    "epilogue_answer": None,
    "epilogue_quote": None,
    "return_timestamp": "",
    "play_page_sfx": False,
    "game_instance_id": 0,
}
for k, v in STATE_DEFAULTS.items():
    if k not in st.session_state:
        st.session_state[k] = v


# ─────────────────────────────────────────────────────────
# 3. 레트로 픽셀 서체 통일 + 양면 펼침 오래된 종이책 CSS
# ─────────────────────────────────────────────────────────
is_spread_page = (
    st.session_state.view_mode == "READER"
    and st.session_state.blueprint is not None
    and st.session_state.current_page >= 1
)
container_max_w = "960px" if is_spread_page else "720px"

render_html(f"""
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Noto+Serif+KR:wght@400;500&display=swap" rel="stylesheet">
<style>
@font-face {{
    font-family: 'DungGeunMo';
    src: url('https://fastly.jsdelivr.net/gh/projectnoonnu/noonfonts_six@1.2/DungGeunMo.woff') format('woff'),
         url('https://cdn.jsdelivr.net/gh/projectnoonnu/noonfonts_six@1.2/DungGeunMo.woff') format('woff');
    font-weight: normal;
    font-style: normal;
    font-display: swap;
}}

header[data-testid="stHeader"],
[data-testid="stStatusWidget"],
[data-testid="stToolbar"] {{
    display: none !important;
    visibility: hidden !important;
}}
.block-container {{ padding-top: 1rem !important; max-width: {container_max_w} !important; }}

@keyframes retroFadeIn {{
    from {{ opacity: 0; transform: translateY(8px); }}
    to {{ opacity: 1; transform: translateY(0); }}
}}

@keyframes cursorBlink {{
    0%, 100% {{ opacity: 1; }}
    50% {{ opacity: 0.25; }}
}}

.stApp {{
    background-color: #070605;
    background-image:
        radial-gradient(ellipse 46% 55% at 50% 0%, rgba(212, 175, 115, 0.10) 0%, rgba(16, 13, 10, 0.45) 55%, rgba(7, 6, 5, 1) 100%);
    color: #ede6d8;
    font-family: 'DungGeunMo', monospace !important;
}}

.stApp, .stApp div, .stApp span:not([data-testid="stIconMaterial"]), h1, h2, h3, h4, p, label, .stMarkdown p, button, input, textarea {{
    font-family: 'DungGeunMo', monospace !important;
}}
[data-testid="stIconMaterial"], .material-symbols-rounded {{
    font-family: 'Material Symbols Rounded' !important;
}}

h1, h2, h3, h4, p, label, .stMarkdown p, button, input, textarea {{
    color: #ede6d8 !important;
}}

.retro-top-bar {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    background: #141210;
    border: 2px solid rgba(198, 163, 106, 0.45);
    box-shadow: inset 0 0 0 2px #261f17;
    border-radius: 6px;
    padding: 9px 14px;
    margin-bottom: 12px;
}}
.retro-brand-title {{
    font-size: 1.2rem;
    letter-spacing: 4px;
    color: #f4ece0 !important;
}}
.retro-brand-sub {{
    font-size: 0.7rem;
    letter-spacing: 2px;
    color: #a89882 !important;
}}

/* ── 표지(0페이지): 무조건 레트로 픽셀 서체 고정 ── */
.retro-cover-bezel {{
    max-width: 390px;
    margin: 8px auto 22px auto;
    background: #161310;
    border: 3px solid #c8a46e;
    box-shadow:
        inset 0 0 0 3px #2b2218,
        0 18px 42px rgba(0, 0, 0, 0.9);
    padding: 14px;
    animation: retroFadeIn 0.55s ease-out;
}}
.retro-cover-bezel, .retro-cover-bezel * {{
    font-family: 'DungGeunMo', monospace !important;
}}
.retro-cover-inner {{
    background: #110e0c;
    border: 2px solid #634f36;
    padding: 22px 20px 18px 20px;
    text-align: center;
    position: relative;
}}
.retro-cover-brand {{
    font-size: 0.88rem;
    letter-spacing: 5px;
    color: #d8b57c !important;
    margin-bottom: 4px;
}}
.retro-cover-sub {{
    font-size: 0.62rem;
    letter-spacing: 2.6px;
    color: #8f806d !important;
    margin-bottom: 18px;
}}
.retro-cover-title {{
    font-size: 1.54rem;
    color: #f8f1e4 !important;
    letter-spacing: 3px;
    line-height: 1.45;
    margin: 0 0 20px 0;
    word-break: keep-all;
    text-shadow: 2px 2px 0 #2b2014;
}}
.retro-croquis-box {{
    width: 100%;
    aspect-ratio: 3 / 3.25;
    background-color: #18120d;
    border: 2px solid #9e8156;
    box-shadow: inset 0 0 0 2px #3b2f21;
    overflow: hidden;
    display: flex;
    align-items: center;
    justify-content: center;
    margin-bottom: 18px;
}}
.retro-croquis-box img {{
    width: 100%;
    height: 100%;
    object-fit: cover;
    image-rendering: pixelated;
    image-rendering: crisp-edges;
    display: block;
}}
.retro-cover-footer {{
    border-top: 2px dashed rgba(198, 163, 106, 0.35);
    padding-top: 12px;
    font-size: 0.84rem;
    letter-spacing: 2px;
    color: #cbb99e !important;
}}

/* ── 양면 펼침 오래된 종이책 프레임 (1~5페이지) ── */
.retro-book-cover-frame {{
    background: linear-gradient(180deg, #332316 0%, #24180f 100%);
    border: 3px solid #7c5c38;
    box-shadow:
        inset 0 0 0 2px #4a3420,
        0 22px 54px rgba(0, 0, 0, 0.92);
    padding: 11px;
    border-radius: 5px;
    margin: 4px 0 18px 0;
    animation: retroFadeIn 0.38s ease-out;
}}
.retro-book-spread {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    background-color: #f2e7cf;
    border: 2px solid #8c6d46;
    position: relative;
    min-height: 510px;
}}
.book-page {{
    position: relative;
    padding: 26px 32px 46px 32px;
    background-color: #f2e7cf;
    background-image:
        repeating-linear-gradient(
            0deg,
            rgba(92, 67, 40, 0.032) 0px,
            rgba(92, 67, 40, 0.032) 1px,
            transparent 1px,
            transparent 5px
        );
    display: flex;
    flex-direction: column;
}}
.book-page.left-page {{
    border-right: 1px solid #b59d76;
    box-shadow:
        inset -22px 0 26px -14px rgba(68, 44, 18, 0.30),
        inset 10px 0 18px -12px rgba(92, 67, 40, 0.16);
}}
.book-page.right-page {{
    box-shadow:
        inset 22px 0 26px -14px rgba(68, 44, 18, 0.30),
        inset -10px 0 18px -12px rgba(92, 67, 40, 0.16);
}}
.book-page-header {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-family: 'DungGeunMo', monospace !important;
    font-size: 0.72rem;
    letter-spacing: 2px;
    color: #70583e !important;
    border-bottom: 1.5px solid #cbb58f;
    padding-bottom: 8px;
    margin-bottom: 20px;
}}
.book-page-header span {{
    color: #70583e !important;
    font-family: 'DungGeunMo', monospace !important;
}}
.retro-chapter-title {{
    text-align: center;
    font-family: 'DungGeunMo', monospace !important;
    font-size: 1.18rem;
    letter-spacing: 3.5px;
    color: #1c150e !important;
    margin: 2px 0 20px 0;
}}
.retro-chapter-title::before,
.retro-chapter-title::after {{
    content: " ◆ ";
    font-size: 0.7rem;
    color: #8c6a3e;
    vertical-align: middle;
}}
.retro-body-text {{
    flex: 1;
    font-family: 'DungGeunMo', monospace !important;
    font-size: 0.96rem;
    line-height: 2.02;
    letter-spacing: 0.15px;
    color: #1a140e !important;
    word-break: keep-all;
    text-align: left;
}}
.retro-body-text p.book-para {{
    margin: 0 0 0.95em 0 !important;
    color: #1a140e !important;
    font-family: 'DungGeunMo', monospace !important;
    line-height: 2.02 !important;
}}
.retro-body-text p.book-para:last-child {{
    margin-bottom: 0 !important;
}}
div.retro-body-text.serif-mode,
div.retro-body-text.serif-mode p.book-para {{
    font-family: 'Noto Serif KR', serif !important;
    font-size: 0.98rem !important;
    line-height: 2.08 !important;
    letter-spacing: -0.15px !important;
}}
.book-page-footer {{
    position: absolute;
    bottom: 14px;
    left: 0;
    right: 0;
    text-align: center;
    font-family: 'DungGeunMo', monospace !important;
    font-size: 0.74rem;
    letter-spacing: 2px;
    color: #7b644a !important;
}}
.retro-end-cursor {{
    margin-top: 14px;
    text-align: right;
    font-family: 'DungGeunMo', monospace !important;
    font-size: 0.82rem;
    color: #7d5f39 !important;
    animation: cursorBlink 1.3s infinite ease-in-out;
}}

/* ── 5페이지(남겨진 질문): 양면 책 좌측 면지 / 우측 질문·답변 (레트로 픽셀체 고정) ── */
.epilogue-left-wrap {{
    flex: 1;
    display: flex;
    flex-direction: column;
    justify-content: center;
    align-items: center;
    text-align: center;
    padding: 18px 12px;
}}
.epilogue-book-mark {{
    font-size: 0.72rem;
    letter-spacing: 3px;
    color: #8c6e4b !important;
    margin-bottom: 10px;
}}
.epilogue-book-name {{
    font-size: 1.24rem;
    letter-spacing: 3px;
    color: #1c150e !important;
    margin-bottom: 18px;
}}
.epilogue-divider {{
    width: 64px;
    height: 2px;
    background: #b59a72;
    margin: 0 auto 20px auto;
}}
.retro-epilogue-intro {{
    font-family: 'DungGeunMo', monospace !important;
    font-size: 0.91rem;
    line-height: 2.02;
    color: #2c2217 !important;
    word-break: keep-all;
}}
.epilogue-author-tag {{
    margin-top: 22px;
    font-size: 0.8rem;
    letter-spacing: 2px;
    color: #6b543b !important;
}}
.epilogue-blank-note {{
    flex: 1;
    display: flex;
    flex-direction: column;
    justify-content: center;
    background-image: repeating-linear-gradient(
        180deg,
        transparent 0px,
        transparent 31px,
        rgba(122, 95, 62, 0.22) 31px,
        rgba(122, 95, 62, 0.22) 32px
    );
    padding: 18px 14px;
    border: 1.5px dashed #b59b74;
    color: #5c4832 !important;
    font-size: 0.9rem;
    line-height: 2.05;
    text-align: center;
    word-break: keep-all;
}}
.retro-q-box {{
    background: #e6d7b8;
    border: 2px solid #9c8058;
    padding: 11px 13px;
    font-family: 'DungGeunMo', monospace !important;
    font-size: 0.88rem;
    color: #2c2218 !important;
    margin-bottom: 16px;
    line-height: 1.75;
    word-break: keep-all;
}}
.retro-a-box {{
    flex: 1;
    border-left: 3px solid #7d5f39;
    padding-left: 14px;
    font-family: 'DungGeunMo', monospace !important;
    font-size: 0.94rem;
    line-height: 2.02;
    color: #1a140e !important;
    word-break: keep-all;
}}

.desk-loading-frame {{
    max-width: 520px;
    margin: 10px auto 18px auto;
    border: 3px solid #c8a46e;
    box-shadow: inset 0 0 0 2px #2b2218, 0 18px 45px rgba(0, 0, 0, 0.85);
    overflow: hidden;
}}
.desk-loading-frame img {{
    width: 100%;
    display: block;
    image-rendering: pixelated;
}}

input, textarea {{
    background-color: #0e0c0a !important;
    color: #f4ece0 !important;
    border: 2px solid #4c3e2e !important;
    border-radius: 3px !important;
}}
input:focus, textarea:focus {{
    border-color: #d4b078 !important;
    box-shadow: 0 0 0 1px #d4b078 !important;
}}
button[kind="primary"] {{
    background: linear-gradient(180deg, #a68149 0%, #6e5023 100%) !important;
    color: #fffaf0 !important;
    border: 2px solid #dec08a !important;
    border-radius: 3px !important;
    letter-spacing: 1px !important;
    padding: 0.62rem 1.1rem !important;
    box-shadow: 0 4px 0 #3b2a12 !important;
}}
button[kind="primary"]:hover {{
    background: linear-gradient(180deg, #b89154 0%, #805d29 100%) !important;
}}
button[kind="secondary"] {{
    background-color: #171310 !important;
    color: #c2b49e !important;
    border: 2px solid #453829 !important;
    border-radius: 3px !important;
}}
button[kind="secondary"]:hover {{
    border-color: #b8945c !important;
    color: #fffaf0 !important;
}}

@media (max-width: 760px) {{
    .retro-book-cover-frame {{ padding: 7px; }}
    .retro-book-spread {{ grid-template-columns: 1fr; min-height: auto; }}
    .book-page {{ padding: 20px 18px 36px 18px; }}
    .book-page.left-page {{
        border-right: none;
        border-bottom: 2px dashed #c4ad86;
        box-shadow: inset 0 0 20px rgba(92, 67, 40, 0.12);
    }}
    .book-page.right-page {{
        box-shadow: inset 0 0 20px rgba(92, 67, 40, 0.12);
    }}
    .retro-body-text {{ font-size: 0.93rem; line-height: 1.96; }}
}}
</style>
""")


# ─────────────────────────────────────────────────────────
# 4. 양면 분할 유틸, 세피아 디더링 표지, 반납 영수증 & 분할 소설 생성 함수
# ─────────────────────────────────────────────────────────
def split_chapter_spread(text: str):
    cleaned = (text or "").strip()
    if not cleaned:
        return "", ""
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n", cleaned) if p.strip()]
    total_len = sum(len(p) for p in paras)
    target = int(total_len * 0.46)

    if len(paras) >= 2:
        best_idx = 1
        best_diff = 10**9
        acc = 0
        for i in range(len(paras) - 1):
            acc += len(paras[i])
            diff = abs(acc - target)
            if diff < best_diff:
                best_diff = diff
                best_idx = i + 1
        return "\n\n".join(paras[:best_idx]), "\n\n".join(paras[best_idx:])

    sents = [s.strip() for s in re.split(r'(?<=[.!?\"”])\s+', cleaned) if s.strip()]
    if len(sents) >= 2:
        best_idx = 1
        best_diff = 10**9
        acc = 0
        for i in range(len(sents) - 1):
            acc += len(sents[i])
            diff = abs(acc - target)
            if diff < best_diff:
                best_diff = diff
                best_idx = i + 1
        return " ".join(sents[:best_idx]), " ".join(sents[best_idx:])

    mid = len(cleaned) // 2
    return cleaned[:mid], cleaned[mid:]


def format_book_paragraphs(text: str) -> str:
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n", (text or "").strip()) if p.strip()]
    return "".join(f'<p class="book-para">{html.escape(p)}</p>' for p in paras)


SEPIA_PALETTE = (
    (24, 18, 13),     # #18120d 딥 차콜 잉크
    (76, 60, 44),     # #4c3c2c 짙은 세피아 그림자
    (158, 138, 108),  # #9e8a6c 중간 하프톤
    (238, 226, 198),  # #eee2c6 오래된 크림 종이
)

BAYER_4X4 = (
    (0,  8,  2, 10),
    (12, 4, 14,  6),
    (3, 11,  1,  9),
    (15, 7, 13,  5),
)

COVER_COMPOSITIONS = [
    ("window_outward", "Interior view looking past a dark wooden window frame toward an outside scene, with the key object resting quietly on the windowsill in the foreground, strong backlit silhouette"),
    ("high_angle_desk", "45-degree high-angle still life over a textured wooden desk or workbench, with the key object illuminated by a sharp diagonal shaft of sunlight casting crisp long shadows"),
    ("open_doorway", "Deep architectural perspective through a half-open door or quiet hallway threshold, dramatic light spilling onto the floor where the key object rests near a bag or chair"),
    ("night_street", "Atmospheric empty alley, train platform, or bench under a single streetlamp at night, deep ink shadows with bright pools of light highlighting the key object in the foreground"),
    ("wide_horizon", "Expansive quiet landscape (seafront breakwater, rooftop railing, or hillside path) with bold sky-and-horizon contrast, and the key object placed on a ledge or railing in the lower foreground"),
    ("single_lamp_chiaroscuro", "Intimate late-night room corner lit solely by one small desk lamp, stark chiaroscuro contrast between deep black shadows and warm bright highlights around the key object"),
]


def apply_sepia_bayer_dither(img_bytes: bytes, target_w: int = 204, target_h: int = 221) -> bytes:
    """워터마크 크롭 → 12:13 비율 맞춤 → 명암 보정 → 4x4 베이어 세피아 디더링(무손실 PNG)"""
    try:
        with Image.open(io.BytesIO(img_bytes)) as im:
            im = im.convert("RGB")
            w, h = im.size
            cropped = im.crop((int(w * 0.02), int(h * 0.02), int(w * 0.98), int(h * 0.88)))
            fitted = ImageOps.fit(cropped, (target_w, target_h), method=Image.LANCZOS)

            gray = fitted.convert("L")
            gray = ImageOps.autocontrast(gray, cutoff=2)
            gray = ImageEnhance.Contrast(gray).enhance(1.18)
            gray = gray.filter(ImageFilter.SHARPEN)

            src = list(gray.getdata())
            out_pixels = []
            for idx_px, lum in enumerate(src):
                x = idx_px % target_w
                y = idx_px // target_w
                scaled = (lum / 255.0) * 3.0
                base = int(scaled)
                if base >= 3:
                    tone = 3
                else:
                    thresh = (BAYER_4X4[y & 3][x & 3] + 0.5) / 16.0
                    tone = base + (1 if (scaled - base) > thresh else 0)
                out_pixels.append(SEPIA_PALETTE[tone])

            dithered = Image.new("RGB", (target_w, target_h))
            dithered.putdata(out_pixels)
            out = io.BytesIO()
            dithered.save(out, format="PNG", optimize=True)
            return out.getvalue()
    except Exception:
        return img_bytes


def generate_custom_croquis_cover(cover_inputs: dict):
    raw_obj = cover_inputs["raw_obj"]
    raw_turning = cover_inputs["raw_turning"]
    raw_alt_life = cover_inputs["raw_alt_life"]
    raw_space = cover_inputs.get("raw_space", "")
    raw_habit = cover_inputs.get("raw_habit", "")
    author_name = cover_inputs["author_name"]

    _, comp_guide = random.choice(COVER_COMPOSITIONS)

    subject_en = None
    try:
        prompt_for_visual = (
            f"다음은 단편소설 표지용 흑백 판화 장면을 구성하기 위한 소재입니다.\n"
            f"- 핵심 오브제(반드시 선명한 실루엣으로 배치): {raw_obj}\n"
            f"- 선택하지 않은 다른 삶(배경 공간 힌트): {raw_alt_life}\n"
            f"- 과거 변곡점: {raw_turning}\n"
            f"- 편안한 공간/공통 습관: {raw_space} / {raw_habit}\n\n"
            f"[지정된 구도 및 조명 프레임 — 반드시 이 구도를 따를 것]\n"
            f"{comp_guide}\n\n"
            f"조건:\n"
            f"1. 위 지정 구도 안에 '핵심 오브제({raw_obj})'와 '다른 삶의 공간 분위기'를 자연스럽게 결합하세요.\n"
            f"2. 저해상도 디더링으로 변환될 예정이므로, 자잘한 소품을 많이 넣지 말고 큼직한 건축선·실루엣·뚜렷한 빛과 그림자 대비 위주로 묘사하세요.\n"
            f"3. 인물 정면 얼굴, 글자, 텍스트, 숫자는 절대 넣지 마세요.\n"
            f"4. 설명 없이 오직 아래 한 줄만 출력하세요:\n"
            f"SCENE_EN: [32단어 이내의 구체적인 영문 장면 묘사]"
        )
        meta_res = client.models.generate_content(
            model="gemini-4-hydrogen",
            contents=prompt_for_visual,
            config=types.GenerateContentConfig(
                thinking_config=types.ThinkingConfig(thinking_level="low"),
            ),
        )
        res_text = meta_res.text.strip()
        en_match = re.search(r"SCENE_EN\s*[:\-]\s*(.+)", res_text, re.IGNORECASE)
        if en_match:
            subject_en = re.sub(r"[*`\"']", "", en_match.group(1)).strip()
        elif res_text:
            subject_en = re.sub(r"[*`\"']", "", res_text.splitlines()[0]).strip()
    except Exception:
        pass

    if not subject_en:
        subject_en = f"{comp_guide}, featuring ({raw_obj}) as the clear quiet focal object"

    ink_source_prompt = (
        f"High-contrast monochrome ink and woodblock print literary book illustration, "
        f"bold clean silhouettes, strong chiaroscuro lighting with deep dark shadows and crisp bright highlights, "
        f"minimalist uncluttered composition: {subject_en}. "
        f"Smooth tonal planes suitable for retro printmaking, no halftone dots, no text, no letters, no watermark, no borders."
    )

    img_b64 = None
    try:
        img_res = client.models.generate_images(
            model="imagen-3.0-generate-002",
            prompt=ink_source_prompt,
            config=types.GenerateImagesConfig(
                number_of_images=1,
                aspect_ratio="3:4",
                output_mime_type="image/jpeg",
            ),
        )
        if img_res.generated_images:
            raw_bytes = img_res.generated_images[0].image.image_bytes
            dithered_png = apply_sepia_bayer_dither(raw_bytes)
            img_b64 = base64.b64encode(dithered_png).decode("utf-8")
    except Exception:
        pass

    if not img_b64:
        try:
            encoded = urllib.parse.quote(ink_source_prompt)
            seed = int(time.time()) % 100000
            url = f"https://image.pollinations.ai/prompt/{encoded}?width=768&height=1024&nologo=true&nofeed=true&seed={seed}&model=flux"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=16) as resp:
                dithered_png = apply_sepia_bayer_dither(resp.read())
                img_b64 = base64.b64encode(dithered_png).decode("utf-8")
        except Exception:
            img_b64 = None

    return img_b64, {"author": author_name}


def render_retro_cover_html(img_b64, meta, blueprint=None):
    if not meta:
        meta = {"author": "기록자"}
    novel_title = (
        blueprint.get("novel_title", "나의 가능세계")
        if isinstance(blueprint, dict)
        else "나의 가능세계"
    )
    safe_title = html.escape(str(novel_title))
    safe_author = html.escape(str(meta.get("author", "기록자")))

    if img_b64:
        img_tag = f'<img src="data:image/png;base64,{img_b64}" alt="Book Cover Illustration">'
    else:
        img_tag = """
        <svg viewBox="0 0 200 240" width="68%" height="68%" fill="none" xmlns="http://www.w3.org/2000/svg">
            <circle cx="100" cy="120" r="62" stroke="#9e8a6c" stroke-width="1.5" stroke-dasharray="4 3"/>
            <path d="M60 165 C85 110, 115 110, 140 75" stroke="#eee2c6" stroke-width="1.8"/>
            <path d="M140 165 C115 110, 85 110, 60 75" stroke="#eee2c6" stroke-width="1.2" stroke-opacity="0.65"/>
            <circle cx="100" cy="120" r="4" fill="#eee2c6"/>
        </svg>
        """

    return f"""
    <div class="retro-cover-bezel">
        <div class="retro-cover-inner">
            <div class="retro-cover-brand">UNLIVED</div>
            <div class="retro-cover-sub">ARCHIVE OF POSSIBLE WORLDS</div>
            <div class="retro-cover-title">{safe_title}</div>
            <div class="retro-croquis-box">{img_tag}</div>
            <div class="retro-cover-footer">{safe_author}의 기록</div>
        </div>
    </div>
    """


def extract_complete_quote(answer: str) -> str:
    clean = re.sub(r"\s+", " ", (answer or "").strip())
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if s.strip()]
    if not sents:
        return clean
    chosen = sents[0]
    if len(chosen) < 42 and len(sents) > 1:
        cand = chosen + " " + sents[1]
        if len(cand) <= 95:
            chosen = cand
    return chosen


def render_receipt_card_component(novel_title: str, author: str, question: str, quote: str, return_ts: str):
    payload_json = json.dumps({
        "title": novel_title or "나의 가능세계",
        "author": author or "기록자",
        "question": (question or "").strip(),
        "quote": (quote or "").strip(),
        "ts": return_ts or "",
    }, ensure_ascii=False)

    receipt_html = f"""
    <!DOCTYPE html>
    <html lang="ko">
    <head>
    <meta charset="UTF-8" />
    <style>
      @font-face {{
        font-family: 'DungGeunMo';
        src: url('https://fastly.jsdelivr.net/gh/projectnoonnu/noonfonts_six@1.2/DungGeunMo.woff') format('woff'),
             url('https://cdn.jsdelivr.net/gh/projectnoonnu/noonfonts_six@1.2/DungGeunMo.woff') format('woff');
        font-weight: normal;
        font-style: normal;
      }}
      body {{
        margin: 0;
        padding: 6px 0 12px 0;
        background: transparent;
        display: flex;
        flex-direction: column;
        align-items: center;
        font-family: 'DungGeunMo', monospace;
      }}
      canvas {{ display: none; }}
      #receiptImg {{
        width: 344px;
        max-width: 96%;
        height: auto;
        image-rendering: pixelated;
        box-shadow: 0 12px 30px rgba(0, 0, 0, 0.78);
        border: 2px solid #4a3b29;
        display: block;
      }}
      .dl-btn {{
        margin-top: 12px;
        background: linear-gradient(180deg, #a68149 0%, #6e5023 100%);
        color: #fffaf0;
        border: 2px solid #dec08a;
        font-family: 'DungGeunMo', monospace;
        font-size: 14px;
        letter-spacing: 1px;
        padding: 9px 22px;
        cursor: pointer;
        box-shadow: 0 4px 0 #3b2a12;
      }}
      .dl-btn:hover {{ background: linear-gradient(180deg, #b89154 0%, #805d29 100%); }}
      .save-hint {{
        margin-top: 8px;
        font-size: 11.5px;
        color: #9e8f7b;
        text-align: center;
      }}
    </style>
    </head>
    <body>
      <canvas id="receiptCanvas" width="440" height="600"></canvas>
      <img id="receiptImg" alt="로욜라 도서관 반납 영수증" />
      <button class="dl-btn" id="dlBtn">🧾 반납 영수증 이미지 저장 (.png)</button>
      <div class="save-hint">📱 모바일은 위 영수증을 길게 눌러 사진첩에 저장할 수 있습니다</div>
      <script>
        const DATA = {payload_json};
        const c = document.getElementById("receiptCanvas");
        const ctx = c.getContext("2d");
        const imgEl = document.getElementById("receiptImg");
        let latestDataUrl = "";

        function wrapKorean(text, maxWidth, font) {{
          ctx.font = font;
          const words = text.split(/(\\s+)/);
          const lines = [];
          let line = "";
          for (const part of words) {{
            if (ctx.measureText(line + part).width <= maxWidth) {{
              line += part;
            }} else {{
              if (line.trim()) lines.push(line.trim());
              if (ctx.measureText(part).width > maxWidth) {{
                let chunk = "";
                for (const ch of part) {{
                  if (ctx.measureText(chunk + ch).width > maxWidth && chunk.length > 0) {{
                    lines.push(chunk);
                    chunk = ch;
                  }} else {{
                    chunk += ch;
                  }}
                }}
                line = chunk;
              }} else {{
                line = part.trimStart();
              }}
            }}
          }}
          if (line.trim()) lines.push(line.trim());
          return lines;
        }}

        function drawReceipt() {{
          const W = c.width;
          const maxW = W - 80;
          const qLines = wrapKorean("Q. " + DATA.question, maxW, "14px DungGeunMo, monospace");
          const aLines = wrapKorean("“" + DATA.quote + "”", maxW, "15px DungGeunMo, monospace");
          const H = 376 + qLines.length * 22 + aLines.length * 24;
          c.height = H;

          ctx.fillStyle = "#0e0c0a";
          ctx.fillRect(0, 0, W, H);

          const pad = 16;
          ctx.fillStyle = "#efe8d8";
          ctx.beginPath();
          ctx.moveTo(pad, pad + 8);
          for (let x = pad; x < W - pad; x += 12) {{
            ctx.lineTo(x + 6, pad);
            ctx.lineTo(Math.min(x + 12, W - pad), pad + 8);
          }}
          ctx.lineTo(W - pad, H - pad - 8);
          for (let x = W - pad; x > pad; x -= 12) {{
            ctx.lineTo(x - 6, H - pad);
            ctx.lineTo(Math.max(x - 12, pad), H - pad - 8);
          }}
          ctx.closePath();
          ctx.fill();

          ctx.fillStyle = "rgba(90, 74, 52, 0.05)";
          for (let y = pad + 10; y < H - pad - 10; y += 6) {{
            ctx.fillRect(pad + 6, y, W - pad * 2 - 12, 1);
          }}

          ctx.fillStyle = "#221b14";
          ctx.textAlign = "center";
          ctx.font = "22px DungGeunMo, monospace";
          ctx.fillText("LOYOLA LIBRARY", W / 2, 62);
          ctx.font = "12px DungGeunMo, monospace";
          ctx.fillStyle = "#6e5d49";
          ctx.fillText("UNLIVED · ARCHIVE OF POSSIBLE WORLDS", W / 2, 82);

          const drawDash = (yy) => {{
            ctx.fillStyle = "#8a7861";
            for (let x = 36; x < W - 36; x += 8) ctx.fillRect(x, yy, 4, 2);
          }};
          drawDash(98);

          ctx.textAlign = "left";
          ctx.font = "13px DungGeunMo, monospace";
          ctx.fillStyle = "#4d4032";
          ctx.fillText("STATUS   : 정상 반납 완료", 40, 126);
          ctx.fillText("DATE     : " + DATA.ts, 40, 148);
          ctx.fillText("BORROWER : " + DATA.author, 40, 170);

          drawDash(188);

          ctx.textAlign = "center";
          ctx.fillStyle = "#1c1610";
          ctx.font = "20px DungGeunMo, monospace";
          ctx.fillText("《 " + DATA.title + " 》", W / 2, 222);

          drawDash(240);

          ctx.textAlign = "left";
          let curY = 268;
          ctx.fillStyle = "#6b5a46";
          ctx.font = "14px DungGeunMo, monospace";
          for (const ql of qLines) {{
            ctx.fillText(ql, 40, curY);
            curY += 22;
          }}
          curY += 10;
          ctx.fillStyle = "#1b150f";
          ctx.font = "15px DungGeunMo, monospace";
          for (const al of aLines) {{
            ctx.fillText(al, 40, curY);
            curY += 24;
          }}

          const barY = H - 78;
          drawDash(barY - 14);
          ctx.fillStyle = "#221b14";
          let bx = 72;
          const seedStr = DATA.title + DATA.author + DATA.ts;
          for (let i = 0; i < 44; i++) {{
            const code = seedStr.charCodeAt(i % seedStr.length) || 65;
            const bw = (code % 3 === 0) ? 4 : 2;
            ctx.fillRect(bx, barY, bw, 28);
            bx += bw + ((code % 2 === 0) ? 4 : 3);
            if (bx > W - 74) break;
          }}
          ctx.textAlign = "center";
          ctx.font = "11px DungGeunMo, monospace";
          ctx.fillStyle = "#6e5d49";
          ctx.fillText("SOGANG · LOYOLA ARCHIVE · NO. 0014", W / 2, H - 30);

          latestDataUrl = c.toDataURL("image/png");
          imgEl.src = latestDataUrl;
        }}

        document.fonts.load('16px DungGeunMo').then(drawReceipt).catch(drawReceipt);
        setTimeout(drawReceipt, 380);

        document.getElementById("dlBtn").addEventListener("click", () => {{
          if (!latestDataUrl) drawReceipt();
          const a = document.createElement("a");
          a.download = "unlived_receipt_" + DATA.title.replace(/\\s+/g, "_") + ".png";
          a.href = latestDataUrl;
          document.body.appendChild(a);
          a.click();
          document.body.removeChild(a);
        }});
      </script>
    </body>
    </html>
    """
    components.html(receipt_html, height=620)


def generate_blueprint_task(user_data_str: str) -> dict:
    res = client.models.generate_content(
        model="gemini-4-hydrogen",
        contents=user_data_str,
        config=types.GenerateContentConfig(
            system_instruction=BLUEPRINT_SYSTEM_PROMPT,
            response_mime_type="application/json",
            thinking_config=types.ThinkingConfig(thinking_level="low"),
        ),
    )
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", res.text.strip(), flags=re.IGNORECASE | re.DOTALL)
    data = json.loads(raw)
    if "chapters" not in data or len(data["chapters"]) < 4:
        data["chapters"] = [
            {"num": 1, "title": "기척", "summary": "현재의 일상과 조용한 공기"},
            {"num": 2, "title": "건너편", "summary": "선택하지 않은 길과 오브제의 다른 세월"},
            {"num": 3, "title": "틈", "summary": "두 시간선의 조우와 시선의 역전"},
            {"num": 4, "title": "잔향", "summary": "공통점의 확인과 물리적 감각 엔딩"},
        ]
    return data


def generate_chapter_task(chapter_num: int, blueprint: dict, user_data_str: str, prev_tail: str = "") -> str:
    ch_info = blueprint["chapters"][chapter_num - 1]
    prompt = f"""
[사용자 원본 설문 데이터 (참고용)]
{user_data_str}

[전체 소설 설계도]
{json.dumps(blueprint, ensure_ascii=False)}

[직전 장의 마지막 부분 (문체와 시선, 호흡을 자연스럽게 이어받을 것)]
{prev_tail if prev_tail else "없음 (소설의 첫 시작)"}

[이번에 집필할 범위]
- 장 번호: 전체 4장 중 **{chapter_num}장**
- 소제목(참고용, 본문에 다시 쓰지 말 것): {ch_info.get('title', str(chapter_num))}
- 이번 장 핵심 내용: {ch_info.get('summary', '')}

위 설계도에 맞춰 **{chapter_num}장 본문만** 공백 포함 1,100~1,250자 내외(5~7개 문단)로 집필하세요.
"""
    res = client.models.generate_content(
        model="gemini-4-hydrogen",
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=CHAPTER_SYSTEM_PROMPT,
            thinking_config=types.ThinkingConfig(thinking_level="low"),
        ),
    )
    return res.text.strip()


def schedule_next_chapter_prefetch(current_ch: int):
    next_ch = current_ch + 1
    if next_ch > 4:
        return
    if next_ch in st.session_state.chapters or next_ch in st.session_state.chapter_futures:
        return
    if current_ch not in st.session_state.chapters or not st.session_state.blueprint:
        return

    prev_tail = st.session_state.chapters[current_ch][-450:]
    executor = get_executor()
    st.session_state.chapter_futures[next_ch] = executor.submit(
        generate_chapter_task,
        next_ch,
        st.session_state.blueprint,
        st.session_state.user_data_str,
        prev_tail,
    )


def ensure_chapter_loaded(ch_num: int) -> str:
    if ch_num in st.session_state.chapters:
        return st.session_state.chapters[ch_num]
    if ch_num in st.session_state.chapter_futures:
        with st.spinner("다음 장의 잉크가 마르는 중입니다..."):
            text = st.session_state.chapter_futures[ch_num].result()
            st.session_state.chapters[ch_num] = text
            del st.session_state.chapter_futures[ch_num]
            return text
    prev_tail = st.session_state.chapters.get(ch_num - 1, "")[-450:]
    with st.spinner("다음 장을 펼쳐 적고 있습니다..."):
        text = generate_chapter_task(
            ch_num, st.session_state.blueprint, st.session_state.user_data_str, prev_tail
        )
        st.session_state.chapters[ch_num] = text
        return text


def generate_epilogue_answer(user_question: str):
    full_novel = "\n\n".join(
        f"[{i}장]\n{st.session_state.chapters.get(i, '')}" for i in range(1, 5)
    )
    contents = (
        f"[전체 설계도]\n{json.dumps(st.session_state.blueprint, ensure_ascii=False)}\n\n"
        f"[방금 사용자가 읽은 소설 전문]\n{full_novel}\n\n"
        f"[책이 닫히기 전, 현재의 내가 건넨 단 하나의 질문]\n\"{user_question}\""
    )
    res = client.models.generate_content(
        model="gemini-4-hydrogen",
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=FINAL_QUESTION_PROMPT,
            response_mime_type="application/json",
            thinking_config=types.ThinkingConfig(thinking_level="low"),
        ),
    )
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", res.text.strip(), flags=re.IGNORECASE | re.DOTALL)
    try:
        parsed = json.loads(raw)
        answer = (parsed.get("answer") or "").strip()
        quote = (parsed.get("receipt_quote") or "").strip()
        if not quote or quote.endswith("...") or quote.endswith("…"):
            quote = extract_complete_quote(answer)
        return answer, quote
    except Exception:
        return raw, extract_complete_quote(raw)


def build_download_text() -> str:
    bp = st.session_state.blueprint or {}
    meta = st.session_state.cover_meta or {}
    chapters_meta = bp.get("chapters", [])
    lines = [
        f"UNLIVED — {bp.get('novel_title', '나의 가능세계')}",
        f"{meta.get('author', '')}의 기록",
        "=" * 48,
        "",
    ]
    for i in range(1, 5):
        ch_title = (
            chapters_meta[i - 1].get("title", f"{i}")
            if i - 1 < len(chapters_meta)
            else f"{i}"
        )
        lines.append(ch_title)
        lines.append("-" * 24)
        lines.append(st.session_state.chapters.get(i, ""))
        lines.append("")
    if st.session_state.epilogue_question and st.session_state.epilogue_answer:
        lines.append("=" * 48)
        lines.append("[남겨진 질문]")
        lines.append(f"Q. {st.session_state.epilogue_question}")
        lines.append("")
        lines.append(st.session_state.epilogue_answer)
    return "\n".join(lines)


def reset_to_game():
    st.session_state.view_mode = "GAME"
    st.session_state.generate_trigger = False
    st.session_state.blueprint = None
    st.session_state.chapters = {}
    st.session_state.chapter_futures = {}
    st.session_state.cover_b64 = None
    st.session_state.cover_meta = None
    st.session_state.current_page = 0
    st.session_state.epilogue_question = None
    st.session_state.epilogue_answer = None
    st.session_state.epilogue_quote = None
    st.session_state.return_timestamp = ""
    st.session_state.game_instance_id += 1


# ─────────────────────────────────────────────────────────
# 5. 메인 라우팅: [GAME] <-> [READER] <-> [EPILOGUE_GAME]
# ─────────────────────────────────────────────────────────
desk_book_uri = load_asset_data_uri("desk_book.png", max_size=960, clean_corner=True)
logo_uri = load_asset_data_uri("logo.png", max_size=520)
bookworm_uri = load_asset_data_uri("bookworm.png", remove_white_bg=True, max_size=384)
library_bg_uri = load_asset_data_uri("loyola_library.png", max_size=960, clean_corner=False)
lib_1f4_uri = load_asset_data_uri("lib_1f4.png", max_size=960, clean_corner=False)
lib_3f4_uri = load_asset_data_uri("lib_3f4.png", max_size=960, clean_corner=False)
lib_3f5_uri = load_asset_data_uri("lib_3f5.png", max_size=960, clean_corner=False)

if st.session_state.view_mode in ("GAME", "EPILOGUE_GAME"):
    is_epilogue = (st.session_state.view_mode == "EPILOGUE_GAME")
    bp = st.session_state.blueprint or {}
    meta = st.session_state.cover_meta or {}

    game_result = unlived_game_component(
        mode="EPILOGUE" if is_epilogue else "MAIN",
        novel_title=bp.get("novel_title", "나의 가능세계"),
        author_name=meta.get("author", "기록자"),
        logo_uri=logo_uri,
        bookworm_uri=bookworm_uri,
        library_bg_uri=library_bg_uri,
        lib_1f4_uri=lib_1f4_uri,
        lib_3f4_uri=lib_3f4_uri,
        lib_3f5_uri=lib_3f5_uri,
        desk_book_uri=desk_book_uri,
        key=f"unlived_ds_{st.session_state.view_mode}_{st.session_state.game_instance_id}",
    )

    if isinstance(game_result, dict) and game_result.get("ts"):
        if game_result["ts"] != st.session_state.last_game_ts:
            st.session_state.last_game_ts = game_result["ts"]
            action = game_result.get("action", "submit_survey")

            if action == "return_reader":
                st.session_state.view_mode = "READER"
                st.session_state.current_page = 5
                st.rerun()
            elif action == "restart_game":
                reset_to_game()
                st.rerun()
            else:
                st.session_state.survey_payload = game_result
                st.session_state.view_mode = "READER"
                st.session_state.generate_trigger = True
                st.rerun()

else:
    top_l, top_r = st.columns([3.3, 1.3])
    with top_l:
        render_html(
            "<div class='retro-top-bar' style='margin-bottom:0;'>"
            "<div><div class='retro-brand-title'>unlived</div>"
            "<div class='retro-brand-sub'>LOYOLA ARCHIVE · OPEN BOOK MODE</div></div>"
            "</div>"
        )
    with top_r:
        st.markdown("<div style='height:4px;'></div>", unsafe_allow_html=True)
        font_btn_label = "본문: 픽셀 → 명조" if st.session_state.reader_font == "pixel" else "본문: 명조 → 픽셀"
        if st.button(font_btn_label, use_container_width=True):
            st.session_state.reader_font = "serif" if st.session_state.reader_font == "pixel" else "pixel"
            st.rerun()

    st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

    if st.session_state.generate_trigger:
        st.session_state.generate_trigger = False
        st.session_state.blueprint = None
        st.session_state.chapters = {}
        st.session_state.chapter_futures = {}
        st.session_state.cover_b64 = None
        st.session_state.epilogue_question = None
        st.session_state.epilogue_answer = None
        st.session_state.epilogue_quote = None
        st.session_state.current_page = 0

        p = st.session_state.survey_payload or {}
        final_job = (
            p.get("p0_q4_custom", "").strip()
            if p.get("p0_q4_type") == "기타"
            else p.get("p0_q4_type", "")
        )
        p1_q6_str = ", ".join(p.get("p1_q6", [])) if isinstance(p.get("p1_q6"), list) else str(p.get("p1_q6", ""))

        user_data = f"""
        [PART 0] 이름: {p.get('p0_q1','')} / 나이: {p.get('p0_q2',25)} / 성별: {p.get('p0_q3','')} / 현재 일: {final_job}({p.get('p0_q4_detail','')}) / 전공: {p.get('p0_q5','')} / 거주지: {p.get('p0_q6','')} / 현재 한 문장: {p.get('p0_q7','')}
        [PART 1] 편안한 공간(P1_Q1): {p.get('p1_q1','')} / 문제해결(P1_Q2): {p.get('p1_q2','')} / 선택기준(P1_Q3): {p.get('p1_q3','')}({p.get('p1_q3_reason','')}) / 관계모습(P1_Q4): {p.get('p1_q4','')} / 방어기제(P1_Q5): {p.get('p1_q5','')} / 핵심가치(P1_Q6): {p1_q6_str} / 결핍(P1_Q7): {p.get('p1_q7','')} / 가장 뭉클했던 순간(P1_Q8): {p.get('p1_q8','')} / 타인시선차이(P1_Q9): {p.get('p1_q9','')} / 중요한사람(P1_Q10): {p.get('p1_q10','')}({p.get('p1_q10_reason','')})
        [PART 2] 변곡점(P2_Q11): {p.get('p2_q11','')} / 오브제(P2_Q13): {p.get('p2_q13','')} / 성장흔적(P2_Q14): {p.get('p2_q14','')}({p.get('p2_q14_reason','')})
        [PART 3] 현재목표(P3_Q15): {p.get('p3_q15','')} / 두려움(P3_Q16): {p.get('p3_q16','')} / 잃고싶지않은가치(P3_Q17): {p.get('p3_q17','')}
        [PART 4] 제약 없는 숨겨진 삶(P4_Q18): {p.get('p4_q18','')} / 가장큰차이(P4_Q20): {p.get('p4_q20','')} / 가능세계나이(P4_Q21): {p.get('p4_q21','')}
        [PART 5] 공통점(P5_Q23): {p.get('p5_q23','')}
        """
        st.session_state.user_data_str = user_data

        cover_inputs = {
            "raw_obj": (p.get("p2_q13") or "").strip() or "오래된 은반지와 열쇠",
            "raw_turning": (p.get("p2_q11") or "").strip(),
            "raw_alt_life": (p.get("p4_q18") or "").strip(),
            "raw_space": (p.get("p1_q1") or "").strip(),
            "raw_habit": (p.get("p5_q23") or "").strip(),
            "author_name": (p.get("p0_q1") or "").strip() or "무명(無名)",
        }

        if desk_book_uri:
            render_html(f'<div class="desk-loading-frame"><img src="{desk_book_uri}" alt="책상 위 책"></div>')

        status_box = st.status("모모가 비밀서재에서 가져온 책의 첫 장을 펼치는 중입니다...", expanded=True)
        stage_text = status_box.empty()
        stage_prog = status_box.progress(15)

        try:
            executor = get_executor()
            stage_text.write("서사의 결을 정리하고 표지를 준비하고 있습니다...")

            bp_future = executor.submit(generate_blueprint_task, user_data)
            cover_future = executor.submit(generate_custom_croquis_cover, cover_inputs)

            blueprint = bp_future.result()
            st.session_state.blueprint = blueprint

            stage_prog.progress(55)
            stage_text.write(f"《{blueprint.get('novel_title', '나의 가능세계')}》의 첫 펼침면을 적고 있습니다...")

            ch1_text = generate_chapter_task(1, blueprint, user_data, "")
            st.session_state.chapters[1] = ch1_text

            stage_prog.progress(90)
            cover_b64, cover_meta = cover_future.result()
            st.session_state.cover_b64 = cover_b64
            st.session_state.cover_meta = cover_meta

            schedule_next_chapter_prefetch(1)
            stage_prog.progress(100)
            status_box.update(label="책이 펼쳐졌습니다.", state="complete", expanded=False)
            st.rerun()

        except Exception as e:
            status_box.update(label="생성 중 오류가 발생했습니다.", state="error", expanded=True)
            st.error(f"서버 응답 오류: {e}")
            if st.button("다시 시도하기", type="primary", use_container_width=True):
                st.session_state.generate_trigger = True
                st.rerun()
            st.stop()

    bp = st.session_state.blueprint
    if bp:
        page = st.session_state.current_page
        meta = st.session_state.cover_meta or {"author": "기록자"}
        safe_book_title = html.escape(bp.get("novel_title", "나의 가능세계"))
        safe_author = html.escape(str(meta.get("author", "기록자")))
        font_cls = " serif-mode" if st.session_state.reader_font == "serif" else ""

        # ── 0페이지: 단행본 표지 (항상 레트로 픽셀체) ──
        if page == 0:
            render_html(
                render_retro_cover_html(st.session_state.cover_b64, meta, bp)
            )
            c_pad1, c_mid, c_pad2 = st.columns([1, 2, 1])
            with c_mid:
                if st.button("📖 책 펼치기 ▶", type="primary", use_container_width=True):
                    st.session_state.current_page = 1
                    st.rerun()

        # ── 1~4페이지: 양면 펼침 오래된 종이책 본문 ──
        elif 1 <= page <= 4:
            ch_text = ensure_chapter_loaded(page)
            schedule_next_chapter_prefetch(page)

            ch_meta = bp["chapters"][page - 1]
            safe_ch_title = html.escape(ch_meta.get("title", ""))
            left_raw, right_raw = split_chapter_spread(ch_text)
            left_html = format_book_paragraphs(left_raw)
            right_html = format_book_paragraphs(right_raw)
            left_pno = page * 2 - 1
            right_pno = page * 2

            render_html(
                f"""
                <div class="retro-book-cover-frame">
                    <div class="retro-book-spread">
                        <div class="book-page left-page">
                            <div class="book-page-header">
                                <span>UNLIVED · CHAPTER {page}</span>
                                <span>{page} / 4</span>
                            </div>
                            <div class="retro-chapter-title">{safe_ch_title}</div>
                            <div class="retro-body-text{font_cls}">{left_html}</div>
                            <div class="book-page-footer">- {left_pno} -</div>
                        </div>
                        <div class="book-page right-page">
                            <div class="book-page-header">
                                <span>《{safe_book_title}》</span>
                                <span>{safe_author}</span>
                            </div>
                            <div class="retro-body-text{font_cls}">{right_html}</div>
                            <div class="retro-end-cursor">▼</div>
                            <div class="book-page-footer">- {right_pno} -</div>
                        </div>
                    </div>
                </div>
                """
            )

            nav_l, nav_c, nav_r = st.columns([1.2, 1.8, 1.2])
            with nav_l:
                prev_label = "◀ 표지 덮기" if page == 1 else "◀ 이전 펼침면"
                if st.button(prev_label, use_container_width=True):
                    st.session_state.current_page = page - 1
                    st.rerun()
            with nav_r:
                next_label = "남겨진 질문 ▶" if page == 4 else "다음 펼침면 ▶"
                if st.button(next_label, type="primary", use_container_width=True):
                    st.session_state.current_page = page + 1
                    st.rerun()

        # ── 5페이지: 양면 펼침 남겨진 질문 & 반납 영수증 (항상 레트로 픽셀체) ──
        else:
            if not st.session_state.epilogue_answer:
                render_html(
                    f"""
                    <div class="retro-book-cover-frame">
                        <div class="retro-book-spread">
                            <div class="book-page left-page">
                                <div class="book-page-header">
                                    <span>UNLIVED · EPILOGUE</span>
                                    <span>마지막 장</span>
                                </div>
                                <div class="epilogue-left-wrap">
                                    <div class="epilogue-book-mark">ARCHIVE OF POSSIBLE WORLDS</div>
                                    <div class="epilogue-book-name">《 {safe_book_title} 》</div>
                                    <div class="epilogue-divider"></div>
                                    <div class="retro-epilogue-intro">
                                        책장이 덮이기 전,<br>
                                        건너편의 나에게 단 하나의 질문을<br>
                                        건넬 수 있습니다.<br><br>
                                        아직 묻지 못한 말이 있다면<br>
                                        오른쪽 여백에 조용히 남겨두세요.
                                    </div>
                                    <div class="epilogue-author-tag">— {safe_author}의 기록</div>
                                </div>
                                <div class="book-page-footer">- 9 -</div>
                            </div>
                            <div class="book-page right-page">
                                <div class="book-page-header">
                                    <span>남겨진 질문</span>
                                    <span>《{safe_book_title}》</span>
                                </div>
                                <div class="retro-chapter-title">남겨진 질문</div>
                                <div class="epilogue-blank-note">
                                    아래 입력칸에 질문을 적어 건네면<br>
                                    건너편의 내가 이 페이지에<br>
                                    마지막 대답을 남겨둡니다.
                                </div>
                                <div class="retro-end-cursor">▼</div>
                                <div class="book-page-footer">- 10 -</div>
                            </div>
                        </div>
                    </div>
                    """
                )

                user_q = st.text_input(
                    "건너편의 나에게 건넬 질문",
                    placeholder="예: 그 선택을 했던 날로 돌아가도 망설이지 않고 똑같이 갈 거야?",
                    label_visibility="collapsed",
                    key="epilogue_input_box",
                )

                q_col1, q_col2 = st.columns([1, 2])
                with q_col1:
                    if st.button("◀ 이전 펼침면", use_container_width=True):
                        st.session_state.current_page = 4
                        st.rerun()
                with q_col2:
                    if st.button("질문 건네기 ▶", type="primary", use_container_width=True):
                        if not user_q or len(user_q.strip()) < 2:
                            st.warning("질문을 두 글자 이상 입력해 주세요.")
                        else:
                            with st.spinner("건너편의 내가 잠시 시선을 멈추고 대답을 고릅니다..."):
                                for i in range(1, 5):
                                    ensure_chapter_loaded(i)
                                answer, quote = generate_epilogue_answer(user_q.strip())
                                kst = timezone(timedelta(hours=9))
                                st.session_state.return_timestamp = datetime.now(kst).strftime("%Y.%m.%d %H:%M")
                                st.session_state.epilogue_question = user_q.strip()
                                st.session_state.epilogue_answer = answer
                                st.session_state.epilogue_quote = quote
                                st.rerun()
            else:
                safe_q = html.escape(st.session_state.epilogue_question)
                safe_a = html.escape(st.session_state.epilogue_answer).replace("\n", "<br>")
                render_html(
                    f"""
                    <div class="retro-book-cover-frame">
                        <div class="retro-book-spread">
                            <div class="book-page left-page">
                                <div class="book-page-header">
                                    <span>UNLIVED · EPILOGUE</span>
                                    <span>기록 완료</span>
                                </div>
                                <div class="epilogue-left-wrap">
                                    <div class="epilogue-book-mark">LOYOLA LIBRARY ARCHIVE</div>
                                    <div class="epilogue-book-name">《 {safe_book_title} 》</div>
                                    <div class="epilogue-divider"></div>
                                    <div class="retro-epilogue-intro">
                                        두 세계의 경계가 조용히 닫혔습니다.<br><br>
                                        이제 책을 덮고<br>
                                        밤이 내려앉은 도서관을 나설 차례입니다.
                                    </div>
                                    <div class="epilogue-author-tag">— {safe_author}의 기록</div>
                                </div>
                                <div class="book-page-footer">- 9 -</div>
                            </div>
                            <div class="book-page right-page">
                                <div class="book-page-header">
                                    <span>남겨진 질문</span>
                                    <span>《{safe_book_title}》</span>
                                </div>
                                <div class="retro-chapter-title">남겨진 질문</div>
                                <div class="retro-q-box">“{safe_q}”</div>
                                <div class="retro-a-box">{safe_a}</div>
                                <div class="retro-end-cursor">■</div>
                                <div class="book-page-footer">- 10 -</div>
                            </div>
                        </div>
                    </div>
                    """
                )

                if st.button("🌙 책 덮고 도서관 나서기 ▶", type="primary", use_container_width=True):
                    st.session_state.view_mode = "EPILOGUE_GAME"
                    st.session_state.game_instance_id += 1
                    st.rerun()

                fin_c1, fin_c2 = st.columns(2)
                with fin_c1:
                    if st.button("◀ 표지부터 다시 읽기", use_container_width=True):
                        st.session_state.current_page = 0
                        st.rerun()
                with fin_c2:
                    st.download_button(
                        label="📥 소설 전문 저장 (.txt)",
                        data=build_download_text().encode("utf-8"),
                        file_name=f"unlived_{bp.get('novel_title', 'novel')}.txt",
                        mime="text/plain",
                        use_container_width=True,
                    )

                st.markdown("---")
                render_html(
                    "<div style='text-align:center; font-size:0.86rem; color:#c8a46e; letter-spacing:2px; margin-bottom:6px;'>"
                    "◆ LOYOLA LIBRARY RETURN RECEIPT ◆</div>"
                )
                quote_str = st.session_state.epilogue_quote or extract_complete_quote(st.session_state.epilogue_answer)
                render_receipt_card_component(
                    novel_title=bp.get("novel_title", "나의 가능세계"),
                    author=meta.get("author", "기록자"),
                    question=st.session_state.epilogue_question,
                    quote=quote_str,
                    return_ts=st.session_state.return_timestamp,
                )

        st.markdown("---")
        with st.expander("◆ 작가의 시선 · 서사 설계 노트"):
            st.markdown(f"**• 서사 구조:** {bp.get('archetype', '')}")
            subtle_note = bp.get("subtle_distance") or bp.get("unconscious_habit", "")
            st.markdown(f"**• 행간에 스민 거리감:** {subtle_note}")
            irony = bp.get("cross_irony", {})
            st.markdown(f"**• 건너편의 그늘 (Future B):** {irony.get('future_b_shadow', '')}")
            st.markdown(f"**• 일상 속 숨은 조각 (Future A):** {irony.get('future_a_spark', '')}")
            st.markdown(f"**• 오브제의 두 가지 세월:** {bp.get('object_contrast', '')}")

        res_c1, res_c2 = st.columns(2)
        with res_c1:
            if st.button("같은 답변으로 다른 소설 열기", use_container_width=True):
                st.session_state.generate_trigger = True
                st.rerun()
        with res_c2:
            if st.button("처음부터 다시 플레이하기", use_container_width=True):
                reset_to_game()
                st.rerun()
