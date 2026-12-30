-- parkable
-- 1. A public list of known bad addresses, compared here (badlist.py). 2. Two positions beside L1 to L3 (duties.py): AEPD, who watches the open breach cases,
-- and LEAD, who looks at the whole desk. Only additions, and checks that allow more than before.

-- One row for all companies: the last good list, and how the last try went. Nothing of a company is in it.
CREATE TABLE bad_list(
  one boolean PRIMARY KEY DEFAULT true CHECK (one), source text NOT NULL DEFAULT '', addresses text NOT NULL DEFAULT '', n int NOT NULL DEFAULT 0,
  fetched_at timestamptz, tried_at timestamptz, error text NOT NULL DEFAULT '');
ALTER TABLE bad_list ENABLE ROW LEVEL SECURITY;
ALTER TABLE bad_list FORCE ROW LEVEL SECURITY;
REVOKE ALL ON bad_list FROM PUBLIC;
CREATE POLICY clock ON bad_list TO ontagio_login USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE ON bad_list TO ontagio_login;
CREATE POLICY everybody ON bad_list FOR SELECT TO ontagio_app USING (current_org() IS NOT NULL);
GRANT SELECT (one, source, n, fetched_at, tried_at, error) ON bad_list TO ontagio_app;

-- Which listed addresses came to which service. Deleted together with the events, after the same days.
CREATE TABLE bad_seen(
  org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, agent_id bigint NOT NULL, address text NOT NULL,
  first_ts timestamptz NOT NULL, last_ts timestamptz NOT NULL, n bigint NOT NULL DEFAULT 1, entered boolean NOT NULL DEFAULT false,
  PRIMARY KEY (org_id, agent_id, address), FOREIGN KEY (org_id, agent_id) REFERENCES agents(org_id, id) ON DELETE RESTRICT);
CREATE INDEX bad_seen_last ON bad_seen(org_id, last_ts);
ALTER TABLE bad_seen ENABLE ROW LEVEL SECURITY;
ALTER TABLE bad_seen FORCE ROW LEVEL SECURITY;
REVOKE ALL ON bad_seen FROM PUBLIC;
CREATE POLICY one_org ON bad_seen TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org());
GRANT SELECT, INSERT, UPDATE, DELETE ON bad_seen TO ontagio_app;

-- --- the positions
ALTER TABLE agent_versions DROP CONSTRAINT agent_versions_level_check, ADD CONSTRAINT agent_versions_level_check CHECK (level IN ('L1','L2','L3','AEPD','LEAD'));
ALTER TABLE soc_levels DROP CONSTRAINT soc_levels_level_check, ADD CONSTRAINT soc_levels_level_check CHECK (level IN ('L1','L2','L3','AEPD','LEAD'));
ALTER TABLE agent_builds DROP CONSTRAINT agent_builds_level_check, ADD CONSTRAINT agent_builds_level_check CHECK (level IN ('L1','L2','L3','AEPD','LEAD'));
-- How often an agent in one of the two positions looks by itself. 'button': only when a person asks.
ALTER TABLE agent_installs ADD COLUMN rhythm text NOT NULL DEFAULT 'daily' CHECK (rhythm IN ('daily','weekly','button'));
GRANT UPDATE (rhythm) ON agent_installs TO ontagio_app;

-- One row per question of these two, like agent_runs for alerts: what was reserved before asking, what was sent, and the answer.
CREATE TABLE agent_duties(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, install_id bigint NOT NULL,
  version_id bigint NOT NULL REFERENCES agent_versions(id) ON DELETE RESTRICT, connection_id bigint NOT NULL, model text NOT NULL, simulated boolean NOT NULL,
  level text NOT NULL CHECK (level IN ('AEPD','LEAD')), incident_id bigint, sample text NOT NULL DEFAULT '', by_user bigint REFERENCES users(id) ON DELETE RESTRICT,
  asked_at timestamptz NOT NULL DEFAULT now(), deadline timestamptz NOT NULL, finished_at timestamptz, month date NOT NULL,
  reserved_money bigint NOT NULL CHECK (reserved_money >= 0), reserved_tokens bigint NOT NULL CHECK (reserved_tokens >= 0), money bigint CHECK (money >= 0), tokens bigint CHECK (tokens >= 0),
  state text NOT NULL DEFAULT 'asked' CHECK (state IN ('asked','answered','failed')), error text NOT NULL DEFAULT '', answer jsonb, sent text NOT NULL DEFAULT '', names jsonb NOT NULL DEFAULT '{}',
  CHECK (sample <> '' OR (level = 'AEPD') = (incident_id IS NOT NULL)), CHECK (state <> 'answered' OR answer IS NOT NULL),
  UNIQUE (org_id, id), FOREIGN KEY (org_id, incident_id) REFERENCES incidents(org_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (org_id, install_id) REFERENCES agent_installs(org_id, id) ON DELETE RESTRICT, FOREIGN KEY (org_id, connection_id) REFERENCES model_connections(org_id, id) ON DELETE RESTRICT);
CREATE INDEX agent_duties_month ON agent_duties(org_id, connection_id, month);
CREATE INDEX agent_duties_install ON agent_duties(org_id, install_id, id);
ALTER TABLE agent_duties ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_duties FORCE ROW LEVEL SECURITY;
REVOKE ALL ON agent_duties FROM PUBLIC;
CREATE POLICY one_org ON agent_duties TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org());
GRANT SELECT, INSERT, UPDATE (finished_at, money, tokens, state, error, answer, sent, names) ON agent_duties TO ontagio_app;

-- The texts for a report can come from such a question too. An earlier release only shows those of agent_runs.
ALTER TABLE case_proposals ALTER COLUMN run_id DROP NOT NULL, ADD COLUMN duty_id bigint, ADD CONSTRAINT proposal_from_one CHECK ((run_id IS NULL) <> (duty_id IS NULL)),
  ADD FOREIGN KEY (org_id, duty_id) REFERENCES agent_duties(org_id, id) ON DELETE RESTRICT;
