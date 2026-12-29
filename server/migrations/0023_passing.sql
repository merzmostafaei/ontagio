-- parkable
-- Passing an alert up: who, with which model and why stays in the log, with a limit (runner.py) and a way back for a person (soc.py). Only additions.
ALTER TABLE handovers ADD COLUMN run_id bigint, ADD COLUMN agent text NOT NULL DEFAULT '', ADD COLUMN model text NOT NULL DEFAULT '', ADD COLUMN said text NOT NULL DEFAULT '' CHECK (length(said) <= 1500),
  ADD CHECK (run_id IS NULL OR said <> '' AND agent <> '' AND model <> ''), ADD FOREIGN KEY (org_id, run_id) REFERENCES agent_runs(org_id, id) ON DELETE RESTRICT;

-- What all agents of a company together may do. No row: the defaults. month_money in millionths of a US dollar.
CREATE TABLE ai_rules(
  org_id bigint PRIMARY KEY REFERENCES orgs(id) ON DELETE RESTRICT, passes_hour int NOT NULL DEFAULT 10 CHECK (passes_hour BETWEEN 0 AND 1000), passes_day int NOT NULL DEFAULT 30 CHECK (passes_day BETWEEN 0 AND 10000),
  month_money bigint NOT NULL DEFAULT 5000000 CHECK (month_money BETWEEN 1 AND 10000000000), questions_day int NOT NULL DEFAULT 50 CHECK (questions_day BETWEEN 0 AND 10000),
  changed_by bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, changed_at timestamptz NOT NULL DEFAULT now());
ALTER TABLE ai_rules ENABLE ROW LEVEL SECURITY;
ALTER TABLE ai_rules FORCE ROW LEVEL SECURITY;
REVOKE ALL ON ai_rules FROM PUBLIC;
CREATE POLICY one_org ON ai_rules TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org());
GRANT SELECT, INSERT, UPDATE ON ai_rules TO ontagio_app;
CREATE TRIGGER ai_limits BEFORE INSERT OR UPDATE ON ai_rules FOR EACH ROW EXECUTE FUNCTION ai_limits();

-- 0005, but only one level at a time.
CREATE OR REPLACE FUNCTION ai_limits() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
  IF current_setting('app.part', true) IS DISTINCT FROM 'ai' THEN RETURN NEW; END IF;
  IF TG_TABLE_NAME = 'tickets' AND TG_OP = 'UPDATE' THEN
    IF (OLD.stage, NEW.stage) IN (('L1','L2'), ('L2','L3')) AND to_jsonb(NEW) - 'stage' = to_jsonb(OLD) - 'stage' THEN RETURN NEW; END IF;
  END IF;
  RAISE EXCEPTION 'the AI may only raise a ticket (%)', TG_TABLE_NAME;
END $$;
