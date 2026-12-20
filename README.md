# 한정판 꿀붕어빵 드롭 판매 시스템

한정 수량을 먼저 확보한 회원이 제한 시간 안에 포인트로 결제한다.
관리자는 판매 회차를 등록하고 만료 재고를 회수하며 판매율과 월별 매출을 조회한다.

- **GitHub 저장소:** https://github.com/river040118/dropsale-db-project
- **시연 동영상:** https://youtu.be/H9UD6mzz0Lo
- **실행 환경:** PostgreSQL 16.14, Python 3.12.16, psycopg 3.3.10

### 저장소 구성

```
README.md
docs/      한정판꿀붕어빵_user-scenario.md, _erd.pdf, _spec.xlsx, _report.tex, _report.pdf
sql/       schema.sql (테이블·제약조건·인덱스), seed.sql (가상 데이터)
src/       응용 프로그램 (app.py CLI, web.py 웹 UI, tools/ 검증 도구), requirements.txt
slides/    발표자료 PDF
evidence/  실험 로그(test.txt)와 시연 화면 캡처
.env.example, .gitignore
```

### 시연 상황별 실행 방법

| 시연 상황 | 테스트 | 실행 위치 (아래 3장) |
|---|---|---|
| 정상 실행과 결과 검증 | TEST-01 | TEST-04 → TEST-02 → TEST-01 |
| 동시 트랜잭션 | TEST-02, TEST-04, TEST-06 | 같은 절, TEST-06 절 |
| 잘못된 입력 | TEST-07 | TEST-07 절 |
| 실행 중 중단과 롤백 | TEST-05 | TEST-05 절 |
| 인덱스 전후 실행 계획 | TEST-08 | TEST-08 절 |

## 1. 준비

PostgreSQL 16.14, Python 3.12.16, psycopg 3.3.10에서 검증했다. 아래는 macOS/Linux 기준이며 psql과 DB의 스키마 생성 권한이 필요하다.

```bash
git clone https://github.com/river040118/dropsale-db-project.git
cd dropsale-db-project
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r src/requirements.txt
cp -n .env.example .env
chmod 600 .env
```

.env에 개인 접속 설정을 입력한다. 셸 특수문자가 있는 값은 작은따옴표로 감싼다. 실제 비밀번호는 저장소에 올리지 않는다. 새 터미널마다 가상환경을 활성화하고 다음 설정을 불러온다.

```bash
set -a
source .env
set +a
```

**자동 검증**은 임의 이름의 새 스키마를 만들고 종료 시 해당 스키마만 삭제한다. 기존 시연 데이터는 사용하지 않는다. TEST-03은 이 안에서만 합계 제약을 제거한다. 결과 원문은 [실험 로그](evidence/test.txt)에 있다.

```bash
python src/tools/test_race.py
python -u src/tools/integration.py
```

**수동 시연**은 새 전용 스키마에서만 시작한다. 아래 초기화 묶음은 같은 이름이 이미 있으면 멈춘다. schema.sql은 기존 테이블을 삭제하고 seed.sql은 데이터를 초기화하므로 기존 업무 스키마에서 실행하지 않는다.

```bash
export PGOPTIONS="-c search_path=dropsale_lab"
export DROPHOLD_LAB=1
psql -X -v ON_ERROR_STOP=1 -c 'CREATE SCHEMA dropsale_lab' &&
psql -X -v ON_ERROR_STOP=1 -f sql/schema.sql &&
psql -X -v ON_ERROR_STOP=1 -f sql/seed.sql &&
cd src &&
python web.py
```

새 터미널에서도 실험 시 위 두 export를 실행한다. 일반 사용에서는 DROPHOLD_LAB=0으로 두면 동시 신청 실험과 초기화가 거절된다. 결제 유효성은 DB 트랜잭션 시작 시각으로 판단한다. 교착 상태(40P01)가 감지되면 PostgreSQL이 한쪽 트랜잭션을 전체 롤백하고, 앱은 "다시 시도하세요" 안내를 돌려준다. 자동 재시도는 하지 않는다.

### 시드 데이터

| 구분 | 내용 |
|---|---|
| 계정 (비밀번호 모두 `1234`) | `admin`(ADMIN), `mina`(50,000P), `user001` ~ `user200` |
| 현재 회차 1 | 꿀붕어빵 클래식, 총 1개 (TEST-02, TEST-03) |
| 현재 회차 2 | 슈크림 꿀붕어빵 세트 12,000P, 총 3개 (TEST-01, TEST-04) |
| 현재 회차 3, 6 | 오픈 예정 |
| 현재 회차 4, 5, 7, 8 | 판매 중. 7번은 피스타치오 꿀붕어빵 박스 100개, 8번은 확보 유지 1분 |
| 과거 회차 9 ~ 258 | 지난 6개월, 회원 200명 × 250회차 = 확보 이력 50,000행 (PAID 약 70%, EXPIRED 약 30%, 미처리 HELD 313행) |

`garam`은 시드에 넣지 않았습니다. TEST-01에서 `signup`으로 가입합니다.

## 2. 명령

이 장과 3장의 명령은 모두 `src/` 폴더에서 실행한다 (`cd src`).

| 명령 | 설명 |
|---|---|
| `./app signup <ID> [--name 이름]` | 회원 가입 |
| `./app charge <금액> --user <ID>` | 포인트 충전 |
| `./app drops [--category 간식] [--min-price N] [--max-price N] [--page N]` | 드롭 목록 (로그인 불필요) |
| `./app history --user <ID> [--page N]` | 내 확보·주문 내역 |
| `./app hold <회차 번호> --user <ID>` | 구매 신청 (임시 확보) |
| `./app pay <확보 번호> --user <ID>` | 결제 확정 |
| `./app add-product --name .. --category .. --price .. [--description ..] --user admin` | 상품 등록 |
| `./app add-drop --product N --open "2026-12-20 12:00" --close "2026-12-21 12:00" --qty N [--hold-minutes 10] --user admin` | 회차 등록 |
| `./app expire --user admin` | 만료 처리 |
| `./app report drops\|sales [--from 2026-12-01] [--to 2026-12-31] --user admin` | 통계 (`--to` 날짜 포함) |

비밀번호는 `getpass`로 입력받습니다. 백그라운드 실행처럼 입력이 어려운 경우에는 환경변수 `DROPHOLD_PASSWORD`를 설정하면 그 값을 비밀번호로 씁니다.

### 시연용 웹 UI

```bash
python web.py            # http://127.0.0.1:8000
```

웹 서버를 띄운 터미널은 그대로 두고, CLI 명령은 새 터미널에서 실행한다. 새 터미널에서도 가상환경 활성화와 환경변수 설정을 마친 뒤 `src/`로 이동한다.

CLI와 같은 모듈(`hold`, `payment`, `expire` …)을 호출하므로 트랜잭션·제약조건이 똑같이 적용됩니다. 로그인은 브라우저 탭마다 따로 유지되므로, 탭 두 개에 다른 회원으로 로그인해 경쟁 상황을 보여 줄 수 있습니다. `admin`으로 로그인하면 동시 신청 실험(`concurrent_test.py`와 같은 동작), 만료 처리, 통계, 상품·회차 등록 화면이 나타납니다. `DROPHOLD_PAUSE`가 필요한 TEST-05, 06은 CLI로 진행합니다.

## 3. 테스트 절차

시드 직후 먼저 TEST-08을 실행한다. 이후 아래 순서로 진행한다. 확보 명령이 출력한 번호를 입력하고, 각 단계 후 `python tools/check.py`로 불일치 여부를 확인한다. TEST-06의 두 터미널은 같은 스키마를 사용해야 한다.

### TEST-04 → TEST-02 → TEST-01 (회차 1, 2 사용)

```bash
python tools/concurrent_test.py --drop 2 --clients 2 --mode safe --same-member
python tools/concurrent_test.py --drop 1 --clients 20 --mode safe

python tools/concurrent_test.py --drop 2 --reset-only
./app signup garam --name demo
./app charge 50000 --user garam
./app hold 2 --user garam
read -r HOLD_ID
./app pay "$HOLD_ID" --user garam
./app history --user garam
psql -c "SELECT point_balance FROM member WHERE login_id='garam';"
psql -c "SELECT * FROM point_ledger WHERE member_id=(SELECT member_id FROM member WHERE login_id='garam');"
psql -c "SELECT * FROM drop_event WHERE drop_id=2;"
```

### TEST-03 (격리 수준 비교)

`python -u tools/integration.py` 결과의 TEST-03 세 줄을 비교한다. 순서대로 합계 CHECK 없는 READ COMMITTED, CHECK 있는 READ COMMITTED, CHECK 있는 REPEATABLE READ다. 재고 튜플은 판매 가능, 확보 중, 판매 완료, 실제 HELD 행 수다. 동시 요청의 실행 순서에 따라 오류 건수가 달라질 수 있다.

### TEST-05 (결제 중 Ctrl+C)

```bash
./app hold 7 --user garam
read -r HOLD_ID
DROPHOLD_PAUSE=10 ./app pay "$HOLD_ID" --user garam
psql -c "SELECT point_balance FROM member WHERE login_id='garam';"
./app pay "$HOLD_ID" --user garam
./app pay "$HOLD_ID" --user garam
```

`DROPHOLD_PAUSE=10 ./app pay` 명령을 실행한 뒤 `[디버그] 포인트 차감 완료, 10초 대기 중...`이 표시되면 10초 안에 Ctrl+C를 누른다. 이어지는 `psql` 조회에서 잔액이 차감 전과 같으면 롤백된 것이다. 그다음 `./app pay`를 두 번 실행하면 첫 번째는 결제되고 두 번째는 "이미 결제됨" 오류가 난다.

### TEST-06 (결제와 만료 처리 경쟁)

먼저 `./app expire --user admin`으로 과거 만료분을 정리한다. (b)의 다른 터미널에서는 같은 확보 번호를 HOLD_ID에 설정한다.

확보 유지 시간은 최소 1분입니다. 시연 시간을 줄이려면 아래처럼 만료 시각을 직접 앞당깁니다.

(a) 결제가 먼저 잠근 경우

```bash
./app hold 8 --user mina
read -r HOLD_ID
psql -X -v id="$HOLD_ID" <<'SQL'
UPDATE stock_hold SET expires_at = now() + interval '5 seconds' WHERE hold_id = :'id'::bigint;
SQL
DROPHOLD_PAUSE=8 ./app pay "$HOLD_ID" --user mina
./app expire --user admin
```

마지막 `./app expire` 명령만 터미널 B에서, 결제 명령을 실행하고 6초쯤 뒤에 실행한다. 나머지는 터미널 A에서 실행한다.

(b) 만료 처리가 먼저 잠근 경우

```bash
./app hold 4 --user mina
read -r HOLD_ID
psql -X -v id="$HOLD_ID" <<'SQL'
UPDATE stock_hold SET held_at = now() - interval '11 minutes', expires_at = now() - interval '1 minute' WHERE hold_id = :'id'::bigint;
SQL
DROPHOLD_PAUSE=5 ./app expire --user admin
./app pay "$HOLD_ID" --user mina
```

마지막 `./app pay` 명령만 터미널 B에서, 만료 처리가 대기하는 동안 실행한다. 나머지는 터미널 A에서 실행한다.

만료 처리를 두 터미널에서 동시에 실행하면 두 번째 실행은 "다른 만료 처리가 실행 중입니다" 오류를 냅니다 (advisory lock).

### TEST-07 (제약조건 위반)

```bash
./app signup poor
./app charge 1000 --user poor
./app hold 7 --user poor
read -r HOLD_ID
./app pay "$HOLD_ID" --user poor
./app add-drop --product 1 --open "2026-12-20 12:00" --close "2026-12-21 12:00" --qty 0 --user admin
./app add-drop --product 1 --open "2026-12-20 12:00" --close "2026-12-19 12:00" --qty 10 --user admin
./app add-drop --product 999 --open "2026-12-20 12:00" --close "2026-12-21 12:00" --qty 10 --user admin
```

### TEST-08 (인덱스 전후 실행 계획)

```bash
python tools/perf.py
python tools/check.py
```

`perf.py`는 트랜잭션 안에서 `idx_hold_expire`와 `idx_hold_member`를 지우고 실행 계획을 출력한 뒤 ROLLBACK합니다. 그다음 인덱스가 있는 상태의 실행 계획을 이어서 출력합니다. 인덱스를 직접 지우고 다시 만들 필요가 없습니다. 만료 대상을 보려면 `expire`를 실행하기 전, 즉 시드 직후에 실행해야 합니다.

