#!/usr/bin/env python3
"""법령 확인 로봇(scripts/laws.py) 자체 시험. 실제 법령 별표 원문(tests/fixtures)과 가짜 API로 돌린다."""
import datetime as dt
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import laws  # noqa: E402
import update  # noqa: E402

FX = json.load(open(os.path.join(HERE, "fixtures", "law_tables.json"), encoding="utf-8"))
ok = 0


def check(cond, msg):
    global ok
    if not cond:
        print("실패:", msg)
        sys.exit(1)
    ok += 1


def byul(no, gaji, content, title="표"):
    return {"별표구분": "별표", "별표번호": f"{no:04d}", "별표가지번호": f"{gaji:02d}", "별표제목": title, "별표내용": content}


def jo(no, title, text, gaji=""):
    return {"조문번호": str(no), "조문가지번호": gaji, "조문여부": "조문", "조문제목": title, "조문내용": text}


def law(arts, tables=(), info=None):
    return {"기본정보": info or {"공포일자": "20260101", "제개정구분": "일부개정"},
            "조문": {"조문단위": list(arts)}, "별표": {"별표단위": list(tables)}}


# 1. 간이세액표 (실제 별표 2 원문)
t = laws.tax_table(laws.byul(law([], [byul(2, 0, FX["tax"])]), 2))
check(len(t["rows"]) == 646 and t["rows"][0][:2] == [770, 775] and t["rows"][-1][1] == 10000, "간이세액표 줄 수·범위")
row = next(r for r in t["rows"] if r[0] == 3000)
check(row[2:6] == [74350, 56850, 31940, 26690], "300만원 구간 세액")
check(t["top"][:3] == [1507400, 1431570, 1200840], "1천만원 행")
check(t["over"][0] == [10000000, 25000, 0.35, 0.98] and t["over"][1] == [14000000, 1397000, 0.38, 0.98]
      and t["over"][3] == [30000000, 7394600, 0.40, 1], "1천만원 초과 계산식")
check(t["child"] == [20830, 45830, 33330] and t["revised"] == "2026.2.27", "자녀 공제·개정일")
broken = [l for l in FX["tax"][0] if "│3,000 " not in l]
try:
    laws.tax_table(broken)
    check(False, "구간이 빠진 표를 통과시킴")
except laws.ParseError:
    check(True, "")

# 2. 가족수당·정근수당 (실제 별표 원문)
fam = laws.family_table(FX["fam"][0])
check(fam == {"spouse": 40000, "other": 20000, "child": [50000, 80000, 120000]}, f"가족수당 {fam}")
jg = laws.jeonggeun_table(FX["jg"][0])
check(jg == [[2, .1], [5, .2], [6, .25], [7, .3], [8, .35], [9, .4], [10, .45], [None, .5]], f"정근수당 {jg}")
jk = laws.jik_table(FX["jik"][0])
check(laws.jik_table(FX["jik"][0] + ["", "  비고 표", "┌──┬──┬──┬──┬──┐", "│  │  │경사, 경위│  │130,000원│", "└──┴──┴──┴──┴──┘"]) == jk, "직급보조비 본표만 읽기")
check(jk == {"g3": 500000, "g4": 400000, "g5": 250000, "g6": 185000, "g7": 180000, "g8": 175000, "g9": 175000,
             "rs": 185000, "rg": 250000, "ds": 185000, "dg": 250000, "p1": 175000, "p2": 175000, "p3": 180000,
             "p4": 185000, "p5": 185000, "p6": 250000, "p7": 400000, "p8": 500000}, f"직급보조비 {jk}")
ja = laws.jg_add_table(FX["jgadd"][0])
check(ja == {"steps": [[0, 30000], [5, 50000], [7, 50000], [10, 60000], [15, 80000], [20, 100000]],
             "extra": [[20, 10000], [25, 30000]]}, f"정근수당 가산금 {ja}")
hz = laws.hazard_table(FX["hazard"][0])
check(hz == {"gap": 60000, "eul": 50000, "byeong": 40000}, f"위험근무수당 {hz}")
for fn, bad in ((laws.jik_table, ["│9급│175,000원│"]), (laws.jg_add_table, ["2. 정근수당 가산금", "│5년 미만│30,000원│"]), (laws.hazard_table, ["갑종 6만원"])):
    try:
        fn(bad)
        check(False, f"{fn.__name__} 이상한 표를 통과시킴")
    except laws.ParseError:
        check(True, "")

# 3. 조문에서 숫자 읽기
h = law([jo(44, "보험료율", "제44조(보험료율) ① 법 제73조제1항에 따른 직장가입자의 보험료율 및 같은 조 제3항에 따른 지역가입자의 보험료율은 각각 1만분의 719로 한다.")])
check(laws.x_health(h)[0] == {"health": 7.19}, "건강보험료율")
l4 = law([jo(4, "장기요양보험료율", "제4조(장기요양보험료율) 법 제9조제1항에 따른 장기요양보험료율은 100만분의 9,448로 한다.")])
check(laws.x_ltc(l4)[0] == {"ltcIncome": 0.9448}, "장기요양보험료율")
p = law([jo(67, "기여금", "제67조(기여금)\n② 제1항에 따른 기여금은 기준소득월액의 9퍼센트로 한다. 이 경우 기준소득월액은 공무원 전체의 기준소득월액 평균액의 160퍼센트를 초과할 수 없다.\n① … 다만, 기여금 납부기간이 36년을 초과한 사람은 기여금을 내지 아니한다.")])
check(laws.x_pension(p)[0] == {"pension": {"rate": 9.0, "capRatio": 1.6, "maxYears": 36}}, "기여금")
try:
    laws.x_health(law([jo(44, "보험료율", "보험료율은 따로 정한다.")]))
    check(False, "모양이 바뀐 조문을 통과시킴")
except laws.ParseError:
    check(True, "")

# 4. 공휴일 (2026·2027은 공식 달력과 같아야 함)
H26 = ["2026-01-01", "2026-02-16", "2026-02-17", "2026-02-18", "2026-03-01", "2026-03-02", "2026-05-01", "2026-05-05",
       "2026-05-24", "2026-05-25", "2026-06-03", "2026-06-06", "2026-07-17", "2026-08-15", "2026-08-17", "2026-09-24",
       "2026-09-25", "2026-09-26", "2026-10-03", "2026-10-05", "2026-10-09", "2026-12-25"]
check(laws.holidays(2026) == H26, f"2026 공휴일 {laws.holidays(2026)}")
h27 = laws.holidays(2027)
check(len(h27) == 24 and "2027-02-09" in h27 and "2027-08-16" in h27 and "2027-10-11" in h27, f"2027 공휴일 {h27}")
check(laws.election_days(2018) == [dt.date(2018, 6, 6)] and "2018-06-13" in laws.holidays(2018), "선거일이 현충일과 겹치면 다음 주")
check(laws.election_days(2024) == [dt.date(2024, 4, 10)], "2024 총선일")

# 5. 연 단위 값 규칙
ser = [["2026-05-12", 0.9448]]
today = dt.date(2026, 12, 15)
check(laws.year_value(ser, 2027, today, 0.9994) == (0.9994, "estimate"), "법령 반영 전엔 발표값")
check(laws.year_value(ser + [["2027-01-01", 0.9994]], 2027, today, 0.9994) == (0.9994, "law"), "시행예정 판이 생기면 법령값")
check(laws.year_value(ser, 2027, today, None) == (0.9448, "carry"), "발표값 없으면 현행값")
check(laws.year_value(ser, 2027, today, None, ["2026-05-12", "2027-01-01"]) == (0.9448, "law"), "값이 같은 시행예정 판도 확정으로")
check(laws.series([{"date": "20260101", "x": {"a": 1}}, {"date": "20260601", "x": {"a": 1}}, {"date": "20270101", "x": {"a": 2}}], "a")
      == [["2026-01-01", 1], ["2027-01-01", 2]], "같은 값은 하나로")

# 6. 전체 흐름: 가짜 API (현행 + 시행예정, 두 번째 실행은 다시 받지 않기, 지문 변화 알림)
BODIES = {
    "국민건강보험법 시행령": [("1", "20261201", "현행", h)],
    "노인장기요양보험법 시행령": [("2", "20260512", "현행", l4)],
    "공무원수당 등에 관한 규정": [("3", "20261002", "현행", law([
        jo(18, "정액급식비", "제18조(정액급식비) 공무원에게는 예산의 범위에서 월 16만원의 정액급식비를 보수지급일에 지급한다."),
        jo(10, "가족수당", "① … 부양가족의 수는 4명 이내로 한다."),
        jo(15, "시간외근무수당", "시간외근무수당은 … 209분의 1의 150퍼센트를 지급한다.")],
        [byul(5, 0, FX["fam"]), byul(2, 0, FX["jg"]), byul(8, 0, [["갑종 60,000원"]])]))],
    "공무원보수규정": [("4", "20260801", "현행", law([jo(11, "승급", "승급은 …")]))],
    "소득세법 시행령": [("5", "20261203", "현행", law([], [byul(2, 0, FX["tax"])])),
                    ("6", "20270101", "시행예정", law([], [byul(2, 0, FX["tax"])]))],
    "공무원연금법": [("7", "20261002", "현행", p)],
    "공무원연금법 시행령": [("8", "20261002", "현행", law([jo(5, "기준소득월액의 결정", "…")]))],
    "관공서의 공휴일에 관한 규정": [("9", "20260501", "현행", law([
        jo(2, "공휴일", "4. 설날 전날, 설날, 설날 다음 날(음력 12월 말일, 1월 1일, 2일)\n5. 부처님 오신 날(음력 4월 8일)\n6. 노동절(5월 1일)\n"
                      "7. 어린이날(5월 5일)\n8. 현충일(6월 6일)\n9. 추석 전날, 추석, 추석 다음 날(음력 8월 14일, 15일, 16일)\n"
                      "10. 기독탄신일(12월 25일)\n10의2. 「공직선거법」 제34조에 따른 임기만료에 의한 선거의 선거일"),
        jo(3, "대체공휴일", "…"), jo(4, "임시공휴일의 지정", "…")]))],
}
calls = []


def fake_get(path, **q):
    calls.append(path)
    if path == "lawSearch.do":
        return {"LawSearch": {"law": [{"법령명한글": q["query"], "법령일련번호": m, "시행일자": dd, "현행연혁코드": k}
                                      for m, dd, k, _ in BODIES[q["query"]]]}}
    for name, vs in BODIES.items():
        for m, dd, k, b in vs:
            if m == q["MST"] and dd == q["efYd"]:
                return {"법령": b}
    raise AssertionError(q)


tmp = tempfile.mkdtemp()
try:
    data = os.path.join(tmp, "pay-data.json")
    shutil.copy(os.path.join(HERE, "..", "data", "pay-data.json"), data)
    with open(data, encoding="utf-8") as f:
        dd = json.load(f)
    dd.pop("law", None)
    dd.pop("holidays", None)
    with open(data, "w", encoding="utf-8") as f:
        json.dump(dd, f, ensure_ascii=False)
    laws.DATA = update.DATA = data
    laws.REPORT, laws.NOTICE = os.path.join(tmp, "report.md"), os.path.join(tmp, "notice.md")
    laws.get = fake_get
    os.environ.setdefault("LAW_OC", "test")
    check(laws.main() == 0, "1회차 실행")
    out = json.load(open(data, encoding="utf-8"))
    L = out["law"]
    check(out["rates"]["health"][str(dt.date.today().year + 1)] == 7.19, "건강보험료율 저장")
    check(out["law"]["watch"].get("공무원수당 등에 관한 규정 제15조"), "조문 지문 이름")
    check(L["values"]["meal"][-1][1] == 160000 and L["values"]["family"][-1][1]["otherMax"] == 4, "급식비·가족수당 저장")
    check(len(L["incomeTax"]) == 1 and len(L["values"]["incomeTax"]) == 1, "같은 간이세액표는 하나만")
    check(str(dt.date.today().year) in out["holidays"] and out["holidays"][str(dt.date.today().year)]["seollal"], "공휴일 저장")
    check(not os.path.exists(laws.NOTICE), "첫 실행엔 알림 없음")
    n1 = calls.count("lawService.do")
    check(n1 == 9, f"본문 9개 읽기 ({n1})")
    # 2회차: 위험근무수당 별표가 바뀐 새 시행예정 판
    BODIES["공무원수당 등에 관한 규정"].append(("10", "20270101", "시행예정", law(
        [jo(18, "정액급식비", "월 18만원의 정액급식비를"), jo(10, "가족수당", "부양가족의 수는 4명 이내로 한다."),
         jo(15, "시간외근무수당", "시간외근무수당은 … 209분의 1의 150퍼센트를 지급한다.")],
        [byul(5, 0, FX["fam"]), byul(2, 0, FX["jg"]), byul(8, 0, [["갑종 70,000원"]])])))
    check(laws.main() == 0, "2회차 실행")
    check(calls.count("lawService.do") == n1 + 1, "이미 읽은 판은 다시 받지 않음")
    out = json.load(open(data, encoding="utf-8"))
    check(out["law"]["values"]["meal"] == [["2026-10-02", 160000], ["2027-01-01", 180000]], "시행예정 급식비가 날짜와 함께 기록")
    notice = open(laws.NOTICE, encoding="utf-8").read()
    check("별표 8 위험근무수당" in notice, "숫자로 안 읽는 별표 변화 알림")
finally:
    shutil.rmtree(tmp)

# 7. 과거 판(과거 급여 조회용): HIST_FROM 당시 시행 중이던 판부터 읽고, 지난 변화는 알리지 않기
h709 = law([jo(44, "보험료율", "제44조(보험료율) ① 직장가입자의 보험료율은 1만분의 709로 한다.")])
l_old = law([jo(4, "장기요양보험료율", "제4조(장기요양보험료율) 법 제9조제2항에 따른 장기요양보험료율은 1만분의 1295로 한다.")])
check(laws.x_ltc(l_old)[0] == {"ltcPct": 12.95}, "장기요양 옛 표기")
allow_old = law([jo(18, "정액급식비", "월 14만원의 정액급식비를 보수지급일에 지급한다."), jo(10, "가족수당", "부양가족의 수는 4명 이내로 한다."),
                 jo(15, "시간외근무수당", "시간외근무수당은 … 209분의 1의 150퍼센트를 지급한다.")],
                [byul(5, 0, FX["fam"]), byul(2, 0, FX["jg"]), byul(8, 0, [["갑종 50,000원"]]), byul(15, 0, FX["jik"])])
allow_bad = law([jo(18, "정액급식비", "급식비는 따로 정한다.")])
BODIES2 = {k: list(v) for k, v in BODIES.items()}
BODIES2["국민건강보험법 시행령"] = [("21", "20230101", "연혁", h709), ("22", "20240101", "연혁", h709), ("1", "20261201", "현행", h)]
BODIES2["노인장기요양보험법 시행령"] = [("23", "20230101", "연혁", l_old), ("2", "20260512", "현행", l4)]
BODIES2["공무원수당 등에 관한 규정"] = [("31", "20230301", "연혁", allow_bad), ("32", "20230901", "연혁", allow_old),
                                  ("33", "20250101", "연혁", allow_old), BODIES["공무원수당 등에 관한 규정"][0]]
BODIES2["소득세법 시행령"] = [("41", "20231201", "연혁", law([], [byul(2, 0, FX["tax"])])), BODIES["소득세법 시행령"][0]]
BODIES2["공무원연금법"] = [("42", "20200101", "연혁", p), ("7", "20261002", "현행", p)]
BODIES2["공무원수당 등에 관한 규정"][3][3]["별표"]["별표단위"].append(byul(15, 0, FX["jik"]))
BODIES2["공무원수당 등에 관한 규정"][3][3]["별표"]["별표단위"].append(byul(2, 0, FX["jgadd"]))
for i in (1, 2):
    BODIES2["공무원수당 등에 관한 규정"][i][3]["별표"]["별표단위"].append(byul(2, 0, FX["jgadd"]))
calls.clear()


def fake_get2(path, **q):
    calls.append(path)
    if path == "lawSearch.do":
        return {"LawSearch": {"law": [{"법령명한글": q["query"], "법령일련번호": m, "시행일자": dd, "현행연혁코드": k}
                                      for m, dd, k, _ in BODIES2[q["query"]]]}}
    for name, vs in BODIES2.items():
        for m, dd, k, b in vs:
            if m == q["MST"] and dd == q["efYd"]:
                return {"법령": b}
    raise AssertionError(q)


laws.get = fake_get2
vs = laws.versions("공무원수당 등에 관한 규정")
check([v["date"] for v in vs] == ["20230901", "20250101", "20261002"], f"과거 판 고르기 {[v['date'] for v in vs]}")
check([v["date"] for v in laws.versions("공무원연금법")] == ["20200101", "20261002"], "그 전부터 시행 중인 판")
tmp = tempfile.mkdtemp()
try:
    data = os.path.join(tmp, "pay-data.json")
    shutil.copy(os.path.join(HERE, "..", "data", "pay-data.json"), data)
    with open(data, encoding="utf-8") as f:
        dd = json.load(f)
    for k in ("law", "holidays"):
        dd.pop(k, None)
    with open(data, "w", encoding="utf-8") as f:
        json.dump(dd, f, ensure_ascii=False)
    laws.DATA = update.DATA = data
    laws.REPORT, laws.NOTICE = os.path.join(tmp, "report.md"), os.path.join(tmp, "notice.md")
    check(laws.main() == 0, "과거 판 실행")
    out = json.load(open(data, encoding="utf-8"))
    V = out["law"]["values"]
    check(V["meal"][0] == ["2023-09-01", 140000] and V["meal"][-1][1] == 160000, f"급식비 과거 값 {V['meal']}")
    check(out["rates"]["health"]["2024"] == 7.09 and out["rates"]["health"]["2025"] == 7.09, f"과거 건강보험료율 {out['rates']['health']}")
    check(abs(out["rates"]["ltcIncome"]["2025"] - 0.918155) < 1e-9, f"과거 장기요양 {out['rates']['ltcIncome']}")
    check(out["law"]["histFrom"] == "2024-01-01", f"과거 조회 시작 {out['law'].get('histFrom')}")
    check(not os.path.exists(laws.NOTICE), "과거 판 변화는 알리지 않음")
    # 과거 판 하나를 못 읽으면 그 다음 판부터
    BODIES2["공무원수당 등에 관한 규정"][1] = ("32", "20230901", "연혁", allow_bad)
    out["law"]["versions"]["allow"] = [v for v in out["law"]["versions"]["allow"] if v["mst"] != "32"]
    with open(data, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    laws.main()
    out = json.load(open(data, encoding="utf-8"))
    check(out["law"]["histFrom"] == "2025-01-01", f"못 읽은 판 다음부터 {out['law'].get('histFrom')}")
finally:
    shutil.rmtree(tmp)
print(f"법령 로봇 시험 {ok}개 모두 통과")
