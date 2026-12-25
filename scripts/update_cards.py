import glob
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
import boto3
import requests
from bs4 import BeautifulSoup

REQUIRED_FIELDS = ("id", "issuer", "name", "summary")
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )
}

def make_slug(text: str) -> str:
    """카드명을 영문/숫자/한글 기반 고유 ID 조각으로 변환"""
    cleaned = re.sub(r"[^a-zA-Z0-9가-힣]+", "_", text.strip().lower()).strip("_")
    return cleaned or hashlib.md5(text.encode("utf-8")).hexdigest()[:8]

def load_existing_issuer_cards(issuer_key: str) -> list[dict]:
    """수집 실패 시 폴백(유지)할 기존 카드사 JSON 로드"""
    path = f"data/issuers/{issuer_key}.json"
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def save_issuer_cards(issuer_key: str, cards: list[dict]) -> None:
    os.makedirs("data/issuers", exist_ok=True)
    path = f"data/issuers/{issuer_key}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cards, f, ensure_ascii=False, indent=2)

# ---------------------------------------------------------
# 1. 카드사별 자동 수집기 (여기에 실제 공개 URL 및 CSS 선택자 연결)
# ---------------------------------------------------------
def fetch_generic_html_cards(issuer_key: str, issuer_name: str, url: str, item_selector: str, name_selector: str, summary_selector: str) -> list[dict]:
    """공개 HTML 목록 페이지에서 카드명과 한 줄 요약을 자동 추출하는 공통 수집기"""
    if not url:
        return []

    resp = requests.get(url, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    results = []
    seen = set()
    for el in soup.select(item_selector):
        name_el = el.select_one(name_selector)
        summary_el = el.select_one(summary_selector)
        if not name_el:
            continue

        name = " ".join(name_el.get_text(" ", strip=True).split())
        summary = " ".join(summary_el.get_text(" ", strip=True).split()) if summary_el else f"{issuer_name} 주요 혜택 카드"
        card_id = f"{issuer_key}_{make_slug(name)}"
        if card_id in seen:
            continue
        seen.add(card_id)

        results.append({
            "id": card_id,
            "issuer": issuer_name,
            "name": name,
            "summary": summary
        })
    return results

def get_issuer_sources() -> list[dict]:
    """
    수집 대상 카드사 목록 설정.
    url에 실제 공개 목록 페이지 주소를 넣고, 브라우저 개발자도구(F12)로 확인한 CSS 선택자를 지정하세요.
    """
    return [
        {
            "key": "shinhan",
            "name": "신한카드",
            "url": "https://www.shinhancard.com/pconts/html/card/credit/CONFM70002/CONFM70002R01.html?crustMenuId=ms223",  # 예: 공개 카드 목록 URL
            "item_selector": "li.product-section__item",
            "name_selector": ".card__footer",
            "summary_selector": ".card__benefits",
        },
        {
            "key": "samsung",
            "name": "삼성카드",
            "url": "",
            "item_selector": ".card-item",
            "name_selector": ".card-name",
            "summary_selector": ".card-benefit",
        },
        {
            "key": "kb",
            "name": "KB국민카드",
            "url": "",
            "item_selector": ".card-item",
            "name_selector": ".card-name",
            "summary_selector": ".card-benefit",
        },
        {
            "key": "lotte",
            "name": "롯데카드",
            "url": "",
            "item_selector": ".card-item",
            "name_selector": ".card-name",
            "summary_selector": ".card-benefit",
        },
    ]

# ---------------------------------------------------------
# 2. 검증 및 안전 병합
# ---------------------------------------------------------
def validate_cards(cards: list[dict]) -> None:
    if not cards:
        raise ValueError("전체 카드 목록이 비어 있어 업로드를 중단합니다.")
    seen_ids = set()
    for idx, card in enumerate(cards):
        for field in REQUIRED_FIELDS:
            val = card.get(field)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"[{idx}]번 카드의 '{field}' 필드가 비어 있습니다: {card}")
        cid = card["id"].strip()
        if cid in seen_ids:
            raise ValueError(f"중복된 카드 ID 발견: {cid}")
        seen_ids.add(cid)

def main():
    all_cards = []
    sources = get_issuer_sources()

    for src in sources:
        key, name = src["key"], src["name"]
        existing = load_existing_issuer_cards(key)

        try:
            if not src["url"]:
                print(f"[{name}] 수집 URL 미설정 -> 기존 데이터({len(existing)}건) 유지")
                fetched = existing
            else:
                print(f"[{name}] 자동 수집 시작: {src['url']}")
                fetched = fetch_generic_html_cards(
                    key, name, src["url"],
                    src["item_selector"], src["name_selector"], src["summary_selector"]
                )
                time.sleep(1.5)  # 대상 서버 부하 방지 대기

                # 안전장치: 갑자기 기존 대비 절반 이하로 줄면 수집 오류로 간주하고 기존 데이터 유지
                if existing and len(fetched) < max(1, len(existing) // 2):
                    print(f"[{name}] 경고: 수집 건수 급감({len(existing)} -> {len(fetched)}). 기존 데이터 유지")
                    fetched = existing
                elif not fetched:
                    print(f"[{name}] 경고: 수집 결과 0건. 기존 데이터 유지")
                    fetched = existing
                else:
                    save_issuer_cards(key, fetched)
                    print(f"[{name}] 자동 갱신 완료: {len(fetched)}건")
        except Exception as e:
            print(f"[{name}] 수집 오류({e}) -> 기존 데이터({len(existing)}건)로 안전 폴백")
            fetched = existing

        all_cards.extend(fetched)

    # sources에 없는 추가 JSON 파일이 data/issuers/에 있으면 함께 포함
    configured_keys = {s["key"] for s in sources}
    for path in sorted(glob.glob("data/issuers/*.json")):
        file_key = os.path.splitext(os.path.basename(path))[0]
        if file_key not in configured_keys:
            all_cards.extend(load_existing_issuer_cards(file_key))

    validate_cards(all_cards)
    all_cards.sort(key=lambda c: (c["issuer"], c["id"]))

    cards_bytes = json.dumps(all_cards, ensure_ascii=False, indent=2).encode("utf-8")
    content_hash = hashlib.sha256(cards_bytes).hexdigest()[:12]

    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ["R2_ACCOUNT_ENDPOINT"],
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        region_name="auto"
    )
    bucket = os.environ["R2_BUCKET_NAME"]

    # 버전 동일 시 업로드 생략
    try:
        obj = s3.get_object(Bucket=bucket, Key="version.json")
        if json.loads(obj["Body"].read().decode("utf-8")).get("version") == content_hash:
            print(f"변경 사항 없음 (version={content_hash}). R2 업로드 생략")
            return
    except Exception:
        pass

    version_bytes = json.dumps({
        "version": content_hash,
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "count": len(all_cards)
    }, ensure_ascii=False, indent=2).encode("utf-8")

    s3.put_object(
        Bucket=bucket,
        Key="cards_data.json",
        Body=cards_bytes,
        ContentType="application/json; charset=utf-8",
        CacheControl="public, max-age=3600"
    )
    s3.put_object(
        Bucket=bucket,
        Key="version.json",
        Body=version_bytes,
        ContentType="application/json; charset=utf-8",
        CacheControl="public, max-age=300"
    )
    print(f"R2 업로드 완료! version={content_hash}, count={len(all_cards)}")

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[치명적 오류] 파이프라인 중단: {e}", file=sys.stderr)
        sys.exit(1)
