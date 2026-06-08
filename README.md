# 응급의료 입지분석 — 데이터 수집·통합 파이프라인

세 종류의 시설 데이터를 **하나의 통합 테이블(`facilities_unified.csv`)** 로 합쳐
입지 분석(취약지 도출 → 신설/등급상향 최적화)의 입력 데이터를 만든다.

| role | 의미 | 출처 | 좌표 |
|---|---|---|---|
| `baseline_emergency` | 기존 응급의료기관 = **커버리지 기준선** + 등급 | 응급의료정보 API | API가 WGS84 제공 |
| `upgrade_candidate` | 종합병원·병원 = **등급상향 후보** | 전국의료기관표준데이터 CSV | EPSG:5174 → WGS84 변환 |
| `new_candidate` | 보건소·지소·진료소 = **신설 후보** | 지역보건의료기관현황 CSV | 주소 → 지오코딩 필요 |

---

## 1. 준비

```powershell
pip install -r requirements.txt
```

원본 CSV 두 개(`전국의료기관표준데이터.csv`, `지역보건의료기관현황.csv`)를
이 폴더 또는 `data/` 폴더에 둔다.

`.env.example` 을 복사해 `.env` 로 만들고 키를 채운다.

```powershell
copy .env.example .env
```

- `NEMC_SERVICE_KEY_DECODING` : 공공데이터포털 응급의료정보 **디코딩 키** (필수)
- `KAKAO_REST_KEY` : 카카오 REST 키 (선택 — 보건기관 좌표 지오코딩용). 없어도 진행됨.

---

## 2. 실행 순서

```powershell
python 01_fetch_emergency.py   # API → data/emergency_baseline.csv
python 02_ingest_csv.py        # CSV 2개 → upgrade_candidates.csv, new_candidates.csv
python 03_build_unified.py     # 셋 합치기 → facilities_unified.csv
```

---

## 3. 통합 테이블 스키마 (`facilities_unified.csv`)

| 컬럼 | 설명 |
|---|---|
| `fac_id` | 시설 고유 ID (ER_/UP_/NEW_ 접두어) |
| `name` | 기관명 |
| `role` | baseline_emergency / upgrade_candidate / new_candidate |
| `grade` | 등급(권역·지역센터·지역기관) / 종별(종합병원·병원) / 기관유형(보건소 등) |
| `lat`, `lon` | WGS84 위경도 |
| `sido`, `sigungu`, `eupmyeondong` | 행정구역 |
| `beds` | 병상수 (병원 후보만) |
| `specialties` | 진료과목 (병원 후보만) |
| `is_island` | 도서지역 여부 (보건기관만) — 취약지 분석에 유용 |
| `address`, `tel`, `source` | 주소·전화·출처 |
| `needs_geocoding` | True면 좌표 미부여 — 카카오 키 넣고 02 재실행 시 채워짐 |

---

## 4. 참고 / 다음 단계

- **시도 명칭**: API(`config.SIDO_LIST`)는 강원/전북을 구 명칭으로 호출한다.
  특정 시도가 0건이면 `강원도→강원특별자치도` 식으로 바꿔본다.
- **서비스키 오류**(401·SERVICE_KEY): `.env` 의 `USE_ENCODING_KEY=1` 로 바꿔 인코딩 키로 재시도.
- **좌표 결측**: 병원 일부(좌표정보 미기재)와 보건기관 전부는 지오코딩이 필요하다.
- **중복 제거(다음 단계)**: 등급상향 후보(병원) 중 이미 응급의료기관인 곳은
  기준선과 겹치므로, 추후 이름·좌표 근접도로 매칭해 제외해야 이중계상을 막는다.
- 이 `facilities_unified.csv` 가 만들어지면, 다음은 30분 도달권 커버리지 계산 →
  취약지(미커버 동) 도출 → 신설/등급상향 최적 배치로 이어진다.
