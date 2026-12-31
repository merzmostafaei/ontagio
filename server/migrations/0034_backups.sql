-- parkable
-- The daily backup of this computer: the time that a person chose, and when somebody asked for one now (server/ontagio/backups.py). Only additions.
CREATE TABLE backup_wishes(
  org_id bigint PRIMARY KEY REFERENCES orgs(id) ON DELETE RESTRICT, at text NOT NULL DEFAULT '03:30' CHECK (at ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'), asked_at timestamptz);
ALTER TABLE backup_wishes ENABLE ROW LEVEL SECURITY;
ALTER TABLE backup_wishes FORCE ROW LEVEL SECURITY;
REVOKE ALL ON backup_wishes FROM PUBLIC;
CREATE POLICY one_org ON backup_wishes TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org());
GRANT SELECT, INSERT, UPDATE (at, asked_at) ON backup_wishes TO ontagio_app;
