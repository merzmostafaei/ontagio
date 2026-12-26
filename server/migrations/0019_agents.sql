-- parkable
-- AI agents: the catalog (for all companies), the companies' own connections to models, and every run. Only additions.
-- The words "agent" and "agents" were already taken: the table `agents` holds the connected services.

-- --- the catalog. One definition is one public GitHub repository, or one of our own files. A version is one exact commit.
CREATE TABLE agent_definitions(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, repo text UNIQUE NOT NULL, created timestamptz NOT NULL DEFAULT now());
CREATE TABLE agent_versions(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, definition_id bigint NOT NULL REFERENCES agent_definitions(id) ON DELETE RESTRICT,
  commit text NOT NULL, content jsonb, sha256 text NOT NULL DEFAULT '',
  name text NOT NULL DEFAULT '', creator text NOT NULL DEFAULT '', version text NOT NULL DEFAULT '', level text CHECK (level IN ('L1','L2','L3')),
  state text NOT NULL DEFAULT 'submitted' CHECK (state IN ('submitted','checking','waiting','approved','rejected','disabled')),
  note text NOT NULL DEFAULT '' CHECK (length(note) <= 500), submitted_org bigint REFERENCES orgs(id) ON DELETE RESTRICT, submitted_by bigint REFERENCES users(id) ON DELETE RESTRICT,
  submitted_at timestamptz NOT NULL DEFAULT now(), checked_at timestamptz, reviewed_at timestamptz,
  UNIQUE (definition_id, commit),
  CHECK (state NOT IN ('waiting','approved','disabled') OR content IS NOT NULL AND level IS NOT NULL AND name <> '' AND version <> '' AND sha256 <> ''));
-- What the staff decided, never changed later. creator: that person said to be the creator too.
CREATE TABLE agent_decisions(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, version_id bigint NOT NULL REFERENCES agent_versions(id) ON DELETE RESTRICT, ts timestamptz NOT NULL DEFAULT now(),
  user_id bigint REFERENCES users(id) ON DELETE RESTRICT, action text NOT NULL CHECK (action IN ('approve','reject','disable')), creator boolean NOT NULL DEFAULT false,
  note text NOT NULL CHECK (length(note) <= 500));
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON agent_decisions FOR EACH STATEMENT EXECUTE FUNCTION append_only();
-- The content of a version is fixed when it has been read; an approved one only becomes disabled, and nothing brings that or a rejected one back.
CREATE FUNCTION agent_version_fixed() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
  IF (NEW.definition_id, NEW.commit, NEW.submitted_org, NEW.submitted_by) IS DISTINCT FROM (OLD.definition_id, OLD.commit, OLD.submitted_org, OLD.submitted_by)
    OR OLD.content IS NOT NULL AND (NEW.content, NEW.sha256, NEW.name, NEW.creator, NEW.version, NEW.level) IS DISTINCT FROM (OLD.content, OLD.sha256, OLD.name, OLD.creator, OLD.version, OLD.level)
    OR NEW.state <> OLD.state AND (OLD.state, NEW.state) NOT IN (('submitted','checking'), ('submitted','rejected'), ('checking','waiting'), ('checking','rejected'), ('waiting','approved'), ('waiting','rejected'), ('approved','disabled'))
  THEN RAISE EXCEPTION 'a version of an agent does not change (%)', OLD.id; END IF;
  IF current_user = 'ontagio_app' AND NEW.state IN ('approved','disabled') THEN RAISE EXCEPTION 'only the staff decides about an agent (%)', OLD.id; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER fixed BEFORE UPDATE ON agent_versions FOR EACH ROW EXECUTE FUNCTION agent_version_fixed();

-- --- what belongs to one company
-- Money in millionths of a US dollar; prices per million tokens. Without a known price the limit is one of tokens.
CREATE TABLE model_connections(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  name text NOT NULL, kind text NOT NULL CHECK (kind IN ('anthropic','openai','simulated')), url text NOT NULL, model text NOT NULL,
  key text NOT NULL DEFAULT '', has_key boolean NOT NULL DEFAULT false,                 -- key: sealed with server.key, emptied when the connection is removed
  input_price bigint CHECK (input_price >= 0), output_price bigint CHECK (output_price >= 0),
  month_money bigint CHECK (month_money > 0), month_tokens bigint CHECK (month_tokens > 0), private_network boolean NOT NULL DEFAULT false,
  consent_by bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, consent_at timestamptz NOT NULL DEFAULT now(), consent_to text NOT NULL,
  removed_at timestamptz, UNIQUE (org_id, id),
  CHECK (input_price IS NOT NULL AND output_price IS NOT NULL AND month_money IS NOT NULL AND month_tokens IS NULL
      OR input_price IS NULL AND output_price IS NULL AND month_money IS NULL AND month_tokens IS NOT NULL));
-- One exact address inside, for example a model on this computer. Only a command on the server writes here.
CREATE TABLE allowed_models(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, host text NOT NULL, port int NOT NULL,
  added_at timestamptz NOT NULL DEFAULT now(), ended_at timestamptz);
CREATE TABLE agent_installs(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  version_id bigint NOT NULL REFERENCES agent_versions(id) ON DELETE RESTRICT, connection_id bigint NOT NULL,
  state text NOT NULL DEFAULT 'active' CHECK (state IN ('active','paused','removed')), why text NOT NULL DEFAULT '' CHECK (length(why) <= 500),
  tried_at timestamptz, accepted_by bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, accepted_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, id), FOREIGN KEY (org_id, connection_id) REFERENCES model_connections(org_id, id) ON DELETE RESTRICT);
CREATE TABLE agent_reports(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  version_id bigint NOT NULL REFERENCES agent_versions(id) ON DELETE RESTRICT, ts timestamptz NOT NULL DEFAULT now(), text text NOT NULL CHECK (length(text) BETWEEN 1 AND 1000));

ALTER TABLE soc_levels ADD COLUMN install_id bigint, ADD FOREIGN KEY (org_id, install_id) REFERENCES agent_installs(org_id, id) ON DELETE RESTRICT;
ALTER TABLE ticket_work ADD COLUMN person_only boolean NOT NULL DEFAULT true;           -- true: no agent works on it while it is on this level

-- An agent works only on its own level, only if it is approved, not paused, and was tried as it is now.
CREATE FUNCTION soc_agent_fits() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
  IF NEW.install_id IS NULL THEN RETURN NEW; END IF;
  IF NOT EXISTS (SELECT 1 FROM agent_installs i JOIN agent_versions v ON v.id = i.version_id JOIN model_connections c ON c.org_id = i.org_id AND c.id = i.connection_id
    WHERE i.org_id = NEW.org_id AND i.id = NEW.install_id AND i.state = 'active' AND i.tried_at IS NOT NULL AND v.state = 'approved' AND v.level = NEW.level AND c.removed_at IS NULL)
  THEN RAISE EXCEPTION 'this agent may not work on level %', NEW.level; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER agent_fits BEFORE INSERT OR UPDATE ON soc_levels FOR EACH ROW EXECUTE FUNCTION soc_agent_fits();
-- Another version or another model has not been tried.
CREATE FUNCTION agent_untried() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
  IF (NEW.version_id, NEW.connection_id) IS DISTINCT FROM (OLD.version_id, OLD.connection_id) THEN NEW.tried_at := NULL; END IF;
  IF OLD.state = 'removed' AND NEW.state <> 'removed' THEN RAISE EXCEPTION 'a removed agent does not come back (%)', OLD.id; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER untried BEFORE UPDATE ON agent_installs FOR EACH ROW EXECUTE FUNCTION agent_untried();

-- One row per question: what was reserved before asking, and the answer. No personal data: addresses and names are stand-ins ("address 1").
CREATE TABLE agent_runs(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, install_id bigint NOT NULL,
  version_id bigint NOT NULL REFERENCES agent_versions(id) ON DELETE RESTRICT, connection_id bigint NOT NULL, model text NOT NULL, simulated boolean NOT NULL,
  level text NOT NULL, ticket_id bigint, ticket_count bigint, sample text NOT NULL DEFAULT '',            -- a ticket, or the name of a sample
  asked_at timestamptz NOT NULL DEFAULT now(), deadline timestamptz NOT NULL, finished_at timestamptz, month date NOT NULL,
  reserved_money bigint NOT NULL CHECK (reserved_money >= 0), reserved_tokens bigint NOT NULL CHECK (reserved_tokens >= 0), money bigint CHECK (money >= 0), tokens bigint CHECK (tokens >= 0),
  state text NOT NULL DEFAULT 'asked' CHECK (state IN ('asked','answered','failed')), error text NOT NULL DEFAULT '',
  result text CHECK (result IN ('handle','false_alarm','pass_up','unsure')), confidence text CHECK (confidence IN ('low','medium','high')), priority text CHECK (priority IN ('low','medium','high','critical')),
  reason text, next_step text, evidence jsonb NOT NULL DEFAULT '[]',
  CHECK ((ticket_id IS NULL) <> (sample = '')), CHECK (state <> 'answered' OR result IS NOT NULL AND confidence IS NOT NULL AND priority IS NOT NULL AND reason IS NOT NULL AND next_step IS NOT NULL),
  UNIQUE (org_id, id), FOREIGN KEY (org_id, ticket_id) REFERENCES tickets(org_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (org_id, install_id) REFERENCES agent_installs(org_id, id) ON DELETE RESTRICT, FOREIGN KEY (org_id, connection_id) REFERENCES model_connections(org_id, id) ON DELETE RESTRICT);
CREATE INDEX agent_runs_month ON agent_runs(org_id, connection_id, month);
CREATE INDEX agent_runs_ticket ON agent_runs(org_id, ticket_id, id);
CREATE INDEX agent_runs_open ON agent_runs(deadline) WHERE state = 'asked';
-- What was sent, word for word, and who the stand-ins are. Deleted after 30 days; the stand-ins of a breach case stay with the case (sent is then empty).
CREATE TABLE agent_texts(
  org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, run_id bigint NOT NULL, ts timestamptz NOT NULL DEFAULT now(), sent text NOT NULL, names jsonb NOT NULL,
  PRIMARY KEY (org_id, run_id), FOREIGN KEY (org_id, run_id) REFERENCES agent_runs(org_id, id) ON DELETE RESTRICT);
CREATE INDEX agent_texts_ts ON agent_texts(ts);
-- The same for the questions of the release before.
GRANT UPDATE (sent) ON ai_calls TO ontagio_app;

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['agent_definitions','agent_versions','agent_decisions','model_connections','allowed_models','agent_installs','agent_reports','agent_runs','agent_texts'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON %I FROM PUBLIC', t);
  END LOOP;
  FOREACH t IN ARRAY ARRAY['model_connections','allowed_models','agent_installs','agent_reports','agent_runs','agent_texts'] LOOP
    EXECUTE format('CREATE POLICY one_org ON %I TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org())', t);
  END LOOP;
END $$;
GRANT SELECT, INSERT, UPDATE (key, has_key, month_money, month_tokens, removed_at) ON model_connections TO ontagio_app;
GRANT SELECT ON allowed_models TO ontagio_app;
GRANT SELECT, INSERT, UPDATE (version_id, connection_id, state, why, tried_at, accepted_by, accepted_at) ON agent_installs TO ontagio_app;
GRANT SELECT, INSERT ON agent_reports TO ontagio_app;
GRANT SELECT, INSERT, UPDATE (finished_at, money, tokens, state, error, result, confidence, priority, reason, next_step, evidence) ON agent_runs TO ontagio_app;
GRANT SELECT, INSERT, UPDATE (sent), DELETE ON agent_texts TO ontagio_app;

-- A company sees what is approved (or was, and is disabled now), and what it submitted itself. It can submit; it cannot approve.
CREATE POLICY one_org ON agent_versions FOR SELECT TO ontagio_app USING (current_org() IS NOT NULL AND (state IN ('approved','disabled') OR submitted_org = current_org()));
CREATE POLICY submit ON agent_versions FOR INSERT TO ontagio_app WITH CHECK (submitted_org = current_org() AND state = 'submitted' AND content IS NULL);
CREATE POLICY check_own ON agent_versions FOR UPDATE TO ontagio_app USING (submitted_org = current_org()) WITH CHECK (submitted_org = current_org() AND state IN ('checking','waiting','rejected'));
CREATE POLICY one_org ON agent_definitions FOR SELECT TO ontagio_app USING (current_org() IS NOT NULL);
CREATE POLICY submit ON agent_definitions FOR INSERT TO ontagio_app WITH CHECK (current_org() IS NOT NULL);
GRANT SELECT, INSERT ON agent_definitions TO ontagio_app;
GRANT SELECT, INSERT, UPDATE (content, sha256, name, creator, version, level, state, note, checked_at) ON agent_versions TO ontagio_app;

-- The staff: an admin reviews. Nobody of the staff sees keys, connections, runs or texts of a company.
CREATE POLICY staff_reads ON agent_definitions FOR SELECT TO ontagio_staff USING ((SELECT staff_role()) = 'admin');
CREATE POLICY staff_reads ON agent_versions FOR SELECT TO ontagio_staff USING ((SELECT staff_role()) = 'admin');
CREATE POLICY staff_decides ON agent_versions FOR UPDATE TO ontagio_staff USING ((SELECT staff_role()) = 'admin') WITH CHECK ((SELECT staff_role()) = 'admin' AND state IN ('approved','rejected','disabled'));
CREATE POLICY staff_reads ON agent_decisions FOR SELECT TO ontagio_staff USING ((SELECT staff_role()) = 'admin');
CREATE POLICY staff_decides ON agent_decisions FOR INSERT TO ontagio_staff WITH CHECK ((SELECT staff_role()) = 'admin' AND user_id = current_staff());
CREATE POLICY staff_reads ON agent_reports FOR SELECT TO ontagio_staff USING ((SELECT staff_role()) = 'admin');
GRANT SELECT ON agent_definitions, agent_versions, agent_decisions TO ontagio_staff;
GRANT UPDATE (state, note, reviewed_at) ON agent_versions TO ontagio_staff;
GRANT INSERT (version_id, user_id, action, creator, note) ON agent_decisions TO ontagio_staff;
GRANT SELECT (id, version_id, ts, text) ON agent_reports TO ontagio_staff;

-- The clock that finds runs that never ended asks for all companies.
CREATE POLICY clock ON agent_runs FOR SELECT TO ontagio_login USING (true);
GRANT SELECT (id, org_id, deadline, state) ON agent_runs TO ontagio_login;

-- 0005: the work of an AI (app.part = 'ai') may only raise a stage. The same for everything that decides about agents and people.
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['soc_levels','model_connections','agent_installs','agent_versions','agent_definitions','agent_reports','mcp_tokens','orgs','users','agents','responses','alert_settings'] LOOP
    EXECUTE format('CREATE TRIGGER ai_limits BEFORE INSERT OR UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION ai_limits()', t);
  END LOOP;
END $$;
