# gongmuwon-paydata

공무원 계산기 봉급표 자동 업데이트 데이터

## 하는 일

- 매일 오전 9시 30분(한국 시간)에 인사혁신처 [직종별 공무원 봉급표](https://www.mpm.go.kr/mpm/info/resultPay/bizSalary/) 페이지를 확인합니다.
- 새 연도 봉급표가 올라오면 읽어서 검산한 뒤 `data/pay-data.json`에 자동으로 반영합니다.
  - 호봉이 오를수록 봉급이 늘어나는지, 전년 대비 인상률이 정상 범위인지, 앱이 쓰는 표가 모두 있는지 확인합니다.
- 검산에 걸리거나 사이트 구조가 바뀌어 읽지 못하면 반영하지 않고, 이 저장소에 **이슈**를 열어 알립니다(GitHub 알림 메일).
- 이미 반영된 연도는 매일 다시 읽어 저장된 값과 같은지 확인합니다.

## 앱이 받아 가는 주소

```
https://raw.githubusercontent.com/lollolljh/gongmuwon-paydata/main/data/pay-data.json
https://cdn.jsdelivr.net/gh/lollolljh/gongmuwon-paydata@main/data/pay-data.json   (예비)
```

## 표 이름

| 키 | 내용 |
|---|---|
| g1~g9 | 일반직 1~9급 (별표 3) |
| k4~k9 | 공안직 4~9급 (별표 4) |
| u5~u9 | 우정직 우정5~9급 (별표 8) |
| rs, rg | 연구사, 연구관 (별표 5) |
| ds, dg | 지도사, 지도관 (별표 6) |
| p1~p8 | 경찰 순경~경무관 (별표 10) |
| f1~f8 | 소방 소방사~소방준감 (별표 10) |
| t1 | 유·초·중·고 교원 (별표 11) |

각 배열은 1호봉부터의 월 봉급(원)입니다.

## 직접 실행

- 저장소의 **Actions → 봉급표 자동 확인 → Run workflow** 로 언제든 바로 확인할 수 있습니다.
- 로컬: `python3 tests/test_update.py` (시험), `python3 scripts/update.py` (실제 확인)

봉급표는 「공무원보수규정」 별표로, 법령은 저작권 보호 대상이 아닙니다.
