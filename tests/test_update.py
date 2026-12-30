"""인사처 페이지와 같은 구조의 시험 페이지로 로봇을 검증한다: python3 tests/test_update.py"""
import json, os, shutil, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import update as U

def page(y, T):
    rnd = lambda v: f"{v:,}"
    h = [f"<html><body><h2>{y}년 직종별 공무원 봉급표</h2>"]
    def table(label, title, heads, cols, steplabel=lambda i: f"{i} 호봉"):
        h.append(f"<p>[별표 {label}]</p><p>{title}(제5조 및 별표 1 관련)</p><p>(월지급액, 단위 : 원)</p><p>{y}년 {title}</p><table><tr><th>계급<br>호봉</th>" + "".join(f"<th>{x}</th>" for x in heads) + "</tr>")
        n = max(len(c) for c in cols)
        for i in range(n):
            h.append(f"<tr><td>{steplabel(i+1)}</td>" + "".join(f"<td>{rnd(c[i]) if i < len(c) else ''}</td>" for c in cols) + "</tr>")
        h.append("</table>")
    g = lambda k: T.get(k, [])
    table("3", "일반직공무원 등의 봉급표", ["1급", "2급", "3급", "4급·6등급", "5급·5등급", "6급·4등급", "7급·3등급", "8급·2등급", "9급·1등급"], [g(f"g{i}") for i in range(1, 10)])
    table("4", "공안업무 등에 종사하는 공무원의 봉급표", [f"{i}급" for i in range(4, 10)], [g(f"k{i}") for i in range(4, 10)])
    table("5", "연구직공무원의 봉급표", ["연구관", "연구사"], [g("rg"), g("rs")], lambda i: str(i))
    table("6", "지도직공무원의 봉급표", ["지 도 관", "지 도 사"], [g("dg"), g("ds")], lambda i: str(i))
    table("8", "일반직 우정직군 공무원의 봉급표", [f"우정{i}급" for i in range(5, 10)], [g(f"u{i}") for i in range(5, 10)], lambda i: str(i))
    heads = ["치안정감<br>소방정감", "치 안 감<br>소 방 감", "경 무 관<br>소방준감", "총 경<br>소방정", "경 정<br>소방령", "경 감<br>소방경", "경 위<br>소방위", "경 사<br>소방장", "경 장<br>소방교", "순 경<br>소방사"]
    fake = [[v + 900000 for v in g("p8")], [v + 500000 for v in g("p8")]]  # 치안정감·치안감 (앱에서 안 씀)
    table("10", "경찰공무원과 소방공무원의 봉급표", heads, fake + [g(f"p{i}") for i in range(8, 0, -1)], lambda i: str(i))
    t = g("t1")
    h.append(f"<p>[별표 11]</p><p>{y}년 교원 등의 봉급표</p><table><tr><th>호봉</th><th>봉급</th><th>호봉</th><th>봉급</th></tr>")
    for i in range(20):
        h.append(f"<tr><td>{i+1}</td><td>{rnd(t[i])}</td><td>{i+21}</td><td>{rnd(t[i+20])}</td></tr>")
    h.append("</table>")
    # 실제 페이지처럼 앱에서 안 쓰는 표(국립대 교원·군인)도 섞어 둠
    h.append("<p>[별표 12]</p><p>국립대학 교원 등의 봉급표(제5조 및 별표 1 관련)</p><table><tr><th>호봉</th><th>봉급</th><th>호봉</th><th>봉급</th></tr>")
    for i in range(20):
        h.append(f"<tr><td>{i+1}</td><td>{rnd(t[i]+300000)}</td><td>{i+21}</td><td>{rnd(t[i+20]+300000)}</td></tr>")
    h.append("</table><p>[별표 13]</p><p>군인의 봉급표</p><table><tr><th>계급<br>호봉</th><th>소장</th><th>준장</th><th>대령</th><th>하사</th></tr>")
    for i in range(10):
        h.append(f"<tr><td>{i+1}</td><td>{rnd(6000000+i*10000)}</td><td>{rnd(5700000+i*10000)}</td><td>{rnd(4600000+i*10000)}</td><td>{rnd(2100000+i*10000)}</td></tr>")
    h.append("</table></body></html>")
    return "".join(h)

def run(pages):
    tmp = tempfile.mkdtemp(); os.makedirs(os.path.join(tmp, "data"))
    shutil.copy(U.DATA, os.path.join(tmp, "data", "pay-data.json"))
    U.DATA, U.REPORT = os.path.join(tmp, "data", "pay-data.json"), os.path.join(tmp, "report.md")
    U.fetch = lambda y: pages.get(y)
    code = U.main()
    return code, json.load(open(U.DATA, encoding="utf-8")), open(U.REPORT, encoding="utf-8").read()

# 시험은 저장소 데이터와 따로: 2026년 표만 있는 상태에서 시작
d = json.load(open(U.DATA, encoding="utf-8")); T26 = d["years"]["2026"]["tables"]
d["years"] = {"2026": d["years"]["2026"]}
d["estimates"] = {"2027": {"raise": 0.039, "ltcIncome": 0.9994}}
orig = os.path.join(tempfile.mkdtemp(), "pay-data.json")
json.dump(d, open(orig, "w", encoding="utf-8"), ensure_ascii=False)
ok = True
def expect(name, cond):
    global ok
    print(("통과 " if cond else "실패 ") + name); ok &= bool(cond)

# 1. 2027년 미고시: 변화 없음
U.DATA = orig; code, nd, rep = run({2026: page(2026, T26)})
expect("2026년 다시 읽기 = 저장값, 2027년 없음 → 변경 없음", code == 0 and "2027" not in nd["years"] and "모두 같아요" in rep)
# 2. 2027년 주소가 2026년 내용을 보여 주는 경우
U.DATA = orig; code, nd, rep = run({2026: page(2026, T26), 2027: page(2026, T26)})
expect("2027년 주소에 2026년 표 → 반영 안 함", code == 0 and "2027" not in nd["years"])
# 3. 2027년 정상 고시(+3.9%, 저연차 추가 인상)
T27 = {k: [round(v * 1.039 / 100) * 100 for v in a] for k, a in T26.items()}
for k in ("g9", "g8", "g7"): T27[k][0] = round(T26[k][0] * 1.045 / 100) * 100
U.DATA = orig; code, nd, rep = run({2026: page(2026, T26), 2027: page(2027, T27)})
expect("2027년 고시 → 공식값으로 반영, 추정 인상률은 보수인상률로 옮김",
       code == 0 and nd["years"]["2027"]["tables"]["g9"] == T27["g9"] and nd["years"]["2027"].get("raise") == 0.039
       and "raise" not in nd.get("estimates", {}).get("2027", {}))
expect("경찰·소방·교원·연구·지도·우정 표 모두 정확", all(nd["years"]["2027"]["tables"][k] == T27[k] for k in T27))
# 3-1. 전년도(2025) 봉급표 채우기
T25 = {k: [round(v / 1.035 / 100) * 100 for v in a] for k, a in T26.items()}
U.DATA = orig; code, nd, rep = run({2026: page(2026, T26), 2025: page(2025, T25)})
expect("전년도 봉급표가 없으면 채움", code == 0 and nd["years"].get("2025", {}).get("tables", {}).get("g9") == T25["g9"])
# 3-2. 두 해가 있어도 한 해씩 더 채우고(과거 급여 조회용), 다음 해 인상률이 비면 중앙값으로 채움, FLOOR_Y 까지만
d2 = json.load(open(orig, encoding="utf-8")); d2["years"]["2025"] = {"status": "official", "effective": "2025-01-01", "tables": T25}
o2 = os.path.join(tempfile.mkdtemp(), "pay-data.json"); json.dump(d2, open(o2, "w", encoding="utf-8"), ensure_ascii=False)
T24 = {k: [round(v / 1.03 / 100) * 100 for v in a] for k, a in T25.items()}
U.DATA = o2; code, nd, rep = run({2026: page(2026, T26), 2025: page(2025, T25), 2024: page(2024, T24)})
expect("2024년도 채움 + 2025년 인상률 3.0%", code == 0 and nd["years"].get("2024", {}).get("tables", {}).get("g9") == T24["g9"]
       and nd["years"]["2025"].get("raise") == 0.03 and nd["years"]["2026"].get("raise") == 0.035)
d3 = json.load(open(U.DATA, encoding="utf-8")); d3["years"]["2023"] = {"status": "official", "effective": "2023-01-01", "tables": T24}
o3 = os.path.join(tempfile.mkdtemp(), "pay-data.json"); json.dump(d3, open(o3, "w", encoding="utf-8"), ensure_ascii=False)
asked = []
U.DATA = o3
tmp3 = tempfile.mkdtemp(); os.makedirs(os.path.join(tmp3, "data")); shutil.copy(o3, os.path.join(tmp3, "data", "pay-data.json"))
U.DATA, U.REPORT = os.path.join(tmp3, "data", "pay-data.json"), os.path.join(tmp3, "report.md")
U.fetch = lambda y: (asked.append(y), {2026: page(2026, T26)}.get(y))[1]
U.main()
expect("FLOOR_Y(2023) 아래는 찾지 않음", 2022 not in asked)
# 4. 잘못된 값(호봉 역전) → 저장 안 하고 실패
bad = {k: list(v) for k, v in T27.items()}; bad["g7"][5] = bad["g7"][4] - 1000
U.DATA = orig; code, nd, rep = run({2026: page(2026, T26), 2027: page(2027, bad)})
expect("검산 실패 → 저장 안 하고 알림(코드 2)", code == 2 and "2027" not in nd["years"] and "줄어드는" in rep)
# 5. 사이트 구조 변경(표를 못 읽음) → 알림
U.DATA = orig; code, nd, rep = run({2026: "<html><body>점검 중</body></html>"})
expect("사이트 구조 변경 감지 → 알림(코드 2)", code == 2)
# 6. 일시적 접속 실패 → 알림 없이 통과(최근 확인 기록이 있으면)
U.DATA = orig
def boom(y): raise U.NetError("timed out")
tmp = tempfile.mkdtemp(); os.makedirs(os.path.join(tmp, "data")); shutil.copy(orig, os.path.join(tmp, "data", "pay-data.json"))
U.DATA, U.REPORT, U.fetch = os.path.join(tmp, "data", "pay-data.json"), os.path.join(tmp, "report.md"), boom
dd = json.load(open(U.DATA, encoding="utf-8")); dd["years"]["2026"]["checked"] = U.dt.datetime.now(U.KST).date().isoformat(); json.dump(dd, open(U.DATA, "w", encoding="utf-8"))
expect("일시적 접속 실패 → 조용히 넘어감", U.run() == 0)
dd["years"]["2026"]["checked"] = "2026-01-01"; json.dump(dd, open(U.DATA, "w", encoding="utf-8"))
expect("40일 넘게 접속 실패 → 알림", U.run() == 2)
print("\n전체:", "통과" if ok else "실패"); sys.exit(0 if ok else 1)
