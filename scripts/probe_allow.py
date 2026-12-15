"""임시: 수당 규정 제14·15조, 별표 11(특수업무수당) 원문 확인."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import laws
vs = laws.versions("공무원수당 등에 관한 규정")
cur = [v for v in vs if v["kind"] == "현행"][-1]
L = laws.body(cur)
for a in laws.articles(L):
    print("조문", a.get("조문번호"), a.get("조문가지번호") or "", a.get("조문제목"))
for no in (14, 15):
    print(f"\n@@ 제{no}조\n" + laws.art(L, no))
for b in laws.lst((L.get("별표") or {}).get("별표단위")):
    if b.get("별표번호") == "0011":
        print("\n@@ 별표", b.get("별표번호"), b.get("별표가지번호"), b.get("별표제목"))
        lines = laws.byul(L, 11, int(b.get("별표가지번호")))
        print("\n".join(lines))
