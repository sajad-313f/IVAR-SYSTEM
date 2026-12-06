-- Activation of this copy of the system (see ivar/license.py). One row, not tied to a lounge: it belongs to the installation.
CREATE TABLE IF NOT EXISTS license_state (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  token TEXT,                       -- the activation code that is in force (signed by the vendor)
  lid TEXT, gen INTEGER, device TEXT, venue TEXT, owner TEXT, srv TEXT, issued_at TEXT, activated_at TEXT,
  min_gen INTEGER NOT NULL DEFAULT 0,   -- codes of this generation or older are refused here (set when the owner moves the system to another device)
  released_at TEXT,                 -- the owner released this device (moved the system elsewhere)
  revoked_at TEXT, revoked_reason TEXT, -- the vendor's server said this code was cancelled or replaced
  last_check_at TEXT, last_check_status TEXT
);
