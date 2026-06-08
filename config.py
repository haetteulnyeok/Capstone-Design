# -*- coding: utf-8 -*-
"""
config.py — 공통 설정·유틸 모음
모든 스크립트(01·02·03)가 여기서 경로·키·헬퍼를 가져다 씁니다.
"""
import os
import sys
import json
import time
from pathlib import Path

from dotenv import load_dotenv

# ── 경로 ────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"            # 산출물(csv) 저장 위치
DATA_DIR.mkdir(exist_ok=True)

# 업로드한 원본 CSV 두 개를 이 폴더(또는 data/) 에 두세요.
# 두 위치 중 먼저 발견되는 파일을 사용합니다.
HOSPITAL_CSV_NAME = "전국의료기관표준데이터.csv"
HEALTH_CSV_NAME   = "지역보건의료기관현황.csv"

def find_input(name: str) -> Path:
    """원본 CSV를 BASE_DIR 또는 data/ 에서 찾는다."""
    for p in (BASE_DIR / name, DATA_DIR / name):
        if p.exists():
            return p
    raise FileNotFoundError(
        f"'{name}' 파일을 찾을 수 없습니다. "
        f"{BASE_DIR} 또는 {DATA_DIR} 안에 넣어주세요."
    )

# ── .env 로드 ───────────────────────────────────────────────────
load_dotenv(BASE_DIR / ".env")

def _key() -> str:
    """USE_ENCODING_KEY 설정에 따라 디코딩/인코딩 서비스키를 고른다."""
    use_enc = os.getenv("USE_ENCODING_KEY", "0").strip() == "1"
    dec = (os.getenv("NEMC_SERVICE_KEY_DECODING") or "").strip()
    enc = (os.getenv("NEMC_SERVICE_KEY_ENCODING") or "").strip()
    k = enc if use_enc else dec
    if not k or k.startswith("여기에"):
        sys.exit("[설정 오류] .env 에 NEMC 서비스키를 채워주세요. (.env.example 참고)")
    return k

NEMC_KEY = _key()
KAKAO_KEY = (os.getenv("KAKAO_REST_KEY") or "").strip()

# ── 시도 목록 (응급의료 API Q0 파라미터용) ──────────────────────
# 강원/전북은 명칭 개편(강원특별자치도·전북특별자치도) 후 API가 신 명칭을 받는다.
# 구 명칭은 0건이 나오므로 신 명칭을 사용. (혹시 신 명칭이 0이면 구 명칭으로 교체)
SIDO_LIST = [
    "서울특별시", "부산광역시", "대구광역시", "인천광역시", "광주광역시",
    "대전광역시", "울산광역시", "세종특별자치시", "경기도", "강원특별자치도",
    "충청북도", "충청남도", "전북특별자치도", "전라남도", "경상북도",
    "경상남도", "제주특별자치도",
]

# ── 좌표 변환기 (EPSG:5174 → WGS84) ─────────────────────────────
# 전국의료기관표준데이터의 좌표정보(X,Y)는 EPSG:5174(중부원점) 입니다.
# always_xy=True → transform(easting_X, northing_Y) → (lon, lat)
_transformer = None
def to_wgs84(x, y):
    """EPSG:5174 (X=동거리, Y=북거리) → (lat, lon). 변환 불가 시 (None, None)."""
    global _transformer
    if _transformer is None:
        from pyproj import Transformer
        _transformer = Transformer.from_crs("EPSG:5174", "EPSG:4326", always_xy=True)
    try:
        lon, lat = _transformer.transform(float(x), float(y))
        # 대한민국 영역 sanity check
        if 33.0 <= lat <= 39.5 and 124.0 <= lon <= 132.0:
            return round(lat, 6), round(lon, 6)
    except (TypeError, ValueError):
        pass
    return None, None

# ── 주소 파서 ───────────────────────────────────────────────────
def split_sido_sigungu(addr: str):
    """'서울특별시 종로구 ...' → ('서울특별시','종로구'). 실패 시 (None,None)."""
    if not isinstance(addr, str):
        return None, None
    parts = addr.split()
    sido = parts[0] if len(parts) >= 1 else None
    sigungu = parts[1] if len(parts) >= 2 else None
    return sido, sigungu

# ── 지오코딩 (카카오 주소검색) ──────────────────────────────────
def clean_address(addr: str) -> str:
    """괄호 안 부가정보 제거 등 카카오 주소검색 적중률을 높이는 정리."""
    if not isinstance(addr, str):
        return ""
    a = addr.split("(")[0]          # 괄호 이후(건물명 등) 제거
    return " ".join(a.split()).strip()

def geocode_addresses(addresses):
    """
    주소 리스트 → {원본주소: {'lat':..,'lon':..} 또는 None} 딕셔너리.
    KAKAO_REST_KEY 가 없으면 빈 dict 반환(좌표 미부여).
    결과는 data/geocode_cache.json 에 캐시되어 재실행 시 재사용됩니다.
    """
    cache_path = DATA_DIR / "geocode_cache.json"
    cache = {}
    if cache_path.exists():
        cache = json.loads(cache_path.read_text(encoding="utf-8"))

    if not KAKAO_KEY:
        log("  [건너뜀] KAKAO_REST_KEY 미설정 → 좌표 없이 진행 (needs_geocoding=True)")
        return cache  # 기존 캐시만 활용

    import requests
    sess = requests.Session()
    sess.headers.update({"Authorization": f"KakaoAK {KAKAO_KEY}"})

    def _one(q):
        """주소검색 → 실패 시 키워드검색 폴백. (lat,lon)/None/'AUTH'(인증실패)."""
        for url in ("https://dapi.kakao.com/v2/local/search/address.json",
                    "https://dapi.kakao.com/v2/local/search/keyword.json"):
            r = sess.get(url, params={"query": q}, timeout=10)
            if r.status_code in (401, 403):
                log(f"  [중단] 카카오 인증 실패 HTTP {r.status_code}: {r.text[:200]}")
                log("        → .env 의 KAKAO_REST_KEY 가 'REST API 키'인지 확인하세요"
                    " (JavaScript 키 아님).")
                return "AUTH"
            docs = r.json().get("documents", [])
            if docs:
                return (float(docs[0]["y"]), float(docs[0]["x"]))
        return None

    # 실패(None)로 캐시된 것도 재시도 → 키 고친 뒤 재실행하면 자가복구
    todo = [a for a in dict.fromkeys(addresses)
            if a and (a not in cache or cache[a] is None)]
    if not todo:
        return cache
    log(f"  지오코딩 대상 {len(todo)}건 (캐시 {len(cache)}건 보유)")

    hits = 0
    for i, addr in enumerate(todo, 1):
        res = _one(clean_address(addr))
        if res == "AUTH":
            break                       # 인증 실패 → 헛도는 호출 즉시 중단
        if res:
            cache[addr] = {"lat": round(res[0], 6), "lon": round(res[1], 6)}
            hits += 1
        else:
            cache[addr] = None
        if i % 200 == 0:
            cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
            log(f"    ...{i}/{len(todo)} (적중 {hits})")
        time.sleep(0.03)
    cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    log(f"  지오코딩 결과: 적중 {hits} / 시도 {len(todo)}")
    return cache

# ── 로깅 ────────────────────────────────────────────────────────
def log(msg: str):
    print(msg, flush=True)
