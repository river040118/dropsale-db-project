BEGIN;

TRUNCATE point_ledger, orders, stock_hold, drop_event, product, member RESTART IDENTITY CASCADE;

SELECT setseed(0.20261130);

INSERT INTO member (login_id, password_hash, name, role, created_at) VALUES
('admin', 'scrypt$6b2f1d9a03c4e8577a10b2c3d4e5f601$158dc9724bd04e1d3b6fe23a962bcdea042931e4281b52c762308c78c277a541e1c2c32ddbdedd70dd4cdbc39905d7b52b2bca3debfc07c7c882954af99af298', '관리자', 'ADMIN', now() - interval '1 year'),
('mina',  'scrypt$6b2f1d9a03c4e8577a10b2c3d4e5f601$158dc9724bd04e1d3b6fe23a962bcdea042931e4281b52c762308c78c277a541e1c2c32ddbdedd70dd4cdbc39905d7b52b2bca3debfc07c7c882954af99af298', '미나', 'MEMBER', now() - interval '300 days');

INSERT INTO member (login_id, password_hash, name, role, created_at)
SELECT 'user' || lpad(g::text, 3, '0'),
       'scrypt$6b2f1d9a03c4e8577a10b2c3d4e5f601$158dc9724bd04e1d3b6fe23a962bcdea042931e4281b52c762308c78c277a541e1c2c32ddbdedd70dd4cdbc39905d7b52b2bca3debfc07c7c882954af99af298',
       '회원' || g, 'MEMBER', now() - interval '250 days'
FROM generate_series(1, 200) g;

INSERT INTO product (name, category, price, description, created_at) VALUES
('꿀붕어빵 클래식',          '간식', 3000,  '팥 앙금 기본 꿀붕어빵',       now() - interval '1 year'),
('슈크림 꿀붕어빵 세트',     '간식', 12000, '슈크림 꿀붕어빵 6개',         now() - interval '1 year'),
('녹차 라떼',                '음료', 5500,  '붕어빵과 어울리는 녹차 라떼', now() - interval '1 year'),
('꿀붕어빵 키링',            '굿즈', 9000,  '한정판 아크릴 키링',          now() - interval '1 year'),
('흑임자 꿀붕어빵',          '간식', 4000,  '흑임자 크림 꿀붕어빵',        now() - interval '1 year'),
('겨울 한정 머그컵',         '굿즈', 15000, '붕어빵 일러스트 머그',        now() - interval '1 year'),
('피스타치오 꿀붕어빵 박스', '간식', 12000, '피스타치오 크림 10개입',      now() - interval '1 year'),
('유자 에이드',              '음료', 4500,  '유자청 에이드',               now() - interval '1 year'),
('붕어빵 틀 미니어처',       '굿즈', 25000, '황동 미니어처',               now() - interval '1 year'),
('고구마 꿀붕어빵',          '간식', 3500,  '고구마 무스 꿀붕어빵',        now() - interval '1 year');

INSERT INTO drop_event (product_id, open_at, close_at, total_qty, available_qty, hold_minutes) VALUES
(1,  now() - interval '1 hour', now() + interval '30 days', 1,   1,   10),
(2,  now() - interval '1 hour', now() + interval '30 days', 3,   3,   10),
(5,  now() + interval '1 day',  now() + interval '3 days',  50,  50,  10),
(3,  now() - interval '1 hour', now() + interval '30 days', 50,  50,  10),
(4,  now() - interval '1 hour', now() + interval '30 days', 30,  30,  10),
(6,  now() + interval '2 days', now() + interval '4 days',  40,  40,  10),
(7,  now() - interval '1 hour', now() + interval '30 days', 100, 100, 10),
(9,  now() - interval '1 hour', now() + interval '30 days', 20,  20,  1);

INSERT INTO drop_event (product_id, open_at, close_at, total_qty, available_qty, hold_minutes)
SELECT o.product_id, o.open_at, o.open_at + interval '2 days', 250, 250, 10
FROM (
    SELECT 1 + (g % 10) AS product_id,
           date_trunc('hour', now()) - interval '3 days' - g * interval '17 hours' AS open_at
    FROM generate_series(250, 1, -1) g
) o;

INSERT INTO stock_hold (drop_id, member_id, status, held_at, expires_at, closed_at)
SELECT x.drop_id, x.member_id, x.status, x.held_at,
       x.held_at + make_interval(mins => x.hold_minutes),
       CASE x.status
           WHEN 'PAID'    THEN x.held_at + x.r2 * make_interval(mins => x.hold_minutes)
           WHEN 'EXPIRED' THEN x.held_at + make_interval(mins => x.hold_minutes) + x.r2 * interval '30 minutes'
       END
FROM (
    SELECT y.drop_id, y.member_id, y.hold_minutes, y.held_at, y.r2,
           CASE WHEN y.r < 0.006 THEN 'HELD' WHEN y.r < 0.70 THEN 'PAID' ELSE 'EXPIRED' END AS status
    FROM (
        SELECT d.drop_id, m.member_id, d.hold_minutes,
               d.open_at + random() * interval '47 hours' AS held_at,
               random() AS r,
               random() AS r2
        FROM drop_event d
        CROSS JOIN member m
        WHERE d.drop_id > 8 AND m.login_id LIKE 'user%'
    ) y
) x
ORDER BY x.held_at;

INSERT INTO orders (hold_id, amount, ordered_at)
SELECT h.hold_id, p.price, h.closed_at
FROM stock_hold h
JOIN drop_event d ON d.drop_id = h.drop_id
JOIN product p ON p.product_id = d.product_id
WHERE h.status = 'PAID'
ORDER BY h.closed_at;

INSERT INTO point_ledger (member_id, change_amount, reason, order_id, created_at)
SELECT m.member_id, coalesce(s.spent, 0) + 50000, 'CHARGE', NULL, now() - interval '200 days'
FROM member m
LEFT JOIN (
    SELECT h.member_id, sum(o.amount) AS spent
    FROM orders o JOIN stock_hold h ON h.hold_id = o.hold_id
    GROUP BY h.member_id
) s ON s.member_id = m.member_id
WHERE m.role = 'MEMBER';

INSERT INTO point_ledger (member_id, change_amount, reason, order_id, created_at)
SELECT h.member_id, -o.amount, 'PAYMENT', o.order_id, o.ordered_at
FROM orders o JOIN stock_hold h ON h.hold_id = o.hold_id
ORDER BY o.ordered_at;

UPDATE member m
SET point_balance = l.total
FROM (SELECT member_id, sum(change_amount)::int AS total FROM point_ledger GROUP BY member_id) l
WHERE l.member_id = m.member_id;

UPDATE drop_event d
SET held_qty = c.held,
    sold_qty = c.sold,
    available_qty = d.total_qty - c.held - c.sold
FROM (
    SELECT drop_id,
           count(*) FILTER (WHERE status = 'HELD')::int AS held,
           count(*) FILTER (WHERE status = 'PAID')::int AS sold
    FROM stock_hold
    GROUP BY drop_id
) c
WHERE c.drop_id = d.drop_id;

COMMIT;

ANALYZE member, product, drop_event, stock_hold, orders, point_ledger;
