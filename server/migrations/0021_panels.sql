-- parkable
-- The panels (desktops) of a person, and what else their desktop remembers. Only additions.
CREATE TABLE panels(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  name text NOT NULL DEFAULT '' CHECK (length(name) <= 24),              -- '' : the ready panel, called "Panel"
  ready boolean NOT NULL DEFAULT false,                                  -- only this one can be put back as it was at first
  pos int NOT NULL, open boolean NOT NULL DEFAULT true,
  w jsonb NOT NULL DEFAULT '[]', ic jsonb NOT NULL DEFAULT '[]',         -- widgets and shortcuts
  deleted_at timestamptz);                                               -- in the bin since then
CREATE INDEX panels_of ON panels(org_id, user_id, pos);
ALTER TABLE panels ENABLE ROW LEVEL SECURITY;
ALTER TABLE panels FORCE ROW LEVEL SECURITY;
REVOKE ALL ON panels FROM PUBLIC;
CREATE POLICY one_org ON panels TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org());
GRANT SELECT, INSERT, UPDATE, DELETE ON panels TO ontagio_app;           -- a layout only: no record goes with it

ALTER TABLE users ADD COLUMN desk jsonb;                                 -- pins and hints
GRANT SELECT (desk), UPDATE (desk, lang) ON users TO ontagio_app;
-- Erasing a person removes their panels: their names are the person's own words.
CREATE POLICY sign_in ON panels TO ontagio_login USING (true) WITH CHECK (true);
GRANT SELECT (id, org_id, user_id), DELETE ON panels TO ontagio_login;
