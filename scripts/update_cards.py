import glob
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
import boto3

REQUIRED_FIELDS = ("id", "issuer", "name", "summary")
MIN_CARD_COUNT = 4  # 카드가 늘어나면 20, 50 등으로 점진적으로 상향하세요.

def load_all_cards() -> list[dict]:
    cards = []
    json_files = sorted(glob.glob("data/issuers/*.json"))
    if not json_files:
        raise ValueError("data/issuers/ 폴더에 카드사 JSON 파일이 없습니다.")

    for path in json_files:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            if not isinstance(data, list):
                raise ValueError(f"{path}: 최상위 구조는 JSON 배열([])이어야 합니다.")
            cards.extend(data)
    return cards

def validate_cards(cards: list[dict]) -> None:
    if len(cards) < MIN_CARD_COUNT:
        raise ValueError(f"카드 수 부족: {len(cards)}건 (최소 {MIN_CARD_COUNT}건 필요)")

    seen_ids = set()
    for idx, card in enumerate(cards):
        for field in REQUIRED_FIELDS:
            val = card.get(field)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"[{idx}]번 항목의 '{field}' 값이 비어 있거나 문자열이 아닙니다: {card}")

        card_id = card["id"].strip()
        if card_id in seen_ids:
            raise ValueError(f"중복된 카드 id 발견: {card_id}")
        seen_ids.add(card_id)

def main():
    cards = load_all_cards()
    validate_cards(cards)

    # 정렬해 두면 파일 순서가 바뀌어도 불필요한 해시 변경을 막을 수 있음
    cards.sort(key=lambda c: (c["issuer"], c["id"]))

    cards_json_str = json.dumps(cards, ensure_ascii=False, indent=2)
    cards_bytes = cards_json_str.encode("utf-8")
    content_hash = hashlib.sha256(cards_bytes).hexdigest()[:12]

    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ["R2_ACCOUNT_ENDPOINT"],
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        region_name="auto"
    )
    bucket = os.environ["R2_BUCKET_NAME"]

    # 기존 version.json과 해시가 동일하면 업로드 생략
    try:
        obj = s3.get_object(Bucket=bucket, Key="version.json")
        current_version = json.loads(obj["Body"].read().decode("utf-8")).get("version")
        if current_version == content_hash:
            print(f"변경 사항 없음 (version={content_hash}). 업로드를 생략합니다.")
            return
    except Exception:
        pass  # 첫 실행 등으로 version.json이 없으면 그대로 진행

    version_payload = {
        "version": content_hash,
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "count": len(cards)
    }
    version_bytes = json.dumps(version_payload, ensure_ascii=False, indent=2).encode("utf-8")

    # cards_data.json을 먼저 올리고, 마지막에 version.json을 갱신해야
    # 앱이 새 버전을 보고 아직 안 올라간 파일을 받는 상황을 방지할 수 있음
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
    print(f"안전 검증 및 업로드 완료! version={content_hash}, count={len(cards)}")

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[오류] 파이프라인 중단: {e}", file=sys.stderr)
        sys.exit(1)
