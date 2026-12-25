-- Wake on LAN: registered computers. MAC and address live only here, never in the repository.
CREATE TABLE IF NOT EXISTS wake_computer (
    id SERIAL PRIMARY KEY,
    name VARCHAR(60) NOT NULL UNIQUE,
    mac_address VARCHAR(17) NOT NULL,
    -- IPv4 address or domain, may be a broadcast address
    host VARCHAR(253) NOT NULL,
    wake_port INTEGER NOT NULL DEFAULT 9,
    -- TCP port that proves the computer is on; NULL: power state cannot be checked
    check_port INTEGER,
    last_woken_at TIMESTAMPTZ,
    -- sent | confirmed | no_response | send_failed
    last_wake_result VARCHAR(20),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
