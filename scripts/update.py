#!/usr/bin/env python3
"""공무원 봉급표 자동 업데이트 로봇.

인사혁신처 '직종별 공무원 봉급표' 페이지(연도별 주소)를 읽어 data/pay-data.json 을 갱신한다.
- 새 연도 봉급표가 올라오면: 읽기 → 검산 → 통과하면 저장(공식값), 그 해의 추정치는 지움
- 이미 저장된 연도는: 다시 읽어서 같은지 확인(사이트 구조가 바뀌어 못 읽으면 경고)
- 검산에 실패하면 저장하지 않고 report.md 를 남기고 종료 코드 2 (워크플로가 이슈로 알림)

표준 라이브러리만 사용한다.
"""
import datetime as dt
import html.parser
import json
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "pay-data.json")
REPORT = os.path.join(ROOT, "report.md")
URL = "https://www.mpm.go.kr/mpm/info/resultPay/bizSalary/{y}/"
FLOOR_Y = 2023  # 과거 급여 조회(2024년부터)와 그해 연금 기준소득월액(전년도 보수)에 필요한 가장 이른 해
KST = dt.timezone(dt.timedelta(hours=9))

# 앱이 쓰는 표와 최소 호봉 수
REQUIRED = {**{f"g{i}": 20 for i in range(1, 10)}, **{f"k{i}": 25 for i in range(4, 10)},
            **{f"u{i}": 25 for i in range(5, 10)}, "rs": 30, "rg": 30, "ds": 30, "dg": 30,
            **{f"p{i}": 25 for i in range(1, 9)}, **{f"f{i}": 25 for i in range(1, 9)}, "t1": 40}

# 경찰·소방 계급 → 번호 (1 순경/소방사 … 8 경무관/소방준감)
# '치안정감 소방정감' 열이 총경·소방정으로 잡히지 않도록 '소방정' 뒤에 '감'이 오면 제외
POLICE = [("경무관", 8), ("총경", 7), ("경정", 6), ("경감", 5), ("경위", 4), ("경사", 3), ("경장", 2), ("순경", 1)]
FIRE = [("소방준감", 8), ("소방정(?!감)", 7), ("소방령", 6), ("소방경", 5), ("소방위", 4), ("소방장", 3), ("소방교", 2), ("소방사", 1)]


class Tables(html.parser.HTMLParser):
    """페이지의 모든 <table>을 [행][칸] 텍스트로, 표 앞에 나온 '[별표 N]' 표시와 함께 모은다."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.label, self.recent = [], None, ""
        self.depth, self.rows, self.row, self.cell = 0, None, None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.depth += 1
            if self.depth == 1:
                self.rows = []
                self.caption = self.recent[-300:]
        elif self.depth == 1 and tag == "tr":
            self.row = []
        elif self.depth == 1 and tag in ("td", "th"):
            self.cell = []
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_endtag(self, tag):
        if tag == "table" and self.depth:
            self.depth -= 1
            if self.depth == 0:
                m = re.findall(r"별표\s*(\d+(?:\s*의\s*\d+)?)", self.caption)
                lab = re.sub(r"\s", "", m[-1]) if m else None
                if lab:
                    self.label = lab
                self.tables.append({"label": self.label, "caption": self.caption, "rows": self.rows})
                self.rows = None
        elif self.depth == 1 and tag in ("td", "th") and self.cell is not None:
            self.row.append(re.sub(r"\s+", " ", "".join(self.cell)).strip())
            self.cell = None
        elif self.depth == 1 and tag == "tr" and self.row is not None:
            if self.row:
                self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)
        elif self.depth == 0:
            self.recent = (self.recent + " " + data)[-2000:]


def num(s):
    s = s.replace(",", "").replace(" ", "")
    return int(s) if re.fullmatch(r"\d{6,8}", s) else None


def step_no(s):
    m = re.fullmatch(r"(\d{1,2})\s*(?:호\s*봉)?", s.strip())
    return int(m.group(1)) if m else None


def column_key(label, head):
    h = re.sub(r"\s", "", head)
    if label == "3":
        m = re.match(r"(\d)급", h)
        return [f"g{m.group(1)}"] if m else []
    if label == "4":
        m = re.match(r"(\d)급", h)
        return [f"k{m.group(1)}"] if m else []
    if label == "8":
        m = re.match(r"우정(\d)급", h)
        return [f"u{m.group(1)}"] if m else []
    if label == "5":
        return ["rg"] if "연구관" in h else ["rs"] if "연구사" in h else []
    if label == "6":
        return ["dg"] if "지도관" in h else ["ds"] if "지도사" in h else []
    if label == "10":
        keys = []
        for name, n in POLICE:
            if re.search(name, h):
                keys.append(f"p{n}")
                break
        for name, n in FIRE:
            if re.search(name, h):
                keys.append(f"f{n}")
                break
        return keys
    return []


def classify(rows, seen):
    """표 머리글로 어떤 봉급표인지 판단(표 위 제목의 '별표 N 관련' 문구는 믿지 않음)."""
    if not rows:
        return None
    head = [re.sub(r"\s", "", c) for c in rows[0]]
    if any(re.match(r"\d급·?\d등급", c) for c in head):
        return "3"  # 일반직 (예: 4급·6등급)
    if any(c.startswith("우정") and c.endswith("급") for c in head):
        return "8"
    if "연구관" in head or "연구사" in head:
        return "5"
    if "지도관" in head or "지도사" in head:
        return "6"
    if any("순경" in c for c in head):
        return "10"
    if head[:4] == ["호봉", "봉급", "호봉", "봉급"] and "11" not in seen:
        return "11"  # 첫 번째 '호봉·봉급' 쌍 표만 유·초·중·고 교원 (다음 것은 국립대 교원)
    if sum(bool(re.fullmatch(r"\d급", c)) for c in head) >= 6:
        return "4"  # 공안직 (1급~9급, 등급 표시 없음)
    return None


def parse(html_text):
    p = Tables()
    p.feed(html_text)
    out, teach, seen = {}, {}, set()
    for t in p.tables:
        rows = t["rows"]
        lab = classify(rows, seen)
        t["label"] = lab
        if lab:
            seen.add(lab)
        if not rows or lab not in ("3", "4", "5", "6", "8", "10", "11"):
            continue
        if lab == "11":  # 교원: [호봉, 봉급, 호봉, 봉급] 쌍
            for r in rows:
                for i in range(0, len(r) - 1, 2):
                    s, v = step_no(r[i]), num(r[i + 1])
                    if s and v:
                        teach[s] = v
            continue
        head = None
        for r in rows:
            if head is None and any(column_key(lab, c) for c in r[1:]):
                head = [column_key(lab, c) for c in r]
                continue
            if head is None:
                continue
            s = step_no(r[0]) if r else None
            if not s:
                continue
            # 표에 따라 맨 앞 칸이 비어 있지 않으면 머리글과 칸 수를 맞춰 오른쪽 정렬
            vals = r[1:]
            heads = head[1:][-len(vals):] if len(vals) <= len(head) - 1 else head[1:]
            for keys, cell in zip(heads, vals):
                v = num(cell)
                if v:
                    for k in keys:
                        out.setdefault(k, {})[s] = v
    if teach:
        out["t1"] = teach
    tables = {}
    for k, d in out.items():
        n = max(d)
        if all(i in d for i in range(1, n + 1)):
            tables[k] = [d[i] for i in range(1, n + 1)]
    return tables, p


def fetch(y):
    req = urllib.request.Request(URL.format(y=y), headers={
        "User-Agent": "Mozilla/5.0 (compatible; gongmuwon-paydata/1.0; +https://github.com/lollolljh/gongmuwon-paydata)",
        "Accept-Language": "ko-KR,ko;q=0.9"})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                if r.status != 200:
                    return None
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = e
        except Exception as e:  # 일시 오류는 다시 시도
            err = e
        time.sleep(10 * (i + 1))
    raise NetError(f"{URL.format(y=y)} 접속 실패: {err}")


class NetError(RuntimeError):
    """인사처 사이트 접속 실패(일시적일 수 있음)"""


def check(tables, prev):
    """문제 목록을 돌려준다(빈 목록이면 통과)."""
    bad = []
    for k, need in REQUIRED.items():
        a = tables.get(k)
        if not a:
            bad.append(f"{k} 표가 없음")
            continue
        if len(a) < need:
            bad.append(f"{k} 호봉 수가 {len(a)}개뿐(최소 {need})")
        if any(b <= x for x, b in zip(a, a[1:])):
            bad.append(f"{k} 호봉이 올라가는데 봉급이 같거나 줄어드는 곳이 있음")
    if prev:
        ratios = [b / a for k, arr in tables.items() if k in prev for a, b in zip(prev[k], arr)]
        if ratios:
            med = statistics.median(ratios)
            if not 1.0 <= med <= 1.12:
                bad.append(f"전년 대비 인상률 중앙값이 {(med - 1) * 100:.2f}%로 이상함")
            if min(ratios) < 0.98 or max(ratios) > 1.25:
                bad.append(f"전년 대비 변화 폭이 비정상({(min(ratios) - 1) * 100:.1f}% ~ {(max(ratios) - 1) * 100:.1f}%)")
    return bad


def save(d):
    # 표 하나를 한 줄로: 변경 내역을 보기 쉽게
    txt = json.dumps(d, ensure_ascii=False, indent=1)
    txt = re.sub(r"\[\n\s+((?:\d+,\n\s+)*\d+)\n\s+\]", lambda m: "[" + re.sub(r",\n\s+", ",", m.group(1)) + "]", txt)
    with open(DATA, "w", encoding="utf-8") as f:
        f.write(txt + "\n")


def main():
    with open(DATA, encoding="utf-8") as f:
        d = json.load(f)
    now = dt.datetime.now(KST)
    today = now.date().isoformat()
    official = sorted(int(y) for y, v in d["years"].items() if v.get("status") == "official")
    last = official[-1]
    report, changed, failed = [], False, False

    # 1) 저장된 최신 연도 다시 읽기: 파서가 아직 맞게 읽는지 확인
    html_text = fetch(last)
    if html_text is None:
        report.append(f"- {last}년 페이지를 찾지 못했어요(주소가 바뀌었을 수 있음).")
        failed = True
    else:
        got, _ = parse(html_text)
        stored = d["years"][str(last)]["tables"]
        diff = [k for k in stored if got.get(k) != stored[k]]
        if diff:
            report.append(f"- {last}년 봉급표를 다시 읽었더니 저장된 값과 다른 표가 있어요: {', '.join(diff[:12])}"
                          " (사이트 구조가 바뀌었거나 정정 고시가 있었을 수 있음)")
            for k in diff[:6]:  # 무엇이 달랐는지(원인 찾기용)
                g, s = got.get(k), stored[k]
                if not g:
                    report.append(f"  - {k}: 읽지 못함")
                else:
                    i = next((j for j, (x, y) in enumerate(zip(g, s)) if x != y), min(len(g), len(s)))
                    report.append(f"  - {k}: 읽은 {len(g)}개/저장 {len(s)}개, {i + 1}호봉부터 다름 (읽은 값 {g[i:i + 3]}, 저장 값 {s[i:i + 3]})")
            if os.environ.get("PAYDATA_DEBUG"):
                for t in _.tables:
                    print("[표]", t["label"], "| 행", len(t["rows"]), "| 첫 행", t["rows"][:2])
            failed = True
        else:
            d["years"][str(last)]["checked"] = today
            report.append(f"- {last}년 봉급표: 다시 읽어 보니 저장된 값과 모두 같아요.")

    # 2) 다음 연도 봉급표가 올라왔는지 확인
    y = last + 1
    if not failed or html_text is not None:
        nxt = fetch(y)
        if nxt is None:
            report.append(f"- {y}년 봉급표는 아직 올라오지 않았어요.")
        else:
            got, p = parse(nxt)
            page_year_ok = f"{y}년" in " ".join(t["caption"] for t in p.tables) or f"{y}년도" in nxt
            same_as_prev = all(got.get(k) == d["years"][str(last)]["tables"].get(k) for k in REQUIRED)
            if not got or not page_year_ok or same_as_prev:
                report.append(f"- {y}년 주소는 열리지만 아직 {y}년 봉급표가 아니에요.")
            else:
                bad = check(got, d["years"][str(last)]["tables"])
                if bad:
                    report.append(f"- {y}년 봉급표를 찾았지만 검산에서 걸려 저장하지 않았어요:")
                    report += [f"  - {b}" for b in bad]
                    failed = True
                else:
                    keep = {k: v for k, v in got.items() if k in REQUIRED}
                    d["years"][str(y)] = {"status": "official", "effective": f"{y}-01-01",
                                          "source": URL.format(y=y), "checked": today, "tables": keep}
                    # 추정 인상률은 '공무원보수인상률'(연금 기준소득월액 계산에 씀)로 옮겨 두고, 다른 발표값은 그대로 둔다
                    est = d.get("estimates", {}).get(str(y), {})
                    if est.get("raise") is not None:
                        d["years"][str(y)]["raise"] = est.pop("raise")
                    est.pop("note", None)
                    if not [k for k in est if not k.endswith("Note")]:
                        d.get("estimates", {}).pop(str(y), None)
                    rs = [b / a for k in keep for a, b in zip(d["years"][str(last)]["tables"][k], keep[k])]
                    report.append(f"- {y}년 봉급표를 새로 반영했어요. 전년 대비 인상률 중앙값 "
                                  f"{(statistics.median(rs) - 1) * 100:.2f}% (9급 1호봉 {keep['g9'][0]:,}원)")
                    changed = True

    # 3) 지난 봉급표 채우기: 과거 급여 조회와 연금 기준소득월액(전년도 보수로 계산)에 쓴다. 한 번 실행에 한 해씩 FLOOR_Y 까지
    p_y = official[0] - 1
    if p_y >= FLOOR_Y and str(p_y) not in d["years"] and not failed:
        prev_html = fetch(p_y)
        if prev_html is not None:
            got, p = parse(prev_html)
            page_ok = f"{p_y}년" in " ".join(t["caption"] for t in p.tables) or f"{p_y}년도" in prev_html
            keep = {k: v for k, v in got.items() if k in REQUIRED}
            bad = (check(keep, None) or check(d["years"][str(official[0])]["tables"], keep)) if keep and page_ok else ["표를 찾지 못함"]
            if bad:
                report.append(f"- {p_y}년(전년도) 봉급표는 채우지 못했어요: {'; '.join(bad[:3])}")
            else:
                d["years"][str(p_y)] = {"status": "official", "effective": f"{p_y}-01-01",
                                        "source": URL.format(y=p_y), "checked": today, "tables": keep}
                # 다음 해의 공무원보수인상률이 비어 있으면 두 해 봉급표 인상률의 중앙값으로 채움(연금 기준소득월액 계산용)
                nx = d["years"][str(p_y + 1)]
                rs = [b / a for k in keep if k in nx["tables"] for a, b in zip(keep[k], nx["tables"][k])]
                if nx.get("raise") is None and rs:
                    nx["raise"] = round(statistics.median(rs) - 1, 3)
                report.append(f"- {p_y}년 봉급표를 채웠어요 (9급 1호봉 {keep['g9'][0]:,}원"
                              + (f", {p_y + 1}년 인상률 {nx['raise'] * 100:.1f}%" if nx.get("raise") is not None else "") + ")")
                changed = True

    # 매달 1일엔 확인 날짜를 남겨 저장소에 변화를 만든다(공개 저장소의 예약 실행은 60일간 변화가 없으면 꺼짐)
    monthly = not failed and d["years"][str(last)].get("checked", "")[:7] != today[:7]
    if changed:
        n = d.get("version", "")
        d["version"] = f"{today.replace('-', '.')}." + str(int(n.split(".")[-1]) + 1 if n.startswith(today.replace('-', '.')) else 1)
        d["updated"] = today
    if changed or monthly:
        save(d)
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write(f"# 봉급표 자동 확인 ({now:%Y-%m-%d %H:%M} KST)\n\n" + "\n".join(report) + "\n")
    print("\n".join(report))
    return 2 if failed else 0


def run():
    try:
        return main()
    except NetError as e:
        # 하루 접속 실패는 조용히 넘기고, 마지막 확인이 40일 넘게 지났을 때만 알림
        with open(DATA, encoding="utf-8") as f:
            d = json.load(f)
        last = max(v.get("checked", "2000-01-01") for v in d["years"].values())
        days = (dt.datetime.now(KST).date() - dt.date.fromisoformat(last)).days
        msg = f"- 인사혁신처 사이트에 접속하지 못했어요({e}). 마지막 확인: {last} ({days}일 전)"
        with open(REPORT, "w", encoding="utf-8") as f:
            f.write(f"# 봉급표 자동 확인\n\n{msg}\n")
        print(msg)
        return 2 if days > 40 else 0


if __name__ == "__main__":
    sys.exit(run())
