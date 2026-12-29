-- parkable
-- Claude Code as a connection: it costs no money per question, so it has a number of questions a day (ai_rules). Only additions.
ALTER TABLE model_connections DROP CONSTRAINT model_connections_kind_check, ADD CONSTRAINT model_connections_kind_check CHECK (kind IN ('anthropic','openai','simulated','claude_code'));
CREATE INDEX agent_runs_connection ON agent_runs(org_id, connection_id, id);
