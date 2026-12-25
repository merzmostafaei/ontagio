-- Response console, dry-run only. There is no state for "executed", on purpose: nothing here is ever carried out.
-- requested_by is NOT NULL: a request always comes from a person, never from the rules or an AI.
CREATE TABLE responses(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  number bigint NOT NULL, ticket_id bigint NOT NULL, agent_id bigint NOT NULL,
  action text NOT NULL CHECK (action IN ('block_address','end_sessions','restart_service','isolate_server','rotate_key')),
  params jsonb NOT NULL, preview jsonb NOT NULL, hash text NOT NULL,
  requested_by bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, created timestamptz NOT NULL DEFAULT now(), expires timestamptz NOT NULL,
  status text NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting','simulated','refused','expired')),
  decided_by bigint REFERENCES users(id) ON DELETE RESTRICT, decided_at timestamptz,
  self_approved boolean NOT NULL DEFAULT false, UNIQUE(org_id, number), UNIQUE(org_id, id),
  CHECK ((status IN ('simulated','refused')) = (decided_by IS NOT NULL)),
  CHECK (self_approved = (status = 'simulated' AND decided_by = requested_by)),
  FOREIGN KEY (org_id, ticket_id) REFERENCES tickets(org_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (org_id, agent_id) REFERENCES agents(org_id, id) ON DELETE RESTRICT);
CREATE INDEX responses_ticket ON responses(ticket_id);
CREATE INDEX responses_waiting ON responses(org_id, expires) WHERE status = 'waiting';

CREATE TABLE response_history(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  response_id bigint NOT NULL, ts timestamptz NOT NULL DEFAULT clock_timestamp(), user_id bigint REFERENCES users(id) ON DELETE RESTRICT,
  step text NOT NULL CHECK (step IN ('request','approve','refuse','expire')), hash text NOT NULL,
  CHECK ((step = 'expire') = (user_id IS NULL)),
  FOREIGN KEY (org_id, response_id) REFERENCES responses(org_id, id) ON DELETE RESTRICT);
CREATE INDEX response_history_response ON response_history(response_id);

-- Decided once: a request that no longer waits cannot change again.
CREATE FUNCTION decided_once() RETURNS trigger LANGUAGE plpgsql
  AS $$ BEGIN IF OLD.status <> 'waiting' THEN RAISE EXCEPTION 'already decided: response %', OLD.number; END IF; RETURN NEW; END $$;
CREATE TRIGGER decided_once BEFORE UPDATE ON responses FOR EACH ROW EXECUTE FUNCTION decided_once();
CREATE TRIGGER append_only BEFORE DELETE OR TRUNCATE ON responses FOR EACH STATEMENT EXECUTE FUNCTION append_only();
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON response_history FOR EACH STATEMENT EXECUTE FUNCTION append_only();

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['responses','response_history'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON %I FROM PUBLIC', t);
    EXECUTE format('CREATE POLICY one_org ON %I TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org())', t);
  END LOOP;
END $$;
GRANT SELECT, INSERT ON responses, response_history TO ontagio_app;
GRANT UPDATE (status, decided_by, decided_at, self_approved) ON responses TO ontagio_app;       -- never what was asked
