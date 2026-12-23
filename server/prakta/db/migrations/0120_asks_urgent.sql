-- 0120_asks_urgent: an ask its Bot marked urgent is sent to the owner at once,
-- also at night when the others wait for the morning.

ALTER TABLE prakta.asks ADD COLUMN IF NOT EXISTS urgent BOOLEAN NOT NULL DEFAULT false;
