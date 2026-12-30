-- parkable
-- What the Wazuh of this computer reported, for the Wazuh page (server/ontagio/wazuh.py). Only for people: no rule and no agent reads it. Only additions.
CREATE TABLE wazuh_alerts(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, agent_id bigint NOT NULL, uid text NOT NULL CHECK (length(uid) <= 64),
  ts timestamptz NOT NULL, about text NOT NULL CHECK (about IN ('file','malware','agent','other')), rule int NOT NULL, level int NOT NULL CHECK (level BETWEEN 0 AND 16),
  title text NOT NULL CHECK (length(title) <= 160), path text NOT NULL DEFAULT '' CHECK (length(path) <= 200), changed text[] NOT NULL DEFAULT '{}',
  UNIQUE (org_id, uid), FOREIGN KEY (org_id, agent_id) REFERENCES agents(org_id, id) ON DELETE RESTRICT);
CREATE INDEX wazuh_alerts_ts ON wazuh_alerts(org_id, ts);
ALTER TABLE wazuh_alerts ENABLE ROW LEVEL SECURITY;
ALTER TABLE wazuh_alerts FORCE ROW LEVEL SECURITY;
REVOKE ALL ON wazuh_alerts FROM PUBLIC;
CREATE POLICY one_org ON wazuh_alerts TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org());
GRANT SELECT, INSERT, DELETE ON wazuh_alerts TO ontagio_app;
