-- What a person, or a whole company, leaves waiting in the alerts and in the response console when it is deactivated (people.py).
GRANT UPDATE (name) ON mcp_tokens TO ontagio_login;         -- erasing: the name of a key may be the name of a person

ALTER TABLE responses DROP CONSTRAINT responses_status_check, ADD CONSTRAINT responses_status_check CHECK (status IN ('waiting','simulated','refused','expired','withdrawn'));
ALTER TABLE response_history DROP CONSTRAINT response_history_step_check, DROP CONSTRAINT response_history_check,
  ADD CONSTRAINT response_history_step_check CHECK (step IN ('request','approve','refuse','expire','withdraw')),
  ADD CONSTRAINT response_history_check CHECK (step = 'withdraw' OR (step = 'expire') = (user_id IS NULL));        -- withdraw without a number: a local command

-- There was somebody else who could approve when it was asked for. Then it stays that way, also if that person is deactivated afterwards.
-- The console cannot change it later. true for rows from before: the safe side.
ALTER TABLE responses ADD COLUMN needs_second boolean NOT NULL DEFAULT true, ADD CHECK (NOT (needs_second AND self_approved)) NOT VALID;

-- Deactivation is one transaction of the sign-in role, which has no right to these tables and gets none: only this function, for one company.
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['alert_sends','alert_settings','ai_settings','responses','response_history'] LOOP
    EXECUTE format('CREATE POLICY leaving ON %I TO ontagio_owner USING (org_id = current_org()) WITH CHECK (org_id = current_org())', t);
  END LOOP;
END $$;

-- people NULL: the whole company. who: the number of who does it, NULL for a local command. Returns what the audit must say.
-- The caller holds the company's lock (7002), so nobody asks for or decides on a response meanwhile. alert_sends before alert_settings, as in alerts.py.
CREATE FUNCTION stop_waiting(company bigint, people bigint[], who bigint) RETURNS TABLE(what text, response bigint, kind text)
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE linked boolean; r record; BEGIN
  PERFORM set_config('app.org_id', company::text, true);
  PERFORM pg_advisory_xact_lock(7044, company::int);
  -- the linked chat is private and belongs to whoever made its code: it leaves with that person
  linked := EXISTS(SELECT 1 FROM alert_settings s WHERE s.org_id = company AND s.chat <> '' AND (people IS NULL OR s.code_by = ANY(people)));
  UPDATE alert_sends a SET state = 'skipped', done = now() WHERE a.org_id = company AND a.state = 'waiting'
    AND (people IS NULL OR a.user_id = ANY(people) OR linked AND a.channel = 'telegram');
  UPDATE alert_settings s SET chat = '', linked_at = NULL, code = '', code_until = NULL, code_by = NULL, email_on = s.email_on AND people IS NOT NULL
    WHERE s.org_id = company AND (people IS NULL OR s.code_by = ANY(people));
  IF linked THEN RETURN QUERY SELECT 'telegram', NULL::bigint, NULL::text; END IF;
  IF people IS NULL THEN UPDATE ai_settings s SET enabled = false WHERE s.org_id = company AND s.enabled; END IF;
  FOR r IN UPDATE responses x SET status = 'withdrawn' WHERE x.org_id = company AND x.status = 'waiting' AND (people IS NULL OR x.requested_by = ANY(people)) RETURNING x.* LOOP
    INSERT INTO response_history(org_id, response_id, user_id, step, hash) VALUES (company, r.id, who, 'withdraw', r.hash);
    RETURN QUERY SELECT 'response', r.number::bigint, r.action::text;
  END LOOP;
END $$;
REVOKE ALL ON FUNCTION stop_waiting(bigint, bigint[], bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION stop_waiting(bigint, bigint[], bigint) TO ontagio_login;

-- Before a company is deactivated somebody must know that a 72-hour clock is running. A number and a time; nothing of the cases themselves.
CREATE POLICY leaving ON incidents FOR SELECT TO ontagio_owner USING (org_id = current_org());
CREATE FUNCTION cases_left(company bigint, OUT n bigint, OUT aware_at timestamptz)
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$ BEGIN
  PERFORM set_config('app.org_id', company::text, true);
  SELECT count(*), min(i.aware_at) INTO n, aware_at FROM incidents i WHERE i.org_id = company AND i.status IN ('open','approved');
END $$;
REVOKE ALL ON FUNCTION cases_left(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION cases_left(bigint) TO ontagio_login;
