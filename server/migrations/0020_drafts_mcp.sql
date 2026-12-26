-- parkable
-- What agents prepare for a report, the DORA draft of a person, and a permission of its own for investigating with one's own AI. Only additions.
CREATE TABLE case_proposals(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, ticket_id bigint NOT NULL, run_id bigint NOT NULL,
  ts timestamptz NOT NULL DEFAULT now(), field text NOT NULL CHECK (field IN ('nature','data_types','consequences','measures','impact','cause')), text text NOT NULL CHECK (length(text) BETWEEN 1 AND 2000),
  FOREIGN KEY (org_id, ticket_id) REFERENCES tickets(org_id, id) ON DELETE RESTRICT, FOREIGN KEY (org_id, run_id) REFERENCES agent_runs(org_id, id) ON DELETE RESTRICT);
CREATE INDEX case_proposals_ticket ON case_proposals(org_id, ticket_id, id);
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON case_proposals FOR EACH STATEMENT EXECUTE FUNCTION append_only();
-- In a table of its own: an earlier release writes incidents.fields as a whole and would drop what it does not know. Every version is kept.
CREATE TABLE case_dora(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, incident_id bigint NOT NULL,
  ts timestamptz NOT NULL DEFAULT now(), user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, fields jsonb NOT NULL,
  FOREIGN KEY (org_id, incident_id) REFERENCES incidents(org_id, id) ON DELETE RESTRICT);
CREATE INDEX case_dora_incident ON case_dora(org_id, incident_id, id);
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON case_dora FOR EACH STATEMENT EXECUTE FUNCTION append_only();
CREATE TRIGGER not_for_analysts BEFORE INSERT ON case_dora FOR EACH ROW EXECUTE FUNCTION not_for_analysts();
CREATE TRIGGER ai_limits BEFORE INSERT ON case_dora FOR EACH ROW EXECUTE FUNCTION ai_limits();
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['case_proposals','case_dora'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON %I FROM PUBLIC', t);
    EXECUTE format('CREATE POLICY one_org ON %I TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org())', t);
    EXECUTE format('GRANT SELECT, INSERT ON %I TO ontagio_app', t);
  END LOOP;
END $$;

-- Keys made before do not get it.
ALTER TABLE mcp_tokens ADD COLUMN investigate boolean NOT NULL DEFAULT false;
GRANT SELECT (investigate) ON mcp_tokens TO ontagio_app;
