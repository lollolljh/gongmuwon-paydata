#!/usr/bin/env python3
"""법령 자동 확인 로봇.

법제처 '국가법령정보 공동활용' API(인증값: 환경변수 LAW_OC, 저장소 비밀값)로
월급 계산에 쓰는 법령을 매일 읽어 data/pay-data.json 의 "law" 부분을 갱신한다.

- 현행 법령과 '시행예정' 법령을 모두 읽어, 값이 바뀌는 날짜까지 기록한다.
- 숫자로 읽을 수 있는 값(보험료율, 급식비, 가족수당, 정근수당, 기여금률, 근로소득 간이세액표)은
  읽어서 범위 검사를 통과하면 바로 반영한다.
- 숫자로 읽지 않는 조문·별표(위험근무수당, 직급보조비, 시간외근무수당 등)는 내용 지문만 기록해 두고
  바뀌면 notice.md 를 남긴다(워크플로가 이슈로 알림).
- 관공서 공휴일은 규정의 규칙(음력 명절, 대체공휴일, 임기만료 선거일)으로 올해·내년을 계산한다.
  정부가 따로 정하는 임시공휴일은 계산할 수 없다.

한 번 읽은 법령 판(법령일련번호+시행일자)은 내용이 바뀌지 않으므로 다시 받지 않는다.
"""
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from update import DATA, KST, ROOT, save  # noqa: E402

REPORT = os.path.join(ROOT, "report.md")
NOTICE = os.path.join(ROOT, "notice.md")
API = "https://www.law.go.kr/DRF/"
START = time.time()
BUDGET = 8 * 60  # 법제처가 느릴 때 작업 전체가 멈추지 않도록 한 번 실행에 쓰는 최대 시간(초)

LAWS = {
    "health": "국민건강보험법 시행령",
    "ltc": "노인장기요양보험법 시행령",
    "allow": "공무원수당 등에 관한 규정",
    "pay": "공무원보수규정",
    "tax": "소득세법 시행령",
    "pension": "공무원연금법",
    "pensionDecree": "공무원연금법 시행령",
    "holiday": "관공서의 공휴일에 관한 규정",
}


# 읽는 방법(EXTRACT)을 바꾸면 올려서, 이미 읽은 판도 한 번 다시 읽게 한다
XV = 8


class NetError(Exception):
    pass


class ParseError(Exception):
    pass


# ───────────────────────── 접속 ─────────────────────────
def get(path, **q):
    oc = os.environ.get("LAW_OC", "")
    if not oc:
        raise NetError("LAW_OC 비밀값이 없어요")
    url = API + path + "?" + urllib.parse.urlencode({"OC": oc, "type": "JSON", **q})
    last = None
    for i in range(3):
        if time.time() - START > BUDGET:
            raise NetError("시간 초과(다음 실행 때 이어서 확인)")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (gongmuwon-paydata)"})
            with urllib.request.urlopen(req, timeout=45) as r:
                raw = r.read().decode("utf-8", "replace")
            try:
                return json.loads(raw)
            except ValueError:
                # 인증 실패 등은 HTML/문장으로 온다: 인증값이 섞여 있을 수 있어 가린다
                raise NetError("JSON이 아닌 응답: " + raw[:120].replace(oc, "***"))
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            last = str(e).replace(oc, "***")
            time.sleep(5 * (i + 1))
    raise NetError(last or "접속 실패")


def lst(x):
    return [] if x is None else (x if isinstance(x, list) else [x])


# 과거 급여 조회용: 이 날짜부터의 값을 알 수 있게 그 전에 시행 중이던 판까지 읽는다
HIST_FROM = "20240101"


def versions(name):
    """현행·시행예정 판 + 과거 판(HIST_FROM 이후 시행된 판, HIST_FROM 당시 시행 중이던 판): [{id, mst, date, kind}] (시행일자 순)"""
    out, seen = [], set()
    for page in range(1, 6):
        q = dict(target="eflaw", query=name, display=100, page=page, sort="efdes")
        d = get("lawSearch.do", **q)
        items = lst(next(iter(d.values())).get("law"))
        mine = [it for it in items if it.get("법령명한글") == name]
        for it in mine:
            kind = it.get("현행연혁코드")
            if kind not in ("현행", "시행예정", "연혁"):
                continue
            key = f'{it["법령일련번호"]}@{it["시행일자"]}'
            if key in seen:
                continue
            seen.add(key)
            out.append({"id": key, "mst": it["법령일련번호"], "date": it["시행일자"], "kind": kind})
        if len(items) < 100 or (any(v["kind"] == "현행" for v in out) and any(it.get("시행일자", "9") < HIST_FROM for it in mine)):
            break
    if not any(v["kind"] == "현행" for v in out):
        raise ParseError(f"{name}: 현행 법령을 찾지 못했어요")
    now = [v for v in out if v["kind"] != "연혁"]
    hist = [v for v in out if v["kind"] == "연혁"]
    keep = [v for v in hist if v["date"] >= HIST_FROM]
    # HIST_FROM 당시 시행 중이던 판 (현행 판이 그 전부터 시행 중이면 필요 없음)
    if not any(v["date"] <= HIST_FROM for v in now + keep):
        before = [v for v in hist if v["date"] < HIST_FROM]
        if before:
            keep.append(max(before, key=lambda v: v["date"]))
    return sorted(now + keep, key=lambda v: (v["date"], v["mst"]))


def body(v):
    d = get("lawService.do", target="eflaw", MST=v["mst"], efYd=v["date"])
    law = d.get("법령", d)
    if "조문" not in law:
        raise ParseError(f'{v["id"]}: 본문이 비어 있어요')
    return law


# ───────────────────────── 본문 다루기 ─────────────────────────
def articles(law):
    return [a for a in lst((law.get("조문") or {}).get("조문단위")) if a.get("조문여부") == "조문"]


def art_text(a):
    out = [a.get("조문내용", "")]
    for h in lst(a.get("항")):
        if not isinstance(h, dict):
            continue
        out.append(h.get("항내용", ""))
        for ho in lst(h.get("호")):
            if isinstance(ho, dict):
                out.append(ho.get("호내용", ""))
                for mo in lst(ho.get("목")):
                    if isinstance(mo, dict):
                        out.append(mo.get("목내용", ""))
    return "\n".join(x.strip() for x in out if isinstance(x, str) and x.strip())


def art(law, no, gaji=""):
    for a in articles(law):
        if a.get("조문번호") == str(no) and (a.get("조문가지번호") or "") == gaji:
            return art_text(a)
    raise ParseError(f"제{no}조{'의' + gaji if gaji else ''}를 찾지 못했어요")


def art_by_title(law, pat):
    return {f'{a.get("조문번호")}조{"의" + a["조문가지번호"] if a.get("조문가지번호") else ""}': art_text(a)
            for a in articles(law) if re.search(pat, a.get("조문제목") or "")}


def byul(law, no, gaji=0):
    for b in lst((law.get("별표") or {}).get("별표단위")):
        if b.get("별표구분") == "별표" and b.get("별표번호") == f"{no:04d}" and b.get("별표가지번호") == f"{gaji:02d}":
            c = b.get("별표내용")
            lines = []
            for part in lst(c):
                lines += lst(part) if isinstance(part, list) else [part]
            return [str(x).rstrip() for x in lines]
    raise ParseError(f"별표 {no}{'의' + str(gaji) if gaji else ''}를 찾지 못했어요")


def fp(x):
    """지문: 공백 차이는 무시"""
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(re.sub(r"\s+", "", s).encode()).hexdigest()[:16]


def n(s):
    return int(s.replace(",", ""))


def cells(line):
    return [c.strip() for c in re.split(r"[│┃]", line)]


# ───────────────────────── 법령별 읽기 ─────────────────────────
def x_health(law):
    t = art(law, 44)
    m = re.search(r"직장가입자의 보험료율[^\n]*?1만분의\s*([\d,]+)", t)
    if not m:
        raise ParseError("제44조에서 건강보험료율(1만분의 N)을 찾지 못했어요")
    return {"health": n(m.group(1)) / 100}, {}


def x_ltc(law):
    t = art(law, 4)
    m = re.search(r"장기요양보험료율은\s*100만분의\s*([\d,]+)", t)
    if m:
        return {"ltcIncome": n(m.group(1)) / 10000}, {}
    # 2025년까지의 표기: 건강보험료의 1만분의 N (소득 대비 율은 같은 날의 건강보험료율로 바꿔 쓴다)
    m = re.search(r"장기요양보험료율은\s*1만분의\s*([\d,]+)", t)
    if m and 500 <= n(m.group(1)) <= 3000:
        return {"ltcPct": n(m.group(1)) / 100}, {}
    raise ParseError("제4조에서 장기요양보험료율(100만분의 N)을 찾지 못했어요")


def family_table(lines):
    want = {"spouse": r"^배우자$", "other": r"^배우자 및 자녀를 제외한", "child1": r"^첫째\s*자녀$",
            "child2": r"^둘째\s*자녀$", "child3": r"^셋째\s*이후\s*자녀$"}
    got = {}
    for line in lines:
        cs = cells(line)
        for k, pat in want.items():
            if k in got:
                continue
            for i, c in enumerate(cs):
                if re.search(pat, c):
                    for c2 in cs[i + 1:]:
                        m = re.fullmatch(r"([\d,]+)원", c2)
                        if m:
                            got[k] = n(m.group(1))
                        if c2:
                            break
                    break
    if set(got) != set(want):
        raise ParseError(f"별표 5(가족수당)에서 {sorted(set(want) - set(got))}을 읽지 못했어요")
    return {"spouse": got["spouse"], "other": got["other"], "child": [got["child1"], got["child2"], got["child3"]]}


def jeonggeun_table(lines):
    text = "\n".join(lines)
    part = text.split("2. 정근수당 가산금")[0]
    pairs = re.findall(r"(\d+)년\s*(미만|이상)\s*[│┃]\s*월봉급액의\s*(\d+)%", part)
    if len(pairs) < 6:
        raise ParseError("별표 2(정근수당)에서 지급률을 읽지 못했어요")
    rows = sorted(((int(y), k == "이상", int(p)) for y, k, p in pairs), key=lambda r: (r[0], r[1]))
    out = []
    for y, over, p in rows:
        out.append([None if over else y, p / 100])
    if out[-1][0] is not None or any(r[0] is None for r in out[:-1]):
        raise ParseError("별표 2(정근수당) 구간 모양이 예상과 달라요")
    return out


def box_rows(lines):
    """표의 한 칸(가로줄 사이)을 열별로 이어 붙임. 칸 안에서 줄이 바뀐 글자도 이어진다."""
    rows, cur = [], None
    for line in lines:
        t = line.strip()
        if not t:
            continue
        if t[0] in "┌├└":
            if cur:
                rows.append(cur)
            cur = None
            continue
        if t[0] not in "│┃":
            if cur:
                rows.append(cur)
                cur = None
            continue
        cs = cells(t)[1:-1]
        if cur is None:
            cur = [""] * len(cs)
        for i, c in enumerate(cs[:len(cur)]):
            cur[i] += c.strip()
    if cur:
        rows.append(cur)
    return rows


# 직급보조비(별표 15): 일반직 직급·연구직·지도직·경찰 계급별 월지급액
POLICE = {"순경": "p1", "경장": "p2", "경사": "p3", "경위": "p4", "경감": "p5", "경정": "p6", "총경": "p7", "경무관": "p8"}


def jik_table(lines):
    out = {}
    first = []  # 첫 번째 표(본표)만: 비고 아래 다른 표의 금액이 섞이지 않게
    for line in lines:
        first.append(line)
        if line.strip().startswith("└"):
            break
    for r in box_rows(first):
        if len(r) < 5:
            continue
        m = re.fullmatch(r"([\d,]+)원", r[-1])
        if not m:
            continue
        v, c0, c2 = n(m.group(1)), r[0], r[2]
        for g, pat in (("g3", r"^3급\(상당\)"), ("g4", r"^4급\(상당\)"), ("g5", r"^5급\(상당\)"), ("g6", r"^6급\(상당\)"),
                       ("g7", r"^7급\(상당\)"), ("g8", r"^8ㆍ9급\(상당\)"), ("g9", r"^8ㆍ9급\(상당\)")):
            if re.search(pat, c0):
                out[g] = v
        if re.search(r"^6급\(상당\).*연구사ㆍ지도사", c0):
            out["rs"] = out["ds"] = v
        if re.search(r"^5급\(상당\).*연구관ㆍ지도관(?!\()", c0):
            out["rg"] = out["dg"] = v
        for tok in re.split(r"[,ㆍ\s]+", c2):
            if tok in POLICE:
                out[POLICE[tok]] = v
    want = ["g3", "g4", "g5", "g6", "g7", "g8", "g9", "rs", "rg", "ds", "dg"] + sorted(POLICE.values())
    miss = [k for k in want if k not in out]
    if miss or not all(100000 <= out[k] <= 1500000 for k in want):
        raise ParseError(f"별표 15(직급보조비)에서 {miss or '금액'}을 읽지 못했어요")
    return {k: out[k] for k in want}


# 정근수당 가산금(별표 2 제2호): 근무연수 구간별 월지급액(전 공무원 열) + 20년 이상 추가 가산금
def jg_add_table(lines):
    text = "\n".join(lines)
    if "2. 정근수당 가산금" not in text:
        raise ParseError("별표 2에서 정근수당 가산금 표를 찾지 못했어요")
    part = re.split(r"\n\s*비\s*고\s*\n", text.split("2. 정근수당 가산금", 1)[1])[0]
    steps, last = {}, None
    for r in box_rows(part.split("\n")):
        if len(r) < 2:
            continue
        lo = re.match(r"(\d+)년\s*이상", r[0]) or (re.fullmatch(r"\d+년\s*미만", r[0]) and "0")
        if not lo:
            continue
        a = re.fullmatch(r"([\d,]+)원", r[1])
        v = n(a.group(1)) if a else last  # 위 칸과 합쳐진 칸은 위 금액
        if v is None:
            raise ParseError("별표 2 정근수당 가산금 칸 모양이 예상과 달라요")
        steps[0 if lo == "0" else int(lo.group(1))] = v
        last = v
    flat = re.sub(r"\s+", "", part)
    ok = "20년이상" in flat and "월10,000원" in flat and "월30,000원" in flat
    if sorted(steps) != [0, 5, 7, 10, 15, 20] or not ok or not all(10000 <= x <= 300000 for x in steps.values()):
        raise ParseError(f"별표 2 정근수당 가산금을 읽지 못했어요 {steps}")
    return {"steps": [[k, steps[k]] for k in sorted(steps)], "extra": [[20, 10000], [25, 30000]]}


# 위험근무수당(별표 8): 갑·을·병종 월지급액
def hazard_table(lines):
    t = re.sub(r"\s+", "", "\n".join(lines))
    got = {k: n(v) for k, v in re.findall(r"(갑종|을종|병종)│([\d,]+)원", t)}
    if set(got) != {"갑종", "을종", "병종"} or not all(10000 <= x <= 500000 for x in got.values()):
        raise ParseError("별표 8(위험근무수당)을 읽지 못했어요")
    return {"gap": got["갑종"], "eul": got["을종"], "byeong": got["병종"]}


def x_allow(law):
    t18 = art(law, 18)
    m = re.search(r"월\s*([\d,]+)만\s*원의 정액급식비", t18)
    if not m:
        raise ParseError("제18조에서 정액급식비를 찾지 못했어요")
    t10 = art(law, 10)
    m2 = re.search(r"부양가족의 수는\s*(\d+)명 이내", t10)
    if not m2:
        raise ParseError("제10조에서 부양가족 수 한도를 찾지 못했어요")
    fam = family_table(byul(law, 5))
    fam["otherMax"] = int(m2.group(1))
    vals = {"meal": n(m.group(1)) * 10000, "family": fam, "jeonggeun": jeonggeun_table(byul(law, 2))}
    # 연가보상비(제18조의5): 월봉급액의 N퍼센트 × 1/30 × 일수, 6월 30일 기준 5일분(잔여 10일 이상)
    # 보상일수 한도(20일)는 이 조문이 아니라 인사혁신처 보수업무지침에 있어 여기서는 읽지 않음(엔진 기본값 20 유지)
    try:
        t185 = art(law, 18, "5")
        if os.environ.get("PAYDATA_DEBUG"):
            print("[제18조의5]", t185[:600])
        r = re.findall(r"월봉급액의\s*(\d+)\s*퍼센트", t185)
        ok = re.search(r"×\s*5\s*일", t185) and re.search(r"10\s*일\s*이상", t185)
        if r and len(set(r)) == 1 and 50 <= int(r[0]) <= 100 and ok:
            vals["annlComp"] = {"rate": int(r[0]) / 100, "max": 20}
    except ParseError:
        pass
    for key, fn, no in (("jik", jik_table, 15), ("jgAdd", jg_add_table, 2), ("hazard", hazard_table, 8)):
        try:
            vals[key] = fn(byul(law, no))
        except ParseError as e:
            print("  ·", e)
    watch = {}
    for no, g, label in ((2, 0, "별표 2 정근수당·가산금"), (2, 3, "별표 2의3 성과상여금 지급기준액"),
                         (2, 4, "별표 2의4 성과상여금 지급률"), (8, 0, "별표 8 위험근무수당"),
                         (11, 0, "별표 11 특수업무수당"), (12, 0, "별표 12 시간외근무 기준호봉"), (13, 0, "별표 13 관리업무수당 대상"),
                         (15, 0, "별표 15 직급보조비")):
        try:
            watch[label] = fp(byul(law, no, g))
        except ParseError:
            watch[label] = "없음"
    for k, v in art_by_title(law, r"특수업무수당|연가보상비|시간외근무수당|명절휴가비|관리업무수당|육아휴직수당|대우공무원수당|직급보조비|정근수당").items():
        watch[f"제{k}"] = fp(v)
    return vals, watch


def x_pay(law):
    watch = {}
    for k, v in art_by_title(law, r"승급|호봉|봉급의 지급|보수의 지급").items():
        watch[f"제{k}"] = fp(v)
    return {}, watch


def tax_table(lines):
    rows = []
    for line in lines:
        cs = [c for c in cells(line) if c]
        if len(cs) == 13 and re.fullmatch(r"[\d,]+", cs[0]) and re.fullmatch(r"[\d,]+", cs[1]):
            try:
                rows.append([n(cs[0]), n(cs[1])] + [0 if v in ("-", "―", "－") else n(v) for v in cs[2:]])
            except ValueError:
                raise ParseError(f"간이세액표 숫자를 읽지 못했어요: {line.strip()[:60]}")
    top = None
    for line in lines:
        cs = [c for c in cells(line) if c]
        if len(cs) == 12 and re.fullmatch(r"10,000천원", cs[0]):
            top = [n(v) for v in cs[1:]]
    over = []
    for line in lines:
        m = re.search(r"([\d,]+)천원 초과\s*[│┃]\s*\(10,000천원인 경우의 해당 세액\)(.*)", line)
        if m:
            rest = m.group(2)
            rate = re.search(r"(\d+)%\s*상당액", rest)
            consts = [n(c) for c in re.findall(r"\(\s*([\d,]+)원\s*\)", rest)]
            if not rate:
                raise ParseError("간이세액표 1천만원 초과 계산식을 읽지 못했어요")
            over.append([n(m.group(1)) * 1000, sum(consts), int(rate.group(1)) / 100,
                         0.98 if re.search(r"98%를 곱한", rest) else 1])
    text = "\n".join(lines)
    ch = re.search(r"자녀가 1명인 경우\s*:\s*([\d,]+)원.*?자녀가 2명인 경우\s*:\s*([\d,]+)원.*?2명 초과 자녀 1명당\s*([\d,]+)원",
                   text, re.S)
    head = re.search(r"\[별표 2\]\s*<(?:개정|신설)\s*([\d.\s]+)>", text)
    bad = []
    if len(rows) < 500:
        bad.append(f"표 줄 수가 너무 적어요({len(rows)})")
    for a, b in zip(rows, rows[1:]):
        if a[1] != b[0]:
            bad.append(f"구간이 끊겨요({a[1]}→{b[0]})")
            break
        if any(b[i] < a[i] for i in range(2, 13)):
            bad.append(f"세액이 줄어드는 구간이 있어요({b[0]}천원)")
            break
    if rows and (rows[0][0] > 1500 or rows[-1][1] != 10000):
        bad.append("표 범위가 예상(약 77만원~1천만원)과 달라요")
    if not top or len(over) < 3 or not ch:
        bad.append("1천만원 행·초과 계산식·자녀 공제 중 일부를 읽지 못했어요")
    if bad:
        raise ParseError("간이세액표: " + "; ".join(bad))
    return {"revised": re.sub(r"\s", "", head.group(1)).rstrip(".") if head else "",
            "rows": rows, "top": top, "over": over, "child": [n(ch.group(1)), n(ch.group(2)), n(ch.group(3))]}


def x_tax(law):
    t = tax_table(byul(law, 2))
    return {"incomeTax": t}, {}


def x_pension(law):
    t = art(law, 67)
    rate = re.search(r"기여금은 기준소득월액의\s*([\d.]+)퍼센트", t)
    cap = re.search(r"평균액의\s*(\d+)퍼센트를 초과할 수 없다", t)
    yrs = re.search(r"납부기간이\s*(\d+)년을 초과한 사람은 기여금을 내지", t)
    if not (rate and cap and yrs):
        raise ParseError("공무원연금법 제67조(기여금)에서 기여율·상한·납부기간을 읽지 못했어요")
    return {"pension": {"rate": float(rate.group(1)), "capRatio": int(cap.group(1)) / 100,
                        "maxYears": int(yrs.group(1))}}, {}


def x_pension_decree(law):
    return {}, {f"제{k}": fp(v) for k, v in art_by_title(law, r"기준소득월액").items()}


def x_holiday(law):
    watch = {f"제{no}조": fp(art(law, no)) for no in (2, 3, 4)}
    t2 = art(law, 2)
    # 계산 규칙이 전제하는 항목이 그대로 있는지 확인
    need = ["설날 전날, 설날, 설날 다음 날", "부처님 오신 날", "노동절(5월 1일)", "어린이날(5월 5일)", "현충일(6월 6일)",
            "추석 전날, 추석, 추석 다음 날", "기독탄신일(12월 25일)", "임기만료에 의한 선거의 선거일"]
    missing = [w for w in need if w not in t2]
    return {"holidayRuleOk": not missing, "holidayMissing": missing}, watch


EXTRACT = {"health": x_health, "ltc": x_ltc, "allow": x_allow, "pay": x_pay, "tax": x_tax,
           "pension": x_pension, "pensionDecree": x_pension_decree, "holiday": x_holiday}


# ───────────────────────── 공휴일 계산 ─────────────────────────
def lunar(y, m, d):
    from korean_lunar_calendar import KoreanLunarCalendar
    c = KoreanLunarCalendar()
    if not c.setLunarDate(y, m, d, False):
        raise ParseError(f"음력 {y}-{m}-{d} 변환 실패")
    return dt.date.fromisoformat(c.SolarIsoFormat())


def election_days(y):
    """공직선거법 제34조: 임기만료일 전 N일 이후 첫 수요일, 그날·전날·다음날이 공휴일이면 다음 주 수요일"""
    out = []
    terms = []
    if (y - 2028) % 4 == 0:
        terms.append((dt.date(y, 5, 29), 50))   # 국회의원(임기 5.30~)
    if (y - 2026) % 4 == 0:
        terms.append((dt.date(y, 6, 30), 30))   # 지방선거(임기 7.1~)
    if y >= 2030 and (y - 2030) % 5 == 0:
        terms.append((dt.date(y, 6, 3), 70))    # 대통령(2025.6.4 취임, 보궐 등은 계산 불가)
    for end, before in terms:
        d = end - dt.timedelta(days=before)
        while d.weekday() != 2:
            d += dt.timedelta(days=1)
        out.append(d)
    return out


def holidays(y):
    """관공서의 공휴일에 관한 규정(2026.4.30. 개정) 제2조·제3조로 y년 공휴일 계산 (일요일 제외 목록)"""
    D = dt.date
    base = {}  # 날짜 → 호 목록

    def add(d, ho):
        base.setdefault(d, []).append(ho)

    for md in ((3, 1), (7, 17), (8, 15), (10, 3), (10, 9)):
        add(D(y, *md), 2)
    add(D(y, 1, 1), 3)
    s = lunar(y, 1, 1)
    for k in (-1, 0, 1):
        add(s + dt.timedelta(days=k), 4)
    add(lunar(y, 4, 8), 5)
    add(D(y, 5, 1), 6)
    add(D(y, 5, 5), 7)
    add(D(y, 6, 6), 8)
    c = lunar(y, 8, 15)
    for k in (-1, 0, 1):
        add(c + dt.timedelta(days=k), 9)
    add(D(y, 12, 25), 10)
    # 선거일: 전날·다음날 공휴일이면 다음 주 수요일 (제34조 ②)
    for e in election_days(y):
        while any(e + dt.timedelta(days=k) in base for k in (-1, 0, 1)):
            e += dt.timedelta(days=7)
        add(e, 10.2)

    def is_holiday(d, extra):
        return d.weekday() == 6 or d in base or d in extra

    subs = []
    for d in sorted(base):
        hos = [h for h in base[d] if 2 <= h <= 10 and h != 10.2]
        need = 0
        if d.weekday() == 5:
            need = sum(1 for h in hos if h in (2, 5, 6, 7, 10))
        elif d.weekday() == 6:
            need = sum(1 for h in hos if h in (2, 4, 5, 6, 7, 9, 10))
        elif len(hos) >= 2 and any(h in (2, 4, 5, 6, 7, 9, 10) for h in hos):
            need = len(hos) - 1
        for _ in range(need):
            x = d + dt.timedelta(days=1)
            while is_holiday(x, subs) or x.weekday() == 5:
                x += dt.timedelta(days=1)
            subs.append(x)
    days = sorted(set(base) | set(subs))
    return [x.isoformat() for x in days if x.year == y]


# ───────────────────────── 값 정리 ─────────────────────────
def iso(d8):
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:]}"


def series(vs, key):
    """판별 값 → [[시행일, 값], ...] (같은 값이 이어지면 하나로)"""
    out = []
    for v in vs:
        x = v.get("x", {})
        if key not in x:
            continue
        if not out or out[-1][1] != x[key]:
            out.append([iso(v["date"]), x[key]])
    return out


def at(ser, date):
    cur = None
    for d, val in ser:
        if d <= date:
            cur = val
    return cur if cur is not None else (ser[0][1] if ser else None)


def year_value(ser, y, today, estimate, dates=()):
    """연 단위 값과 상태: law(법령 확정) / estimate(발표값, 법령 반영 전) / carry(현행 값을 그대로)
    dates: 이 값을 담은 법령 판들의 시행일 (값이 같아 series 에서 합쳐진 판도 포함)"""
    if not ser:
        return None, None
    if y <= today.year:
        return at(ser, max(f"{y}-01-01", today.isoformat() if y == today.year else "")), "law"
    if any(d[:4] == str(y) for d in list(dates) + [d for d, _ in ser]):
        return at(ser, f"{y}-01-01"), "law"
    if estimate is not None:
        return estimate, "estimate"
    return at(ser, f"{y}-01-01"), "carry"


# 과거 급여 계산에 꼭 필요한 값과 그 값을 담은 법령
HIST_NEED = {"health": "health", "ltcIncome": "ltc", "meal": "allow", "family": "allow", "jeonggeun": "allow",
             "jik": "allow", "jgAdd": "allow", "incomeTax": "tax", "pension": "pension"}


def hist_from(cache):
    """과거 급여를 법령 값으로 계산할 수 있는 첫날(YYYY-MM-DD). 값마다: 읽지 못한 판이 없고 그날 시행 중인 판까지 있어야 함"""
    start = iso(HIST_FROM)
    for k, law_key in HIST_NEED.items():
        vs = sorted(cache.get(law_key, []), key=lambda v: v["date"])
        if not vs:
            return None
        ok_from = None
        for v in vs:
            has = k in (v.get("x") or {}) or (k == "ltcIncome" and "ltcPct" in (v.get("x") or {}))
            if not has:
                ok_from = None  # 이 판을 못 읽었으면 그 다음 판부터
                continue
            if ok_from is None:
                ok_from = iso(v["date"])
        if ok_from is None:
            return None
        start = max(start, ok_from if ok_from > iso(HIST_FROM) else iso(HIST_FROM))
    return start


# ───────────────────────── 실행 ─────────────────────────
def main(save_raw=None):
    with open(DATA, encoding="utf-8") as f:
        d = json.load(f)
    today = dt.datetime.now(KST).date()
    prev_checked = (d.get("law") or {}).get("checked", "")

    def snapshot():
        c = json.loads(json.dumps(d))
        (c.get("law") or {}).pop("checked", None)
        return json.dumps(c, ensure_ascii=False, sort_keys=True)

    old = snapshot()
    L = d.setdefault("law", {})
    cache = L.setdefault("versions", {})
    taxes = L.setdefault("incomeTax", {})
    watch = L.setdefault("watch", {})
    report, notices, net_fail, hist_err = [], [], [], []

    for key, name in LAWS.items():
        try:
            vs = versions(name)
        except NetError as e:
            net_fail.append(f"{name}: {e}")
            break  # 접속이 안 되면 나머지 법령도 다음 실행으로 미룬다
        except ParseError as e:
            notices.append(str(e))
            continue
        known = {v["id"]: v for v in cache.get(key, [])}
        new_list, fresh = [], 0
        for v in vs:
            if v["id"] in known and "x" in known[v["id"]] and known[v["id"]].get("xv") == XV:
                nv = {**known[v["id"]], "kind": v["kind"]}
            else:
                try:
                    law = body(v)
                except NetError as e:
                    net_fail.append(f"{name} {v['id']}: {e}")
                    nv = known.get(v["id"], {**v})
                    new_list.append(nv)
                    continue
                if save_raw:
                    os.makedirs(save_raw, exist_ok=True)
                    with open(os.path.join(save_raw, f"{key}_{v['id'].replace('@', '_')}.json"), "w", encoding="utf-8") as f:
                        json.dump(law, f, ensure_ascii=False)
                info = law.get("기본정보", {})
                nv = {**v, "promulgated": info.get("공포일자", ""), "type": info.get("제개정구분", "")}
                try:
                    vals, w = EXTRACT[key](law)
                    if "incomeTax" in vals:
                        h = fp(vals["incomeTax"])
                        taxes[h] = vals["incomeTax"]
                        vals = {**vals, "incomeTax": h}
                    nv["x"], nv["w"], nv["xv"] = vals, w, XV
                    fresh += 1
                except ParseError as e:
                    nv["error"] = str(e)
                    if v["kind"] == "연혁":
                        hist_err.append(f"{name}({iso(v['date'])} 시행분): {e}")
                    else:
                        notices.append(f"{name}({iso(v['date'])} 시행분): {e} — 앞에서 읽은 값을 계속 씁니다.")
            new_list.append(nv)
        cache[key] = new_list
        cur = [v for v in new_list if v["kind"] == "현행"]
        fut = [v for v in new_list if v["kind"] == "시행예정"]
        old_v = [v for v in new_list if v["kind"] == "연혁"]
        report.append(f"- {name}: 현행 {iso(cur[-1]['date']) if cur else '?'} 시행"
                      + (f", 시행예정 {', '.join(sorted({iso(v['date']) for v in fut}))}" if fut else "")
                      + (f", 과거 판 {len(old_v)}개({iso(old_v[0]['date'])}~)" if old_v else "")
                      + (f" (새로 읽음 {fresh}건)" if fresh else ""))
        # 숫자로 읽지 않는 부분: 지문이 바뀌면 알림 (현행·시행예정 모두)
        for v in new_list:
            if v["kind"] == "연혁":  # 지난 판은 이미 지나간 변화라 알리지 않음
                continue
            for label, h in (v.get("w") or {}).items():
                wk = f"{name} {label}"
                prev = watch.get(wk)
                if prev is None:
                    watch[wk] = {"fp": h, "since": iso(v["date"])}
                elif prev["fp"] != h and iso(v["date"]) >= prev["since"]:
                    notices.append(f"{name} {label} 내용이 바뀌었어요({iso(v['date'])} 시행분). 앱 계산에 영향이 있는지 확인해 주세요.")
                    watch[wk] = {"fp": h, "since": iso(v["date"])}

    # 판별 값 → 날짜별 값
    allv = [v for k in cache for v in cache[k]]
    allv.sort(key=lambda v: v["date"])
    # 장기요양 옛 표기(건강보험료의 N%) → 소득 대비 율: 같은 날의 건강보험료율 × N%
    hs = series(allv, "health")
    for v in allv:
        x = v.get("x") or {}
        if "ltcPct" in x and "ltcIncome" not in x and hs:
            hr = at(hs, iso(v["date"]))
            if hr:
                v["x"] = {**x, "ltcIncome": round(hr * x["ltcPct"] / 100, 6)}
    vals = {}
    for k in ("health", "ltcIncome", "meal", "family", "jeonggeun", "pension", "incomeTax", "annlComp", "jik", "jgAdd", "hazard"):
        s = series(allv, k)
        if s:
            vals[k] = s
    L["histFrom"] = hist_from(cache)
    NAMES = {"health": "건강보험료율", "ltcIncome": "장기요양보험료율", "meal": "정액급식비", "family": "가족수당",
             "jeonggeun": "정근수당 지급률", "pension": "연금 기여금", "incomeTax": "근로소득 간이세액표",
             "annlComp": "연가보상비 기준", "jik": "직급보조비", "jgAdd": "정근수당 가산금", "hazard": "위험근무수당"}
    for k, s in vals.items():
        before = {tuple(x[:1]) for x in (L.get("values") or {}).get(k, [])}
        if L.get("values") is not None:
            for date, v in s:
                if (date,) not in before:
                    shown = v if k != "incomeTax" else "새 표"
                    report.append(f"- {NAMES[k]}: {date}부터 {shown} (자동 반영)")
    L["values"] = vals
    L["incomeTax"] = {h: t for h, t in taxes.items() if any(h == x for _, x in vals.get("incomeTax", []))}

    # 연 단위 값(앱 호환): 확정/발표값/현행값 구분
    rates = d.setdefault("rates", {})
    status = rates.setdefault("status", {})
    est = d.get("estimates", {})
    for k in ("health", "ltcIncome"):
        if k not in vals:
            continue
        for y in range(int(HIST_FROM[:4]), today.year + 2):
            e = est.get(str(y), {}).get(k) if y >= today.year else None
            dates = [iso(v["date"]) for v in allv if k in v.get("x", {})]
            v, st = year_value(vals[k], y, today, e, dates)
            if v is None:
                continue
            if st == "law" and e is not None and abs(e - v) > 1e-9:
                notices.append(f"{y}년 {'건강보험료율' if k == 'health' else '장기요양보험료율'}: 발표값 {e}%와 법령 {v}%가 달라요. 법령 값을 씁니다.")
            rates.setdefault(k, {})[str(y)] = v
            status.setdefault(k, {})[str(y)] = st
            if st == "law" and e is not None:
                est[str(y)].pop(k, None)
    if "pension" in vals:
        rates["pensionContribution"] = at(vals["pension"], today.isoformat())["rate"]

    # 공휴일
    hv = [v for v in cache.get("holiday", []) if v.get("x") and v.get("kind") != "연혁"]  # 지난 판은 옛 규칙이라 빼고 확인
    ok = all(v["x"].get("holidayRuleOk") for v in hv) if hv else True
    if not ok:
        miss = sorted({m for v in hv for m in v["x"].get("holidayMissing", [])})
        notices.append(f"공휴일 규정에서 계산 규칙이 전제하는 항목이 없어졌어요({', '.join(miss)}). 공휴일 계산을 확인해 주세요.")
    try:
        hol = {str(y): holidays(y) for y in range(today.year - 1, today.year + 3)}
        H = d.setdefault("holidays", {})
        for y, days in hol.items():
            old_days = H.get(y, {}).get("days")
            extra = H.get(y, {}).get("extra", [])  # 임시공휴일 등 사람이 넣은 날
            H[y] = {"days": sorted(set(days) | set(extra)), "extra": extra,
                    "seollal": lunar(int(y), 1, 1).isoformat(), "chuseok": lunar(int(y), 8, 15).isoformat(),
                    "rule": "관공서의 공휴일에 관한 규정 계산값(임시공휴일 제외)"}
            if old_days and old_days != H[y]["days"]:
                report.append(f"- {y}년 공휴일 목록이 바뀌었어요: +{sorted(set(H[y]['days']) - set(old_days))} -{sorted(set(old_days) - set(H[y]['days']))}")
        for y in list(H):
            if int(y) < today.year - 1:
                del H[y]
    except Exception as e:  # 음력 변환 등
        notices.append(f"공휴일 계산 실패: {e}")

    if net_fail:
        report.append("- 접속 실패(다음 실행 때 다시 시도): " + "; ".join(net_fail[:5]))
    else:
        L["checked"] = today.isoformat()
    L["source"] = f"법제처 국가법령정보 공동활용 API (현행·시행예정, {iso(HIST_FROM)} 이후 과거 판)"
    if hist_err:
        report.append(f"- 과거 판 중 읽지 못한 것 {len(hist_err)}개(그 전 기간은 과거 조회에서 빠짐): " + "; ".join(hist_err[:4]))

    changed = snapshot() != old
    if changed:
        stamp = today.isoformat().replace("-", ".")
        nv = d.get("version", "")
        d["version"] = f"{stamp}." + str(int(nv.split(".")[-1]) + 1 if nv.startswith(stamp) else 1)
        d["updated"] = today.isoformat()
    # 내용이 같으면 한 달에 한 번만 확인 날짜를 남긴다(매일 커밋하지 않도록)
    if changed or L.get("checked", "")[:7] != prev_checked[:7]:
        save(d)

    summary = [f"- 건강보험료율 {rates.get('health')} / 장기요양 {rates.get('ltcIncome')} (상태 {status})",
               f"- 급식비 {at(vals.get('meal', []), today.isoformat())}, 가족수당 {at(vals.get('family', []), today.isoformat())}",
               f"- 간이세액표 {len(L['incomeTax'])}종, 공휴일 {', '.join(f'{y}년 {len(v['days'])}일' for y, v in d.get('holidays', {}).items())}"]
    with open(REPORT, "a", encoding="utf-8") as f:
        f.write("\n## 법령 자동 확인\n\n" + "\n".join(report + summary) + "\n")
    if notices:
        with open(NOTICE, "w", encoding="utf-8") as f:
            f.write("# 법령 변경 확인 필요\n\n" + "\n".join(f"- {x}" for x in notices) + "\n")
    print("\n".join(report + summary + ["", "알림:"] + notices))
    last = L.get("checked", "2000-01-01")
    days = (today - dt.date.fromisoformat(last)).days
    return 2 if days > 40 else 0


if __name__ == "__main__":
    raw = sys.argv[sys.argv.index("--save-raw") + 1] if "--save-raw" in sys.argv else None
    sys.exit(main(raw))
