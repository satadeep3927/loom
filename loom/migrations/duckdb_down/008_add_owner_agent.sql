-- Reverse: remove owner, agent, and total_steps columns (DuckDB)

ALTER TABLE workflows DROP COLUMN owner;
ALTER TABLE workflows DROP COLUMN agent;
ALTER TABLE workflows DROP COLUMN total_steps;
