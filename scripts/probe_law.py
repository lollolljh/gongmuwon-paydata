"""법제처 API 응답 구조 확인용(임시). 인증키는 환경변수 LAW_OC."""
import json, os, re, sys, urllib.parse, urllib.request
OC = os.environ.get("LAW_OC", "")
if not OC:
    print("LAW_OC 비밀값이 없어요"); sys.exit(0)
BASE = "https://www.law.go.kr/DRF/"
def get(path, **q):
    q = {"OC": OC, "type": "JSON", **q}
    url = BASE + path + "?" + urllib.parse.urlencode(q)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (gongmuwon-paydata)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read().decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except Exception:
        print("  [JSON 아님]", raw[:300].replace(OC, "***")); return None
def short(x, n=400):
    s = json.dumps(x, ensure_ascii=False)
    return s[:n].replace(OC, "***")
LAWS = ["국민건강보험법 시행령", "노인장기요양보험법 시행령", "공무원수당 등에 관한 규정", "공무원보수규정",
        "소득세법 시행령", "공무원연금법", "공무원연금법 시행령", "관공서의 공휴일에 관한 규정"]
for name in LAWS:
    print("\n=====", name)
    for target in ("law", "eflaw"):
        d = get("lawSearch.do", target=target, query=name, display=10)
        if not d: continue
        top = next(iter(d.values())) if isinstance(d, dict) else d
        items = top.get("law") if isinstance(top, dict) else None
        if isinstance(items, dict): items = [items]
        print(f" [{target}] 키:", list(top.keys())[:12] if isinstance(top, dict) else type(top))
        for it in (items or [])[:6]:
            print("   ", {k: it.get(k) for k in it if k in ("법령일련번호", "법령명한글", "법령ID", "공포일자", "시행일자", "현행연혁코드", "제개정구분명", "법령구분명")})
    d = get("lawSearch.do", target="law", query=name, display=10)
    items = next(iter(d.values())).get("law") if d else None
    if isinstance(items, dict): items = [items]
    it = next((x for x in (items or []) if x.get("법령명한글") == name), None)
    if not it: print("  정확히 같은 이름 없음"); continue
    body = get("lawService.do", target="law", MST=it["법령일련번호"])
    if not body: continue
    law = body.get("법령", body)
    print("  본문 키:", list(law.keys()))
    print("  기본정보:", short(law.get("기본정보", {}), 500))
    arts = (law.get("조문") or {}).get("조문단위") or []
    if isinstance(arts, dict): arts = [arts]
    print("  조문 수:", len(arts), "| 첫 조문 키:", list(arts[0].keys()) if arts else None)
    pats = {"국민건강보험법 시행령": r"보험료율", "노인장기요양보험법 시행령": r"보험료율", "공무원수당 등에 관한 규정": r"정액급식비|가족수당|만원",
            "관공서의 공휴일에 관한 규정": r"공휴일|대체", "공무원연금법": r"기여금|1천분의|100분의", "공무원연금법 시행령": r"기준소득월액|보수인상률"}
    pat = pats.get(name)
    shown = 0
    for a in arts:
        txt = json.dumps(a, ensure_ascii=False)
        if pat and re.search(pat, txt) and shown < 4:
            print("  [조문]", a.get("조문번호"), a.get("조문제목"), "|", short(a, 900)); shown += 1
    bt = (law.get("별표") or {}).get("별표단위") or []
    if isinstance(bt, dict): bt = [bt]
    print("  별표 수:", len(bt))
    for b in bt[:30]:
        print("   ", {k: (v if not isinstance(v, (str,)) or len(v) < 80 else v[:80] + "…") for k, v in b.items() if k != "별표내용"}, "| 내용 길이:", len(str(b.get("별표내용", ""))))
