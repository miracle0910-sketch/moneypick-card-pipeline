import hashlib
import json
import os
from datetime import datetime, timezone
import boto3

# 1. 카드 데이터 생성 (실제 운영 시 이 부분에서 공개 데이터 수집·파싱 수행)
def build_card_catalog():
    return [
        {
            "id": "shinhan_hipoint",
            "issuer": "신한카드",
            "name": "신한 Hi-Point",
            "summary": "백화점·편의점·카페 등 업종별 포인트 적립"
        },
        {
            "id": "samsung_idon",
            "issuer": "삼성카드",
            "name": "삼성 iD ON",
            "summary": "배달앱·커피·델리 할인 및 교통·통신 할인"
        },
        {
            "id": "kb_allez",
            "issuer": "KB국민카드",
            "name": "KB ALL ez",
            "summary": "일상 생활 영역 간편결제 및 기본 할인"
        },
        {
            "id": "lotte_localikit",
            "issuer": "롯데카드",
            "name": "LOCA LIKIT",
            "summary": "스타벅스·편의점·배달·대중교통 할인"
        }
    ]

def main():
    cards = build_card_catalog()
    cards_json_str = json.dumps(cards, ensure_ascii=False, indent=2)
    cards_bytes = cards_json_str.encode("utf-8")

    # 내용 기반 해시로 버전 생성 (데이터가 안 바뀌면 해시도 동일)
    content_hash = hashlib.sha256(cards_bytes).hexdigest()[:12]
    version_payload = {
        "version": content_hash,
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "count": len(cards)
    }
    version_bytes = json.dumps(version_payload, ensure_ascii=False, indent=2).encode("utf-8")

    # Cloudflare R2 업로드 (S3 호환 클라이언트 사용)
    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ["R2_ACCOUNT_ENDPOINT"],
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        region_name="auto"
    )
    bucket = os.environ["R2_BUCKET_NAME"]

    s3.put_object(
        Bucket=bucket,
        Key="cards_data.json",
        Body=cards_bytes,
        ContentType="application/json; charset=utf-8",
        CacheControl="public, max-age=3600"  # CDN 1시간 캐시
    )
    s3.put_object(
        Bucket=bucket,
        Key="version.json",
        Body=version_bytes,
        ContentType="application/json; charset=utf-8",
        CacheControl="public, max-age=300"   # 버전 파일은 5분 캐시
    )

    print(f"업로드 완료! version={content_hash}, count={len(cards)}")

if __name__ == "__main__":
    main()
