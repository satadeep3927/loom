-- Add owner, agent, and total_steps columns for AI-native progress tracking (DuckDB)

ALTER TABLE workflows ADD COLUMN owner TEXT DEFAULT NULL;
ALTER TABLE workflows ADD COLUMN agent TEXT DEFAULT NULL;
ALTER TABLE workflows ADD COLUMN total_steps INTEGER DEFAULT 0;
