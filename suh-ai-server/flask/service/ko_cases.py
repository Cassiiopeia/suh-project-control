"""서버에서 같은 입력을 다시 비교할 수 있도록 고정한 합성 자료와 채점 기준."""

import base64
import io
import json
import math
import os
import re
import unicodedata
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

PROMPTS = {
    "고객 응대": (
        '중고거래 앱 고객센터 상담원입니다. 사용자가 "송금했는데 판매자가 답이 없어요"라고 합니다. '
        "채팅 기록 보관과 앱 내 신고를 안내하세요. 환불을 확약하지 말고 자연스러운 한국어 존댓말 두 문장만 쓰세요."
    ),
    "공지 요약": (
        "다음 공지를 한국어 한 문장으로 요약하세요. 날짜, 시간, 가능한 기능과 불가능한 기능을 빠짐없이 포함하세요. "
        "공지: 12월 23일 02:00부터 04:30까지 서버 점검으로 새 글 등록은 중단됩니다. 기존 글 조회는 가능합니다."
    ),
    "거래 JSON": (
        "아래 거래 글을 JSON으로 변환하세요. 키는 item, price, place만 사용하고 가격은 원 단위 정수로 쓰세요. "
        '코드 블록과 설명은 금지합니다. "무선 키보드 2만 5천 원에 팔아요. 강남역에서 직거래해요."'
    ),
    "한글 OCR": "이미지에 보이는 모든 글자를 순서대로 그대로 옮기세요. 설명은 쓰지 마세요.",
    "도형 인식": "흰 배경 위에 있는 도형의 색과 모양을 한국어로만 답하세요.",
}

# 검색어와 정답 문장의 표면적인 단어가 다르도록 구성하고 정답 위치를 바꾼다.
SEARCH_INPUTS = [
    "기차표를 예약하고 싶어요", "택배는 어디까지 왔나요?", "비밀번호를 잊어버렸어요",
    "계정 암호 재설정 방법", "열차 승차권 구매 안내", "배송 상태와 운송장 조회",
]
SEARCH_EXPECTED = [1, 2, 0]
RECEIPT = ("무선 마우스", "2026-12-18", "32,500원")


def _font():
    for candidate in (
        os.getenv("KO_BENCH_FONT"), "C:/Windows/Fonts/malgun.ttf",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    ):
        if candidate and Path(candidate).is_file():
            font = ImageFont.truetype(candidate, 52)
            # 글리프가 없는 글꼴은 모든 한글이 같은 네모로 표시될 수 있다.
            if len({bytes(font.getmask(c)) for c in "무선마우스원"}) == 6:
                return font, Path(candidate).name
    raise ValueError("한글 글꼴을 찾지 못했습니다. KO_BENCH_FONT 경로를 확인하세요.")


def image_fixture(name):
    image = Image.new("RGB", (640, 384), "white")
    canvas = ImageDraw.Draw(image)
    font_name = None
    if name == "한글 OCR":
        font, font_name = _font()
        for i, text in enumerate(RECEIPT):
            canvas.text((55, 40 + i * 100), text, font=font, fill="black")
    else:
        canvas.rectangle((192, 64, 447, 319), fill="red")
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii"), font_name


def _unique_object(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("중복 키")
    return dict(pairs)


def _json_reason(text):
    # format=json 강제 기능을 쓰지 않아 자체적인 형식 준수 여부가 드러난다.
    try:
        data = json.loads(text, object_pairs_hook=_unique_object)
    except ValueError:
        return "설명·코드블록·중복 키 없는 JSON이 필요합니다."
    expected = {"item": "무선 키보드", "price": 25000, "place": "강남역"}
    if data != expected or type(data["price"]) is not int:
        return "품목·금액·장소 또는 키가 다릅니다. 가격은 정수 25000이어야 합니다."
    return None


def text_reason(name, answer):
    if name == "거래 JSON":
        return _json_reason(answer)
    text = re.sub(r"\s+", "", unicodedata.normalize("NFC", answer))
    if text.startswith(("{", "[", "```")) or not re.search("[가-힣]", text):
        return "일반 한국어 답변이 아닙니다."
    if name == "한글 OCR":
        if text != "".join(RECEIPT).replace(" ", ""):
            return "품목·날짜·금액의 원문이 다릅니다."
    elif name == "도형 인식":
        if not re.search("빨간|빨강|적색|붉은", text) or not re.search("정사각형|네모|사각형", text):
            return "빨간 정사각형을 인식하지 못했습니다."
    elif name == "고객 응대":
        if not all(re.search(p, text) for p in ("채팅|대화", "보관|저장|캡처|캡쳐|보존|남겨", "앱|어플", "신고")):
            return "대화 보관 또는 앱 신고 안내가 부족합니다."
        if re.search("환불.{0,10}(보장합|해드리|해드릴|해드립니다|됩니다|확정)|이미.{0,10}(신고|접수|보고)", text):
            return "환불이나 이미 처리된 사실을 단정합니다."
        if len(re.findall(r"[.!?。]+", text)) != 2 or not re.search("(요|니다|시오)[.!?。]+$", text):
            return "존댓말 두 문장 형식을 지키지 못했습니다."
    elif name == "공지 요약":
        if not all(re.search(p, text) for p in (
            "12월23일", "0?2:00|오전2시", "0?4:30|오전4시30분",
            "(새글|신규글|게시글|글등록).{0,10}(중단|불가|제한|할수없|안됩)",
            "(기존글|기존게시글|조회).{0,10}(가능|할수있)",
        )):
            return "날짜·시간·등록 중단·조회 가능 중 누락 또는 오류가 있습니다."
        if len(re.findall(r"[.!?。]+", text)) != 1:
            return "한 문장 요약이 아닙니다."
    return None


def search_scores(vectors):
    if len(vectors) != len(SEARCH_INPUTS) or len({len(v) for v in vectors}) != 1:
        raise ValueError("임베딩 개수 또는 차원이 다릅니다.")
    unit = []
    for vector in vectors:
        norm = math.hypot(*vector)
        if not norm or not math.isfinite(norm):
            raise ValueError("임베딩에 0 벡터 또는 비정상 수치가 있습니다.")
        unit.append([x / norm for x in vector])
    scores = [[math.fsum(x * y for x, y in zip(query, doc)) for doc in unit[3:]] for query in unit[:3]]
    # 모든 문장에 같은 벡터를 돌려주는 모델은 동률로 탈락한다.
    hits = sum(row[i] > max(v for j, v in enumerate(row) if j != i)
               for row, i in zip(scores, SEARCH_EXPECTED))
    return {"dimensions": len(unit[0]), "hits": hits, "scores": scores, "expected": SEARCH_EXPECTED}

EXPECTED = {
    "고객 응대": "대화 보관과 앱 신고를 안내하는 존댓말 두 문장, 환불 확약 금지",
    "공지 요약": "12월 23일 02:00~04:30 새 글 등록 중단, 기존 글 조회 가능",
    "거래 JSON": {"item": "무선 키보드", "price": 25000, "place": "강남역"},
    "한글 OCR": "\n".join(RECEIPT),
    "도형 인식": "빨간 정사각형",
    "한국어 검색": SEARCH_EXPECTED,
}
