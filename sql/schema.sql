DROP TABLE IF EXISTS point_ledger, orders, stock_hold, drop_event, product, member CASCADE;

CREATE TABLE member (
    member_id     BIGSERIAL PRIMARY KEY,
    login_id      VARCHAR(30)  NOT NULL,
    password_hash VARCHAR(200) NOT NULL,
    name          VARCHAR(50)  NOT NULL,
    role          VARCHAR(10)  NOT NULL DEFAULT 'MEMBER',
    point_balance INTEGER      NOT NULL DEFAULT 0,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT member_login_id_uq UNIQUE (login_id),
    CONSTRAINT member_role_ck CHECK (role IN ('MEMBER', 'ADMIN')),
    CONSTRAINT member_point_balance_ck CHECK (point_balance >= 0)
);

CREATE TABLE product (
    product_id  BIGSERIAL PRIMARY KEY,
    name        VARCHAR(100) NOT NULL,
    category    VARCHAR(30)  NOT NULL,
    price       INTEGER      NOT NULL,
    description TEXT,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT product_price_ck CHECK (price > 0)
);

CREATE TABLE drop_event (
    drop_id       BIGSERIAL PRIMARY KEY,
    product_id    BIGINT      NOT NULL REFERENCES product (product_id),
    open_at       TIMESTAMPTZ NOT NULL,
    close_at      TIMESTAMPTZ NOT NULL,
    total_qty     INTEGER     NOT NULL,
    available_qty INTEGER     NOT NULL,
    held_qty      INTEGER     NOT NULL DEFAULT 0,
    sold_qty      INTEGER     NOT NULL DEFAULT 0,
    hold_minutes  INTEGER     NOT NULL DEFAULT 10,
    CONSTRAINT drop_event_time_ck CHECK (close_at > open_at),
    CONSTRAINT drop_event_total_ck CHECK (total_qty > 0),
    CONSTRAINT drop_event_available_ck CHECK (available_qty >= 0),
    CONSTRAINT drop_event_held_ck CHECK (held_qty >= 0),
    CONSTRAINT drop_event_sold_ck CHECK (sold_qty >= 0),
    CONSTRAINT drop_event_qty_sum_ck CHECK (available_qty + held_qty + sold_qty = total_qty),
    CONSTRAINT drop_event_hold_minutes_ck CHECK (hold_minutes BETWEEN 1 AND 60)
);

CREATE TABLE stock_hold (
    hold_id    BIGSERIAL PRIMARY KEY,
    drop_id    BIGINT      NOT NULL REFERENCES drop_event (drop_id),
    member_id  BIGINT      NOT NULL REFERENCES member (member_id),
    status     VARCHAR(10) NOT NULL,
    held_at    TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    closed_at  TIMESTAMPTZ,
    CONSTRAINT stock_hold_status_ck CHECK (status IN ('HELD', 'PAID', 'EXPIRED')),
    CONSTRAINT stock_hold_expires_ck CHECK (expires_at > held_at),
    CONSTRAINT stock_hold_closed_ck CHECK ((status = 'HELD') = (closed_at IS NULL))
);

CREATE TABLE orders (
    order_id   BIGSERIAL PRIMARY KEY,
    hold_id    BIGINT      NOT NULL REFERENCES stock_hold (hold_id),
    amount     INTEGER     NOT NULL,
    ordered_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT orders_hold_id_uq UNIQUE (hold_id),
    CONSTRAINT orders_amount_ck CHECK (amount > 0)
);

CREATE TABLE point_ledger (
    ledger_id     BIGSERIAL PRIMARY KEY,
    member_id     BIGINT      NOT NULL REFERENCES member (member_id),
    change_amount INTEGER     NOT NULL,
    reason        VARCHAR(10) NOT NULL,
    order_id      BIGINT      REFERENCES orders (order_id),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT point_ledger_order_id_uq UNIQUE (order_id),
    CONSTRAINT point_ledger_reason_ck CHECK (
        (reason = 'CHARGE'  AND change_amount > 0 AND order_id IS NULL) OR
        (reason = 'PAYMENT' AND change_amount < 0 AND order_id IS NOT NULL)
    )
);

CREATE UNIQUE INDEX ux_hold_one_per_member ON stock_hold (drop_id, member_id) WHERE status IN ('HELD', 'PAID');
CREATE INDEX idx_hold_expire ON stock_hold (expires_at) WHERE status = 'HELD';
CREATE INDEX idx_hold_member ON stock_hold (member_id, held_at DESC, hold_id DESC);
CREATE INDEX idx_hold_drop ON stock_hold (drop_id, status);
CREATE INDEX idx_drop_open ON drop_event (open_at DESC, drop_id DESC);
CREATE INDEX idx_order_time ON orders (ordered_at);
