# app.py
import base64
import html
import io
import json
import os
import re
import time
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import streamlit as st
import streamlit.components.v1 as components
from PIL import Image
from google import genai
from google.genai import types


# ─────────────────────────────────────────────────────────
# 0. 에셋 탐색 (.png.png 이중 확장자 자동 보정) & 이미지 전처리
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
def load_asset_data_uri(filename: str, remove_white_bg: bool = False, max_size: int = 960):
    path = find_asset(filename)
    if not path:
        return ""
    try:
        with Image.open(path) as im:
            im = im.convert("RGBA")
            if max(im.size) > max_size:
                im.thumbnail((max_size, max_size), Image.LANCZOS)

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
                    # 우측 하단 미세 워터마크 포함 밝은 외곽 배경 제거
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
# 1. 20문항 기준 프롬프트 3종 (기존과 동일)
# ─────────────────────────────────────────────────────────
BLUEPRINT_SYSTEM_PROMPT = """
당신은 한국 현대문학의 최전선에서 활동하는 단편 소설 기획자입니다.
사용자의 설문 데이터를 교차 분석하여, 4장 구성의 세련되고 건조한 현대 단편소설 설계도를 반드시 아래 JSON 스키마로만 출력하세요.

[설계 원칙]
1. 단어의 굴절: 설문 답변의 단어를 그대로 쓰지 말고 감각적 사물·소리·습관으로 한 단계 굴절시키세요.
2. 4가지 아키타입 중 성향(PART 1)에 가장 어울리는 1가지를 선택하세요.
   - 구조 A [일상 침투와 우연한 합석]: 심야 공항 라운지, 비 오는 세탁방, 오래된 바 등 현실 공간에서 우연히 합석해 일상적 대화로 공명.
   - 구조 B [교차 몽타주와 찰나의 스침]: 두 세계가 교차되다 회전문·횡단보도 등에서 떨어진 오브제를 건네는 짧은 시선과 한두 마디로 파문.
   - 구조 C [역전된 시점 (가짜 현재)]: 1장을 Future B의 일상으로 시작해 현실처럼 믿게 만든 뒤 중반부 미세한 균열로 Future A와 교차.
   - 구조 D [매체와 흔적의 공명]: 외투 주머니의 낯선 영수증, 중고 물품의 필체, 잘못 걸려 온 전화 등 흔적을 매개로 두 시간선이 조우.
3. 4대 문학적 비틀기 필수 반영:
   - 가면과 방어기제의 역설: P1_Q4·Q9(사회적 가면)와 P1_Q5·Q7(방어기제·결핍)이 충돌할 때 무의식적으로 새어 나오는 모순적 신체 습관.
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
  "unconscious_habit": "가면과 방어기제의 충돌에서 나온 무의식적 신체 습관",
  "cross_irony": {
    "future_b_shadow": "Future B가 욕망을 얻은 대가로 마주한 그늘과 부재",
    "future_a_spark": "Future A가 평범한 일상에서 뜻밖에 누리는 욕망의 조각"
  },
  "object_contrast": "오브제의 두 세계 물성 차이와 사소한 분기점",
  "ending_image": "4장 마지막 문장의 담백한 물리적 감각 엔딩",
  "chapters": [
    {"num": 1, "title": "짧고 건조한 소제목", "summary": "1장 핵심 장면과 감각 디테일"},
    {"num": 2, "title": "짧고 건조한 소제목", "summary": "2장 핵심 장면과 감각 디테일"},
    {"num": 3, "title": "짧고 건조한 소제목", "summary": "3장 조우, 오브제 대비, 시선의 역전"},
    {"num": 4, "title": "짧고 건조한 소제목", "summary": "4장 여운과 물리적 감각 엔딩"}
  ]
}
"""

CHAPTER_SYSTEM_PROMPT = """
당신은 한국 현대문학의 최전선에서 활동하는 단편 소설가입니다.
주어진 전체 설계도와 직전 장의 호흡을 이어받아, 요청받은 단 하나의 장(Chapter)만 공백 포함 850~1,050자 분량으로 밀도 있게 집필하세요.

[집필 절대 원칙]
1. 단어의 굴절: 설문지 원문을 복사하지 말고 설계도의 감각적 굴절 표현과 구체적인 생활 디테일로만 묘사하세요.
2. 진부한 부자 클리셰 금지: 펜트하우스, 요트, 오로라, 퍼스트 클래스 같은 표현을 쓰지 말고 현실적인 생활 소음·질감·직업 디테일을 쓰세요.
3. 연극조 설교 대사 금지: 인물이 자기 삶의 주제를 스스로 요약·설명하는 대사를 절대 쓰지 마세요. 서브텍스트(행간)로만 감정을 전달하세요.
4. 추상어·교훈어 금지: '행복, 후회, 운명, 세계, 불꽃, 보석, 기적, 궤도, 평행우주, 만감' 같은 단어를 쓰지 마세요.
5. 장별 호흡:
   - 1~3장은 교훈으로 닫지 말고 다음 장으로 자연스럽게 이어지는 여운 있는 장면 컷으로 마무리하세요.
   - 4장의 마지막 문단은 내면 다짐이나 교훈 요약 없이, 반드시 구체적인 신체 동작·사물의 소리·공기의 촉감 등 담백한 물리적 묘사로만 뚝 끊어 끝내세요.
6. 출력 형식: 소제목, 장 번호, 마크다운 기호(`#`, `**`), 메타 설명("Future A", "1장" 등) 없이 오직 소설 본문 문단만 출력하세요.
"""

FINAL_QUESTION_PROMPT = """
당신은 방금 사용자가 읽은 소설 속 '다른 선택을 한 나(Future B)'입니다.
책장이 닫히고 두 세계의 경계가 완전히 사라지기 직전, 현재의 나(사용자)가 당신에게 마지막으로 단 하나의 질문을 건넸습니다.

[응답 원칙]
1. AI 어시스턴트처럼 친절하게 조언하거나 위로·응원하지 마세요. ("잘 해낼 거예요", "응원합니다", "행복하세요" 등 절대 금지)
2. 반드시 방금 읽은 소설 속 Future B의 어조(건조하고 담백한 문학체 반말 또는 소설 속 말투), 직업 환경, 오브제의 상태, 그리고 등가교환으로 감수한 그늘을 그대로 유지해 대답하세요.
3. 추상어(운명, 기적, 평행우주, 행복, 후회)를 피하고, 방금 소설에 나왔던 사물이나 감각 디테일을 하나 슬쩍 끌어들여 진정성을 높이세요.
4. 분량은 공백 포함 240~380자(4~6문장)로 짧고 묵직하게 작성하세요.
5. 맨 마지막 문장은 대사가 아니라, 두 세계의 경계가 닫히며 남는 짧은 지문(구체적인 물리적 동작과 정적 묘사)으로 끝내세요. 마크다운 기호는 쓰지 마세요.
"""


# ─────────────────────────────────────────────────────────
# 2. 공통 다크 서재 & 단행본 명조 서체 CSS
# ─────────────────────────────────────────────────────────
render_html("""
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@400;500;600&family=Gowun+Batang:wght@400;700&family=Noto+Serif+KR:wght@300;400;500;600;700&display=swap" rel="stylesheet">

<style>
header[data-testid="stHeader"] { background: transparent !important; }
.block-container { padding-top: 1.2rem !important; max-width: 740px !important; }

@keyframes fadeInUp {
    from { opacity: 0; transform: translateY(14px); }
    to { opacity: 1; transform: translateY(0); }
}
@keyframes pageTurnIn {
    0% { opacity: 0; transform: perspective(1200px) rotateY(-5deg) translateX(8px); }
    100% { opacity: 1; transform: perspective(1200px) rotateY(0deg) translateX(0); }
}

.stApp {
    background-color: #070605;
    background-image:
        radial-gradient(ellipse 46% 55% at 50% 0%, rgba(212, 175, 115, 0.12) 0%, rgba(18, 14, 10, 0.45) 55%, rgba(7, 6, 5, 1) 100%);
    color: #e6dfd5;
    font-family: 'Noto Serif KR', 'Gowun Batang', 'Batang', serif;
}

h1, h2, h3, h4, p, label, .stMarkdown p, button, input, textarea {
    font-family: 'Noto Serif KR', 'Gowun Batang', 'Batang', serif !important;
    color: #e6dfd5 !important;
}

.book-cover-outer, .book-cover-outer div, .book-cover-outer span {
    font-family: 'Noto Serif KR', 'Gowun Batang', 'Batang', serif !important;
}
.book-cover-outer {
    max-width: 390px;
    margin: 14px auto 36px auto;
    background-color: #ede7da;
    background-image:
        radial-gradient(circle at center, transparent 52%, rgba(110, 94, 72, 0.2) 100%),
        linear-gradient(90deg, rgba(55, 43, 30, 0.18) 0%, rgba(55, 43, 30, 0.04) 5%, transparent 12%);
    padding: 16px;
    border-radius: 2px 7px 7px 2px;
    border-left: 7px solid #352c22;
    box-shadow:
        0 26px 60px rgba(0, 0, 0, 0.9),
        4px 4px 0 #ddd5c3,
        8px 8px 0 #c6bba4;
    animation: fadeInUp 0.9s ease-out;
}
.book-cover-inner {
    border: 1px solid #a29580;
    padding: 30px 24px 24px 24px;
    text-align: center;
}
.book-series-brand {
    font-family: 'Cormorant Garamond', 'Noto Serif KR', serif !important;
    font-size: 0.92rem;
    font-weight: 500;
    letter-spacing: 5px;
    color: #463d32 !important;
    text-transform: uppercase;
    margin-bottom: 4px;
}
.book-series-sub {
    font-family: 'Cormorant Garamond', 'Noto Serif KR', serif !important;
    font-size: 0.64rem;
    font-weight: 400;
    letter-spacing: 3.2px;
    color: #7a6e5d !important;
    text-transform: uppercase;
    margin-bottom: 24px;
}
.book-cover-title {
    font-size: 1.62rem;
    font-weight: 500;
    color: #1c1813 !important;
    letter-spacing: 0.16em;
    line-height: 1.45;
    margin: 0 0 26px 0;
    word-break: keep-all;
}
.croquis-frame {
    width: 100%;
    aspect-ratio: 3 / 3.35;
    background-color: #ece6d9;
    border: 1px solid #b8ad9b;
    overflow: hidden;
    display: flex;
    align-items: center;
    justify-content: center;
    margin-bottom: 22px;
}
.croquis-frame img {
    width: 108%;
    height: 116%;
    object-fit: cover;
    object-position: center 15%;
    filter: grayscale(100%) contrast(138%) brightness(104%);
    mix-blend-mode: multiply;
    display: block;
}
.book-cover-footer {
    border-top: 1px solid #c2b6a1;
    padding-top: 14px;
    text-align: center;
    font-size: 0.82rem;
    font-weight: 400;
    color: #42392e !important;
    letter-spacing: 0.16em;
}

.book-spread, .book-spread div, .book-spread span, .book-spread p {
    font-family: 'Noto Serif KR', 'Gowun Batang', 'Batang', serif !important;
    color: #211c16 !important;
}
.book-spread {
    position: relative;
    background-color: #f3ede0;
    background-image:
        linear-gradient(90deg, rgba(72, 54, 32, 0.16) 0%, rgba(72, 54, 32, 0.04) 3.5%, transparent 9%),
        radial-gradient(circle at center, transparent 58%, rgba(139, 109, 70, 0.13) 100%);
    padding: 36px 46px 40px 50px;
    border-radius: 3px 10px 10px 3px;
    border-left: 7px solid #6b5235;
    box-shadow:
        inset 12px 0 22px rgba(92, 68, 40, 0.14),
        4px 0 0 #e5ddc9,
        8px 2px 0 #d5cbb4,
        12px 4px 0 #c3b69c,
        0 24px 55px rgba(0, 0, 0, 0.88);
    margin: 6px 0 24px 0;
    animation: pageTurnIn 0.55s cubic-bezier(0.22, 1, 0.36, 1);
}
.book-running-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-family: 'Cormorant Garamond', 'Noto Serif KR', serif !important;
    font-size: 0.74rem;
    letter-spacing: 2.8px;
    color: #7c6f5d !important;
    border-bottom: 1px solid rgba(110, 92, 68, 0.22);
    padding-bottom: 10px;
    margin-bottom: 34px;
    text-transform: uppercase;
}
.book-chapter-title {
    text-align: center;
    font-size: 1.24rem;
    font-weight: 500;
    letter-spacing: 0.18em;
    color: #1f1a14 !important;
    margin-bottom: 34px;
}
.book-body-text {
    font-size: 1.01rem;
    font-weight: 400;
    line-height: 2.18;
    letter-spacing: -0.01em;
    text-align: justify;
    word-break: keep-all;
}
.book-bottom-ornament {
    margin-top: 34px;
    text-align: center;
    font-size: 0.85rem;
    letter-spacing: 0.5em;
    color: #9b8e7b !important;
}
.epilogue-intro {
    text-align: center;
    font-size: 0.97rem;
    line-height: 2.15;
    color: #382f24 !important;
    margin: 8px auto 12px auto;
    max-width: 460px;
    word-break: keep-all;
}
.epilogue-q-box {
    font-size: 0.92rem;
    color: #6b5d4c !important;
    margin-bottom: 20px;
    padding-bottom: 14px;
    border-bottom: 1px solid rgba(110, 92, 68, 0.25);
    line-height: 1.85;
}
.epilogue-a-box {
    border-left: 2px solid #8c6d46;
    padding-left: 20px;
    font-size: 1.01rem;
    line-height: 2.15;
    color: #201b15 !important;
    word-break: keep-all;
}

.desk-loading-frame {
    max-width: 520px;
    margin: 10px auto 20px auto;
    border: 2px solid rgba(198, 163, 106, 0.35);
    border-radius: 6px;
    overflow: hidden;
    box-shadow: 0 18px 45px rgba(0, 0, 0, 0.8);
}
.desk-loading-frame img {
    width: 100%;
    display: block;
    image-rendering: pixelated;
}

input, textarea {
    background-color: #12100d !important;
    color: #f0e9df !important;
    border: 1px solid #2e261d !important;
}
input:focus, textarea:focus {
    border-color: #b89867 !important;
    box-shadow: 0 0 8px rgba(184, 152, 103, 0.25) !important;
}
button[kind="primary"] {
    background: linear-gradient(135deg, #9e7b47 0%, #6e5023 100%) !important;
    color: #fffaf0 !important;
    border: 1px solid #c49f66 !important;
    font-weight: 500 !important;
    letter-spacing: 0.8px !important;
    padding: 0.65rem 1.2rem !important;
}
button[kind="secondary"] {
    background-color: #14110e !important;
    color: #a69989 !important;
    border: 1px solid #2b241c !important;
}
button[kind="secondary"]:hover {
    border-color: #8c6d3f !important;
    color: #ebe2d5 !important;
}

@media (max-width: 640px) {
    .book-spread { padding: 28px 24px 30px 28px; }
    .book-body-text { font-size: 0.96rem; line-height: 2.05; text-align: left; }
}
</style>
""")


# ─────────────────────────────────────────────────────────
# 3. 세션 상태 초기화
# ─────────────────────────────────────────────────────────
STATE_DEFAULTS = {
    "reading_mode": False,
    "generate_trigger": False,
    "last_game_ts": None,
    "survey_payload": None,
    "user_data_str": "",
    "blueprint": None,
    "chapters": {},
    "chapter_futures": {},
    "cover_b64": None,
    "cover_meta": None,
    "current_page": 1,
    "epilogue_question": None,
    "epilogue_answer": None,
    "scroll_to_book": False,
    "game_instance_id": 0,
}
for k, v in STATE_DEFAULTS.items():
    if k not in st.session_state:
        st.session_state[k] = v


# ─────────────────────────────────────────────────────────
# 4. 표지 크로키 & 분할 소설 생성 함수
# ─────────────────────────────────────────────────────────
def crop_watermark_bytes(img_bytes):
    try:
        with Image.open(io.BytesIO(img_bytes)) as im:
            im = im.convert("RGB")
            w, h = im.size
            cropped = im.crop((int(w * 0.02), int(h * 0.02), int(w * 0.98), int(h * 0.88)))
            out = io.BytesIO()
            cropped.save(out, format="JPEG", quality=92)
            return out.getvalue()
    except Exception:
        return img_bytes


def generate_custom_croquis_cover(cover_inputs: dict):
    raw_obj = cover_inputs["raw_obj"]
    raw_turning = cover_inputs["raw_turning"]
    raw_alt_life = cover_inputs["raw_alt_life"]
    author_name = cover_inputs["author_name"]

    subject_en = None
    try:
        prompt_for_visual = (
            f"다음은 평행우주 단편소설의 핵심 소재입니다.\n"
            f"- 핵심 오브제(가장 중요): {raw_obj}\n"
            f"- 과거의 변곡점: {raw_turning}\n"
            f"- 선택하지 않은 다른 삶: {raw_alt_life}\n\n"
            f"이 소설의 단행본 표지에 들어갈 '가장 임팩트 있고 절제된 흑백 연필 크로키 장면'을 영문 한 줄로 묘사해주세요.\n"
            f"조건:\n"
            f"1. 반드시 '핵심 오브제({raw_obj})'가 화면 중앙 클로즈업 피사체로 명확히 등장하고, 배경이나 그림자에 선택하지 않은 다른 삶의 공기가 은근히 겹쳐야 합니다.\n"
            f"2. 마크다운 기호나 설명 없이 오직 아래 형식 한 줄만 출력하세요:\n"
            f"SCENE_EN: [25단어 이내의 구체적인 영문 시각 묘사. 글자/텍스트 제외]"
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
        subject_en = (
            f"dramatic artistic close-up of ({raw_obj}), resting on an open human palm "
            f"with two diverging shadow paths in the background"
        )

    croquis_prompt = (
        f"Masterpiece rough charcoal and graphite pencil croquis drawing on vintage cream sketch paper, "
        f"centered composition in the upper-middle frame with generous blank paper margin at the bottom, "
        f"dramatic close-up focal point on: {subject_en}. "
        f"Expressive hand-drawn pencil strokes, cross-hatching, high contrast black and white sketch, "
        f"poetic and symbolic literary book illustration, strictly no text, no letters, no watermark, no signature."
    )

    img_b64 = None
    try:
        img_res = client.models.generate_images(
            model="imagen-3.0-generate-002",
            prompt=croquis_prompt,
            config=types.GenerateImagesConfig(
                number_of_images=1,
                aspect_ratio="3:4",
                output_mime_type="image/jpeg",
            ),
        )
        if img_res.generated_images:
            raw_bytes = img_res.generated_images[0].image.image_bytes
            img_b64 = base64.b64encode(crop_watermark_bytes(raw_bytes)).decode("utf-8")
    except Exception:
        pass

    if not img_b64:
        try:
            encoded = urllib.parse.quote(croquis_prompt)
            seed = int(time.time()) % 100000
            url = f"https://image.pollinations.ai/prompt/{encoded}?width=768&height=1024&nologo=true&nofeed=true&seed={seed}&model=flux"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=16) as resp:
                img_b64 = base64.b64encode(crop_watermark_bytes(resp.read())).decode("utf-8")
        except Exception:
            img_b64 = None

    return img_b64, {"author": author_name}


def render_book_cover_html(img_b64, meta, blueprint=None):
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
        img_tag = f'<img src="data:image/jpeg;base64,{img_b64}" alt="Book Cover Illustration">'
    else:
        img_tag = """
        <svg viewBox="0 0 200 240" width="68%" height="68%" fill="none" xmlns="http://www.w3.org/2000/svg">
            <circle cx="100" cy="120" r="62" stroke="#3a3228" stroke-width="1" stroke-dasharray="4 3"/>
            <path d="M60 165 C85 110, 115 110, 140 75" stroke="#231e18" stroke-width="1.4"/>
            <path d="M140 165 C115 110, 85 110, 60 75" stroke="#231e18" stroke-width="0.9" stroke-opacity="0.6"/>
            <circle cx="100" cy="120" r="4" fill="#231e18"/>
        </svg>
        """

    return f"""
    <div class="book-cover-outer">
        <div class="book-cover-inner">
            <div class="book-series-brand">UNLIVED</div>
            <div class="book-series-sub">ARCHIVE OF POSSIBLE WORLDS</div>
            <div class="book-cover-title">{safe_title}</div>
            <div class="croquis-frame">{img_tag}</div>
            <div class="book-cover-footer">{safe_author}의 기록</div>
        </div>
    </div>
    """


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
            {"num": 1, "title": "기척", "summary": "현재의 일상과 무의식적 습관"},
            {"num": 2, "title": "건너편", "summary": "선택하지 않은 길과 오브제의 다른 상태"},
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

위 설계도에 맞춰 **{chapter_num}장 본문만** 공백 포함 850~1,050자 내외로 집필하세요.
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


def generate_epilogue_answer(user_question: str) -> str:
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
            thinking_config=types.ThinkingConfig(thinking_level="low"),
        ),
    )
    return res.text.strip()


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
    st.session_state.reading_mode = False
    st.session_state.generate_trigger = False
    st.session_state.blueprint = None
    st.session_state.chapters = {}
    st.session_state.chapter_futures = {}
    st.session_state.cover_b64 = None
    st.session_state.cover_meta = None
    st.session_state.current_page = 1
    st.session_state.epilogue_question = None
    st.session_state.epilogue_answer = None
    st.session_state.game_instance_id += 1


# ─────────────────────────────────────────────────────────
# 5. 메인 라우팅: [모드 1] 소울실버풍 픽셀 게임 <-> [모드 2] 단행본 열람실
# ─────────────────────────────────────────────────────────
desk_book_uri = load_asset_data_uri("desk_book.png", max_size=960)

if not st.session_state.reading_mode:
    logo_uri = load_asset_data_uri("logo.png", max_size=520)
    bookworm_uri = load_asset_data_uri("bookworm.png", remove_white_bg=True, max_size=384)
    # 새 로욜라 도서관(학생 열람실) 이미지를 최우선 로드 (없으면 내장 열람실 씬 자동 사용)
    library_bg_uri = load_asset_data_uri("loyola_library.png", max_size=960)

    game_result = unlived_game_component(
        logo_uri=logo_uri,
        bookworm_uri=bookworm_uri,
        library_bg_uri=library_bg_uri,
        desk_book_uri=desk_book_uri,
        key=f"unlived_ds_{st.session_state.game_instance_id}",
    )

    if isinstance(game_result, dict) and game_result.get("ts"):
        if game_result["ts"] != st.session_state.last_game_ts:
            st.session_state.last_game_ts = game_result["ts"]
            st.session_state.survey_payload = game_result
            st.session_state.reading_mode = True
            st.session_state.generate_trigger = True
            st.rerun()

else:
    top_l, top_r = st.columns([3, 1])
    with top_l:
        render_html(
            "<div style='font-family:Cormorant Garamond, Noto Serif KR, serif; font-size:1.55rem; letter-spacing:5px; color:#f4ece0;'>unlived</div>"
            "<div style='font-size:0.78rem; color:#9e9283; margin-top:-2px;'>아직 살지 못한 나의 가능세계</div>"
        )
    with top_r:
        if st.button("운동장으로", use_container_width=True):
            reset_to_game()
            st.rerun()

    if st.session_state.generate_trigger:
        st.session_state.generate_trigger = False
        st.session_state.blueprint = None
        st.session_state.chapters = {}
        st.session_state.chapter_futures = {}
        st.session_state.cover_b64 = None
        st.session_state.epilogue_question = None
        st.session_state.epilogue_answer = None
        st.session_state.current_page = 1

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
            "author_name": (p.get("p0_q1") or "").strip() or "무명(無名)",
        }

        if desk_book_uri:
            render_html(f'<div class="desk-loading-frame"><img src="{desk_book_uri}" alt="책상 위 책"></div>')

        status_box = st.status("책벌레가 꺼내온 책의 첫 장을 펼치는 중입니다...", expanded=True)
        stage_text = status_box.empty()
        stage_prog = status_box.progress(15)

        try:
            executor = get_executor()
            stage_text.write("서사의 결을 정리하고 단행본 표지를 준비하고 있습니다...")

            bp_future = executor.submit(generate_blueprint_task, user_data)
            cover_future = executor.submit(generate_custom_croquis_cover, cover_inputs)

            blueprint = bp_future.result()
            st.session_state.blueprint = blueprint

            stage_prog.progress(55)
            stage_text.write(f"《{blueprint.get('novel_title', '나의 가능세계')}》의 첫 장을 펼쳐 적고 있습니다...")

            ch1_text = generate_chapter_task(1, blueprint, user_data, "")
            st.session_state.chapters[1] = ch1_text

            stage_prog.progress(90)
            cover_b64, cover_meta = cover_future.result()
            st.session_state.cover_b64 = cover_b64
            st.session_state.cover_meta = cover_meta

            schedule_next_chapter_prefetch(1)
            stage_prog.progress(100)
            status_box.update(label="첫 장이 펼쳐졌습니다.", state="complete", expanded=False)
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
        render_html(
            render_book_cover_html(st.session_state.cover_b64, st.session_state.cover_meta, bp)
        )
        render_html('<div id="book-reader-anchor"></div>')

        if st.session_state.scroll_to_book:
            components.html(
                """
                <script>
                const anchor = window.parent.document.getElementById('book-reader-anchor');
                if (anchor) { anchor.scrollIntoView({behavior: 'smooth', block: 'start'}); }
                </script>
                """,
                height=0,
            )
            st.session_state.scroll_to_book = False

        page = st.session_state.current_page
        safe_book_title = html.escape(bp.get("novel_title", "나의 가능세계"))

        if 1 <= page <= 4:
            ch_text = ensure_chapter_loaded(page)
            schedule_next_chapter_prefetch(page)

            ch_meta = bp["chapters"][page - 1]
            safe_ch_title = html.escape(ch_meta.get("title", ""))
            safe_body = html.escape(ch_text).replace("\n", "<br>")

            render_html(
                f"""
                <div class="book-spread">
                    <div class="book-running-header">
                        <span>UNLIVED</span>
                        <span>{safe_book_title}</span>
                    </div>
                    <div class="book-chapter-title">{safe_ch_title}</div>
                    <div class="book-body-text">{safe_body}</div>
                    <div class="book-bottom-ornament">·</div>
                </div>
                """
            )

            nav_l, nav_c, nav_r = st.columns([1.2, 1.4, 1.2])
            with nav_l:
                if page > 1:
                    if st.button("← 이전 장", use_container_width=True):
                        st.session_state.current_page = page - 1
                        st.session_state.scroll_to_book = True
                        st.rerun()
            with nav_r:
                if st.button("다음 장 →", type="primary", use_container_width=True):
                    st.session_state.current_page = page + 1
                    st.session_state.scroll_to_book = True
                    st.rerun()

        else:
            if not st.session_state.epilogue_answer:
                render_html(
                    f"""
                    <div class="book-spread">
                        <div class="book-running-header">
                            <span>UNLIVED</span>
                            <span>{safe_book_title}</span>
                        </div>
                        <div class="book-chapter-title">남겨진 질문</div>
                        <div class="epilogue-intro">
                            책장이 덮이기 전,<br>
                            건너편의 나에게 단 하나의 질문을 건넬 수 있습니다.<br><br>
                            아직 묻지 못한 말이 있다면 아래에 조용히 남겨두세요.
                        </div>
                        <div class="book-bottom-ornament">·</div>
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
                    if st.button("← 이전 장", use_container_width=True):
                        st.session_state.current_page = 4
                        st.session_state.scroll_to_book = True
                        st.rerun()
                with q_col2:
                    if st.button("질문 건네기", type="primary", use_container_width=True):
                        if not user_q or len(user_q.strip()) < 2:
                            st.warning("질문을 두 글자 이상 입력해 주세요.")
                        else:
                            with st.spinner("건너편의 내가 잠시 시선을 멈추고 대답을 고릅니다..."):
                                for i in range(1, 5):
                                    ensure_chapter_loaded(i)
                                answer = generate_epilogue_answer(user_q.strip())
                                st.session_state.epilogue_question = user_q.strip()
                                st.session_state.epilogue_answer = answer
                                st.session_state.scroll_to_book = True
                                st.rerun()
            else:
                safe_q = html.escape(st.session_state.epilogue_question)
                safe_a = html.escape(st.session_state.epilogue_answer).replace("\n", "<br>")
                render_html(
                    f"""
                    <div class="book-spread">
                        <div class="book-running-header">
                            <span>UNLIVED</span>
                            <span>{safe_book_title}</span>
                        </div>
                        <div class="book-chapter-title">남겨진 질문</div>
                        <div class="epilogue-q-box">“{safe_q}”</div>
                        <div class="epilogue-a-box">{safe_a}</div>
                        <div class="book-bottom-ornament">·</div>
                    </div>
                    """
                )

                fin_c1, fin_c2 = st.columns(2)
                with fin_c1:
                    if st.button("← 처음부터 다시 읽기", use_container_width=True):
                        st.session_state.current_page = 1
                        st.session_state.scroll_to_book = True
                        st.rerun()
                with fin_c2:
                    st.download_button(
                        label="소설 전문 저장하기 (.txt)",
                        data=build_download_text().encode("utf-8"),
                        file_name=f"unlived_{bp.get('novel_title', 'novel')}.txt",
                        mime="text/plain",
                        type="primary",
                        use_container_width=True,
                    )

        st.markdown("---")
        with st.expander("작가의 시선 · 서사 설계 노트"):
            st.markdown(f"**• 서사 구조:** {bp.get('archetype', '')}")
            st.markdown(f"**• 가면과 방어기제의 역설:** {bp.get('unconscious_habit', '')}")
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
