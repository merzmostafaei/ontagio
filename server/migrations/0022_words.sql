-- parkable
-- How often a service sent a type or a reason that is not on our lists (web/watch.json). A model then reads "other". Only counts, never the word itself. Only additions.
CREATE TABLE unknown_words(
  org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, agent_id bigint NOT NULL, field text NOT NULL CHECK (field IN ('type','reason')),
  day date NOT NULL, n bigint NOT NULL CHECK (n > 0),
  PRIMARY KEY (org_id, agent_id, field, day), FOREIGN KEY (org_id, agent_id) REFERENCES agents(org_id, id) ON DELETE RESTRICT);
ALTER TABLE unknown_words ENABLE ROW LEVEL SECURITY;
ALTER TABLE unknown_words FORCE ROW LEVEL SECURITY;
REVOKE ALL ON unknown_words FROM PUBLIC;
CREATE POLICY one_org ON unknown_words TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org());
GRANT SELECT, INSERT, UPDATE (n), DELETE ON unknown_words TO ontagio_app;
