CREATE TABLE IF NOT EXISTS sites (
    id          SERIAL PRIMARY KEY,
    label       TEXT UNIQUE NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'tent' CHECK (kind IN ('tent', 'rv')),
    x_pct       NUMERIC(5,2) NOT NULL,   -- position on map.jpg, % of width
    y_pct       NUMERIC(5,2) NOT NULL,   -- position on map.jpg, % of height
    max_people  INT NOT NULL DEFAULT 6,
    active      BOOLEAN NOT NULL DEFAULT TRUE,
    sort        INT NOT NULL DEFAULT 0
);

-- Nights the owner has opened for everyone (a "night" is the date you sleep over).
CREATE TABLE IF NOT EXISTS open_nights (night DATE PRIMARY KEY);

CREATE TABLE IF NOT EXISTS reservations (
    id            UUID PRIMARY KEY,
    site_id       INT NOT NULL REFERENCES sites(id),
    name          TEXT NOT NULL,
    email         TEXT NOT NULL,
    party_size    INT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending', 'confirmed', 'cancelled')),
    code_hash     TEXT,
    code_expires  TIMESTAMPTZ,
    attempts      INT NOT NULL DEFAULT 0,
    cancel_hash   TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    confirmed_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS reservations_email_idx ON reservations (email);
CREATE INDEX IF NOT EXISTS reservations_cancel_idx ON reservations (cancel_hash);

-- UNIQUE (site_id, night) is what makes double-booking impossible, even on simultaneous clicks.
CREATE TABLE IF NOT EXISTS reservation_nights (
    reservation_id UUID NOT NULL REFERENCES reservations(id) ON DELETE CASCADE,
    site_id        INT  NOT NULL REFERENCES sites(id),
    night          DATE NOT NULL,
    PRIMARY KEY (reservation_id, night),
    UNIQUE (site_id, night)
);

CREATE TABLE IF NOT EXISTS admin_codes (
    email      TEXT PRIMARY KEY,
    code_hash  TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    attempts   INT NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS rate_events (
    key TEXT NOT NULL,
    at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS rate_events_key_at ON rate_events (key, at);
