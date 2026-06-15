# -*- coding: utf-8 -*-
"""
07_osrm_coverage.py  (v5 — 도서 분류 확정판)
도로 기준(OSRM) 도달시간으로 취약지 진단 — 05의 직선거리 근사를 대체/정밀화.

논리: 수요노드(읍면동 중심점)마다 '기존 응급의료기관'까지 실제 도로 주행시간을
      OSRM Table 로 계산 → 가장 가까운 응급실의 도로시간/거리. 30분 초과 = 취약지.

섬/품질 처리(v5):
  · 길찾기에서 페리 제외(exclude=ferry).
      → 다리 없는 섬 = 도로 경로 없음 = '도서/도로단절' (정확·엄밀한 섬 정의)
      → 다리로 연결된 섬(임자도·천사대교권 등)은 도로로 도달 → 본토 취약지에 정상 포함
  · snap 과다(수요점이 도로망에서 SNAP_FLOOR 초과로 끌려감)는 섬이라 단정하지 않고
      '검토필요(좌표 신뢰불가)'로 분리 → 본토 취약 통계에서 제외(사람이 눈으로 확인).
  · 속도 규칙(SPEED_FLOOR)은 페리 제외 모드에선 도심 오탐만 만들어 미사용.
      (exclude=ferry 미지원으로 폴백할 때만 섬 보조신호로 사용)

선행: OSRM 서버 필요. 기본 http://127.0.0.1:5000 (환경변수 OSRM_URL).
입력: data/dong_nodes.csv, data/facilities_with_admin.csv
      (있으면) data/dong_coverage.csv → 직선근사 비교 컬럼 추가
출력: data/dong_coverage_osrm.csv
"""
import os
import time

import pandas as pd
import requests
from requests.adapters import HTTPAdapter, Retry

from config import DATA_DIR, log

# ── 설정 ─────────────────────────────────────────────
OSRM_URL      = os.environ.get("OSRM_URL", "http://127.0.0.1:5000")
PROFILE       = "driving"
THRESH_MIN    = 30.0
EXCLUDE_FERRY = True
SPEED_FLOOR   = 20.0     # (폴백 전용) 평균속도 미만 → 페리 경유 의심
SNAP_FLOOR    = 2000.0   # 도로망 붙음거리 초과 → 좌표 신뢰불가(검토필요)
CHUNK         = 100
MAX_TABLE     = 8000
TIMEOUT       = 120

EXCLUDE_PARAM = None     # 런타임에 ferry 지원 확인 후 설정

SIDO = {"11": "서울", "21": "부산", "22": "대구", "23": "인천", "24": "광주",
        "25": "대전", "26": "울산", "29": "세종", "31": "경기", "32": "강원",
        "33": "충북", "34": "충남", "35": "전북", "36": "전남", "37": "경북",
        "38": "경남", "39": "제주"}


def make_session():
    s = requests.Session()
    retry = Retry(total=3, backoff_factor=0.5, status_forcelist=[502, 503, 504])
    s.mount("http://", HTTPAdapter(max_retries=retry))
    return s


def _coord_str(coords):
    return ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat in coords)


def osrm_table(coords, n_src, n_dst, sess):
    src = ";".join(str(i) for i in range(n_src))
    dst = ";".join(str(i) for i in range(n_src, n_src + n_dst))
    url = (f"{OSRM_URL}/table/v1/{PROFILE}/{_coord_str(coords)}"
           f"?sources={src}&destinations={dst}&annotations=duration,distance")
    if EXCLUDE_PARAM:
        url += f"&exclude={EXCLUDE_PARAM}"
    r = sess.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    j = r.json()
    if j.get("code") != "Ok":
        raise RuntimeError(f"OSRM code={j.get('code')} {j.get('message', '')}")
    snap = [w.get("distance") for w in j.get("sources", [])]
    return j["durations"], j["distances"], snap


def check_server(sess):
    try:
        sess.get(f"{OSRM_URL}/nearest/v1/{PROFILE}/127.0,37.5", timeout=10).raise_for_status()
    except Exception as e:
        raise SystemExit(
            f"OSRM 서버({OSRM_URL})에 연결 실패: {e}\n"
            f"→ docker 로 osrm-routed 를 먼저 띄우세요 (--max-table-size {MAX_TABLE} 권장).")


def validate_destinations(probe, er_coords, sess):
    good = []

    def rec(idxs):
        if not idxs:
            return
        coords = [probe] + [er_coords[i] for i in idxs]
        try:
            osrm_table(coords, 1, len(idxs), sess)
            good.extend(idxs)
        except Exception:
            if len(idxs) == 1:
                log(f"  ⚠ 라우팅 불가 응급실 좌표 제외: idx={idxs[0]} {er_coords[idxs[0]]}")
                return
            mid = len(idxs) // 2
            rec(idxs[:mid]); rec(idxs[mid:])

    rec(list(range(len(er_coords))))
    return sorted(good)


def table_chunk(node_chunk, er_coords, sess):
    n_src, n_dst = len(node_chunk), len(er_coords)
    try:
        return osrm_table(node_chunk + er_coords, n_src, n_dst, sess)
    except Exception:
        if n_src == 1:
            return [[None] * n_dst], [[None] * n_dst], [None]
        mid = n_src // 2
        d1, x1, s1 = table_chunk(node_chunk[:mid], er_coords, sess)
        d2, x2, s2 = table_chunk(node_chunk[mid:], er_coords, sess)
        return d1 + d2, x1 + x2, s1 + s2


def main():
    global EXCLUDE_PARAM
    sess = make_session()
    check_server(sess)

    nodes = pd.read_csv(DATA_DIR / "dong_nodes.csv",
                        dtype={"dong_code": str, "sigungu_code": str, "sido_code": str})
    fac = pd.read_csv(DATA_DIR / "facilities_with_admin.csv")
    ed = (fac[fac["role"] == "baseline_emergency"]
          .dropna(subset=["lat", "lon"]).reset_index(drop=True))
    log(f"수요노드 {len(nodes)}개 / 공급(기존 응급실) {len(ed)}개 → OSRM 도로 도달시간 계산")

    er_coords = list(zip(ed["lon"].astype(float), ed["lat"].astype(float)))
    probe = (float(nodes["lon"].iloc[0]), float(nodes["lat"].iloc[0]))

    # 페리 제외 지원 여부 확인
    if EXCLUDE_FERRY:
        EXCLUDE_PARAM = "ferry"
        try:
            osrm_table([probe, er_coords[0]], 1, 1, sess)
            log("  · 페리 제외 라우팅(exclude=ferry) → 다리 없는 섬은 '도서/도로단절'로 분류")
        except Exception as e:
            EXCLUDE_PARAM = None
            log(f"  · exclude=ferry 미지원({e}) → 폴백: 속도/snap 보조신호 사용")
    exclude_on = EXCLUDE_PARAM is not None

    good = validate_destinations(probe, er_coords, sess)
    if len(good) < len(er_coords):
        log(f"  · 응급실 {len(er_coords)}개 중 {len(good)}개만 라우팅 가능 → 나머지 제외")
    ed = ed.iloc[good].reset_index(drop=True)
    er_coords = [er_coords[i] for i in good]
    if not er_coords:
        raise SystemExit("라우팅 가능한 응급실이 없습니다. OSRM 전처리/프로파일을 확인하세요.")

    chunk = max(1, min(CHUNK, MAX_TABLE - len(er_coords)))
    if chunk < CHUNK:
        log(f"  · max-table-size({MAX_TABLE}) 고려해 chunk={chunk} 로 조정")

    node_coords = list(zip(nodes["lon"].astype(float), nodes["lat"].astype(float)))

    best_min, best_km, best_idx, snap_m = [], [], [], []
    t0 = time.time()
    for s in range(0, len(node_coords), chunk):
        durs, dists, snaps = table_chunk(node_coords[s:s + chunk], er_coords, sess)
        for row_d, row_x, sm in zip(durs, dists, snaps):
            bi = bd = None
            for j, d in enumerate(row_d):
                if d is not None and (bd is None or d < bd):
                    bd, bi = d, j
            if bi is None:
                best_min.append(None); best_km.append(None); best_idx.append(None)
            else:
                best_min.append(round(bd / 60, 1))
                xv = row_x[bi]
                best_km.append(round(xv / 1000, 2) if xv is not None else None)
                best_idx.append(bi)
            snap_m.append(sm)
        log(f"  ...{min(s + chunk, len(node_coords))}/{len(node_coords)} 노드")
    log(f"  · 계산 완료 ({time.time() - t0:.1f}s)")

    out = nodes[["dong_code", "dong_name", "sigungu_code", "sido_code"]].copy()
    out["road_min"] = best_min
    out["road_km"] = best_km
    out["nearest_ed"] = [ed["name"].iloc[i] if i is not None else None for i in best_idx]
    out["nearest_ed_grade"] = [ed["grade"].iloc[i] if i is not None else None for i in best_idx]
    out["reachable"] = out["road_min"].notna()
    out["snap_m"] = pd.to_numeric(pd.Series(snap_m, index=out.index), errors="coerce").round()
    out["implied_kmh"] = (out["road_km"] / (out["road_min"] / 60)).where(
        out["road_min"] > 0).round(1)

    # ── 분류 ─────────────────────────────────────────────
    out["road_disconnected"] = ~out["reachable"]                       # 페리제외 시 = 다리없는 섬
    # 속도 의심은 폴백 때만(제외 모드에선 도심 오탐이라 미사용)
    out["ferry_suspect"] = ((out["reachable"] & (out["implied_kmh"] < SPEED_FLOOR))
                            if not exclude_on else False)
    out["review"] = out["reachable"] & (out["snap_m"] > SNAP_FLOOR)    # 좌표 신뢰불가 → 검토필요

    out["island"] = out["road_disconnected"] | out["ferry_suspect"]
    # 신뢰 가능한 본토: 도달가능 & 섬아님 & 검토불필요
    out["clean_mainland"] = out["reachable"] & ~out["ferry_suspect"] & ~out["review"]
    out["is_vulnerable"] = out["clean_mainland"] & (out["road_min"] > THRESH_MIN)

    def _cat(r):
        if r["road_disconnected"]:
            return "도서/도로단절"
        if r["ferry_suspect"]:
            return "도서/페리의심"           # 폴백 모드에서만
        if r["review"]:
            return "검토필요(좌표snap과다)"
        if r["road_min"] > THRESH_MIN:
            return "취약(30분초과)"
        return "양호"
    out["category"] = out.apply(_cat, axis=1)

    sl_path = DATA_DIR / "dong_coverage.csv"
    if sl_path.exists():
        sl = (pd.read_csv(sl_path, dtype={"dong_code": str})
              [["dong_code", "dist_km", "est_min"]]
              .rename(columns={"dist_km": "sl_km", "est_min": "sl_min"}))
        out = out.merge(sl, on="dong_code", how="left")
        out["delta_min"] = (out["road_min"] - out["sl_min"]).round(1)

    p = DATA_DIR / "dong_coverage_osrm.csv"
    out.to_csv(p, index=False, encoding="utf-8-sig")
    log(f"저장: {p}")

    # ── 요약 ──────────────────────────────────────────
    island = out[out["island"]]
    review = out[out["review"]]
    clean  = out[out["clean_mainland"]]
    vul    = clean[clean["is_vulnerable"]]

    log("-" * 52)
    log(f"전체 {len(out)} → 본토(신뢰) {len(clean)} / 도서 {len(island)} / 검토필요 {len(review)}")
    log(f"  · 도서 내역: 도로단절(다리없는섬) {int(out['road_disconnected'].sum())}"
        + (f" / 페리의심 {int(out['ferry_suspect'].sum())}" if not exclude_on else ""))
    if len(clean):
        log(f"본토 취약지(도로 {THRESH_MIN:.0f}분 초과): {len(vul)} "
            f"({len(vul) / len(clean) * 100:.1f}% of 본토 {len(clean)})")
        log(f"본토 평균 최근접 응급실 도로시간 {clean['road_min'].mean():.1f}분 "
            f"/ 중앙값 {clean['road_min'].median():.1f}분")
        log(f"본토 평균 도로거리 {clean['road_km'].mean():.1f}km "
            f"/ 중앙값 {clean['road_km'].median():.1f}km")

    if len(vul):
        log("-" * 52)
        log("시도별 취약 읍면동 수 (본토, 상위 10):")
        for k, v in vul["sido_code"].str[:2].map(SIDO).value_counts().head(10).items():
            log(f"  {k}: {v}")

    if len(clean):
        log("-" * 52)
        log("도로시간 가장 먼 읍면동 Top 10 (본토, 취약 핵심):")
        has_sl = "sl_min" in clean.columns
        for _, r in clean.nlargest(10, "road_min").iterrows():
            extra = (f", 직선근사 {r['sl_min']}분"
                     if has_sl and pd.notna(r.get("sl_min")) else "")
            log(f"  {r['dong_name']} - {r['road_km']}km (~{r['road_min']}분){extra}"
                f", 최근접: {r['nearest_ed']}")

    if len(island):
        log("-" * 52)
        log(f"도서/도로단절 {len(island)}건 — 자동차(다리 포함) 도달 불가, 별도 정책 대상:")
        for _, r in island.head(25).iterrows():
            log(f"  {r['dong_name']} ({r['sigungu_code']})")

    if len(review):
        log("-" * 52)
        log(f"검토필요 {len(review)}건 — 좌표가 도로망에서 멀어 시간 신뢰 불가(눈으로 확인):")
        for _, r in review.sort_values("snap_m", ascending=False).head(20).iterrows():
            log(f"  {r['dong_name']} ({r['sigungu_code']}) - snap {int(r['snap_m'])}m")

    if "delta_min" in out.columns and len(clean):
        d = clean["delta_min"].dropna()
        if len(d):
            log("-" * 52)
            log(f"본토: 직선근사 대비 도로시간 평균 +{d.mean():.1f}분")

    log("\n※ 본토(신뢰)는 OSRM 도로(페리 제외) 기준. 섬·검토필요는 별도. "
        "다음: 인구가중(격자) 결합으로 '취약 인구' 추정.")


if __name__ == "__main__":
    main()
