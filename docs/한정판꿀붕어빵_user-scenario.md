# 사용자 시나리오 — 한정판 드롭 판매 시스템 (임시 확보 + 만료 처리)

| 항목 | 내용 |
|---|---|
| 팀명 | 한정판 꿀붕어빵 (1인 팀) |
| 팀원 | 1인 개발자 |
| 제출일 | 2026-12-20 |
| 문서 버전 | v2 |

## 1. 프로젝트 개요

한정 수량 상품을 정해진 시각에 오픈해서 판매하는 프로그램이다. 명령줄(`app.py`)과 시연용 웹 화면(`web.py`)이 같은 업무 모듈을 호출한다. 회원이 구매 신청을 하면 재고 1개를 10분 동안 임시로 확보하고, 그 안에 포인트로 결제해야 구매가 확정된다. 결제하지 않으면 확보가 만료되고 재고는 다시 판매 가능 상태로 돌아간다.
재고는 회차마다 판매 가능 / 확보 중 / 판매 완료 세 칸으로 나누어 관리하고, 세 값의 합이 항상 총 수량과 같도록 제약조건을 둔다.
오픈 직후 요청이 몰릴 때 생기는 초과 판매, 1인 중복 구매, 결제와 만료 처리의 충돌을 트랜잭션과 잠금으로 막는 것이 핵심이다.

## 2. 사용자

| 사용자 | 설명 | 데이터 접근 범위 |
|---|---|---|
| 회원 (MEMBER) | 포인트를 충전하고 드롭 상품을 확보·결제하는 사용자 | 드롭 목록 조회. 본인 포인트 충전, 본인 확보 생성·결제, 본인 구매 내역 조회 |
| 관리자 (ADMIN) | 상품과 드롭 회차를 운영하는 사용자 | 상품·드롭 회차 등록, 만료 처리 실행, 통계 조회 |

## 3. 시나리오

### SC-01. 회원이 한정판 상품을 확보하고 결제한다

- **사용자**: 회원 garam
- **상황**: "피스타치오 꿀붕어빵 박스" 100개 드롭이 열렸다. garam은 포인트가 없다.
- **목표**: 포인트를 충전하고, 재고를 확보한 뒤 10분 안에 결제한다.

**진행 흐름**

1. garam이 30,000P를 충전한다. 프로그램은 `member.point_balance`를 늘리고 `point_ledger`에 CHARGE 기록을 추가한다. 두 작업은 한 트랜잭션이다. (QRY-03, QRY-04)
2. garam이 드롭 목록을 조회한다. 프로그램은 `drop_event`와 `product`를 조인해 남은 수량과 판매 상태를 보여준다. (QRY-07)
3. garam이 7번 회차에 구매 신청을 한다. 프로그램은 `drop_event`에서 `available_qty > 0`이고 판매 시간 안일 때만 판매 가능 1을 확보 1로 옮기고, `stock_hold`에 HELD 기록을 만든다. (QRY-09, QRY-10)
4. garam이 결제한다. 프로그램은 `stock_hold` 행을 `FOR UPDATE`로 잠그고 본인 확보인지, HELD인지, 만료 전인지 확인한 뒤 포인트 차감, 주문 생성, 원장 기록, 확보 PAID 변경, 확보 → 판매 완료 이동을 한 트랜잭션으로 처리한다. (QRY-13 ~ QRY-17, QRY-04)
5. garam이 구매 내역을 조회한다. (QRY-08)

**실행 예시**

```bash
$ ./app charge 30000 --user garam
비밀번호:
충전 완료: 잔액 30,000P

$ ./app drops --category 간식
번호  상품명                   가격      오픈 시각         판매가능  확보중  판매완료  상태
7     피스타치오 꿀붕어빵 박스  12,000P   2026-12-05 12:00  58        21      21        판매중

$ ./app hold 7 --user garam
비밀번호:
확보 완료: 확보 번호 1532, 12:13:40까지 결제해야 합니다.

$ ./app pay 1532 --user garam
비밀번호:
결제 완료: 주문 번호 811, 12,000P 사용 (잔액 18,000P)
```

**결과**: `point_ledger`에 CHARGE(+30,000), PAYMENT(-12,000) 2행, `orders`에 1행이 추가된다. `stock_hold` 1532번은 PAID이고 잔액은 18,000P이다. 7번 회차는 신청 때 판매 가능 → 확보, 결제 때 확보 → 판매 완료로 1씩 이동하여 합계 100을 유지한다.

### SC-02. 마지막 재고 1개에 여러 명이 동시에 신청한다 (예외: 동시 갱신)

- **사용자**: 회원 20명, 회원 garam
- **상황**: 시드 데이터의 1번 회차는 총 수량이 1개다. 판매가 열리자마자 20명이 동시에 신청한다. 별도로 2번 회차(총 3개)에서는 garam이 신청 명령을 실수로 두 번 동시에 실행한다.
- **기대 동작**: 1번 회차에서는 1명만 성공하고 나머지 19명은 "매진" 오류를 받는다. 2번 회차에서는 garam의 신청 중 하나만 성공하고, 다른 하나는 "이미 확보함" 오류로 거부되며 그 요청이 줄였던 재고도 함께 롤백된다.

**진행 흐름**

1. 20개 세션이 거의 동시에 1번 회차에 대해 QRY-09(조건부 UPDATE)를 실행한다.
2. 먼저 도착한 세션이 `drop_event` 1번 행을 잠그고 판매 가능을 1에서 0으로 바꾼다. 나머지는 잠금을 기다린다.
3. 첫 세션이 확보 기록을 넣고 커밋하면 잠금이 풀린다. 기다리던 세션들은 READ COMMITTED에서 최신 값으로 `available_qty > 0`을 다시 평가하고, 0행이 갱신되어 롤백 후 "매진"을 출력한다. 재고가 0이면 확보 기록 INSERT(QRY-10)까지 가지 않으므로 이 경우에는 매진 오류가 먼저 난다.
4. 2번 회차는 재고가 남아 있으므로 garam의 두 요청이 모두 QRY-09를 통과한다. 늦게 INSERT한 쪽이 QRY-10에서 부분 UNIQUE 인덱스(`ux_hold_one_per_member`) 위반을 만나고, 트랜잭션 전체가 롤백되어 QRY-09에서 줄인 재고도 돌아온다. (TEST-04)
5. 비교 실험으로 "먼저 조회하고 나중에 차감" 방식(QRY-11, QRY-12)을 실행해, 합계 CHECK가 없으면 초과 판매가 생기고 REPEATABLE READ에서는 직렬화 실패로 막히는 것을 확인한다. (TEST-03)

**실행 예시** (`src/`에서 시드 직후 실행)

```bash
$ python tools/concurrent_test.py --drop 1 --clients 20 --mode safe
요청 20건 / 성공 1건 / 실패 19건 {'SoldOutOrClosed': 19}
최종 수량: 판매가능 0, 확보중 1, 판매완료 0 (합계 1, 총 수량 1)
HELD 확보 기록: 1건

$ python tools/concurrent_test.py --drop 2 --clients 2 --mode safe --same-member
요청 2건 / 성공 1건 / 실패 1건 {'AlreadyHolding': 1}
최종 수량: 판매가능 2, 확보중 1, 판매완료 0 (합계 3, 총 수량 3)
HELD 확보 기록: 1건
```

**결과**: 확보 기록은 1건만 추가되고, 실패한 요청은 아무것도 남기지 않는다. `available_qty + held_qty + sold_qty = total_qty`가 유지된다.

### SC-03. 결제 도중 중단되거나 만료 처리와 겹친다 (예외: 트랜잭션 중단, 동시 갱신)

- **사용자**: 회원 garam, mina, 관리자 admin
- **상황**
  - (a) garam이 결제하는 중 포인트 차감 직후 Ctrl+C로 프로그램이 종료된다. 시연에서는 환경변수 `DROPHOLD_PAUSE`로 이 지점에서 잠시 멈추게 한다.
  - (b) mina가 만료 1초 전에 결제를 시작했고, 그 사이 관리자가 만료 처리를 실행한다.
- **기대 동작**
  - (a) 커밋 전에 연결이 끊겼으므로 전체가 롤백된다. 포인트만 빠지고 주문이 없는 상태가 남으면 안 된다.
  - (b) 확보 행을 먼저 잠근 쪽만 반영된다. 결제가 먼저 잠갔으면 만료 처리는 그 행을 건너뛰고, 만료 처리가 먼저 잠갔으면 결제는 "만료된 확보" 오류를 받는다.

**진행 흐름**

1. (a) 결제 트랜잭션이 QRY-13으로 확보 행을 잠그고 QRY-14로 포인트를 차감한 상태에서 프로세스가 종료된다. PostgreSQL은 커밋되지 않은 트랜잭션을 롤백하고 잠금을 푼다.
2. (a) 같은 명령을 다시 실행하면 정상 결제되고, 한 번 더 실행하면 확보가 이미 PAID이므로 "이미 결제됨" 오류가 난다. `orders.hold_id` UNIQUE 때문에 주문이 두 번 생기지 않는다.
3. (b) mina의 결제가 QRY-13으로 확보 행을 잠근다.
4. (b) 관리자의 만료 처리는 QRY-18(advisory lock)로 만료 처리가 동시에 두 번 돌지 않게 하고, QRY-19(`FOR UPDATE SKIP LOCKED`)로 만료 대상을 잠그는데, mina의 행은 잠겨 있어서 건너뛴다.
5. (b) mina의 결제가 커밋되어 PAID가 된다. 만약 만료 처리가 먼저 잠갔다면, 결제는 잠금이 풀린 뒤 상태가 EXPIRED인 것을 보고 롤백한다.

**실행 예시**

```bash
$ DROPHOLD_PAUSE=10 ./app pay 1532 --user garam
비밀번호:
[디버그] 포인트 차감 완료, 10초 대기 중...
^C
$ psql -c "SELECT point_balance FROM member WHERE login_id = 'garam';"
 point_balance
---------------
         30000
$ ./app pay 1532 --user garam
결제 완료: 주문 번호 811, 12,000P 사용 (잔액 18,000P)
$ ./app pay 1532 --user garam
오류: 이미 결제된 확보입니다.

# 터미널 1
$ DROPHOLD_PAUSE=8 ./app pay 1601 --user mina
결제 완료: 주문 번호 830
# 터미널 2 (터미널 1이 대기 중일 때)
$ ./app expire --user admin
만료 처리: 3건
```

**결과**: (a) 중단 직후 어떤 행도 바뀌지 않고, 재실행 후에는 SC-01과 같은 상태가 된다. (b) 1601번은 PAID, 판매 완료 1 증가. 같은 확보가 결제와 만료에 모두 반영되는 일은 없다.

## 4. 시스템 구조

### 4.1 구성 요소

```
[회원 / 관리자]
      │  ./app <명령> <인자> --user <로그인 ID>   (비밀번호는 getpass로 입력)
      ▼
[app.py  명령 해석, 인증, 관리자 권한 검사]
      │
      ├─ auth.py     가입, 로그인          ├─ hold.py     구매 신청
      ├─ point.py    포인트 충전           ├─ payment.py  결제 확정
      ├─ admin.py    상품·회차 등록        ├─ expire.py   만료 처리
      ├─ query.py    목록·내역 조회        └─ report.py   통계
      │
      │  psycopg 3, 매개변수화 질의, 기능마다 BEGIN / COMMIT
      │  오류 발생 시 ROLLBACK 후 메시지 출력
      ▼
[PostgreSQL 16  수업 서버, 전용 스키마]
      member, product, drop_event, stock_hold, orders, point_ledger

[tools/]  concurrent_test.py (동시 요청 실험), check.py (정합성 점검), perf.py (실행 계획 비교)
```

| 구성 요소 | 역할 | 사용 기술 |
|---|---|---|
| app.py | 명령줄 인자 해석, 로그인·권한 검사, 모듈 호출, 오류 메시지 출력 | Python 3.12, argparse, getpass |
| 업무 모듈 | 기능별 트랜잭션과 SQL 실행 | Python 3.12, psycopg 3 |
| web.py | 시연용 웹 UI. CLI와 같은 업무 모듈을 호출 | Python 표준 라이브러리 http.server |
| tools | 동시성 실험, 정합성 점검, 실행 계획 출력 | Python threading, psycopg 3 |
| PostgreSQL | 데이터 저장, 제약조건, 잠금, 트랜잭션 | PostgreSQL 16.14 (수업 서버) |

### 4.2 테이블 구성

| 테이블 | 설명 | 기본키 | 외래키 | 주요 제약조건 (UNIQUE, CHECK, NOT NULL) |
|---|---|---|---|---|
| member | 회원 정보, 역할, 포인트 잔액 | member_id | 없음 | `UNIQUE(login_id)`, `CHECK (role IN ('MEMBER','ADMIN'))`, `CHECK (point_balance >= 0)` |
| product | 판매 상품 | product_id | 없음 | `CHECK (price > 0)` |
| drop_event | 드롭 회차와 세 종류 재고 수량 | drop_id | product_id → product | 수량 0 이상, `CHECK (available_qty + held_qty + sold_qty = total_qty)`, `CHECK (close_at > open_at)` |
| stock_hold | 임시 확보 기록과 상태 | hold_id | drop_id → drop_event, member_id → member | `CHECK (status IN ('HELD','PAID','EXPIRED'))`, `CHECK (expires_at > held_at)`, `CHECK ((status = 'HELD') = (closed_at IS NULL))`, 부분 UNIQUE `(drop_id, member_id) WHERE status IN ('HELD','PAID')` |
| orders | 결제로 확정된 주문 | order_id | hold_id → stock_hold | `UNIQUE(hold_id)`, `CHECK (amount > 0)` |
| point_ledger | 포인트 변동 원장 | ledger_id | member_id → member, order_id → orders | `UNIQUE(order_id)`, CHARGE면 금액 > 0이고 order_id 없음, PAYMENT면 금액 < 0이고 order_id 있음 |

- 정규화 수준: 여섯 테이블의 논리 설계는 3NF. 주문의 회원과 회차는 `orders.hold_id`로 구한다. `orders.amount`는 결제 당시 가격이라 따로 저장한다.
- 반정규화: `drop_event`의 수량 세 칸과 `member.point_balance`는 각각 `stock_hold`, `point_ledger`로 계산할 수 있지만, 동시 요청에서 한 행을 조건부 UPDATE로 잠그고 바꾸기 위해 둔다. 수량은 합계 CHECK와 정합성 점검(QRY-24)으로, 잔액은 원장 합계 대조(`verify_readonly.sql`)로 일치를 확인한다.

### 4.3 트랜잭션·동시성 처리

기본 격리 수준은 READ COMMITTED이고, 비교 실험(TEST-03)에서만 REPEATABLE READ를 쓴다.

| 작업 | 트랜잭션 범위 (포함되는 질의 ID) | 격리 수준 · 잠금 방식 | 사용 이유 |
|---|---|---|---|
| 포인트 충전 | QRY-03, QRY-04 | READ COMMITTED + 행 잠금 | 잔액과 원장 중 하나만 반영되면 둘이 어긋난다 |
| 구매 신청 | QRY-09, QRY-10 | READ COMMITTED + 조건부 UPDATE, 부분 UNIQUE 인덱스 | 잠금을 기다린 세션이 최신 값으로 조건을 다시 평가하므로 초과 판매가 없다. 1인 1개 위반 시 차감한 재고도 함께 롤백된다 |
| 구매 신청 비교 실험 | QRY-11, QRY-12, QRY-10 | READ COMMITTED / REPEATABLE READ, 잠금 없는 조회 | 조회 후 덮어쓰기의 갱신 손실을 재현하고 격리 수준별 결과를 비교한다 |
| 결제 확정 | QRY-13 ~ QRY-17, QRY-04 | READ COMMITTED + `SELECT ... FOR UPDATE OF h`, 조건부 UPDATE(잔액) | 다섯 가지 변경이 함께 반영되거나 함께 취소되어야 한다. 확보 행을 먼저 잠가 만료 처리, 중복 결제와 순서를 정한다 |
| 만료 처리 | QRY-18 ~ QRY-21 | READ COMMITTED + advisory lock + `FOR UPDATE SKIP LOCKED` | 만료 처리가 동시에 두 번 돌지 않게 하고, 결제 중인 확보는 건너뛰어 기다리지 않는다 |

결제와 만료 처리 모두 `stock_hold` 행을 먼저, `drop_event` 행을 나중에 잠가 교착 상태를 피한다.

### 4.4 인덱스

| 인덱스 | 테이블(컬럼) | 사용하는 질의 ID | 이유 |
|---|---|---|---|
| ux_hold_one_per_member | stock_hold(drop_id, member_id) WHERE status IN ('HELD','PAID') | QRY-10 | 1인 1개 제한을 DB가 보장하는 부분 UNIQUE 인덱스 |
| idx_hold_expire | stock_hold(expires_at) WHERE status = 'HELD' | QRY-19, QRY-25 | 부분 인덱스. 이력 대부분은 PAID·EXPIRED이므로 HELD인 행만 담아 만료 대상을 만료 시각 순으로 바로 찾는다. 전후 비교 대상 (TEST-08) |
| idx_hold_member | stock_hold(member_id, held_at DESC, hold_id DESC) | QRY-08, QRY-26 | 복합 인덱스. 회원 조건으로 찾은 행이 이미 최신순으로 정렬되어 있어 정렬 단계 없이 10건만 읽는다. 전후 비교 대상 (TEST-08) |
| idx_hold_drop | stock_hold(drop_id, status) | QRY-22, QRY-24 | 회차별 상태 집계 |
| idx_drop_open | drop_event(open_at DESC, drop_id DESC) | QRY-07, QRY-22 | 오픈 시각 정렬과 기간 조건 |
| idx_order_time | orders(ordered_at) | QRY-23 | 기간별 매출 집계 |

### 4.5 실행 환경과 초기화 절차

- PostgreSQL 16.14, Python 3.12.16, psycopg 3.3.10
- 접속 정보는 환경변수로 받는다: `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`, `PGOPTIONS="-c search_path=<스키마>"` (형식은 `.env.example`)
- 스키마 생성: `psql -c 'CREATE SCHEMA dropsale_lab'` 후 `psql -f sql/schema.sql`
- 초기 데이터 입력: `psql -f sql/seed.sql` (확보 이력 50,000행 포함)
- 프로그램 실행: `pip install -r src/requirements.txt` 후 `cd src && ./app <명령>` 또는 `python web.py`
- 자세한 절차와 시연 상황별 명령은 저장소(https://github.com/river040118/dropsale-db-project)의 `README.md`에 있다.

### 4.6 UML 다이어그램

#### 유스케이스 다이어그램

```mermaid
flowchart LR
    M(("회원"))
    A(("관리자"))

    subgraph S["한정판 드롭 판매 시스템"]
        UC1(["회원 가입·로그인"])
        UC2(["포인트 충전"])
        UC3(["드롭 목록·구매 내역 조회"])
        UC4(["구매 신청<br/>(임시 확보)"])
        UC5(["결제 확정"])
        UC6(["상품·드롭 등록"])
        UC7(["만료 처리"])
        UC8(["판매 통계 조회"])
        UCA(["인증·권한 검사"])
    end

    M --- UC1
    M --- UC2
    M --- UC3
    M --- UC4
    M --- UC5
    A --- UC6
    A --- UC7
    A --- UC8

    UC2 -. "«include»" .-> UCA
    UC4 -. "«include»" .-> UCA
    UC5 -. "«include»" .-> UCA
    UC6 -. "«include»" .-> UCA
    UC7 -. "«include»" .-> UCA
    UC8 -. "«include»" .-> UCA
```

#### 시퀀스 다이어그램 1: 결제 확정과 만료 처리의 경쟁 (SC-03)

```mermaid
sequenceDiagram
    actor M as 회원 mina
    participant P as app.py / payment.py
    participant DB as PostgreSQL
    participant E as expire.py
    actor A as 관리자

    M->>P: ./app pay 1601
    P->>DB: BEGIN
    P->>DB: QRY-13 SELECT ... FOR UPDATE OF h (hold 1601)
    DB-->>P: HELD, 만료 전, 가격 12000
    A->>E: ./app expire
    E->>DB: BEGIN, QRY-18 advisory lock
    E->>DB: QRY-19 FOR UPDATE SKIP LOCKED
    DB-->>E: 1601 제외한 만료 대상
    E->>DB: QRY-20 재고 복구, QRY-21 EXPIRED
    E->>DB: COMMIT
    P->>DB: QRY-14 포인트 조건부 차감
    alt 잔액 부족 (0행)
        P->>DB: ROLLBACK
        P-->>M: 포인트 부족 오류
    else 차감 성공
        P->>DB: QRY-15 주문 생성
        P->>DB: QRY-04 원장 PAYMENT
        P->>DB: QRY-16 확보 PAID
        P->>DB: QRY-17 확보 → 판매 완료
        alt 커밋 전 Ctrl+C
            DB->>DB: 연결 종료로 자동 ROLLBACK
        else 정상
            P->>DB: COMMIT
            P-->>M: 결제 완료, 주문 번호
        end
    end
```

#### 시퀀스 다이어그램 2: 마지막 재고 동시 신청 (SC-02)

```mermaid
sequenceDiagram
    actor U1 as 회원 garam
    actor U2 as 회원 mina
    participant H as hold.py
    participant DB as PostgreSQL

    U1->>H: ./app hold 1
    U2->>H: ./app hold 1
    H->>DB: [세션 1] BEGIN, QRY-09 조건부 UPDATE
    Note over DB: drop_event 1 행 잠금<br/>available 1 → 0
    H->>DB: [세션 2] BEGIN, QRY-09 조건부 UPDATE
    Note over DB: 세션 2는 행 잠금 대기
    H->>DB: [세션 1] QRY-10 확보 기록 생성
    H->>DB: [세션 1] COMMIT
    H-->>U1: 확보 완료
    Note over DB: 잠금 해제 후 세션 2가<br/>최신 값으로 조건 재평가<br/>available_qty > 0 거짓
    DB-->>H: [세션 2] 0행 갱신
    H->>DB: [세션 2] ROLLBACK
    H-->>U2: 매진 오류
```

## 5. 역할 분담

| 팀원 | 담당 |
|---|---|
| 1인 개발자 | 전체 (1인 팀): 설계(REQ-01 ~ REQ-09, ERD), 구현(FEAT-01 ~ FEAT-09), 검증(TEST-01 ~ TEST-08), 발표 |

## 6. 기타 메모

- 결제는 실제 결제 대신 모의 포인트로 처리한다.
- `DROPHOLD_PAUSE` 환경변수는 중단·경쟁 상황 재현용이며, 값이 없으면 대기하지 않는다.

## 7. 변경 이력

| 버전 | 날짜 | 내용 |
|---|---|---|
| v1 | 2026-11-30 | 최초 제출 |
| v2 | 2026-12-20 | 웹 UI 추가 반영, `closed_at` 제약과 인덱스 정렬 키(동점 처리) 보완, 실행 절차를 저장소 구조(`sql/`, `src/`)에 맞춤 |
