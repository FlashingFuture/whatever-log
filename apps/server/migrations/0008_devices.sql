-- 동기화하는 기기(docs/server.md "기기"). 전에는 달성 줄(progress)의 device_id를 모아 기기 목록을 만들었는데, 그러면 기기가 무엇인지(종류)·
-- 사용자가 붙인 이름·마지막으로 동기화한 시각(보낼 달성 줄이 없어도)·지운 뒤 다시 나타났는지를 둘 곳이 없다.
-- 기기 ID는 무작위 UUID다. 지운 기기도 줄을 남긴다(deleted_at, 이름은 비운다) — 그 기기가 다시 동기화하면 "다시 나타남"으로 보이려고.
CREATE TABLE devices (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    -- 기기 종류(`windows`, 나중에 `android`·`ios`). 모르는 값도 받는다(새 앱이 먼저 보낼 수 있다) — 모양만 확인한다. 옛 앱의 기기는 NULL.
    kind TEXT CHECK (kind IS NULL OR (length(kind) BETWEEN 1 AND 20 AND kind NOT GLOB '*[^a-z0-9-]*')),
    -- 사용자가 붙인 이름(1~30자). 없으면 화면이 종류로 이름을 만든다.
    name TEXT CHECK (name IS NULL OR length(name) BETWEEN 1 AND 30),
    first_seen_at TEXT NOT NULL,
    -- 이 기기가 마지막으로 동기화한 시각(달성 줄을 보내지 않은 주기도 센다).
    last_seen_at TEXT NOT NULL,
    deleted_at TEXT,
    -- 지운 뒤 다시 동기화한 시각. 다시 지우면 비운다.
    reappeared_at TEXT,
    PRIMARY KEY (user_id, id)
);

CREATE INDEX idx_devices_user_live ON devices(user_id) WHERE deleted_at IS NULL;

-- 지금까지 달성 줄을 보낸 기기를 옮긴다(종류·이름은 모른다).
INSERT INTO devices (user_id, id, first_seen_at, last_seen_at)
SELECT user_id, device_id, MIN(updated_at), MAX(updated_at) FROM progress GROUP BY user_id, device_id;
