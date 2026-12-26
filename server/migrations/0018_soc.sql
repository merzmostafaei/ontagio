-- parkable
-- Who works on which level of the alerts (soc.py). Only additions: an earlier release goes on with this database, see pg.park().
ALTER TABLE users DROP CONSTRAINT users_role_check, ADD CONSTRAINT users_role_check CHECK (role IN ('customer','analyst','viewer','staff','operator','admin'));

-- What a program noticed about an open alert: 'recovered'. It closes nothing; a person confirms it. Emptied when the same thing happens again.
ALTER TABLE tickets ADD COLUMN hint text NOT NULL DEFAULT '' CHECK (hint IN ('','recovered'));

-- The person of a level. No row, or somebody who left or only looks now: the first person of the company who decides, see soc_person().
CREATE TABLE soc_levels(
  org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, level text NOT NULL CHECK (level IN ('L1','L2','L3')),
  user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, changed_by bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  changed_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (org_id, level));
-- An alert that somebody took or was given, or that needs a person (user_id NULL: the person of the level). It counts while the alert is on this level.
CREATE TABLE ticket_work(
  org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, ticket_id bigint NOT NULL, level text NOT NULL CHECK (level IN ('L1','L2','L3')),
  user_id bigint REFERENCES users(id) ON DELETE RESTRICT, reason text NOT NULL DEFAULT '' CHECK (length(reason) <= 500), since timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (org_id, ticket_id), FOREIGN KEY (org_id, ticket_id) REFERENCES tickets(org_id, id) ON DELETE RESTRICT);
CREATE TABLE handovers(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, ticket_id bigint NOT NULL,
  ts timestamptz NOT NULL DEFAULT now(), actor text NOT NULL, by_user bigint REFERENCES users(id) ON DELETE RESTRICT,
  from_level text NOT NULL, to_level text NOT NULL, to_user bigint REFERENCES users(id) ON DELETE RESTRICT, reason text NOT NULL CHECK (length(reason) <= 500),
  FOREIGN KEY (org_id, ticket_id) REFERENCES tickets(org_id, id) ON DELETE RESTRICT);
CREATE INDEX handovers_ticket ON handovers(org_id, ticket_id, id);
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON handovers FOR EACH STATEMENT EXECUTE FUNCTION append_only();

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['soc_levels','ticket_work','handovers'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON %I FROM PUBLIC', t);
    EXECUTE format('CREATE POLICY one_org ON %I TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org())', t);
  END LOOP;
END $$;
GRANT SELECT, INSERT, UPDATE ON soc_levels, ticket_work TO ontagio_app;
GRANT SELECT, INSERT ON handovers TO ontagio_app;

-- Runs with the rights of the caller, so it only finds people of the current company.
CREATE FUNCTION soc_person(org bigint, lvl text) RETURNS bigint LANGUAGE sql STABLE AS $$
  SELECT COALESCE(
    (SELECT u.id FROM soc_levels s JOIN users u ON u.id = s.user_id AND u.org_id = s.org_id WHERE s.org_id = org AND s.level = lvl
      AND u.role IN ('customer','analyst') AND u.deactivated_at IS NULL AND u.joined_at IS NOT NULL),
    (SELECT u.id FROM users u WHERE u.org_id = org AND u.role = 'customer' AND u.deactivated_at IS NULL AND u.joined_at IS NOT NULL ORDER BY u.id LIMIT 1)) $$;
REVOKE ALL ON FUNCTION soc_person(bigint, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION soc_person(bigint, text) TO ontagio_app;

-- 0014, with the new role: an analyst may close an alert marked as risk. Whether something is a breach stays with those who decide.
CREATE OR REPLACE FUNCTION decided_by_a_person() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
  IF current_user <> 'ontagio_app' OR OLD.verdict NOT IN ('breach','risk') THEN RETURN NEW; END IF;
  IF NEW.verdict = OLD.verdict AND (NEW.stage = OLD.stage OR NEW.stage <> 'closed') THEN RETURN NEW; END IF;
  IF EXISTS (SELECT 1 FROM users u WHERE u.id = NULLIF(current_setting('app.user_id', true), '')::bigint AND u.org_id = NEW.org_id
    AND (u.role = 'customer' OR u.role = 'analyst' AND OLD.verdict = 'risk' AND NEW.verdict <> 'breach') AND u.deactivated_at IS NULL) THEN RETURN NEW; END IF;
  RAISE EXCEPTION 'only a person of the company may change this decision: %', OLD.number;
END $$;

-- An analyst makes no breach cases and no keys, whatever the program above (also an earlier release) says.
CREATE FUNCTION not_for_analysts() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE who bigint; BEGIN
  who := CASE TG_TABLE_NAME WHEN 'mcp_tokens' THEN (to_jsonb(NEW)->>'user_id')::bigint ELSE NULLIF(current_setting('app.user_id', true), '')::bigint END;
  IF EXISTS (SELECT 1 FROM users u WHERE u.id = who AND u.role = 'analyst') THEN RAISE EXCEPTION 'an analyst may not do this (%)', TG_TABLE_NAME; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER not_for_analysts BEFORE INSERT ON mcp_tokens FOR EACH ROW EXECUTE FUNCTION not_for_analysts();
CREATE TRIGGER not_for_analysts BEFORE INSERT OR UPDATE ON incidents FOR EACH ROW EXECUTE FUNCTION not_for_analysts();
