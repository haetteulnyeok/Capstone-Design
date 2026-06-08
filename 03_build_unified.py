# -*- coding: utf-8 -*-
"""
03_build_unified.py
세 레이어(baseline_emergency / upgrade_candidate / new_candidate)를
하나의 통합 시설 테이블로 합친다 = 입지 분석의 입력 데이터.

입력: data/emergency_baseline.csv, data/upgrade_candidates.csv, data/new_candidates.csv
출력: data/facilities_unified.csv
"""
import pandas as pd

from config import DATA_DIR, log

# 통합 스키마 컬럼 순서
COLS = ["fac_id", "name", "role", "grade", "lat", "lon",
        "sido", "sigungu", "eupmyeondong", "beds", "specialties",
        "is_island", "address", "tel", "source", "needs_geocoding"]


def _load(name):
    p = DATA_DIR / name
    if not p.exists():
        log(f"  [경고] {name} 없음 — 해당 스크립트를 먼저 실행하세요. 이 레이어는 건너뜁니다.")
        return None
    return pd.read_csv(p)


def main():
    parts = []
    for name in ["emergency_baseline.csv", "upgrade_candidates.csv", "new_candidates.csv"]:
        df = _load(name)
        if df is not None:
            parts.append(df)
    if not parts:
        raise SystemExit("합칠 레이어가 없습니다. 01·02 를 먼저 실행하세요.")

    uni = pd.concat(parts, ignore_index=True)
    for c in COLS:                      # 없는 컬럼은 빈 값으로 채워 스키마 통일
        if c not in uni.columns:
            uni[c] = pd.NA
    uni = uni[COLS]

    out = DATA_DIR / "facilities_unified.csv"
    uni.to_csv(out, index=False, encoding="utf-8-sig")

    log(f"\n통합 완료 → {out}  (총 {len(uni)}건)")
    log("─" * 48)
    log("role 별 건수 / 좌표 보유:")
    for role, g in uni.groupby("role"):
        log(f"  {role:20s} {len(g):>5d}건  (좌표 {g['lat'].notna().sum()})")
    log("─" * 48)
    log("시도별 시설 수 (상위 10):")
    for sido, n in uni["sido"].value_counts().head(10).items():
        log(f"  {sido}: {n}")
    miss = int(uni["needs_geocoding"].fillna(False).astype(bool).sum())
    if miss:
        log("─" * 48)
        log(f"※ 좌표 미부여 {miss}건 (지오코딩 실패분). "
            f"04 공간조인에서 '경계 밖'으로 함께 점검됩니다.")


if __name__ == "__main__":
    main()
