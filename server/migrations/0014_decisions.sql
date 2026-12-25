-- "Breach" and "risk" on a ticket are decisions of a person of the company. In the console's role only such a person may replace them, or close
-- a ticket that has one. db.acting() writes the number of the person into app.user_id; rules, AI and all other work in the background have none.
-- (The staff has staff_limits() in 0010; no other role of a program may change tickets.)
CREATE FUNCTION decided_by_a_person() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
  IF current_user <> 'ontagio_app' OR OLD.verdict NOT IN ('breach','risk') THEN RETURN NEW; END IF;
  IF NEW.verdict = OLD.verdict AND (NEW.stage = OLD.stage OR NEW.stage <> 'closed') THEN RETURN NEW; END IF;
  IF EXISTS (SELECT 1 FROM users u WHERE u.id = NULLIF(current_setting('app.user_id', true), '')::bigint AND u.org_id = NEW.org_id
    AND u.role = 'customer' AND u.deactivated_at IS NULL) THEN RETURN NEW; END IF;
  RAISE EXCEPTION 'only a person of the company may change this decision: %', OLD.number;
END $$;
CREATE TRIGGER decided_by_a_person BEFORE UPDATE ON tickets FOR EACH ROW EXECUTE FUNCTION decided_by_a_person();
