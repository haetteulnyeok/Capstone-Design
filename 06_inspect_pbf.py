# 06_inspect_pbf.py  —  OSRM 투입 전 .pbf 위생 점검
# 설치:  uv add osmium      (PyPI 패키지명은 osmium, import도 osmium)
import os
from collections import Counter
import osmium

PBF = "south-korea-260607.osm.pbf"   # 경로 맞춰주세요

# 1) 파일 크기
print(f"File: {PBF}  ({os.path.getsize(PBF)/1e9:.2f} GB)")

# 2) 헤더 / 경계 (전체 파싱 없이 즉시)
rd = osmium.io.Reader(PBF, osmium.osm.osm_entity_bits.NOTHING)
h = rd.header()
print("\n[Header]")
try:
    box = h.box()
    bl, tr = box.bottom_left, box.top_right
    print(f"  lon: {bl.lon:.4f} .. {tr.lon:.4f}")
    print(f"  lat: {bl.lat:.4f} .. {tr.lat:.4f}")
except Exception as e:
    print("  bbox 읽기 실패:", e)
for key in ("generator", "osmosis_replication_timestamp"):
    print(f"  {key}: {h.get(key, '-')}")
rd.close()

# 3) 도로/페리 통계 (전체 1회 패스 — 1~3분 정도 걸릴 수 있음)
class Stats(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.nodes = self.ways = self.rels = 0
        self.highway = Counter()
        self.ferry_ways = self.ferry_rels = 0
    def node(self, n):
        self.nodes += 1
    def way(self, w):
        self.ways += 1
        if "highway" in w.tags:
            self.highway[w.tags["highway"]] += 1
        if "route" in w.tags and w.tags["route"] == "ferry":
            self.ferry_ways += 1
    def relation(self, r):
        self.rels += 1
        if "route" in r.tags and r.tags["route"] == "ferry":
            self.ferry_rels += 1

s = Stats()
s.apply_file(PBF)   # 좌표는 안 읽음(카운트만) → 빠름

print("\n[Counts]")
print(f"  nodes={s.nodes:,}  ways={s.ways:,}  relations={s.rels:,}")
print(f"  ferry ways={s.ferry_ways:,}  ferry relations={s.ferry_rels:,}")
print("\n[Highway types — top 20]")
for k, v in s.highway.most_common(20):
    print(f"  {k:18s} {v:,}")
print(f"  total highway ways = {sum(s.highway.values()):,}")