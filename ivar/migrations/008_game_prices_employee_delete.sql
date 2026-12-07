-- 008: a game can carry its own time block and price (shown on its tile); HR employee records can be erased for good (tombstone)
ALTER TABLE games ADD COLUMN minutes INTEGER;
ALTER TABLE games ADD COLUMN price INTEGER;
ALTER TABLE employees ADD COLUMN deleted_at TEXT;
