-- parkable
-- Apps: what a person allows an agent of L1, L2 or L3 to look up about an address (server/ontagio/lookups.py). Only additions.
ALTER TABLE agent_installs ADD COLUMN apps text[] NOT NULL DEFAULT '{}' CHECK (cardinality(apps) <= 20);
GRANT UPDATE (apps) ON agent_installs TO ontagio_app;

-- One row for each look-up that an agent wanted, written before anything is sent. known: what the model gets; shown: more, for the person only. Deleted after 30 days.
CREATE TABLE agent_lookups(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, run_id bigint NOT NULL,
  app text NOT NULL CHECK (length(app) <= 20), address text NOT NULL CHECK (length(address) <= 60), asked_at timestamptz NOT NULL DEFAULT now(),
  state text NOT NULL DEFAULT 'asked' CHECK (state IN ('asked','found','nothing','failed','limit')), again boolean NOT NULL DEFAULT false, invented boolean NOT NULL DEFAULT false,
  known jsonb NOT NULL DEFAULT '{}', shown jsonb NOT NULL DEFAULT '{}',
  UNIQUE (org_id, id), FOREIGN KEY (org_id, run_id) REFERENCES agent_runs(org_id, id) ON DELETE RESTRICT);
CREATE INDEX agent_lookups_run ON agent_lookups(org_id, run_id);
CREATE INDEX agent_lookups_address ON agent_lookups(org_id, address, app, asked_at);
ALTER TABLE agent_lookups ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_lookups FORCE ROW LEVEL SECURITY;
REVOKE ALL ON agent_lookups FROM PUBLIC;
CREATE POLICY one_org ON agent_lookups TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org());
GRANT SELECT, INSERT, UPDATE (run_id, state, known, shown), DELETE ON agent_lookups TO ontagio_app;
-- The database asks once more: only an app that a person gave to this agent, and that it still has.
CREATE FUNCTION lookup_allowed() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM agent_runs r JOIN agent_installs i ON i.org_id = r.org_id AND i.id = r.install_id WHERE r.org_id = NEW.org_id AND r.id = NEW.run_id AND NEW.app = ANY(i.apps) AND i.state = 'active')
  THEN RAISE EXCEPTION 'this agent does not have the app %', NEW.app; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER lookup_allowed BEFORE INSERT ON agent_lookups FOR EACH ROW EXECUTE FUNCTION lookup_allowed();
