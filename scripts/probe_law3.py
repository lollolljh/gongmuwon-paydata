"""법제처 API 3차 확인(임시): 별표 원문을 로그로 내려받기."""
import hashlib, json, os, urllib.parse, urllib.request
OC = os.environ.get("LAW_OC", "")
def get(path, **q):
    url = "https://www.law.go.kr/DRF/" + path + "?" + urllib.parse.urlencode({"OC": OC, "type": "JSON", **q})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (gongmuwon-paydata)"})
    with urllib.request.urlopen(req, timeout=90) as r: return json.loads(r.read().decode("utf-8", "replace"))
def lst(x): return [] if x is None else (x if isinstance(x, list) else [x])
def search(name, target):
    d = get("lawSearch.do", target=target, query=name, display=30)
    return [x for x in lst(next(iter(d.values())).get("law")) if x.get("법령명한글") == name]
def body(target, **kw):
    d = get("lawService.do", target=target, **kw); return d.get("법령", d)
def dump(tag, obj):
    s = json.dumps(obj, ensure_ascii=False)
    print(f"@@BEGIN {tag} {hashlib.sha256(s.encode()).hexdigest()[:12]} {len(s)}")
    for i in range(0, len(s), 3000): print("@@C " + s[i:i+3000])
    print(f"@@END {tag}")
def byul(L, no, gaji="00"):
    for b in lst((L.get("별표") or {}).get("별표단위")):
        if b.get("별표번호") == no and b.get("별표가지번호") == gaji and b.get("별표구분") == "별표": return b.get("별표내용")
S = body("law", MST=search("소득세법 시행령", "law")[0]["법령일련번호"])
dump("tax_cur", byul(S, "0002"))
for it in search("소득세법 시행령", "eflaw"):
    if it.get("현행연혁코드") == "시행예정":
        F = body("eflaw", MST=it["법령일련번호"], efYd=it["시행일자"])
        c = byul(F, "0002"); s = json.dumps(c, ensure_ascii=False)
        print("예정", it["법령일련번호"], it["시행일자"], "별표2 해시", hashlib.sha256(s.encode()).hexdigest()[:12], len(s))
A = body("law", MST=search("공무원수당 등에 관한 규정", "law")[0]["법령일련번호"])
dump("jg", byul(A, "0002")); dump("fam", byul(A, "0005"))
P = body("law", MST=search("공무원연금법 시행령", "law")[0]["법령일련번호"])
for a in lst((P.get("조문") or {}).get("조문단위")):
    if a.get("조문번호") in ("3", "5", "6", "7", "8") and a.get("조문여부") == "조문": dump("pen" + a["조문번호"], a)
for b in lst((P.get("별표") or {}).get("별표단위")): print("연금시행령 별표", b.get("별표번호"), b.get("별표가지번호"), b.get("별표제목"))
