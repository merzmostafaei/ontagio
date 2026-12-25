-- Help from an AI with L1 tickets (triage.py). Off for every company until one of its people switches it on.
CREATE TABLE ai_settings(
  org_id bigint PRIMARY KEY REFERENCES orgs(id) ON DELETE RESTRICT, enabled boolean NOT NULL DEFAULT false,
  changed_by bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, changed_at timestamptz NOT NULL DEFAULT now());

-- One row per question: the money reserved before asking, what was sent, and the suggestion. Money in millionths of a US dollar.
-- cost NULL: the real cost is not known, so the reservation counts.
CREATE TABLE ai_calls(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  ticket_id bigint NOT NULL, ticket_count bigint NOT NULL, asked_at timestamptz NOT NULL DEFAULT now(), month date NOT NULL,
  model text NOT NULL, simulated boolean NOT NULL, sent text NOT NULL,
  reserved bigint NOT NULL CHECK (reserved >= 0), cost bigint CHECK (cost >= 0),
  status text NOT NULL DEFAULT 'asked' CHECK (status IN ('asked','answered','failed')), finished_at timestamptz, error text NOT NULL DEFAULT '',
  recommendation text CHECK (recommendation IN ('keep','raise_l2','raise_l3','looks_harmless')),
  confidence text CHECK (confidence IN ('low','medium','high')), reason text,
  CHECK ((status = 'answered') = (recommendation IS NOT NULL AND confidence IS NOT NULL AND reason IS NOT NULL)),
  UNIQUE (org_id, ticket_id, ticket_count),
  FOREIGN KEY (org_id, ticket_id) REFERENCES tickets(org_id, id) ON DELETE RESTRICT);
CREATE INDEX ai_calls_month ON ai_calls(month, org_id);

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['ai_settings','ai_calls'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON %I FROM PUBLIC', t);
    EXECUTE format('CREATE POLICY one_org ON %I TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org())', t);
  END LOOP;
END $$;
GRANT SELECT, INSERT, UPDATE ON ai_settings TO ontagio_app;
GRANT SELECT, INSERT, UPDATE (status, finished_at, error, cost, recommendation, confidence, reason) ON ai_calls TO ontagio_app;

-- The limit for the whole installation needs the sum of all companies. The app gets this one number and no rows.
CREATE POLICY total ON ai_calls FOR SELECT TO ontagio_owner USING (true);
CREATE FUNCTION ai_spent_by_all(m date) RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
  AS $$ SELECT COALESCE(sum(COALESCE(cost, reserved)), 0)::bigint FROM ai_calls WHERE month = m $$;
REVOKE ALL ON FUNCTION ai_spent_by_all(date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ai_spent_by_all(date) TO ontagio_app;

-- A transaction that says app.part = 'ai' can do one thing to a ticket: raise its stage. Cases and the switch are closed to it.
CREATE FUNCTION ai_limits() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
  IF current_setting('app.part', true) IS DISTINCT FROM 'ai' THEN RETURN NEW; END IF;
  IF TG_TABLE_NAME = 'tickets' AND TG_OP = 'UPDATE' THEN
    IF (OLD.stage, NEW.stage) IN (('L1','L2'), ('L1','L3'), ('L2','L3')) AND to_jsonb(NEW) - 'stage' = to_jsonb(OLD) - 'stage' THEN RETURN NEW; END IF;
  END IF;
  RAISE EXCEPTION 'the AI may only raise a ticket (%)', TG_TABLE_NAME;
END $$;
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['tickets','incidents','incident_history','ai_settings'] LOOP
    EXECUTE format('CREATE TRIGGER ai_limits BEFORE INSERT OR UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION ai_limits()', t);
  END LOOP;
END $$;
