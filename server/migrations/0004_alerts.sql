-- Alerts by e-mail and Telegram. `alerts` and `alert_sends` are the outbox: what is written here will be sent, also after a restart.
-- chat is the number of the Telegram chat, encrypted with the server's key. No e-mail address is stored: it is looked up when sending.
CREATE TABLE alert_settings(
  org_id bigint PRIMARY KEY REFERENCES orgs(id) ON DELETE RESTRICT, email_on boolean NOT NULL DEFAULT false,
  min_severity text NOT NULL DEFAULT 'high' CHECK (min_severity IN ('low','medium','high','critical')),
  lang text NOT NULL DEFAULT 'es' CHECK (lang IN ('es','en')),
  chat text NOT NULL DEFAULT '', linked_at timestamptz,
  code text NOT NULL DEFAULT '', code_until timestamptz, code_by bigint REFERENCES users(id) ON DELETE RESTRICT);

-- One row per thing worth an alert, once and for ever. number: ticket, or breach case for 'case'. mark: hours left, 0 = time is over.
-- state: out = has its messages in alert_sends; held = over the hourly limit; combined = told in a 'more' message; skipped = nobody is told.
CREATE TABLE alerts(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  kind text NOT NULL CHECK (kind IN ('ticket','l3','case','more','test')), number bigint NOT NULL DEFAULT 0,
  mark int NOT NULL DEFAULT -1, state text NOT NULL CHECK (state IN ('out','held','combined','skipped')),
  created timestamptz NOT NULL DEFAULT now(), UNIQUE(org_id, id));
CREATE UNIQUE INDEX alerts_once ON alerts(org_id, kind, number, mark) WHERE kind IN ('ticket','l3','case');
CREATE INDEX alerts_hour ON alerts(org_id, created);

CREATE TABLE alert_sends(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  alert_id bigint NOT NULL, channel text NOT NULL CHECK (channel IN ('email','telegram')),
  user_id bigint REFERENCES users(id) ON DELETE RESTRICT,
  state text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting','sent','failed','skipped')),
  tries int NOT NULL DEFAULT 0, next_try timestamptz NOT NULL DEFAULT now(), error text NOT NULL DEFAULT '', done timestamptz,
  CHECK ((channel = 'email') = (user_id IS NOT NULL)),
  FOREIGN KEY (org_id, alert_id) REFERENCES alerts(org_id, id) ON DELETE RESTRICT);
CREATE INDEX alert_sends_due ON alert_sends(org_id, channel, next_try) WHERE state = 'waiting';
CREATE INDEX alert_sends_alert ON alert_sends(alert_id);

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['alert_settings','alerts','alert_sends'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON %I FROM PUBLIC', t);
    EXECUTE format('CREATE POLICY one_org ON %I TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org())', t);
  END LOOP;
END $$;
GRANT SELECT, INSERT, UPDATE ON alert_settings TO ontagio_app;
GRANT SELECT, INSERT, UPDATE (state) ON alerts TO ontagio_app;
GRANT SELECT, INSERT, UPDATE (state, tries, next_try, error, done) ON alert_sends TO ontagio_app;
