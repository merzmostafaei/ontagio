-- Roles (made by pg.py): ontagio_owner owns everything and is used only for migrations; ontagio_app works for one company
-- at a time; ontagio_login handles sign-in, before the company is known. Neither can bypass Row-Level Security.
-- No foreign key may use CASCADE or SET NULL: nothing disappears because something else did.
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO ontagio_app, ontagio_login;

CREATE FUNCTION current_org() RETURNS bigint LANGUAGE sql STABLE
  AS $$ SELECT nullif(current_setting('app.org_id', true), '')::bigint $$;
CREATE FUNCTION append_only() RETURNS trigger LANGUAGE plpgsql
  AS $$ BEGIN RAISE EXCEPTION 'append only: %', TG_TABLE_NAME; END $$;

CREATE TABLE orgs(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, slug text UNIQUE NOT NULL, name text NOT NULL,
  dpo text NOT NULL DEFAULT '', plan text NOT NULL DEFAULT 'basico', created timestamptz NOT NULL DEFAULT now(), deactivated_at timestamptz);

CREATE TABLE users(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  email text NOT NULL, name text NOT NULL, pw text NOT NULL, layout jsonb, created timestamptz NOT NULL DEFAULT now(),
  role text NOT NULL DEFAULT 'customer' CHECK (role IN ('customer','viewer','staff','operator','admin')),
  lang text NOT NULL DEFAULT 'es' CHECK (lang IN ('es','en')),
  totp text NOT NULL DEFAULT '', totp_new text NOT NULL DEFAULT '', totp_step bigint NOT NULL DEFAULT 0,
  setup text NOT NULL DEFAULT '', setup_until timestamptz, deactivated_at timestamptz, erased_at timestamptz,
  CHECK (erased_at IS NULL OR deactivated_at IS NOT NULL));
-- An address belongs to one active account. After deactivation it can register again, as somebody new.
CREATE UNIQUE INDEX users_email ON users(email) WHERE deactivated_at IS NULL;
CREATE INDEX users_org ON users(org_id);

CREATE TABLE devices(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, token text UNIQUE NOT NULL, browser text NOT NULL, device text NOT NULL,
  created timestamptz NOT NULL DEFAULT now(), last_used timestamptz NOT NULL DEFAULT now(), expires timestamptz NOT NULL);
CREATE INDEX devices_user ON devices(user_id);
CREATE TABLE sessions(
  token text PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, expires timestamptz NOT NULL,
  device_id bigint REFERENCES devices(id) ON DELETE RESTRICT);
CREATE INDEX sessions_user ON sessions(user_id);
CREATE INDEX sessions_device ON sessions(device_id);
CREATE TABLE recovery_codes(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, code text NOT NULL, used timestamptz);
CREATE INDEX recovery_user ON recovery_codes(user_id);
CREATE TABLE challenges(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, browser_token text UNIQUE NOT NULL,
  method text NOT NULL, status text NOT NULL CHECK (status IN ('waiting','approved','denied','done','dead')),
  created timestamptz NOT NULL DEFAULT now(), expires timestamptz NOT NULL, number text NOT NULL DEFAULT '', link text UNIQUE,
  code text NOT NULL DEFAULT '', secret text NOT NULL DEFAULT '', wrong int NOT NULL DEFAULT 0, sends int NOT NULL DEFAULT 0,
  last_send timestamptz, browser text NOT NULL, device text NOT NULL, lang text NOT NULL);
CREATE INDEX challenges_user ON challenges(user_id);
CREATE TABLE mail_links(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, kind text NOT NULL, token text UNIQUE NOT NULL,
  data text NOT NULL DEFAULT '', expires timestamptz NOT NULL, used timestamptz);
CREATE INDEX mail_links_user ON mail_links(user_id);
CREATE TABLE auth_log(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, ts timestamptz NOT NULL,
  org_id bigint REFERENCES orgs(id) ON DELETE RESTRICT, user_id bigint REFERENCES users(id) ON DELETE RESTRICT,
  action text NOT NULL, ip text NOT NULL, details jsonb NOT NULL, chain text NOT NULL);
CREATE INDEX auth_log_user ON auth_log(user_id, action, ts);

CREATE TABLE agents(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  name text NOT NULL, platform text NOT NULL, token text UNIQUE NOT NULL, created timestamptz NOT NULL DEFAULT now(),
  last_seen timestamptz, version text NOT NULL DEFAULT '', snapshot jsonb NOT NULL DEFAULT '{}', revoked timestamptz, UNIQUE(org_id, id));
CREATE TABLE events(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  agent_id bigint NOT NULL, uid text NOT NULL, ts timestamptz NOT NULL, kind text NOT NULL, service text NOT NULL,
  src_ip text NOT NULL, suspicious boolean NOT NULL, data jsonb NOT NULL, UNIQUE(org_id, agent_id, uid),
  FOREIGN KEY (org_id, agent_id) REFERENCES agents(org_id, id) ON DELETE RESTRICT);
CREATE INDEX events_org ON events(org_id, ts);
CREATE INDEX events_rule ON events(agent_id, kind, ts);
-- agent_id NULL: Ontagio itself opened the ticket. closed_by NULL on a closed ticket: the rules closed it.
CREATE TABLE tickets(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  agent_id bigint, number bigint NOT NULL, rule text NOT NULL, dedupe text NOT NULL,
  severity text NOT NULL CHECK (severity IN ('low','medium','high','critical')), stage text NOT NULL CHECK (stage IN ('L1','L2','L3','closed')),
  verdict text NOT NULL DEFAULT '', count bigint NOT NULL, first_ts timestamptz NOT NULL, last_ts timestamptz NOT NULL, data jsonb NOT NULL,
  closed_by bigint REFERENCES users(id) ON DELETE RESTRICT, closed_at timestamptz, UNIQUE(org_id, number), UNIQUE(org_id, id),
  FOREIGN KEY (org_id, agent_id) REFERENCES agents(org_id, id) ON DELETE RESTRICT);
CREATE UNIQUE INDEX tickets_open ON tickets(org_id, dedupe) WHERE stage <> 'closed';
CREATE TABLE incidents(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  ticket_id bigint NOT NULL, number bigint NOT NULL, status text NOT NULL CHECK (status IN ('open','approved','notified','dismissed')),
  aware_at timestamptz NOT NULL, created timestamptz NOT NULL DEFAULT now(), fields jsonb NOT NULL DEFAULT '{}',
  approved_by bigint REFERENCES users(id) ON DELETE RESTRICT, approved_at timestamptz, notified_at timestamptz,
  dismiss_reason text NOT NULL DEFAULT '', UNIQUE(org_id, number), UNIQUE(org_id, id), UNIQUE(org_id, ticket_id),
  FOREIGN KEY (org_id, ticket_id) REFERENCES tickets(org_id, id) ON DELETE RESTRICT);
-- Every state a breach case has been in, word for word.
CREATE TABLE incident_history(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  incident_id bigint NOT NULL, ts timestamptz NOT NULL DEFAULT now(), user_id bigint REFERENCES users(id) ON DELETE RESTRICT,
  action text NOT NULL, status text NOT NULL, fields jsonb NOT NULL, note text NOT NULL DEFAULT '',
  FOREIGN KEY (org_id, incident_id) REFERENCES incidents(org_id, id) ON DELETE RESTRICT);
CREATE INDEX incident_history_case ON incident_history(incident_id);
-- Who did what. A person appears only by number, so erasing a person never touches this table.
CREATE TABLE audit(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  ts timestamptz NOT NULL DEFAULT now(), actor text NOT NULL, user_id bigint REFERENCES users(id) ON DELETE RESTRICT,
  action text NOT NULL, target text NOT NULL, details jsonb NOT NULL DEFAULT '{}', CHECK ((actor = 'user') = (user_id IS NOT NULL)));
CREATE INDEX audit_org ON audit(org_id, id);

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['audit','auth_log','incident_history'] LOOP
    EXECUTE format('CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION append_only()', t);
  END LOOP;
  FOR t IN SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename <> 'schema_migrations' LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON %I FROM PUBLIC', t);
  END LOOP;
  -- one company at a time
  FOREACH t IN ARRAY ARRAY['users','agents','events','tickets','incidents','incident_history','audit'] LOOP
    EXECUTE format('CREATE POLICY one_org ON %I TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org())', t);
  END LOOP;
  -- sign-in finds the person before it knows the company, and has no right to look at tickets, cases or events
  FOREACH t IN ARRAY ARRAY['orgs','users','devices','sessions','recovery_codes','challenges','mail_links','auth_log','agents','audit'] LOOP
    EXECUTE format('CREATE POLICY sign_in ON %I TO ontagio_login USING (true) WITH CHECK (true)', t);
  END LOOP;
END $$;
CREATE POLICY one_org ON orgs TO ontagio_app USING (id = current_org()) WITH CHECK (id = current_org());

GRANT SELECT ON orgs TO ontagio_app;
GRANT UPDATE (name, dpo) ON orgs TO ontagio_app;
GRANT SELECT (id, org_id, email, name, role, layout, lang, created, deactivated_at) ON users TO ontagio_app;      -- no password, no secrets
GRANT UPDATE (layout) ON users TO ontagio_app;
GRANT SELECT, INSERT, UPDATE ON agents, tickets, incidents TO ontagio_app;
GRANT SELECT, INSERT, DELETE ON events TO ontagio_app;
GRANT SELECT, INSERT ON audit, incident_history TO ontagio_app;

GRANT SELECT, INSERT, UPDATE ON orgs, users TO ontagio_login;
GRANT SELECT, INSERT, UPDATE, DELETE ON devices, sessions, recovery_codes, challenges, mail_links TO ontagio_login;
GRANT SELECT, INSERT ON auth_log TO ontagio_login;
GRANT INSERT ON audit TO ontagio_login;
GRANT SELECT (id, org_id, token, revoked), UPDATE (revoked) ON agents TO ontagio_login;
