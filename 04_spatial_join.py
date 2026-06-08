# -*- coding: utf-8 -*-
"""
04_spatial_join.py
C단계 1조각 — 행정경계 공간조인 (+ 품질점검 + 중복표시 + 수요노드 생성)

하는 일:
  1) 통합 시설을 읍면동 폴리곤에 공간조인 → 각 시설에 dong_code/dong_name 부여
  2) 품질점검: 어느 폴리곤에도 안 들어가는 점 = 지오코딩이 튄 좌표 → 목록 출력
  3) 중복표시: 이미 응급의료기관인 병원후보(기준선과 150m 이내) → is_existing_ed=True
  4) 수요노드: 읍면동 중심점(centroid) → dong_nodes.csv (B단계 인구결합 대기)

입력: data/facilities_unified.csv, boundaries/*.json
출력: data/facilities_with_admin.csv, data/dong_nodes.csv
"""
import geopandas as gpd
import pandas as pd

from config import DATA_DIR, BASE_DIR, log

BND  = BASE_DIR / "boundaries"
DONG = BND / "skorea_submunicipalities_geo_simple.json"   # 읍면동 3,482
SGG  = BND / "skorea_municipalities_geo_simple.json"       # 시군구 251
METER_CRS = 5179   # UTM-K, 거리 계산용(미터)


def main():
    uni = pd.read_csv(DATA_DIR / "facilities_unified.csv")
    has = uni.dropna(subset=["lat", "lon"]).copy()
    log(f"시설 {len(uni)}건 중 좌표 보유 {len(has)}건 → 공간조인")

    fac = gpd.GeoDataFrame(
        has, geometry=gpd.points_from_xy(has["lon"], has["lat"]), crs="EPSG:4326")

    dong = gpd.read_file(DONG)[["code", "name", "geometry"]].rename(
        columns={"code": "dong_code", "name": "dong_name"})
    dong = dong.set_crs("EPSG:4326", allow_override=True)

    # 1) 읍면동 공간조인
    joined = gpd.sjoin(fac, dong, how="left", predicate="within")
    joined = joined[~joined.index.duplicated(keep="first")].drop(columns=["index_right"])
    joined = joined.reset_index(drop=True)

    # 2) 품질점검 — 경계 밖 점
    inb = joined["dong_code"].notna()
    log(f"  경계 내 {int(inb.sum())}건 / 경계 밖(좌표 의심) {int((~inb).sum())}건")
    bad = joined[~inb]
    if len(bad):
        log("  ⚠ 경계 밖 점 예시 (좌표 점검 필요):")
        for _, r in bad.head(10).iterrows():
            log(f"     [{r['role']}] {r['name']} ({r['sido']}/{r['sigungu']}) "
                f"{r['lat']},{r['lon']}")

    # 시군구/시도 코드·이름 derive (읍면동 코드 앞자리)
    joined["sigungu_code"] = joined["dong_code"].str[:5]
    joined["sido_code"] = joined["dong_code"].str[:2]
    sgg = gpd.read_file(SGG)[["code", "name"]].rename(
        columns={"code": "sigungu_code", "name": "sigungu_bnd"})
    joined = joined.merge(sgg, on="sigungu_code", how="left")

    # 3) 중복표시 — 이미 응급의료기관인 병원후보
    joined["is_existing_ed"] = False
    base = joined[(joined["role"] == "baseline_emergency") & joined.geometry.notna()]
    upg  = joined[(joined["role"] == "upgrade_candidate") & joined.geometry.notna()]
    if len(base) and len(upg):
        b = base.to_crs(METER_CRS)
        u = upg.to_crs(METER_CRS)
        near = gpd.sjoin_nearest(u, b[["geometry"]], how="left",
                                 max_distance=150, distance_col="_d")
        dup_idx = near.loc[near["_d"].notna()].index.unique()
        joined.loc[dup_idx, "is_existing_ed"] = True
        log(f"  중복표시(이미 응급실인 병원후보, 150m 이내): {len(dup_idx)}건 "
            f"→ 최적화에서 신규후보에서 제외 대상")

    out = joined.drop(columns="geometry")
    p1 = DATA_DIR / "facilities_with_admin.csv"
    out.to_csv(p1, index=False, encoding="utf-8-sig")
    log(f"저장: {p1}  ({len(out)}건)")

    # 4) 수요노드 — 읍면동 중심점
    cen = dong.to_crs(METER_CRS).geometry.centroid.to_crs("EPSG:4326")
    nodes = pd.DataFrame({
        "dong_code": dong["dong_code"],
        "dong_name": dong["dong_name"],
        "sigungu_code": dong["dong_code"].str[:5],
        "sido_code": dong["dong_code"].str[:2],
        "lat": cen.y.round(6),
        "lon": cen.x.round(6),
    })
    p2 = DATA_DIR / "dong_nodes.csv"
    nodes.to_csv(p2, index=False, encoding="utf-8-sig")
    log(f"저장: {p2}  (수요노드 {len(nodes)}개 = 읍면동 중심점; 인구는 B단계에서 결합)")

    # 요약
    log("─" * 48)
    log("role 별 경계내 시설 수:")
    g = joined[joined["dong_code"].notna()].groupby("role").size()
    for r, n in g.items():
        log(f"  {r:20s} {n}")


if __name__ == "__main__":
    main()
