-- Inviting, deactivating and erasing people (people.py). This file runs right after 0001 on a new database: it must not use later tables.
-- joined_at NULL: invited, and has not chosen a password yet. Such an account counts for nothing: no alerts, no approvals.
ALTER TABLE users ADD COLUMN joined_at timestamptz DEFAULT now(), ADD CHECK (joined_at IS NOT NULL OR pw = '');
GRANT SELECT (joined_at) ON users TO ontagio_app;
CREATE INDEX auth_log_org ON auth_log(org_id, action, ts);

-- An erased person has nothing left but the number, the company, the role and the dates; and that is final.
ALTER TABLE users ADD CHECK (erased_at IS NULL OR (name = 'Deleted user' AND email = 'deleted-' || id AND pw = '' AND layout IS NULL
  AND totp = '' AND totp_new = '' AND totp_step = 0 AND setup = '' AND setup_until IS NULL));
CREATE FUNCTION erased_is_final() RETURNS trigger LANGUAGE plpgsql
  AS $$ BEGIN IF OLD.erased_at IS NOT NULL THEN RAISE EXCEPTION 'erased for good: user %', OLD.id; END IF; RETURN NEW; END $$;
CREATE TRIGGER erased_is_final BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION erased_is_final();
