"""법제처 API 2차 확인(임시): 별표 본문 형식, 시행예정 본문."""
import json, os, re, sys, urllib.parse, urllib.request
OC = os.environ.get("LAW_OC", "")
BASE = "https://www.law.go.kr/DRF/"
def get(path, **q):
    url = BASE + path + "?" + urllib.parse.urlencode({"OC": OC, "type": "JSON", **q})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (gongmuwon-paydata)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read().decode("utf-8", "replace")
    try: return json.loads(raw)
    except Exception: print("  [JSON 아님]", raw[:300].replace(OC, "***")); return None
def lst(x): return [] if x is None else (x if isinstance(x, list) else [x])
def law_by(name, target="law", **kw):
    d = get("lawService.do", target=target, **kw)
    return (d or {}).get("법령", d)
def search(name, target):
    d = get("lawSearch.do", target=target, query=name, display=20)
    return [x for x in lst(next(iter(d.values())).get("law")) if x.get("법령명한글") == name]
def art(law, no):
    for a in lst((law.get("조문") or {}).get("조문단위")):
        if a.get("조문번호") == str(no) and a.get("조문여부") == "조문" and not a.get("조문가지번호"):
            return a
def text_of(a):
    out = [a.get("조문내용", "")]
    for h in lst(a.get("항")):
        if isinstance(h, dict):
            out.append(h.get("항내용", ""))
            for ho in lst(h.get("호")): out.append(ho.get("호내용", "") if isinstance(ho, dict) else str(ho))
    return "\n".join(x for x in out if x)
def bt(law, title_pat, n=1800):
    for b in lst((law.get("별표") or {}).get("별표단위")):
        if re.search(title_pat, b.get("별표제목", "")):
            c = b.get("별표내용", "")
            c = c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
            print(f"\n--- 별표 {b.get('별표번호')}-{b.get('별표가지번호')} {b.get('별표제목')} (길이 {len(c)})")
            print(c[:n])
# 1. 수당 규정
cur = search("공무원수당 등에 관한 규정", "law")[0]
L = law_by("", MST=cur["법령일련번호"])
print("=== 수당규정 시행", L["기본정보"].get("시행일자"))
for no in (18, 13, 15):
    a = art(L, no); print(f"\n[제{no}조]", text_of(a)[:900] if a else "없음")
for pat in (r"정근수당 지급 구분표", r"가족수당 지급 구분표", r"위험근무수당 지급 구분표", r"시간외근무수당 기준 호봉표", r"직급보조비", r"성과상여금 지급기준액"):
    bt(L, pat, 1500 if "직급" not in pat else 2600)
# 2. 시행예정 버전들
for name, no in (("국민건강보험법 시행령", 44), ("노인장기요양보험법 시행령", 4), ("공무원수당 등에 관한 규정", 18)):
    print(f"\n=== {name} 시행예정/현행 목록")
    for it in search(name, "eflaw")[:6]:
        print("  ", it.get("현행연혁코드"), it.get("법령일련번호"), "시행", it.get("시행일자"), "공포", it.get("공포일자"))
    fut = [x for x in search(name, "eflaw") if x.get("현행연혁코드") == "시행예정"]
    for it in fut[:2]:
        F = law_by("", target="eflaw", MST=it["법령일련번호"], efYd=it["시행일자"])
        a = art(F, no) if F else None
        print(f"  [시행예정 {it['시행일자']} 제{no}조]", text_of(a)[:400] if a else "없음")
# 3. 소득세법 시행령 별표 목록·간이세액표 형식
S = law_by("", MST=search("소득세법 시행령", "law")[0]["법령일련번호"])
print("\n=== 소득세법 시행령 시행", S["기본정보"].get("시행일자"), "별표시행일자", S["기본정보"].get("별표시행일자문자열"))
for b in lst((S.get("별표") or {}).get("별표단위")):
    c = b.get("별표내용", ""); print("  별표", b.get("별표번호"), b.get("별표가지번호"), b.get("별표제목")[:60], "| 길이", len(str(c)))
bt(S, r"간이세액표", 2500)
# 4. 공휴일 규정 2·3조, 연금법 기여금
H = law_by("", MST=search("관공서의 공휴일에 관한 규정", "law")[0]["법령일련번호"])
for no in (2, 3, 4): a = art(H, no); print(f"\n[공휴일 제{no}조]", text_of(a)[:900] if a else "없음")
P = law_by("", MST=search("공무원연금법", "law")[0]["법령일련번호"])
for a in lst((P.get("조문") or {}).get("조문단위")):
    if re.search(r"기여금", a.get("조문제목", "") or ""):
        print(f"\n[연금법 제{a.get('조문번호')}조 {a.get('조문제목')}]", text_of(a)[:600])
