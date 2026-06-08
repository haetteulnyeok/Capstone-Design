# -*- coding: utf-8 -*-
"""
02_ingest_csv.py
업로드한 두 CSV 를 후보 레이어로 정제한다.

  (1) 전국의료기관표준데이터.csv → upgrade_candidate (등급상향 후보)
        - 영업 중 + 종별 in {상급종합병원, 종합병원, 병원}
        - 좌표 EPSG:5174 → WGS84 변환 (좌표 없는 곳은 주소 지오코딩 시도)
  (2) 지역보건의료기관현황.csv   → new_candidate (신설 후보)
        - 보건소·지소·진료소 등 전부
        - 좌표가 없어 주소 지오코딩 필요 (카카오 키 있을 때만)

출력: data/upgrade_candidates.csv , data/new_candidates.csv
"""
import pandas as pd

from config import (find_input, HOSPITAL_CSV_NAME, HEALTH_CSV_NAME, DATA_DIR,
                    to_wgs84, split_sido_sigungu, geocode_addresses, log)

# 등급상향(=응급실 운영 가능) 후보로 볼 의료기관 종별
UPGRADE_TYPES = {"상급종합병원", "종합병원", "병원"}


def _apply_geocode(df, addr_col):
    """좌표가 비어있는 행을 주소 기반으로 채운다(가능한 경우)."""
    need = df[df["lat"].isna()]
    if need.empty:
        return df
    cache = geocode_addresses(need[addr_col].tolist())
    if not cache:
        return df
    for idx, addr in need[addr_col].items():
        hit = cache.get(addr)
        if hit:
            df.at[idx, "lat"] = hit["lat"]
            df.at[idx, "lon"] = hit["lon"]
    return df


def ingest_hospitals():
    path = find_input(HOSPITAL_CSV_NAME)
    df = pd.read_csv(path, encoding="cp949", low_memory=False)
    log(f"[병원] 원본 {len(df)}행 로드: {path.name}")

    # 영업 중만
    df = df[df["영업상태명"].astype(str).str.contains("영업", na=False)]
    # 등급상향 후보 종별만
    df = df[df["의료기관종별명"].isin(UPGRADE_TYPES)].copy()
    log(f"[병원] 영업중 + 종합/병원 = {len(df)}행")

    # 좌표 변환 (EPSG:5174 → WGS84)
    lats, lons = [], []
    for x, y in zip(df["좌표정보(X)"], df["좌표정보(Y)"]):
        lat, lon = (None, None) if pd.isna(x) or pd.isna(y) else to_wgs84(x, y)
        lats.append(lat); lons.append(lon)
    df["lat"], df["lon"] = lats, lons

    addr_full = df["도로명주소"].fillna("").where(df["도로명주소"].notna(), df["지번주소"])
    addr_full = addr_full.fillna(df["지번주소"]).fillna("")
    sido, sigungu = zip(*(split_sido_sigungu(a) for a in addr_full))

    out = pd.DataFrame({
        "fac_id": "UP_" + df["관리번호"].astype(str),
        "name": df["사업장명"],
        "role": "upgrade_candidate",
        "grade": df["의료기관종별명"],
        "lat": df["lat"],
        "lon": df["lon"],
        "sido": sido,
        "sigungu": sigungu,
        "beds": pd.to_numeric(df["병상수"], errors="coerce"),
        "specialties": df["진료과목내용명"],
        "address": addr_full.values,
        "source": "전국의료기관표준데이터",
    }).reset_index(drop=True)

    out["address"] = out["address"].astype(str)
    log(f"[병원] 좌표 변환 성공 {out['lat'].notna().sum()} / 결측 {out['lat'].isna().sum()}")
    out = _apply_geocode(out, "address")          # 결측분 주소 지오코딩 시도
    out["needs_geocoding"] = out["lat"].isna()

    p = DATA_DIR / "upgrade_candidates.csv"
    out.to_csv(p, index=False, encoding="utf-8-sig")
    log(f"[병원] 저장: {p}  ({len(out)}건, 좌표보유 {out['lat'].notna().sum()})\n")
    return out


def ingest_health_centers():
    path = find_input(HEALTH_CSV_NAME)
    df = pd.read_csv(path, encoding="cp949")
    log(f"[보건] 원본 {len(df)}행 로드: {path.name}")

    out = pd.DataFrame({
        "fac_id": "NEW_" + df.index.astype(str),
        "name": df["보건기관명"],
        "role": "new_candidate",
        "grade": df["기관유형"],               # 보건소/보건지소/보건진료소 등
        "lat": pd.NA,                           # 원본에 좌표 없음
        "lon": pd.NA,
        "sido": df["시도"],
        "sigungu": df["시군구"],
        "eupmyeondong": df["읍면동명"],
        "is_island": df["도서지역 여부"].astype(str).str.strip().eq("예"),
        "address": df["주소"].astype(str),
        "source": "지역보건의료기관현황",
    })

    out = _apply_geocode(out, "address")          # 카카오 키 있으면 좌표 채움
    out["needs_geocoding"] = out["lat"].isna()

    p = DATA_DIR / "new_candidates.csv"
    out.to_csv(p, index=False, encoding="utf-8-sig")
    log(f"[보건] 저장: {p}  ({len(out)}건, 좌표보유 {out['lat'].notna().sum()}, "
        f"도서지역 {int(out['is_island'].sum())})\n")
    return out


def main():
    ingest_hospitals()
    ingest_health_centers()


if __name__ == "__main__":
    main()
