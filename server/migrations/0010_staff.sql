-- The app of Ontagio's own staff (staff.py). It runs before 0011 and 0012 on a new database: it must not use their tables.
-- ontagio_staff (made by pg.py) sees nothing until a transaction says who is acting (app.staff_id), and then only what that
-- person may see at that moment. To write, the transaction must also name one company (app.org_id).
GRANT USAGE ON SCHEMA public TO ontagio_staff;
DO $$ BEGIN EXECUTE format('GRANT CONNECT ON DATABASE %I TO ontagio_staff', current_database()); END $$;

-- A session, and a sign-in in progress, belong to one of the two apps. seen: the last time the person did something (staff only).
ALTER TABLE sessions ADD COLUMN app text NOT NULL DEFAULT 'console' CHECK (app IN ('console','staff')), ADD COLUMN seen timestamptz NOT NULL DEFAULT now();
ALTER TABLE challenges ADD COLUMN app text NOT NULL DEFAULT 'console' CHECK (app IN ('console','staff'));
CREATE FUNCTION right_app() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
  IF (SELECT u.role IN ('staff','operator','admin') FROM users u WHERE u.id = NEW.user_id) IS DISTINCT FROM (NEW.app = 'staff') THEN
    RAISE EXCEPTION 'this account does not belong to the app %', NEW.app;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER right_app BEFORE INSERT ON sessions FOR EACH ROW EXECUTE FUNCTION right_app();
CREATE TRIGGER right_app BEFORE INSERT ON challenges FOR EACH ROW EXECUTE FUNCTION right_app();

-- Until now somebody of the staff could make a key for an AI in the console. Those end here. (The owner is under the row rules too.)
ALTER TABLE mcp_tokens NO FORCE ROW LEVEL SECURITY;
ALTER TABLE users NO FORCE ROW LEVEL SECURITY;
UPDATE mcp_tokens t SET revoked = now() FROM users u WHERE u.id = t.user_id AND u.role IN ('staff','operator','admin') AND t.revoked IS NULL;
ALTER TABLE users FORCE ROW LEVEL SECURITY;
ALTER TABLE mcp_tokens FORCE ROW LEVEL SECURITY;

-- Which company a person of the staff may look into. An assignment ends; it is never deleted and never comes back (a new row does).
-- ended_by NULL: a local command ended it.
CREATE TABLE staff_assignments(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, assigned_by bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  assigned_at timestamptz NOT NULL DEFAULT now(), ended_at timestamptz, ended_by bigint REFERENCES users(id) ON DELETE RESTRICT,
  UNIQUE(org_id, id), CHECK (ended_by IS NULL OR ended_at IS NOT NULL));
CREATE UNIQUE INDEX staff_assignments_open ON staff_assignments(org_id, user_id) WHERE ended_at IS NULL;
CREATE INDEX staff_assignments_user ON staff_assignments(user_id) WHERE ended_at IS NULL;
CREATE FUNCTION ended_is_final() RETURNS trigger LANGUAGE plpgsql
  AS $$ BEGIN IF OLD.ended_at IS NOT NULL THEN RAISE EXCEPTION 'this assignment has ended: %', OLD.id; END IF; RETURN NEW; END $$;
CREATE TRIGGER ended_is_final BEFORE UPDATE ON staff_assignments FOR EACH ROW EXECUTE FUNCTION ended_is_final();
CREATE TRIGGER append_only BEFORE DELETE OR TRUNCATE ON staff_assignments FOR EACH STATEMENT EXECUTE FUNCTION append_only();

-- What the staff writes on a ticket. The customer reads it.
CREATE TABLE ticket_comments(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  ticket_id bigint NOT NULL, user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, ts timestamptz NOT NULL DEFAULT now(),
  text text NOT NULL CHECK (length(text) BETWEEN 1 AND 2000),
  FOREIGN KEY (org_id, ticket_id) REFERENCES tickets(org_id, id) ON DELETE RESTRICT);
CREATE INDEX ticket_comments_ticket ON ticket_comments(org_id, ticket_id);
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON ticket_comments FOR EACH STATEMENT EXECUTE FUNCTION append_only();
CREATE INDEX audit_staff_view ON audit(org_id, user_id, ts) WHERE action = 'staff.view';

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['staff_assignments','ticket_comments'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON %I FROM PUBLIC', t);
  END LOOP;
END $$;

-- Who is acting, and what that person may see now. The two functions belong to the owner, because the staff role must not read
-- passwords or set the rules it is checked by. No row: nobody, or no longer active.
CREATE FUNCTION current_staff() RETURNS bigint LANGUAGE sql STABLE
  AS $$ SELECT nullif(current_setting('app.staff_id', true), '')::bigint $$;
CREATE POLICY staff_check ON users FOR SELECT TO ontagio_owner USING (role IN ('staff','operator','admin'));
CREATE POLICY staff_check ON orgs FOR SELECT TO ontagio_owner USING (true);
CREATE POLICY staff_check ON staff_assignments FOR SELECT TO ontagio_owner USING (true);
CREATE FUNCTION staff_role() RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT u.role FROM users u JOIN orgs o ON o.id = u.org_id WHERE u.id = current_staff() AND u.role IN ('staff','operator','admin')
    AND u.deactivated_at IS NULL AND u.joined_at IS NOT NULL AND o.deactivated_at IS NULL $$;
-- The companies whose tickets, agents and events this person may read: an operator all active ones; staff, and an admin too, only
-- those assigned. With app.org_id only that one.
CREATE FUNCTION staff_companies() RETURNS SETOF bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT o.id FROM orgs o, (SELECT staff_role() AS role) me WHERE o.deactivated_at IS NULL AND (current_org() IS NULL OR o.id = current_org())
    AND (me.role = 'operator' OR me.role IN ('staff','admin')
      AND EXISTS(SELECT 1 FROM staff_assignments a WHERE a.org_id = o.id AND a.user_id = current_staff() AND a.ended_at IS NULL)) $$;
REVOKE ALL ON FUNCTION current_staff(), staff_role(), staff_companies() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION current_staff(), staff_role(), staff_companies() TO ontagio_staff;

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['tickets','agents','events','ticket_comments'] LOOP
    EXECUTE format('CREATE POLICY staff_reads ON %I FOR SELECT TO ontagio_staff USING (org_id IN (SELECT staff_companies()))', t);
  END LOOP;
END $$;
CREATE POLICY staff_reads ON incidents FOR SELECT TO ontagio_staff USING ((SELECT staff_role()) = 'operator' AND org_id IN (SELECT staff_companies()));
-- An admin manages people and companies, and for that needs their names; not what happens in the companies.
CREATE POLICY staff_reads ON orgs FOR SELECT TO ontagio_staff USING ((SELECT staff_role()) = 'admin' OR id IN (SELECT staff_companies()));
CREATE POLICY staff_reads ON users FOR SELECT TO ontagio_staff USING ((SELECT staff_role()) = 'admin' OR (SELECT staff_role()) IS NOT NULL AND role IN ('staff','operator','admin'));
CREATE POLICY staff_reads ON staff_assignments FOR SELECT TO ontagio_staff USING ((SELECT staff_role()) = 'admin' OR (SELECT staff_role()) IS NOT NULL AND user_id = current_staff());
CREATE POLICY staff_reads ON alert_sends FOR SELECT TO ontagio_staff USING ((SELECT staff_role()) = 'admin' AND state = 'failed');
-- Of the records of a company only one's own lines, to know what was already written down.
CREATE POLICY staff_reads ON audit FOR SELECT TO ontagio_staff USING ((SELECT staff_role()) IS NOT NULL AND user_id = current_staff() AND org_id = current_org());
CREATE POLICY staff_writes ON audit FOR INSERT TO ontagio_staff WITH CHECK (user_id = current_staff() AND org_id = current_org()
  AND ((SELECT staff_role()) = 'admin' OR org_id IN (SELECT staff_companies())));
CREATE POLICY staff_writes ON ticket_comments FOR INSERT TO ontagio_staff WITH CHECK (user_id = current_staff() AND org_id = current_org() AND org_id IN (SELECT staff_companies()));
CREATE POLICY staff_writes ON tickets FOR UPDATE TO ontagio_staff USING (org_id = current_org() AND org_id IN (SELECT staff_companies()))
  WITH CHECK (org_id = current_org() AND org_id IN (SELECT staff_companies()));

-- Only what the pages show. Not here: passwords, app secrets, codes, sessions, tokens of agents and of the customer's AI, the DPO contact,
-- the sign-in log, the case history, responses, settings of alerts and AI.
GRANT SELECT (id, org_id, agent_id, number, rule, severity, stage, verdict, count, first_ts, last_ts, data, closed_by, closed_at),
  UPDATE (stage, verdict, closed_by, closed_at) ON tickets TO ontagio_staff;
GRANT SELECT (id, org_id, name, platform, created, last_seen, version, snapshot, revoked) ON agents TO ontagio_staff;
GRANT SELECT (id, org_id, agent_id, ts, kind, service, src_ip, suspicious, data) ON events TO ontagio_staff;
GRANT SELECT (id, org_id, ticket_id, number, status, aware_at, created, fields, approved_at, notified_at, dismiss_reason) ON incidents TO ontagio_staff;
GRANT SELECT (id, slug, name, plan, created, deactivated_at) ON orgs TO ontagio_staff;
GRANT SELECT (id, org_id, email, name, role, created, joined_at, deactivated_at, erased_at) ON users TO ontagio_staff;
GRANT SELECT ON staff_assignments, ticket_comments TO ontagio_staff;
GRANT INSERT (org_id, ticket_id, user_id, text) ON ticket_comments TO ontagio_staff;
GRANT SELECT (id, org_id, state, done) ON alert_sends TO ontagio_staff;
GRANT SELECT (id, org_id, ts, user_id, actor, action, target, details), INSERT (org_id, actor, user_id, action, target, details) ON audit TO ontagio_staff;

-- Assigning, and ending it when a person or a company is deactivated, is done by people.py in the sign-in role, like the rest there.
CREATE POLICY sign_in ON staff_assignments TO ontagio_login USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE (ended_at, ended_by) ON staff_assignments TO ontagio_login;
CREATE POLICY one_org ON ticket_comments TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org());
GRANT SELECT ON ticket_comments TO ontagio_app;

-- On a ticket the staff can do two things: raise it to a person (L3), or close it in the own name. Whether something is a risk or a breach is
-- the company's decision: the staff can neither say so nor close a ticket about which the company has said it.
CREATE FUNCTION staff_limits() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
  IF current_user <> 'ontagio_staff' THEN RETURN NEW; END IF;
  IF OLD.stage IN ('L1','L2') AND NEW.stage = 'L3' AND (NEW.verdict, NEW.closed_by, NEW.closed_at) IS NOT DISTINCT FROM (OLD.verdict, OLD.closed_by, OLD.closed_at) THEN RETURN NEW; END IF;
  IF OLD.stage <> 'closed' AND OLD.verdict = '' AND NEW.stage = 'closed' AND NEW.verdict IN ('resolved','false_positive')
    AND NEW.closed_by = current_staff() AND NEW.closed_at IS NOT NULL THEN RETURN NEW; END IF;
  RAISE EXCEPTION 'the staff may only raise or close a ticket: %', OLD.number;
END $$;
CREATE TRIGGER staff_limits BEFORE UPDATE ON tickets FOR EACH ROW EXECUTE FUNCTION staff_limits();
