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
from concurrent.futures import ThreadPoolExecutor

import streamlit as st
import streamlit.components.v1 as components
from PIL import Image
from google import genai
from google.genai import types


# ─────────────────────────────────────────────────────────
# 0. 로고 / 파비콘 경로 탐색 헬퍼 (파일이 없어도 안전하게 동작)
# ─────────────────────────────────────────────────────────
def find_asset(filename: str):
    for path in (os.path.join("assets", filename), filename):
        if os.path.exists(path):
            return path
    return None


FAVICON_PATH = find_asset("favicon.png")
LOGO_PATH = find_asset("logo.png")

# 1. 페이지 기본 설정
st.set_page_config(
    page_title="unlived | 아직 살지 못한 나의 가능세계",
    page_icon=FAVICON_PATH if FAVICON_PATH else "📖",
    layout="centered",
)


@st.cache_resource
def get_genai_client():
    return genai.Client(api_key=st.secrets["GEMINI_API_KEY"])


@st.cache_resource
def get_executor():
    return ThreadPoolExecutor(max_workers=4)


client = get_genai_client()


# ─────────────────────────────────────────────────────────
# 2. 분할 생성 및 에필로그 전용 프롬프트 3종 (prompts.py 수정 불필요)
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
   - 욕망과 두려움의 교차 아이러니: Future B는 욕망(P4_Q18·Q19)을 이뤘으나 그 자리에서 현재의 두려움(P3_Q16)이나 소중한 유대(P1_Q10)·성취(P2_Q12)의 부재를 겪음. 반대로 Future A는 평범한 일상 속 뜻밖의 순간에 P4_Q18의 감각적 본질을 누림.
   - 오브제(P2_Q13)의 상반된 물성: 거창한 결단이 아닌 과거(P2_Q11) 무렵의 사소한 우연으로 두 세계가 갈라졌으며, 오브제의 보존 vs 파손·변형 차이로 세월을 대비.
   - 첫 질문(P5_Q22)의 서브텍스트 치환: 직설적으로 묻지 않고 날씨·음료·오브제의 흠집 등 사소한 화제로 에둘러 묻고, Future B가 오히려 Future A의 흔적에 시선을 빼앗기며 대화의 주도권이 역전됨.
4. 소제목 규칙: '~의 ~와 ~한 ~' 식의 꾸밈말을 금지하고, '실금', '영하 2도', '잔광'처럼 건조하고 짧은 단어 1~2개로만 구성하세요.
5. 진부한 부자 클리셰(펜트하우스, 요트, 오로라, 퍼스트 클래스 등)와 추상어(행복, 후회, 운명, 기적, 평행우주, 만감)를 절대 쓰지 마세요.

반드시 아래 JSON 형식만 출력하세요:
{
  "novel_title": "건조하고 여운 있는 단편소설 제목 (12자 이내)",
  "book_subtitle": "표지에 인쇄할 절제된 부제 (18자 이내)",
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
  "subtext_question": "첫 질문(P5_Q22)을 일상어로 치환한 대화와 주도권 역전 포인트",
  "ending_image": "4장 마지막 문장의 담백한 물리적 감각 엔딩",
  "chapters": [
    {"num": 1, "title": "짧고 건조한 소제목", "summary": "1장 핵심 장면과 감각 디테일"},
    {"num": 2, "title": "짧고 건조한 소제목", "summary": "2장 핵심 장면과 감각 디테일"},
    {"num": 3, "title": "짧고 건조한 소제목", "summary": "3장 조우, 오브제 대비, 서브텍스트 대화와 시선의 역전"},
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
# 3. 숭고한 다크 아카이브 & 단행본 책 펼침 CSS
# ─────────────────────────────────────────────────────────
st.markdown("""
<style>
@import url('https://hangeul.pstatic.net/hangeul_static/css/maru-buri.css');

header[data-testid="stHeader"] {
    background: transparent !important;
}

@keyframes slowPulse {
    0%, 100% { opacity: 0.72; }
    50% { opacity: 1; }
}

@keyframes dreamyFloat {
    0%, 100% { transform: translateY(0px) rotate(0deg); filter: drop-shadow(0 0 12px rgba(212, 175, 115, 0.25)); }
    50% { transform: translateY(-6px) rotate(1deg); filter: drop-shadow(0 0 22px rgba(230, 195, 135, 0.5)); }
}

@keyframes starTwinkle {
    0%, 100% { opacity: 0.25; transform: scale(0.85); }
    50% { opacity: 1; transform: scale(1.15); }
}

@keyframes fadeInUp {
    from { opacity: 0; transform: translateY(14px); }
    to { opacity: 1; transform: translateY(0); }
}

@keyframes pageTurnIn {
    0% { opacity: 0; transform: perspective(1200px) rotateY(-6deg) translateX(10px); }
    100% { opacity: 1; transform: perspective(1200px) rotateY(0deg) translateX(0); }
}

/* 전체 배경 */
.stApp {
    background-color: #070605;
    background-image:
        radial-gradient(ellipse 46% 55% at 50% 0%, rgba(212, 175, 115, 0.14) 0%, rgba(18, 14, 10, 0.45) 55%, rgba(7, 6, 5, 1) 100%);
    color: #e6dfd5;
    font-family: 'MaruBuri', serif;
}

h1, h2, h3, h4, p, label, .stMarkdown, .stRadio label, .stSelectbox label,
.stTextInput label, .stTextArea label, .stNumberInput label, .stMultiSelect label {
    font-family: 'MaruBuri', serif !important;
    color: #e6dfd5 !important;
}

/* 상단 네비게이션 버튼 잘림 방지 */
div[data-testid="stHorizontalBlock"] button {
    padding: 0.48rem 0.35rem !important;
    font-size: 0.84rem !important;
    white-space: nowrap !important;
    letter-spacing: -0.2px !important;
    min-height: 40px !important;
}

/* 좌측 상단 픽토그램 */
.dreamy-book-emblem {
    position: fixed;
    top: 54px;
    left: max(28px, calc(50vw - 540px));
    z-index: 999999;
    width: 86px;
    height: 86px;
    display: flex;
    align-items: center;
    justify-content: center;
    pointer-events: none;
    animation: dreamyFloat 6s infinite ease-in-out;
}
.dreamy-book-emblem svg { width: 100%; height: 100%; overflow: visible; }
.dreamy-book-emblem .twinkle-1 { animation: starTwinkle 3.2s infinite ease-in-out; transform-origin: center; }
.dreamy-book-emblem .twinkle-2 { animation: starTwinkle 4.5s infinite ease-in-out 1.2s; transform-origin: center; }

@media (max-width: 1120px) {
    .dreamy-book-emblem {
        position: relative;
        top: 0;
        left: 0;
        width: 66px;
        height: 66px;
        margin: 4px auto 6px auto;
    }
}

/* 입장 페이지 */
.sublime-wrapper {
    position: relative;
    background: linear-gradient(180deg, rgba(16, 14, 12, 0.96) 0%, rgba(9, 8, 7, 0.98) 100%);
    border: 1px solid rgba(198, 163, 106, 0.28);
    padding: 10px;
    margin-top: 14px;
    margin-bottom: 26px;
    box-shadow: 0 30px 80px rgba(0, 0, 0, 0.95);
    animation: fadeInUp 1s ease-out;
}
.sublime-inner-frame {
    border: 1px solid rgba(198, 163, 106, 0.14);
    padding: 0 0 46px 0;
}
.sublime-hero {
    position: relative;
    width: 100%;
    height: 360px;
    background-image:
        linear-gradient(to bottom, rgba(7, 6, 5, 0.35) 0%, rgba(11, 9, 8, 0.74) 70%, #0b0908 100%),
        url('https://images.unsplash.com/photo-1513694203232-719a280e022f?auto=format&fit=crop&w=1400&q=85');
    background-size: cover;
    background-position: center;
    filter: grayscale(45%) contrast(110%);
    display: flex;
    flex-direction: column;
    justify-content: center;
    align-items: center;
    text-align: center;
    padding: 0 24px;
}
.brand-logo-img {
    width: 210px;
    max-width: 65vw;
    height: auto;
    filter: invert(0.92) sepia(0.14) drop-shadow(0 8px 20px rgba(0, 0, 0, 0.85));
    margin-bottom: 12px;
}
.sacred-geometry { margin-bottom: 18px; animation: slowPulse 5s infinite ease-in-out; }
.sublime-kicker {
    font-size: 0.7rem;
    letter-spacing: 5px;
    color: #b89f78 !important;
    text-transform: uppercase;
    margin-bottom: 12px;
}
.sublime-title {
    font-size: 2.7rem;
    font-weight: 400;
    color: #f4ece0 !important;
    letter-spacing: 8px;
    margin-bottom: 10px;
    text-shadow: 0 10px 30px rgba(0, 0, 0, 0.9);
}
.sublime-sub-brand {
    font-size: 0.92rem;
    color: #c9b79c !important;
    letter-spacing: 3px;
    font-weight: 300;
}
.sublime-divider {
    width: 1px;
    height: 40px;
    background: linear-gradient(to bottom, rgba(198, 163, 106, 0.7), transparent);
    margin: 16px auto;
}
.sublime-body-section { padding: 10px 36px 0 36px; text-align: center; }
.sublime-epigraph {
    font-size: 1.02rem;
    color: #d6c8b4 !important;
    line-height: 2.15;
    margin: 0 auto 32px auto;
    max-width: 640px;
    font-weight: 300;
    word-break: keep-all;
}
.sublime-prose {
    font-size: 0.95rem;
    color: #aba090 !important;
    line-height: 2.2;
    max-width: 640px;
    margin: 0 auto 40px auto;
    word-break: keep-all;
}
.pillar-grid {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 18px;
    margin: 0 auto 36px auto;
    border-top: 1px solid rgba(198, 163, 106, 0.18);
    border-bottom: 1px solid rgba(198, 163, 106, 0.18);
    padding: 26px 10px;
}
.pillar-item { text-align: center; padding: 0 8px; }
.pillar-num { font-size: 0.72rem; letter-spacing: 3px; color: #b89867 !important; margin-bottom: 8px; }
.pillar-title { font-size: 0.95rem; color: #ebe2d5 !important; margin-bottom: 8px; font-weight: 600; }
.pillar-desc { font-size: 0.82rem; color: #8f8475 !important; line-height: 1.7; word-break: keep-all; }

.sublime-notice {
    max-width: 600px;
    margin: 0 auto;
    padding: 18px 24px;
    background: rgba(255, 255, 255, 0.015);
    border-left: 2px solid rgba(198, 163, 106, 0.5);
    text-align: left;
    font-size: 0.85rem;
    color: #9e9283 !important;
    line-height: 1.9;
    word-break: keep-all;
}

/* ─────────────────────────────────────────────────────────
   단행본 크로키 표지
   ───────────────────────────────────────────────────────── */
.book-cover-outer {
    max-width: 390px;
    margin: 18px auto 34px auto;
    background-color: #efebe1;
    background-image:
        radial-gradient(circle at center, transparent 55%, rgba(120, 105, 82, 0.18) 100%),
        linear-gradient(90deg, rgba(60, 48, 35, 0.18) 0%, rgba(60, 48, 35, 0.04) 5%, transparent 12%);
    padding: 16px;
    border-radius: 3px 8px 8px 3px;
    border-left: 7px solid #3a3127;
    box-shadow:
        0 26px 60px rgba(0, 0, 0, 0.9),
        4px 4px 0 #dfd7c7,
        8px 8px 0 #c9bfa9;
    animation: fadeInUp 0.9s ease-out;
}
.book-cover-inner {
    border: 1px solid #9c8f7a;
    padding: 24px 22px 20px 22px;
    text-align: center;
    position: relative;
}
.book-series-label {
    font-size: 0.64rem;
    letter-spacing: 3.8px;
    color: #6b5f4f !important;
    text-transform: uppercase;
    margin-bottom: 12px;
}
.book-cover-title {
    font-size: 1.48rem;
    font-weight: 700;
    color: #1f1b16 !important;
    letter-spacing: 2.5px;
    margin-bottom: 6px;
    word-break: keep-all;
}
.book-cover-sub {
    font-size: 0.82rem;
    color: #5c5143 !important;
    font-style: italic;
    margin-bottom: 18px;
}
.croquis-frame {
    width: 100%;
    aspect-ratio: 3 / 3.35;
    background-color: #efeae0;
    border: 1px solid #b8ad9b;
    overflow: hidden;
    display: flex;
    align-items: center;
    justify-content: center;
    margin-bottom: 18px;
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
    border-top: 1px solid #c4b9a5;
    padding-top: 11px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 0.74rem;
    color: #4f4639 !important;
    letter-spacing: 0.6px;
}

/* ─────────────────────────────────────────────────────────
   펼쳐진 책 페이지 (한 장씩 넘기는 단행본 본문 UI)
   ───────────────────────────────────────────────────────── */
.book-spread {
    position: relative;
    background-color: #f4eee1;
    background-image:
        linear-gradient(90deg, rgba(72, 54, 32, 0.16) 0%, rgba(72, 54, 32, 0.04) 3.5%, transparent 9%),
        radial-gradient(circle at center, transparent 58%, rgba(139, 109, 70, 0.13) 100%);
    color: #221d17 !important;
    padding: 36px 44px 34px 48px;
    border-radius: 3px 10px 10px 3px;
    border-left: 7px solid #6e5437;
    box-shadow:
        inset 12px 0 22px rgba(92, 68, 40, 0.14),
        4px 0 0 #e6decb,
        8px 2px 0 #d6ccb6,
        12px 4px 0 #c5b89e,
        0 24px 55px rgba(0, 0, 0, 0.88);
    margin: 6px 0 22px 0;
    animation: pageTurnIn 0.55s cubic-bezier(0.22, 1, 0.36, 1);
}
.book-spread * {
    color: #221d17 !important;
}
.book-running-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 0.72rem;
    letter-spacing: 2.5px;
    color: #7c6f5d !important;
    border-bottom: 1px solid rgba(110, 92, 68, 0.22);
    padding-bottom: 10px;
    margin-bottom: 30px;
    text-transform: uppercase;
}
.book-chapter-num {
    text-align: center;
    font-size: 0.78rem;
    letter-spacing: 4px;
    color: #8a7558 !important;
    margin-bottom: 6px;
}
.book-chapter-title {
    text-align: center;
    font-size: 1.32rem;
    font-weight: 700;
    letter-spacing: 2px;
    color: #1f1a14 !important;
    margin-bottom: 32px;
}
.book-body-text {
    font-family: 'MaruBuri', serif;
    font-size: 1.04rem;
    line-height: 2.12;
    letter-spacing: -0.1px;
    text-align: justify;
    white-space: pre-wrap;
    word-break: keep-all;
}
.book-page-footer {
    margin-top: 36px;
    padding-top: 14px;
    border-top: 1px solid rgba(110, 92, 68, 0.18);
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 0.76rem;
    color: #7a6d5c !important;
    letter-spacing: 1.5px;
}

/* 페이지 인디케이터 점 */
.page-dots {
    display: flex;
    justify-content: center;
    align-items: center;
    gap: 10px;
    margin: 4px 0 18px 0;
}
.page-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: rgba(198, 163, 106, 0.25);
    transition: all 0.25s ease;
}
.page-dot.active {
    width: 22px;
    border-radius: 4px;
    background: #c8a46e;
}

/* 에필로그 단 하나의 질문 카드 */
.epilogue-intro {
    text-align: center;
    font-size: 0.98rem;
    line-height: 2.05;
    color: #3a3126 !important;
    margin: 10px auto 12px auto;
    max-width: 480px;
    word-break: keep-all;
}
.epilogue-q-box {
    font-size: 0.92rem;
    color: #6b5d4c !important;
    margin-bottom: 18px;
    padding-bottom: 12px;
    border-bottom: 1px dashed rgba(110, 92, 68, 0.35);
    line-height: 1.75;
}
.epilogue-a-box {
    border-left: 2.5px solid #8c6d46;
    padding-left: 18px;
    font-size: 1.03rem;
    line-height: 2.1;
    color: #201b15 !important;
    white-space: pre-wrap;
    word-break: keep-all;
}

/* 입력창 & 버튼 스타일 */
input, textarea, [data-baseweb="select"] > div {
    background-color: #12100d !important;
    color: #f0e9df !important;
    border: 1px solid #2e261d !important;
    font-family: 'MaruBuri', serif !important;
}
input:focus, textarea:focus {
    border-color: #b89867 !important;
    box-shadow: 0 0 8px rgba(184, 152, 103, 0.25) !important;
}
button[kind="primary"] {
    background: linear-gradient(135deg, #9e7b47 0%, #6e5023 100%) !important;
    color: #fffaf0 !important;
    border: 1px solid #c49f66 !important;
    font-weight: 600 !important;
    letter-spacing: 0.8px !important;
    padding: 0.65rem 1.2rem !important;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.6) !important;
    transition: all 0.25s ease !important;
}
button[kind="primary"]:hover {
    background: linear-gradient(135deg, #b38d54 0%, #82602b 100%) !important;
    box-shadow: 0 6px 24px rgba(196, 159, 102, 0.35) !important;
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
    .sublime-body-section { padding: 10px 18px 0 18px; }
    .sublime-title { font-size: 2.05rem; letter-spacing: 5px; }
    .sublime-prose br.desktop-br { display: none; }
    .pillar-grid { grid-template-columns: 1fr; gap: 20px; }
    .book-spread { padding: 28px 22px 26px 26px; }
    .book-body-text { font-size: 0.98rem; line-height: 2.0; text-align: left; }
}
</style>

<!-- 좌측 상단 고서 & 천체 궤도 픽토그램 -->
<div class="dreamy-book-emblem">
    <svg viewBox="0 0 120 120" fill="none" xmlns="http://www.w3.org/2000/svg">
        <circle cx="60" cy="60" r="46" stroke="#c8a46e" stroke-width="0.6" stroke-opacity="0.3" stroke-dasharray="2 4"/>
        <ellipse cx="60" cy="56" rx="48" ry="18" transform="rotate(-24 60 56)" stroke="#d8b884" stroke-width="0.9" stroke-opacity="0.55"/>
        <ellipse cx="60" cy="56" rx="48" ry="18" transform="rotate(24 60 56)" stroke="#d8b884" stroke-width="0.9" stroke-opacity="0.55"/>
        <g class="twinkle-1">
            <path d="M60 14 L62.2 23.8 L72 26 L62.2 28.2 L60 38 L57.8 28.2 L48 26 L57.8 23.8 Z" fill="#f6e7c1" fill-opacity="0.9"/>
            <circle cx="60" cy="26" r="2" fill="#ffffff"/>
        </g>
        <g class="twinkle-2">
            <circle cx="28" cy="34" r="1.5" fill="#f4ece0"/>
            <circle cx="92" cy="38" r="1.3" fill="#f4ece0"/>
            <circle cx="82" cy="78" r="1.4" fill="#e3c998"/>
        </g>
        <path d="M60 54 C49 46, 33 45, 22 49 V81 C33 77, 49 78, 60 86 C71 78, 87 77, 98 81 V49 C87 45, 71 46, 60 54 Z"
              fill="rgba(22, 18, 14, 0.85)" stroke="#e2c088" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
        <path d="M25 84 C35 80, 49 81, 60 89 C71 81, 85 80, 95 84" stroke="#b8945c" stroke-width="1.1" stroke-linecap="round"/>
        <line x1="60" y1="38" x2="60" y2="86" stroke="#f4ece0" stroke-width="1.2" stroke-opacity="0.75"/>
    </svg>
</div>
""", unsafe_allow_html=True)


# ─────────────────────────────────────────────────────────
# 4. 세션 상태 초기화 (위젯 전환 시에도 설문 답변 영구 보존)
# ─────────────────────────────────────────────────────────
DEFAULT_KEYS = {
    "p0_q1": "", "p0_q2": 25, "p0_q3": None, "p0_q4_type": None,
    "p0_q4_custom": "", "p0_q4_detail": "", "p0_q5": "", "p0_q6": "", "p0_q7": "",
    "p1_q1": None, "p1_q2": None, "p1_q3": None, "p1_q3_reason": "",
    "p1_q4": None, "p1_q5": None, "p1_q6": [], "p1_q7": None,
    "p1_q8": "", "p1_q9": "", "p1_q10": None, "p1_q10_reason": "",
    "p2_q11": "", "p2_q12": "", "p2_q13": "", "p2_q14": None, "p2_q14_reason": "",
    "p3_q15": "", "p3_q16": None, "p3_q17": "",
    "p4_q18": "", "p4_q19": "", "p4_q20": None, "p4_q21": None,
    "p5_q22": "", "p5_q23": "",
}

for k, default_val in DEFAULT_KEYS.items():
    if k not in st.session_state:
        st.session_state[k] = default_val
    else:
        st.session_state[k] = st.session_state[k]

STATE_DEFAULTS = {
    "entered": False,
    "reading_mode": False,
    "current_step": 0,
    "current_page": 1,          # 1~4: 본문 장, 5: 단 하나의 질문 에필로그
    "scroll_to_top": False,
    "scroll_to_book": False,
    "generate_trigger": False,
    "blueprint": None,
    "chapters": {},             # {1: str, 2: str, 3: str, 4: str}
    "chapter_futures": {},      # {2: Future, 3: Future, 4: Future}
    "user_data_str": "",
    "cover_b64": None,
    "cover_meta": None,
    "epilogue_question": None,
    "epilogue_answer": None,
    "step_warning": None,
}
for k, v in STATE_DEFAULTS.items():
    if k not in st.session_state:
        st.session_state[k] = v

if st.session_state.scroll_to_top:
    components.html(
        "<script>window.parent.document.querySelector('section.main').scrollTo({top: 0, behavior: 'smooth'});</script>",
        height=0,
    )
    st.session_state.scroll_to_top = False


# ─────────────────────────────────────────────────────────
# 5. 이미지 / 로고 / 표지 생성 헬퍼 (스레드 안전 설계)
# ─────────────────────────────────────────────────────────
def get_logo_img_html(css_class="brand-logo-img"):
    if not LOGO_PATH:
        return ""
    try:
        with open(LOGO_PATH, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("utf-8")
        return f'<img src="data:image/png;base64,{b64}" class="{css_class}" alt="unlived logo">'
    except Exception:
        return ""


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
    """스레드 안전한 표지 생성 함수 (session_state 대신 dict 입력)"""
    raw_obj = cover_inputs["raw_obj"]
    raw_turning = cover_inputs["raw_turning"]
    raw_alt_life = cover_inputs["raw_alt_life"]
    raw_free = cover_inputs["raw_free"]
    author_name = cover_inputs["author_name"]

    subject_en = None
    book_subtitle = f"{raw_obj[:16]}에 스민 두 개의 시간"

    try:
        prompt_for_visual = (
            f"다음은 평행우주 단편소설의 핵심 소재입니다.\n"
            f"- 핵심 오브제(가장 중요): {raw_obj}\n"
            f"- 과거의 변곡점: {raw_turning}\n"
            f"- 선택하지 않은 다른 삶: {raw_alt_life} / {raw_free}\n\n"
            f"이 소설의 단행본 표지에 들어갈 '가장 임팩트 있고 시적인 흑백 연필 크로키 장면'을 설계해주세요.\n"
            f"조건:\n"
            f"1. 반드시 '핵심 오브제({raw_obj})'가 화면 중앙 클로즈업 피사체로 명확히 등장해야 하며, 그 배경이나 그림자 속에 '선택하지 않은 다른 삶의 분위기'가 서정적으로 겹쳐 보여야 합니다.\n"
            f"2. 아래 두 줄 형식을 정확히 지켜 출력하세요 (마크다운 기호 없이):\n"
            f"SCENE_EN: [25단어 이내의 구체적인 영문 시각 묘사. 글자/텍스트 제외]\n"
            f"SUBTITLE_KO: [표지에 인쇄할 문학적이고 절제된 한국어 부제, 15자 이내]"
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
        ko_match = re.search(r"SUBTITLE_KO\s*[:\-]\s*(.+)", res_text, re.IGNORECASE)
        if en_match:
            subject_en = re.sub(r"[*`\"']", "", en_match.group(1)).strip()
        if ko_match:
            book_subtitle = re.sub(r"[*`\"']", "", ko_match.group(1)).strip()
        if not subject_en:
            lines = [ln.strip() for ln in res_text.splitlines() if ln.strip()]
            if lines:
                subject_en = re.sub(r"[*`\"']", "", lines[0]).strip()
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

    return img_b64, {
        "author": author_name,
        "object": raw_obj[:20],
        "subtitle": book_subtitle,
    }


def render_book_cover_html(img_b64, meta, blueprint=None):
    if not meta:
        meta = {"author": "기록자", "object": "기억의 사물", "subtitle": "가지 않은 길의 기록"}

    novel_title = (
        blueprint.get("novel_title", "나의 가능세계") if isinstance(blueprint, dict) else "나의 가능세계"
    )
    subtitle = (
        blueprint.get("book_subtitle") or meta.get("subtitle", "가지 않은 길의 기록")
        if isinstance(blueprint, dict)
        else meta.get("subtitle", "가지 않은 길의 기록")
    )

    safe_title = html.escape(str(novel_title))
    safe_sub = html.escape(str(subtitle))
    safe_obj = html.escape(str(meta.get("object", "기억의 사물")))
    safe_author = html.escape(str(meta.get("author", "기록자")))

    if img_b64:
        img_tag = f'<img src="data:image/jpeg;base64,{img_b64}" alt="Book Cover Illustration">'
    else:
        img_tag = """
        <svg viewBox="0 0 200 240" width="70%" height="70%" fill="none" xmlns="http://www.w3.org/2000/svg">
            <circle cx="100" cy="120" r="62" stroke="#3a3228" stroke-width="1" stroke-dasharray="4 3"/>
            <path d="M60 165 C85 110, 115 110, 140 75" stroke="#231e18" stroke-width="1.4"/>
            <path d="M140 165 C115 110, 85 110, 60 75" stroke="#231e18" stroke-width="0.9" stroke-opacity="0.6"/>
            <circle cx="100" cy="120" r="4" fill="#231e18"/>
        </svg>
        """

    return f"""
    <div class="book-cover-outer">
        <div class="book-cover-inner">
            <div class="book-series-label">UNLIVED · ARCHIVE OF POSSIBLE WORLDS</div>
            <div class="book-cover-title">{safe_title}</div>
            <div class="book-cover-sub">{safe_sub}</div>
            <div class="croquis-frame">{img_tag}</div>
            <div class="book-cover-footer">
                <span>MOTIF · {safe_obj}</span>
                <span>{safe_author}의 기록</span>
            </div>
        </div>
    </div>
    """


# ─────────────────────────────────────────────────────────
# 6. 분할 소설 생성 + 백그라운드 프리페칭 함수
# ─────────────────────────────────────────────────────────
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
    raw = res.text.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL)
    data = json.loads(raw)

    # chapters 4개 안전 보장
    if "chapters" not in data or len(data["chapters"]) < 4:
        data["chapters"] = [
            {"num": 1, "title": "기척", "summary": "현재의 일상과 무의식적 습관의 도입"},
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
    """현재 장을 읽는 동안 백그라운드에서 다음 장 미리 생성"""
    next_ch = current_ch + 1
    if next_ch > 4:
        return
    if next_ch in st.session_state.chapters or next_ch in st.session_state.chapter_futures:
        return
    if current_ch not in st.session_state.chapters or not st.session_state.blueprint:
        return

    prev_tail = st.session_state.chapters[current_ch][-450:]
    bp_copy = st.session_state.blueprint
    user_data_copy = st.session_state.user_data_str

    executor = get_executor()
    st.session_state.chapter_futures[next_ch] = executor.submit(
        generate_chapter_task, next_ch, bp_copy, user_data_copy, prev_tail
    )


def ensure_chapter_loaded(ch_num: int) -> str:
    """요청한 장이 준비되어 있으면 즉시 반환, 아직 백그라운드 생성 중이면 완료 대기"""
    if ch_num in st.session_state.chapters:
        return st.session_state.chapters[ch_num]

    if ch_num in st.session_state.chapter_futures:
        with st.spinner("다음 장의 잉크가 마르는 중입니다..."):
            text = st.session_state.chapter_futures[ch_num].result()
            st.session_state.chapters[ch_num] = text
            del st.session_state.chapter_futures[ch_num]
            return text

    # 예외적으로 프리페칭이 안 걸린 경우 즉시 생성
    prev_tail = st.session_state.chapters.get(ch_num - 1, "")[-450:]
    with st.spinner(f"{ch_num}장을 펼쳐 적고 있습니다..."):
        text = generate_chapter_task(
            ch_num, st.session_state.blueprint, st.session_state.user_data_str, prev_tail
        )
        st.session_state.chapters[ch_num] = text
        return text


def generate_epilogue_answer(user_question: str) -> str:
    # 1~4장 전문 결합 (혹시 누락된 장이 없도록 보장)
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
    lines = [
        f"unlived — {bp.get('novel_title', '나의 가능세계')}",
        f"{bp.get('book_subtitle', meta.get('subtitle', ''))}",
        f"기록자: {meta.get('author', '')} | 오브제: {meta.get('object', '')}",
        "=" * 48,
        "",
    ]
    for i in range(1, 5):
        ch_title = bp.get("chapters", [{}]*4)[i - 1].get("title", f"{i}장")
        lines.append(f"{i}. {ch_title}")
        lines.append("-" * 24)
        lines.append(st.session_state.chapters.get(i, ""))
        lines.append("")
    if st.session_state.epilogue_question and st.session_state.epilogue_answer:
        lines.append("=" * 48)
        lines.append("[EPILOGUE · 단 하나의 질문]")
        lines.append(f"Q. {st.session_state.epilogue_question}")
        lines.append("")
        lines.append(st.session_state.epilogue_answer)
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────
# 7. 설문 유효성 & 성실도(50% 이상) 검증 함수
# ─────────────────────────────────────────────────────────
def is_sincere_text(val, min_len=2):
    if not val or not isinstance(val, str):
        return False
    cleaned = val.strip()
    if len(cleaned) < min_len:
        return False
    if re.fullmatch(r"[ㄱ-ㅎㅏ-ㅣ\W_]+", cleaned):
        return False
    if len(set(cleaned.replace(" ", ""))) == 1 and len(cleaned) >= 2:
        return False
    return True


def check_part0_other_job_valid():
    if st.session_state.p0_q4_type == "기타":
        if not st.session_state.p0_q4_custom or not st.session_state.p0_q4_custom.strip():
            return False
    return True


def evaluate_survey_sincerity():
    s = st.session_state
    q4_valid = (
        is_sincere_text(s.p0_q4_custom, min_len=1)
        if s.p0_q4_type == "기타"
        else (s.p0_q4_type is not None)
    )
    part_checks = {
        "I. 기본": [
            is_sincere_text(s.p0_q1, min_len=1),
            s.p0_q3 is not None,
            q4_valid,
            is_sincere_text(s.p0_q5, min_len=2),
            is_sincere_text(s.p0_q6, min_len=2),
            is_sincere_text(s.p0_q7, min_len=3),
        ],
        "II. 성향": [
            s.p1_q1 is not None,
            s.p1_q2 is not None,
            s.p1_q3 is not None,
            s.p1_q4 is not None,
            s.p1_q5 is not None,
            len(s.p1_q6) > 0,
            s.p1_q7 is not None,
            is_sincere_text(s.p1_q8, min_len=3),
            is_sincere_text(s.p1_q9, min_len=3),
            s.p1_q10 is not None,
        ],
        "III. 기억": [
            is_sincere_text(s.p2_q11, min_len=4),
            is_sincere_text(s.p2_q12, min_len=4),
            is_sincere_text(s.p2_q13, min_len=2),
            s.p2_q14 is not None,
        ],
        "IV. 미래": [
            is_sincere_text(s.p3_q15, min_len=4),
            s.p3_q16 is not None,
            is_sincere_text(s.p3_q17, min_len=3),
        ],
        "V. 다른 길": [
            is_sincere_text(s.p4_q18, min_len=4),
            is_sincere_text(s.p4_q19, min_len=2),
            s.p4_q20 is not None,
            s.p4_q21 is not None,
        ],
        "VI. 조우": [
            is_sincere_text(s.p5_q22, min_len=3),
            is_sincere_text(s.p5_q23, min_len=2),
        ],
    }

    total_items, filled_items, weak_parts = 0, 0, []
    for part_name, results in part_checks.items():
        part_total = len(results)
        part_filled = sum(1 for r in results if r)
        total_items += part_total
        filled_items += part_filled
        if part_filled < (part_total / 2):
            weak_parts.append(part_name)

    ratio = filled_items / total_items if total_items > 0 else 0.0
    return ratio, filled_items, total_items, weak_parts


def go_to_step(step_idx):
    if st.session_state.current_step == 0 and step_idx > 0:
        if not check_part0_other_job_valid():
            st.session_state.step_warning = (
                "⚠️ '4. 현재 하고 있는 일'에서 '기타'를 선택하셨습니다. "
                "아래 칸에 현재 하고 있는 일을 직접 입력하셔야 다음 단계로 넘어갈 수 있습니다."
            )
            return
    st.session_state.step_warning = None
    st.session_state.current_step = step_idx
    st.session_state.scroll_to_top = True


def clear_novel_state():
    st.session_state.blueprint = None
    st.session_state.chapters = {}
    st.session_state.chapter_futures = {}
    st.session_state.cover_b64 = None
    st.session_state.cover_meta = None
    st.session_state.epilogue_question = None
    st.session_state.epilogue_answer = None
    st.session_state.current_page = 1


def reset_all():
    for k, default_val in DEFAULT_KEYS.items():
        st.session_state[k] = default_val
    clear_novel_state()
    st.session_state.reading_mode = False
    st.session_state.current_step = 0
    st.session_state.generate_trigger = False
    st.session_state.step_warning = None
    st.session_state.scroll_to_top = True


# ─────────────────────────────────────────────────────────
# [화면 A] 입장 페이지 (unlived 브랜딩)
# ─────────────────────────────────────────────────────────
if not st.session_state.entered:
    logo_html = get_logo_img_html("brand-logo-img")
    hero_brand_block = (
        f'{logo_html}<div class="sublime-sub-brand">아직 살지 못한 나의 가능세계</div>'
        if logo_html
        else """
        <div class="sacred-geometry">
            <svg width="64" height="64" viewBox="0 0 68 68" fill="none" xmlns="http://www.w3.org/2000/svg">
                <circle cx="34" cy="34" r="30" stroke="#c8a46e" stroke-width="0.7" stroke-opacity="0.55"/>
                <circle cx="26" cy="34" r="18" stroke="#e3c998" stroke-width="0.9" stroke-opacity="0.8"/>
                <circle cx="42" cy="34" r="18" stroke="#e3c998" stroke-width="0.9" stroke-opacity="0.8"/>
                <line x1="34" y1="0" x2="34" y2="68" stroke="#c8a46e" stroke-width="0.7" stroke-opacity="0.6"/>
                <circle cx="34" cy="21" r="2" fill="#f4ece0"/>
                <circle cx="34" cy="47" r="2" fill="#f4ece0"/>
            </svg>
        </div>
        <div class="sublime-kicker">THE ARCHIVE OF UNCHOSEN PATHS</div>
        <div class="sublime-title">unlived</div>
        <div class="sublime-sub-brand">아직 살지 못한 나의 가능세계</div>
        """
    )

    intro_html = f"""
<div class="sublime-wrapper">
<div class="sublime-inner-frame">
<div class="sublime-hero">
{hero_brand_block}
</div>
<div class="sublime-divider"></div>
<div class="sublime-body-section">
<div class="sublime-epigraph">
“선택되지 않은 시간은 사라지지 않는다.<br>
다만 우리가 건너지 않은 강 건너편에서, 다른 이름으로 흐르고 있을 뿐이다.”
</div>
<div class="sublime-prose">
한 사람의 생은 무수한 선택의 기록이자,<br class="desktop-br">
동시에 그만큼 남겨진 가능성들의 총합입니다.<br><br>
<b>unlived</b>는 당신이 지나온 기억의 변곡점과 오래 간직한 사물,<br class="desktop-br">
그리고 미처 선택하지 않았던 열망을 단서 삼아<br class="desktop-br">
<b>지금의 내가 걸어갈 미래</b>와 <b>다른 길을 택한 나</b>의 조우를<br class="desktop-br">
한 권의 단편소설로 엮어냅니다.
</div>
<div class="pillar-grid">
<div class="pillar-item">
<div class="pillar-num">I · OBJECT</div>
<div class="pillar-title">기억의 사물</div>
<div class="pillar-desc">오래 간직한 물건과 무의식적 습관이 두 세계를 잇는 표식이 됩니다.</div>
</div>
<div class="pillar-item">
<div class="pillar-num">II · CHAPTERS</div>
<div class="pillar-title">한 장씩 펼치는 기록</div>
<div class="pillar-desc">맞춤형 흑백 크로키 표지 아래, 네 개의 장을 책장 넘기듯 읽어 내려갑니다.</div>
</div>
<div class="pillar-item">
<div class="pillar-num">III · ONE QUESTION</div>
<div class="pillar-title">마지막 단 하나의 질문</div>
<div class="pillar-desc">책이 닫히기 전, 건너편의 나에게 직접 단 하나의 질문을 건넬 수 있습니다.</div>
</div>
</div>
<div class="sublime-notice">
- 총 6개 장(23개 문항)으로 이루어져 있으며, <b>최소 절반(50%) 이상의 문항</b>을 채워주셔야 집필이 시작됩니다.<br>
- 추상적인 단어보다 <b>구체적인 사물의 형태, 계절의 공기, 공간의 소리와 촉감</b>을 적어주실수록 밀도 높은 단편소설이 완성됩니다.<br>
- 모든 응답은 소설 생성 즉시 휘발되며 별도로 저장되지 않습니다.
</div>
</div>
</div>
</div>
"""
    st.markdown(intro_html, unsafe_allow_html=True)

    if st.button("서재로 들어서기", type="primary", use_container_width=True):
        st.session_state.entered = True
        st.session_state.scroll_to_top = True
        st.rerun()


# ─────────────────────────────────────────────────────────
# [화면 C] 단행본 열람실 (생성 트리거 실행 + 표지 + 1~4장 책 넘김 + 5p 에필로그)
# ─────────────────────────────────────────────────────────
elif st.session_state.reading_mode or st.session_state.generate_trigger:
    top_l, top_r = st.columns([3, 1])
    with top_l:
        st.markdown(
            "<div style='font-size:1.45rem; letter-spacing:4px; color:#f4ece0; padding-top:4px;'>unlived</div>"
            "<div style='font-size:0.78rem; color:#9e9283; margin-top:-2px;'>아직 살지 못한 나의 가능세계</div>",
            unsafe_allow_html=True,
        )
    with top_r:
        if st.button("✏️ 설문으로", use_container_width=True):
            st.session_state.reading_mode = False
            st.session_state.scroll_to_top = True
            st.rerun()

    # 신규 생성 파이프라인: (1) 설계도 JSON + 표지 병렬 실행 -> (2) 1장 즉시 집필 -> (3) 2장 백그라운드 프리페칭
    if st.session_state.generate_trigger:
        st.session_state.generate_trigger = False
        clear_novel_state()
        s = st.session_state

        final_job_type = (
            s.p0_q4_custom.strip() if s.p0_q4_type == "기타" else s.p0_q4_type
        )
        user_data = f"""
        [PART 0] 이름: {s.p0_q1} / 나이: {s.p0_q2} / 성별: {s.p0_q3} / 현재 일: {final_job_type}({s.p0_q4_detail}) / 전공: {s.p0_q5} / 거주지: {s.p0_q6} / 현재 한 문장: {s.p0_q7}
        [PART 1] 편안한 공간(P1_Q1): {s.p1_q1} / 문제해결(P1_Q2): {s.p1_q2} / 선택기준(P1_Q3): {s.p1_q3}({s.p1_q3_reason}) / 관계모습(P1_Q4): {s.p1_q4} / 방어기제(P1_Q5): {s.p1_q5} / 핵심가치(P1_Q6): {', '.join(s.p1_q6)} / 결핍(P1_Q7): {s.p1_q7} / 열망(P1_Q8): {s.p1_q8} / 타인시선차이(P1_Q9): {s.p1_q9} / 중요한사람(P1_Q10): {s.p1_q10}({s.p1_q10_reason})
        [PART 2] 변곡점(P2_Q11): {s.p2_q11} / 성취기억(P2_Q12): {s.p2_q12} / 오브제(P2_Q13): {s.p2_q13} / 성장흔적(P2_Q14): {s.p2_q14}({s.p2_q14_reason})
        [PART 3] 현재목표(P3_Q15): {s.p3_q15} / 두려움(P3_Q16): {s.p3_q16} / 잃고싶지않은가치(P3_Q17): {s.p3_q17}
        [PART 4] 숨겨진욕망(P4_Q18): {s.p4_q18} / 제약없는선택(P4_Q19): {s.p4_q19} / 가장큰차이(P4_Q20): {s.p4_q20} / 가능세계나이(P4_Q21): {s.p4_q21}
        [PART 5] 첫질문(P5_Q22): {s.p5_q22} / 공통점(P5_Q23): {s.p5_q23}
        """
        st.session_state.user_data_str = user_data

        cover_inputs = {
            "raw_obj": s.p2_q13.strip() if s.p2_q13 and s.p2_q13.strip() else "오래된 은반지와 열쇠",
            "raw_turning": s.p2_q11.strip() if s.p2_q11 and s.p2_q11.strip() else "",
            "raw_alt_life": s.p4_q18.strip() if s.p4_q18 and s.p4_q18.strip() else "",
            "raw_free": s.p4_q19.strip() if s.p4_q19 and s.p4_q19.strip() else "",
            "author_name": s.p0_q1.strip() if s.p0_q1 and s.p0_q1.strip() else "무명(無名)",
        }

        status_box = st.status("🕯️ 가능세계의 첫 페이지를 여는 중입니다...", expanded=True)
        stage_text = status_box.empty()
        stage_prog = status_box.progress(15)

        try:
            executor = get_executor()
            stage_text.write("📐 **1단계:** 두 세계의 서사 설계도와 단행본 크로키 표지를 동시에 준비하고 있습니다...")

            # 설계도와 표지 생성을 동시에 병렬 실행
            bp_future = executor.submit(generate_blueprint_task, user_data)
            cover_future = executor.submit(generate_custom_croquis_cover, cover_inputs)

            blueprint = bp_future.result()
            st.session_state.blueprint = blueprint

            stage_prog.progress(55)
            stage_text.write(f"✍️ **2단계:** 《{blueprint.get('novel_title', '나의 가능세계')}》의 1장을 집필하고 있습니다...")

            # 1장만 먼저 빠르게 생성 (6~8초)
            ch1_text = generate_chapter_task(1, blueprint, user_data, "")
            st.session_state.chapters[1] = ch1_text

            stage_prog.progress(90)
            stage_text.write("🎨 **3단계:** 표지를 제본하고 책장을 펼칩니다...")

            cover_b64, cover_meta = cover_future.result()
            st.session_state.cover_b64 = cover_b64
            st.session_state.cover_meta = cover_meta

            # 1장이 열리자마자 백그라운드에서 2장 자동 프리페칭 시작
            schedule_next_chapter_prefetch(1)

            stage_prog.progress(100)
            status_box.update(label="✨ 첫 장이 펼쳐졌습니다.", state="complete", expanded=False)

            st.session_state.reading_mode = True
            st.session_state.current_page = 1
            st.rerun()

        except Exception as e:
            status_box.update(label="⚠️ 생성 중 오류가 발생했습니다.", state="error", expanded=True)
            st.error(f"서버 응답 오류: {e}")
            if st.button("설문으로 돌아가기", use_container_width=True):
                st.session_state.reading_mode = False
                st.rerun()
            st.stop()

    # ── 단행본 열람실 본문 렌더링 ──
    bp = st.session_state.blueprint
    if bp:
        # 1) 상단: 맞춤형 흑백 크로키 표지
        st.markdown(
            render_book_cover_html(st.session_state.cover_b64, st.session_state.cover_meta, bp),
            unsafe_allow_html=True,
        )

        # 책장 넘김 시 스크롤 도착 앵커
        st.markdown('<div id="book-reader-anchor"></div>', unsafe_allow_html=True)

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

        # 페이지 인디케이터 점 (1~4장 + 5 에필로그)
        dots_html = "".join(
            f'<div class="page-dot {"active" if i == page else ""}"></div>'
            for i in range(1, 6)
        )
        st.markdown(f'<div class="page-dots">{dots_html}</div>', unsafe_allow_html=True)

        roman_nums = {1: "I", 2: "II", 3: "III", 4: "IV"}
        safe_book_title = html.escape(bp.get("novel_title", "나의 가능세계"))

        # ── [1~4장] 단행본 페이지 출력 ──
        if 1 <= page <= 4:
            ch_text = ensure_chapter_loaded(page)
            # 현재 장을 열자마자 다음 장을 백그라운드에서 미리 생성
            schedule_next_chapter_prefetch(page)

            ch_meta = bp["chapters"][page - 1]
            safe_ch_title = html.escape(ch_meta.get("title", f"{page}장"))
            safe_body = html.escape(ch_text)

            st.markdown(
                f"""
                <div class="book-spread">
                    <div class="book-running-header">
                        <span>UNLIVED</span>
                        <span>{safe_book_title}</span>
                    </div>
                    <div class="book-chapter-num">CHAPTER {roman_nums[page]}</div>
                    <div class="book-chapter-title">{safe_ch_title}</div>
                    <div class="book-body-text">{safe_body}</div>
                    <div class="book-page-footer">
                        <span>{safe_ch_title}</span>
                        <span>{page} / 4</span>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            # 책 넘김 네비게이션
            nav_l, nav_c, nav_r = st.columns([1.2, 1.4, 1.2])
            with nav_l:
                if page > 1:
                    if st.button("← 이전 장", use_container_width=True):
                        st.session_state.current_page = page - 1
                        st.session_state.scroll_to_book = True
                        st.rerun()
            with nav_c:
                st.markdown(
                    f"<div style='text-align:center; color:#8f8475; font-size:0.82rem; padding-top:10px;'>"
                    f"{page}장 / 총 4장</div>",
                    unsafe_allow_html=True,
                )
            with nav_r:
                next_label = "다음 장 →" if page < 4 else "마지막 장 넘기기 →"
                if st.button(next_label, type="primary", use_container_width=True):
                    st.session_state.current_page = page + 1
                    st.session_state.scroll_to_book = True
                    st.rerun()

        # ── [5페이지] 에필로그: 단 하나의 질문 챗봇 ──
        else:
            if not st.session_state.epilogue_answer:
                st.markdown(
                    f"""
                    <div class="book-spread">
                        <div class="book-running-header">
                            <span>EPILOGUE</span>
                            <span>{safe_book_title}</span>
                        </div>
                        <div class="book-chapter-num">THE LAST CHANCE</div>
                        <div class="book-chapter-title">단 하나의 질문</div>
                        <div class="epilogue-intro">
                            책장이 완전히 닫히기 전,<br>
                            다른 선택을 한 건너편의 나에게 <b>단 하나의 질문</b>을 더 건넬 수 있는 기회가 주어졌습니다.<br><br>
                            지금 이 순간 가장 묻고 싶은 말을 아래에 적어 건네보세요.
                        </div>
                        <div class="book-page-footer">
                            <span>경계가 닫히기 직전</span>
                            <span>1회 한정</span>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

                user_q = st.text_input(
                    "건너편의 나에게 건넬 마지막 질문",
                    placeholder="예: 그 선택을 했던 날로 돌아가도 망설이지 않고 똑같이 갈 거야?",
                    label_visibility="collapsed",
                    key="epilogue_input_box",
                )

                q_col1, q_col2 = st.columns([1, 2])
                with q_col1:
                    if st.button("← 4장으로 돌아가기", use_container_width=True):
                        st.session_state.current_page = 4
                        st.session_state.scroll_to_book = True
                        st.rerun()
                with q_col2:
                    if st.button("🕯️ 질문 건네기 (단 1회)", type="primary", use_container_width=True):
                        if not user_q or len(user_q.strip()) < 2:
                            st.warning("질문을 두 글자 이상 입력해 주세요.")
                        else:
                            with st.spinner("건너편의 내가 잠시 시선을 멈추고 대답을 고릅니다..."):
                                # 혹시 4장을 거치지 않고 왔을 때를 대비해 1~4장 로드 보장
                                for i in range(1, 5):
                                    ensure_chapter_loaded(i)
                                answer = generate_epilogue_answer(user_q.strip())
                                st.session_state.epilogue_question = user_q.strip()
                                st.session_state.epilogue_answer = answer
                                st.session_state.scroll_to_book = True
                                st.rerun()
            else:
                safe_q = html.escape(st.session_state.epilogue_question)
                safe_a = html.escape(st.session_state.epilogue_answer)
                st.markdown(
                    f"""
                    <div class="book-spread">
                        <div class="book-running-header">
                            <span>POSTSCRIPT</span>
                            <span>{safe_book_title}</span>
                        </div>
                        <div class="book-chapter-num">EPILOGUE</div>
                        <div class="book-chapter-title">마지막으로 건넨 말</div>
                        <div class="epilogue-q-box">Q. “{safe_q}”</div>
                        <div class="epilogue-a-box">{safe_a}</div>
                        <div class="book-page-footer">
                            <span>UNLIVED</span>
                            <span>FIN.</span>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

                fin_c1, fin_c2 = st.columns(2)
                with fin_c1:
                    if st.button("← 1장부터 다시 읽기", use_container_width=True):
                        st.session_state.current_page = 1
                        st.session_state.scroll_to_book = True
                        st.rerun()
                with fin_c2:
                    st.download_button(
                        label="📥 소설 전문 저장하기 (.txt)",
                        data=build_download_text().encode("utf-8"),
                        file_name=f"unlived_{bp.get('novel_title', 'novel')}.txt",
                        mime="text/plain",
                        type="primary",
                        use_container_width=True,
                    )

        # ── 하단 부록 (설계 노트 & 재생성/초기화) ──
        st.markdown("---")
        with st.expander("🔍 작가의 시선: 나의 가능세계 설계 노트 보기"):
            st.markdown(f"**• 서사 구조:** {bp.get('archetype', '')}")
            st.markdown(f"**• 가면과 방어기제의 역설:** {bp.get('unconscious_habit', '')}")
            irony = bp.get("cross_irony", {})
            st.markdown(f"**• 건너편의 그늘 (Future B):** {irony.get('future_b_shadow', '')}")
            st.markdown(f"**• 일상 속 숨은 조각 (Future A):** {irony.get('future_a_spark', '')}")
            st.markdown(f"**• 오브제의 두 가지 세월:** {bp.get('object_contrast', '')}")

        res_c1, res_c2, res_c3 = st.columns(3)
        with res_c1:
            if st.button("✏️ 설문 답변 수정", use_container_width=True):
                st.session_state.reading_mode = False
                st.session_state.scroll_to_top = True
                st.rerun()
        with res_c2:
            if st.button("🔄 같은 답변으로 다시 열기", use_container_width=True):
                st.session_state.generate_trigger = True
                st.rerun()
        with res_c3:
            if st.button("🧹 처음부터 다시 하기", use_container_width=True):
                reset_all()
                st.rerun()


# ─────────────────────────────────────────────────────────
# [화면 B] 6단계 설문 페이지
# ─────────────────────────────────────────────────────────
else:
    top_col1, top_col2 = st.columns([3, 1])
    with top_col1:
        st.markdown(
            "<div style='font-size:1.85rem; letter-spacing:4px; color:#f4ece0; margin-bottom:2px;'>unlived</div>"
            "<div style='font-size:0.84rem; color:#9e9283; margin-bottom:10px;'>지금의 내가 계속 걸어간 미래와, 다른 선택을 했다면 존재했을 나</div>",
            unsafe_allow_html=True,
        )
    with top_col2:
        if st.session_state.blueprint:
            if st.button("📖 내 소설 다시 보기", type="primary", use_container_width=True):
                st.session_state.reading_mode = True
                st.session_state.scroll_to_top = True
                st.rerun()
        else:
            if st.button("표지로 돌아가기", use_container_width=True):
                st.session_state.entered = False
                st.session_state.scroll_to_top = True
                st.rerun()

    with st.expander("🎧 서재 배경음악 (BGM) 열기"):
        st.audio(
            "https://cdn.pixabay.com/download/audio/2022/05/27/audio_1808fbf07a.mp3?filename=lofi-study-112191.mp3",
            format="audio/mp3",
        )
        st.caption("재생 버튼을 누르면 설문을 작성하는 동안 잔잔한 배경음악이 흐릅니다.")

    PART_TITLES = [
        "I. 기본",
        "II. 성향",
        "III. 기억",
        "IV. 미래",
        "V. 다른 길",
        "VI. 조우",
    ]

    nav_cols = st.columns(6)
    for idx, title in enumerate(PART_TITLES):
        with nav_cols[idx]:
            btn_type = "primary" if st.session_state.current_step == idx else "secondary"
            if st.button(title, key=f"nav_{idx}", type=btn_type, use_container_width=True):
                go_to_step(idx)
                st.rerun()

    st.progress((st.session_state.current_step + 1) / len(PART_TITLES))
    st.markdown("---")

    if st.session_state.step_warning:
        st.warning(st.session_state.step_warning)

    step = st.session_state.current_step

    if step == 0:
        st.subheader("PART 0. 지금의 나")
        st.text_input("1. 소설 속에서 사용할 이름 / 닉네임", placeholder="예: 이선민", key="p0_q1")
        col1, col2 = st.columns(2)
        with col1:
            st.number_input("2. 현재 나이", min_value=10, max_value=100, key="p0_q2")
        with col2:
            st.selectbox(
                "3. 성별",
                ["남성", "여성", "기타", "답하고 싶지 않음"],
                index=None,
                placeholder="선택해주세요",
                key="p0_q3",
            )

        st.selectbox(
            "4. 현재 하고 있는 일",
            ["대학생", "직장인", "취업 준비 중", "프리랜서", "자영업", "기타"],
            index=None,
            placeholder="선택해주세요",
            key="p0_q4_type",
        )
        if st.session_state.p0_q4_type == "기타":
            st.text_input(
                "현재 하고 있는 일을 직접 입력해주세요.",
                placeholder="현재 하고 있는 일을 직접 입력해주세요.",
                key="p0_q4_custom",
            )

        st.text_input("4-1. 구체적인 일상이나 역할", placeholder="예: 학업과 취업 준비 병행 중", key="p0_q4_detail")
        st.text_input("5. 전공 또는 가장 오래 공부한 분야", placeholder="예: 경영학", key="p0_q5")
        st.text_input("6. 현재 살고 있는 곳 (국가와 도시)", placeholder="예: 대한민국 서울", key="p0_q6")
        st.text_input("7. 지금의 내 삶을 한 문장으로 표현한다면?", placeholder="예: 열심히는 하지만 약간의 회의감이 든다.", key="p0_q7")

    elif step == 1:
        st.subheader("PART 1. 나는 어떤 사람인가?")
        st.radio("1. 지친 하루의 끝, 가장 편안한 공간은?", [
            "A. 익숙한 사람들의 대화와 웃음소리가 들리는 거실",
            "B. 햇살과 음악이 흐르는 조용한 나만의 방",
            "C. 좋아하는 일에 몰입할 수 있는 작업실",
            "D. 낯선 풍경과 새로운 사람들을 만날 수 있는 거리",
        ], index=None, key="p1_q1")
        st.radio("2. 문제 발생 시 가장 먼저 하는 행동은?", [
            "A. 상황을 분석하고 해결 방법을 체계적으로 정리한다.",
            "B. 일단 행동하며 해결책을 찾아 나간다.",
            "C. 주변 사람들과 이야기하며 의견을 구한다.",
            "D. 잠시 거리를 두고 혼자 생각을 정리한다.",
        ], index=None, key="p1_q2")
        st.radio("3. 두 가지 길 중 하나만 선택해야 한다면?", [
            "A. 안정적이고 예측 가능하지만 익숙한 길",
            "B. 불확실하지만 새로운 가능성이 열려 있는 길",
        ], index=None, key="p1_q3")
        st.text_input("3-1. 그 길을 선택한 이유 (선택사항)", key="p1_q3_reason")
        st.radio("4. 여러 사람과 함께 있을 때 나는?", [
            "A. 먼저 말을 꺼내고 분위기를 이끄는 사람",
            "B. 다른 사람의 이야기를 듣고 공감하는 사람",
            "C. 상황을 정리하고 방향을 제시하는 사람",
            "D. 조용히 지켜보지만 가까운 사람에게는 다른 모습을 보여주는 사람",
        ], index=None, key="p1_q4")
        st.radio("5. 크게 상처받거나 실망했을 때 나는?", [
            "A. 감정을 직접 표현하고 상대방과 대화한다.",
            "B. 혼자 시간을 보내며 감정을 정리한다.",
            "C. 아무렇지 않은 척하며 평소처럼 행동한다.",
            "D. 상대방과 거리를 두고 관계를 다시 생각한다.",
        ], index=None, key="p1_q5")
        st.multiselect(
            "6. 가장 중요한 것 3개를 순서대로 선택해주세요.",
            ["자유와 독립성", "성취와 성장", "안정과 평온", "사랑과 깊은 유대", "인정과 명예", "새로운 경험과 자극", "경제적 풍요", "온전한 나만의 시간"],
            max_selections=3,
            placeholder="최대 3개까지 선택해주세요",
            key="p1_q6",
        )
        st.radio("7. 타인과의 관계에서 가장 견디기 힘든 순간은?", [
            "A. 나의 선택과 자유를 통제하려 할 때",
            "B. 나의 존재나 노력이 인정받지 못할 때",
            "C. 신뢰했던 사람이 약속을 어기거나 거짓말할 때",
            "D. 소중한 사람에게 외면받거나 멀어졌다고 느낄 때",
            "E. 나의 감정이나 생각을 이해받지 못할 때",
        ], index=None, key="p1_q7")
        st.text_input("8. 가장 깊은 행복이나 뭉클함을 느끼는 순간은?", placeholder="예: 오랫동안 노력한 일이 결실을 맺었을 때", key="p1_q8")
        st.text_input("9. 주변이 보는 나와 실제 나의 차이는?", placeholder="예: 겉으로는 계획적으로 보이지만 속으로는 즉흥적인 낭만을 바람", key="p1_q9")
        st.selectbox("10. 현재 삶에서 가장 중요한 사람은?", ["A. 가족", "B. 연인", "C. 친구", "D. 동료", "E. 나 자신", "F. 기타"], index=None, placeholder="선택해주세요", key="p1_q10")
        st.text_input("10-1. 그 사람이 중요한 이유", key="p1_q10_reason")

    elif step == 2:
        st.subheader("PART 2. 나를 만든 기억과 선택")
        st.text_area("11. 지금의 나를 만든 과거의 한 장면과 그 이후의 변화는?", key="p2_q11")
        st.text_area("12. 스스로가 가장 자랑스러웠던 순간과 그 이유는?", key="p2_q12")
        st.text_input("13. 오랫동안 간직하고 있는 물건과 그 기억은?", placeholder="예: 오래된 편지, 여행지 기념품, 낡은 필름 카메라", key="p2_q13")
        st.selectbox("14. 과거와 비교해 가장 크게 달라진 점은?", [
            "A. 삶에서 중요하게 생각하는 가치", "B. 사람들과 관계를 맺는 방식",
            "C. 실패와 도전을 받아들이는 태도", "D. 꿈과 미래에 대한 생각", "E. 감정을 표현하고 다루는 방식",
        ], index=None, placeholder="선택해주세요", key="p2_q14")
        st.text_input("14-1. 어떤 계기로 달라졌나요?", key="p2_q14_reason")

    elif step == 3:
        st.subheader("PART 3. 지금의 내가 향하는 미래 (Future A)")
        st.text_area("15. 지금 가장 이루고 싶은 목표와 그를 위한 노력은?", key="p3_q15")
        st.radio("16. 미래를 생각할 때 가장 두려운 것은?", [
            "A. 원하는 목표를 이루지 못하는 것", "B. 경제적으로 불안정해지는 것",
            "C. 중요한 사람들과 멀어지는 것", "D. 타인의 기대에 맞추다 나 자신을 잃는 것",
            "E. 도전하지 않은 채 후회하는 것",
        ], index=None, key="p3_q16")
        st.text_input("17. 시간이 흘러도 절대 잃고 싶지 않은 나의 모습은?", key="p3_q17")

    elif step == 4:
        st.subheader("PART 4. 선택하지 않은 길 (Future B)")
        st.text_area("18. 현실적으로 어렵지만 한 번쯤 살아보고 싶은 삶과 그 이유는?", key="p4_q18")
        st.text_input("19. 모든 제약이 사라진다면 가장 먼저 무엇을 해보고 싶나요?", key="p4_q19")
        st.radio("20. 다른 선택을 한 삶에서 가장 크게 달라졌을 것은?", [
            "A. 직업과 사회적 역할", "B. 살아가는 장소와 환경", "C. 인간관계와 소중한 사람들",
            "D. 성격과 가치관", "E. 일상과 생활 방식",
        ], index=None, key="p4_q20")
        st.selectbox("21. 몇 살의 나를 만나보고 싶나요?", ["지금과 비슷한 나이", "20대 후반", "30대", "40대", "50대", "60대 이상"], index=None, placeholder="선택해주세요", key="p4_q21")

    elif step == 5:
        st.subheader("PART 5. 두 세계가 만나는 순간")
        st.text_input("22. 다른 선택을 한 나와 마주 앉는다면 가장 먼저 무엇을 물어보고 싶나요?", key="p5_q22")
        st.text_input("23. 아무리 다른 삶을 살았더라도 똑같이 남아 있을 모습은?", key="p5_q23")

    st.markdown("---")

    btn_col1, btn_col2 = st.columns(2)
    with btn_col1:
        if step > 0:
            if st.button("⬅️ 이전 장으로", use_container_width=True):
                go_to_step(step - 1)
                st.rerun()
    with btn_col2:
        if step < 5:
            if st.button(f"다음 장으로 ({PART_TITLES[step + 1]}) ➡️", type="primary", use_container_width=True):
                go_to_step(step + 1)
                st.rerun()
        else:
            if st.button("🕯️ 나의 가능세계 책 펼치기", type="primary", use_container_width=True):
                if not check_part0_other_job_valid():
                    st.warning(
                        "⚠️ **PART 0의 '4. 현재 하고 있는 일'**에서 **'기타'**를 선택하셨으나 내용을 입력하지 않으셨습니다. "
                        "PART 0으로 돌아가 현재 하고 있는 일을 직접 입력해 주세요."
                    )
                else:
                    ratio, filled_cnt, total_cnt, weak_parts = evaluate_survey_sincerity()
                    if ratio < 0.5:
                        weak_str = ", ".join(weak_parts) if weak_parts else "전체 파트"
                        st.error(
                            f"**아직 가능세계의 기록을 엮기에 단서가 부족합니다.** (현재 성실 답변율: **{int(ratio * 100)}%** / 최소 **50%** 필요)\n\n"
                            f"비어 있거나 단답으로 작성된 문항이 많으면 소설이 생성되지 않습니다. "
                            f"특히 **[{weak_str}]**의 빈칸이나 짧은 답변을 조금만 더 구체적으로 채워주시길 부탁드립니다."
                        )
                    else:
                        st.session_state.generate_trigger = True
                        st.session_state.reading_mode = True
                        st.rerun()
