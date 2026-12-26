-- The owner's own account: every feature that exists, no payment. There is at most one. No role that the web app or the staff app uses
-- can write here: only the local command `ontagio internal-account`, which works as the superuser of this private cluster.
CREATE TABLE internal_account(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, since timestamptz NOT NULL DEFAULT now(), ended_at timestamptz);
CREATE UNIQUE INDEX internal_account_one ON internal_account((true)) WHERE ended_at IS NULL;
ALTER TABLE internal_account ENABLE ROW LEVEL SECURITY;
ALTER TABLE internal_account FORCE ROW LEVEL SECURITY;
REVOKE ALL ON internal_account FROM PUBLIC;
CREATE POLICY one_org ON internal_account FOR SELECT TO ontagio_app USING (org_id = current_org());
CREATE POLICY sign_in ON internal_account FOR SELECT TO ontagio_login USING (true);
GRANT SELECT ON internal_account TO ontagio_app, ontagio_login;
