-- parkable
-- What a company says about its own agent: for which services it works (NULL: all), whether it prepares texts for a report, and a preference. Only additions.
ALTER TABLE agent_installs ADD COLUMN services bigint[] CHECK (cardinality(services) BETWEEN 1 AND 500), ADD COLUMN draft boolean NOT NULL DEFAULT true, ADD COLUMN note text NOT NULL DEFAULT '' CHECK (length(note) <= 500);
GRANT UPDATE (services, draft, note) ON agent_installs TO ontagio_app;
-- Whatever the program asks for: no question about a service that was not chosen for this agent.
CREATE FUNCTION agent_run_fits() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
  IF NEW.ticket_id IS NOT NULL AND EXISTS (SELECT 1 FROM agent_installs i JOIN tickets t ON t.org_id = i.org_id AND t.id = NEW.ticket_id
    WHERE i.org_id = NEW.org_id AND i.id = NEW.install_id AND i.services IS NOT NULL AND (t.agent_id IS NULL OR t.agent_id <> ALL (i.services)))
  THEN RAISE EXCEPTION 'this agent does not work for this service (%)', NEW.install_id; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER fits BEFORE INSERT ON agent_runs FOR EACH ROW EXECUTE FUNCTION agent_run_fits();
