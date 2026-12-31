ALTER TABLE runs ALTER COLUMN estimated_cost DROP NOT NULL;
ALTER TABLE runs ALTER COLUMN estimated_cost DROP DEFAULT;
ALTER TABLE runs ADD COLUMN IF NOT EXISTS cost_currency text;

ALTER TABLE run_generations ALTER COLUMN estimated_cost DROP NOT NULL;
ALTER TABLE run_generations ALTER COLUMN estimated_cost DROP DEFAULT;
ALTER TABLE run_generations ADD COLUMN IF NOT EXISTS cost_currency text;

ALTER TABLE workflow_node_runs ALTER COLUMN estimated_cost DROP NOT NULL;
ALTER TABLE workflow_node_runs ALTER COLUMN estimated_cost DROP DEFAULT;
ALTER TABLE workflow_node_runs ADD COLUMN IF NOT EXISTS cost_currency text;
