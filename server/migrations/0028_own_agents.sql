-- parkable
-- An agent that a company makes for itself: the person says in own words what it should do, their model writes the settings (builder.py). Only additions.
-- It has the same closed form as every other agent, and it is private: no other company and nobody of the staff sees it, and it never gets into the catalog.
ALTER TABLE agent_versions DROP CONSTRAINT agent_versions_state_check, ADD CONSTRAINT agent_versions_state_check
  CHECK (state IN ('submitted','checking','waiting','approved','rejected','disabled','private'));
ALTER TABLE agent_versions ADD CONSTRAINT private_is_whole CHECK (state <> 'private' OR content IS NOT NULL AND level IS NOT NULL AND name <> '' AND version <> '' AND sha256 <> '' AND submitted_org IS NOT NULL);

-- As in 0019, with one more step: checking -> private, and that is the end. Only a definition "own:..." can be private, and such a one can be nothing else.
CREATE OR REPLACE FUNCTION agent_version_fixed() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
  IF (NEW.definition_id, NEW.commit, NEW.submitted_org, NEW.submitted_by) IS DISTINCT FROM (OLD.definition_id, OLD.commit, OLD.submitted_org, OLD.submitted_by)
    OR OLD.content IS NOT NULL AND (NEW.content, NEW.sha256, NEW.name, NEW.creator, NEW.version, NEW.level) IS DISTINCT FROM (OLD.content, OLD.sha256, OLD.name, OLD.creator, OLD.version, OLD.level)
    OR NEW.state <> OLD.state AND (OLD.state, NEW.state) NOT IN (('submitted','checking'), ('submitted','rejected'), ('checking','waiting'), ('checking','rejected'), ('checking','private'), ('waiting','approved'), ('waiting','rejected'), ('approved','disabled'))
  THEN RAISE EXCEPTION 'a version of an agent does not change (%)', OLD.id; END IF;
  IF NEW.state <> OLD.state AND NEW.state IN ('waiting','private')
    AND (NEW.state = 'private') <> EXISTS (SELECT 1 FROM agent_definitions d WHERE d.id = NEW.definition_id AND d.repo LIKE 'own:%')
  THEN RAISE EXCEPTION 'only an own agent is private (%)', OLD.id; END IF;
  IF current_user = 'ontagio_app' AND NEW.state IN ('approved','disabled') THEN RAISE EXCEPTION 'only the staff decides about an agent (%)', OLD.id; END IF;
  RETURN NEW;
END $$;
ALTER POLICY check_own ON agent_versions WITH CHECK (submitted_org = current_org() AND state IN ('checking','waiting','rejected','private'));
CREATE POLICY not_private ON agent_versions AS RESTRICTIVE TO ontagio_staff USING ((SELECT staff_role()) IS NOT NULL AND state <> 'private');

-- A private one works only for its own company: a row that this company cannot see does not count here.
CREATE OR REPLACE FUNCTION soc_agent_fits() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
  IF NEW.install_id IS NULL THEN RETURN NEW; END IF;
  IF NOT EXISTS (SELECT 1 FROM agent_installs i JOIN agent_versions v ON v.id = i.version_id JOIN model_connections c ON c.org_id = i.org_id AND c.id = i.connection_id
    WHERE i.org_id = NEW.org_id AND i.id = NEW.install_id AND i.state = 'active' AND i.tried_at IS NOT NULL AND (v.state = 'approved' OR v.state = 'private' AND v.submitted_org = NEW.org_id)
      AND v.level = NEW.level AND c.removed_at IS NULL)
  THEN RAISE EXCEPTION 'this agent may not work on level %', NEW.level; END IF;
  RETURN NEW;
END $$;

-- One row per wish: what was reserved before asking, and what the model wrote. wish and answer are emptied after 30 days.
CREATE TABLE agent_builds(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  connection_id bigint NOT NULL, model text NOT NULL, level text NOT NULL CHECK (level IN ('L1','L2','L3')), wish text NOT NULL CHECK (length(wish) <= 2000),
  asked_at timestamptz NOT NULL DEFAULT now(), deadline timestamptz NOT NULL, finished_at timestamptz, month date NOT NULL,
  reserved_money bigint NOT NULL CHECK (reserved_money >= 0), reserved_tokens bigint NOT NULL CHECK (reserved_tokens >= 0), money bigint CHECK (money >= 0), tokens bigint CHECK (tokens >= 0),
  state text NOT NULL DEFAULT 'asked' CHECK (state IN ('asked','answered','failed','made')), error text NOT NULL DEFAULT '', answer jsonb,
  UNIQUE (org_id, id), FOREIGN KEY (org_id, connection_id) REFERENCES model_connections(org_id, id) ON DELETE RESTRICT);
CREATE INDEX agent_builds_month ON agent_builds(org_id, connection_id, month);
ALTER TABLE agent_builds ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_builds FORCE ROW LEVEL SECURITY;
REVOKE ALL ON agent_builds FROM PUBLIC;
CREATE POLICY one_org ON agent_builds TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org());
GRANT SELECT, INSERT, UPDATE (wish, finished_at, money, tokens, state, error, answer) ON agent_builds TO ontagio_app;
CREATE TRIGGER ai_limits BEFORE INSERT OR UPDATE ON agent_builds FOR EACH ROW EXECUTE FUNCTION ai_limits();
