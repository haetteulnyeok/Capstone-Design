# -*- coding: utf-8 -*-
"""
01_fetch_emergency.py
응급의료정보 API 에서 '기존 응급의료기관'을 받아온다 = 커버리지 기준선(baseline).

핵심: 목록정보(getEgytListInfoInqire) 응답에 이미 등급(dutyEmclsName)과
      좌표(wgs84Lat/wgs84Lon)가 함께 들어있다 → 목록 한 번으로 끝난다.
      혹시 좌표가 빠진 기관이 있으면 위치정보(getEgytLcinfoInqire)로만 보완.

호출 수: 시도 17개 (좌표 결측 시에만 추가 호출). 개발계정 1,000/일 한도 내.
출력: data/emergency_baseline.csv
"""
import time
import xml.etree.ElementTree as ET

import pandas as pd
import requests

from config import NEMC_KEY, SIDO_LIST, DATA_DIR, split_sido_sigungu, log

BASE = "http://apis.data.go.kr/B552657/ErmctInfoInqireService"
OP_LIST = "getEgytListInfoInqire"   # 목록정보 (등급 + 좌표)
OP_LOC  = "getEgytLcinfoInqire"     # 위치정보 (좌표 보완용)


def _items(root):
    return [{c.tag: (c.text.strip() if c.text else "") for c in it}
            for it in root.iter("item")]


def _check(root):
    rsn = root.findtext(".//returnReasonCode")
    if rsn:
        auth = root.findtext(".//returnAuthMsg") or root.findtext(".//errMsg") or ""
        raise RuntimeError(f"API 거부 (returnReasonCode={rsn}) {auth} "
                           f"— 서비스키/트래픽/승인상태를 확인하세요.")
    code = root.findtext(".//resultCode")
    if code not in (None, "", "00", "0"):
        raise RuntimeError(f"API resultCode={code} {root.findtext('.//resultMsg') or ''}")


def fetch(op, sido, sess):
    rows, page = [], 1
    while True:
        params = {"serviceKey": NEMC_KEY, "Q0": sido,
                  "pageNo": page, "numOfRows": 1000, "_type": "xml"}
        r = sess.get(f"{BASE}/{op}", params=params, timeout=20)
        r.raise_for_status()
        root = ET.fromstring(r.content)
        _check(root)
        items = _items(root)
        rows += items
        total = root.findtext(".//totalCount")
        total = int(total) if (total and total.isdigit()) else len(rows)
        if len(rows) >= total or not items:
            break
        page += 1
        time.sleep(0.2)
    return rows


def pick(d, *keys):
    for k in keys:
        if d.get(k):
            return d[k]
    return None


def to_float(v):
    try:
        return round(float(v), 6)
    except (TypeError, ValueError):
        return None


def main():
    sess = requests.Session()

    # ── 1) 목록정보: 등급 + 좌표 동시 수집 ──────────────────────
    log("[1/2] 목록정보 수집 (등급 + 좌표)")
    list_rows, fields = [], None
    for sido in SIDO_LIST:
        items = fetch(OP_LIST, sido, sess)
        if items and fields is None:
            fields = sorted(items[0].keys())
        log(f"  {sido:10s} {len(items):>4d}건")
        list_rows += items
        time.sleep(0.2)
    if fields:
        log(f"  · 목록 item 필드: {', '.join(fields)}")   # 좌표 필드명 확인용 진단

    records = []
    for d in list_rows:
        hpid = pick(d, "hpid")
        addr = pick(d, "dutyAddr")
        lat = to_float(pick(d, "wgs84Lat", "latitude", "YPos"))
        lon = to_float(pick(d, "wgs84Lon", "longitude", "XPos"))
        sido, sigungu = split_sido_sigungu(addr or "")
        records.append({
            "fac_id": f"ER_{hpid}" if hpid else None,
            "hpid": hpid,
            "name": pick(d, "dutyName"),
            "role": "baseline_emergency",
            "grade": pick(d, "dutyEmclsName", "dgidIdName"),
            "lat": lat, "lon": lon,
            "sido": sido, "sigungu": sigungu,
            "address": addr, "tel": pick(d, "dutyTel1", "dutyTel3"),
            "source": "응급의료기관(API)",
        })

    missing = [r for r in records if r["lat"] is None]

    # ── 2) 좌표 결측분만 위치정보로 보완 ────────────────────────
    if missing:
        log(f"[2/2] 좌표 결측 {len(missing)}건 → 위치정보로 보완 시도")
        loc = {}
        for sido in SIDO_LIST:
            for d in fetch(OP_LOC, sido, sess):
                h = pick(d, "hpid")
                la = to_float(pick(d, "wgs84Lat", "latitude", "YPos"))
                lo = to_float(pick(d, "wgs84Lon", "longitude", "XPos"))
                if h and la and lo:
                    loc[h] = (la, lo)
            time.sleep(0.2)
        filled = 0
        for r in records:
            if r["lat"] is None and r["hpid"] in loc:
                r["lat"], r["lon"] = loc[r["hpid"]]
                filled += 1
        log(f"  · 위치정보로 {filled}건 보완")
    else:
        log("[2/2] 목록에서 좌표 확보 완료 — 위치정보 호출 생략")

    df = pd.DataFrame(records).drop_duplicates(subset=["fac_id"])
    df["needs_geocoding"] = df["lat"].isna()
    df = df.drop(columns=["hpid"])

    out = DATA_DIR / "emergency_baseline.csv"
    df.to_csv(out, index=False, encoding="utf-8-sig")

    log("")
    log(f"저장: {out}  (총 {len(df)}건)")
    log(f"  좌표 보유 {df['lat'].notna().sum()}건 / 결측 {df['lat'].isna().sum()}건")
    log("  등급 분포:")
    for k, v in df["grade"].value_counts(dropna=False).items():
        log(f"    {k}: {v}")


if __name__ == "__main__":
    main()
