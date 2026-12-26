-- "Connect a service". An agent is one service of a company. How it is connected: a one-time token (only its hash), and a tunnel.
-- A tunnel belongs to one machine of one company; several services of that machine may share it.
CREATE SEQUENCE tunnel_hosts MINVALUE 2;            -- never used twice, so an old machine never gets into another one's place
CREATE TABLE tunnels(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  address text UNIQUE NOT NULL, public_key text UNIQUE, port int CHECK (port BETWEEN 1 AND 65535), endpoints jsonb NOT NULL DEFAULT '[]',
  created timestamptz NOT NULL DEFAULT now(), opened_at timestamptz, UNIQUE(org_id, id));
ALTER TABLE tunnels ENABLE ROW LEVEL SECURITY;
ALTER TABLE tunnels FORCE ROW LEVEL SECURITY;
REVOKE ALL ON tunnels FROM PUBLIC;
CREATE POLICY one_org ON tunnels TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org());
CREATE POLICY sign_in ON tunnels FOR SELECT TO ontagio_login USING (true);

ALTER TABLE agents
  ADD COLUMN system text NOT NULL DEFAULT 'linux' CHECK (system IN ('linux','macos','windows')),
  ADD COLUMN logs jsonb NOT NULL DEFAULT '[]', ADD COLUMN wazuh boolean NOT NULL DEFAULT false,
  ADD COLUMN enroll text UNIQUE, ADD COLUMN enroll_until timestamptz, ADD COLUMN enroll_used timestamptz,
  ADD COLUMN enrolled_at timestamptz, ADD COLUMN tested_at timestamptz,
  ADD COLUMN tunnel_id bigint, ADD COLUMN new_tunnel_id bigint,
  ADD COLUMN last_event timestamptz, ADD COLUMN lost_events bigint NOT NULL DEFAULT 0, ADD COLUMN lost_gaps bigint NOT NULL DEFAULT 0, ADD COLUMN lost_at timestamptz,
  ADD COLUMN problems jsonb NOT NULL DEFAULT '[]',
  ADD FOREIGN KEY (org_id, tunnel_id) REFERENCES tunnels(org_id, id) ON DELETE RESTRICT,
  ADD FOREIGN KEY (org_id, new_tunnel_id) REFERENCES tunnels(org_id, id) ON DELETE RESTRICT;
CREATE INDEX agents_tunnel ON agents(tunnel_id);
UPDATE agents SET enrolled_at=created, last_event=(SELECT max(ts) FROM events e WHERE e.agent_id=agents.id);

GRANT SELECT, INSERT, UPDATE ON tunnels TO ontagio_app;
GRANT USAGE ON SEQUENCE tunnel_hosts TO ontagio_app;
GRANT SELECT (id, org_id, address, public_key, port, endpoints) ON tunnels TO ontagio_login;
GRANT SELECT (enroll, enroll_until, enroll_used, tunnel_id, new_tunnel_id, wazuh) ON agents TO ontagio_login;
