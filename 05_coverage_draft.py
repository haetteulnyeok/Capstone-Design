# -*- coding: utf-8 -*-
"""
05_coverage_draft.py
취약지 초안 (직선거리 근사) — OSRM 전 단계의 빠른 1차 진단.

논리: 수요노드(읍면동 중심점)마다 가장 가까운 '기존 응급의료기관'까지의
      직선거리를 재고, 도로우회·평균속도로 예상 이동시간을 추정.
      추정 30분 초과 = 취약지 후보.

가정(맨 위 상수에서 조정):
  SPEED_KMH, DETOUR, THRESH_MIN
※ 직선거리 근사이므로 절대수치보다 '상대적 취약 순위'로 해석. OSRM으로 정밀화 예정.

입력: data/dong_nodes.csv, data/facilities_with_admin.csv
출력: data/dong_coverage.csv
"""
import geopandas as gpd
import pandas as pd

from config import DATA_DIR, log

SPEED_KMH = 50.0
DETOUR    = 1.3
THRESH_MIN = 30.0
METER_CRS = 5179


def main():
    nodes = pd.read_csv(DATA_DIR / "dong_nodes.csv")
    fac = pd.read_csv(DATA_DIR / "facilities_with_admin.csv")

    ed = fac[fac["role"] == "baseline_emergency"].dropna(subset=["lat", "lon"]).copy()
    log(f"수요노드(읍면동) {len(nodes)}개 / 공급(기존 응급실) {len(ed)}개로 도달권 계산")

    n_gdf = gpd.GeoDataFrame(
        nodes, geometry=gpd.points_from_xy(nodes["lon"], nodes["lat"]),
        crs="EPSG:4326").to_crs(METER_CRS)
    e_gdf = gpd.GeoDataFrame(
        ed, geometry=gpd.points_from_xy(ed["lon"], ed["lat"]),
        crs="EPSG:4326").to_crs(METER_CRS)
    e_gdf = e_gdf[["name", "grade", "geometry"]].rename(
        columns={"name": "nearest_ed", "grade": "nearest_ed_grade"})

    near = gpd.sjoin_nearest(n_gdf, e_gdf, how="left", distance_col="dist_m")
    near = near[~near.index.duplicated(keep="first")].reset_index(drop=True)

    near["dist_km"] = (near["dist_m"] / 1000).round(2)
    near["est_min"] = (near["dist_km"] * DETOUR / SPEED_KMH * 60).round(1)
    near["is_vulnerable"] = near["est_min"] > THRESH_MIN

    out = near[["dong_code", "dong_name", "sigungu_code",
                "nearest_ed", "nearest_ed_grade", "dist_km", "est_min",
                "is_vulnerable"]]
    p = DATA_DIR / "dong_coverage.csv"
    out.to_csv(p, index=False, encoding="utf-8-sig")
    log(f"저장: {p}")

    vul = out[out["is_vulnerable"]].copy()
    log("-" * 52)
    log(f"가정: 평균 {SPEED_KMH:.0f}km/h, 우회 x{DETOUR}, 기준 {THRESH_MIN:.0f}분")
    log(f"취약지(추정 {THRESH_MIN:.0f}분 초과): {len(vul)} / {len(out)} 읍면동 "
        f"({len(vul)/len(out)*100:.1f}%)")
    log(f"전국 평균 최근접 응급실 거리: {out['dist_km'].mean():.1f}km, "
        f"중앙값 {out['dist_km'].median():.1f}km")
    log("-" * 52)
    log("시도별 취약 읍면동 수 (상위 10):")
    vul["sido_code"] = vul["sigungu_code"].astype(str).str[:2]
    SIDO = {"11":"서울","21":"부산","22":"대구","23":"인천","24":"광주","25":"대전",
            "26":"울산","29":"세종","31":"경기","32":"강원","33":"충북","34":"충남",
            "35":"전북","36":"전남","37":"경북","38":"경남","39":"제주"}
    for k, v in vul["sido_code"].map(SIDO).value_counts().head(10).items():
        log(f"  {k}: {v}")
    log("-" * 52)
    log("가장 먼 읍면동 Top 10 (취약 핵심):")
    for _, r in out.nlargest(10, "dist_km").iterrows():
        log(f"  {r['dong_name']} - {r['dist_km']}km (~{r['est_min']}분), 최근접: {r['nearest_ed']}")
    log("\n※ 직선거리 근사 결과. 인구가중(B)·OSRM 정밀화로 보완 예정.")


if __name__ == "__main__":
    main()
