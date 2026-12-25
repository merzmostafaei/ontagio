-- Read-only access for a customer's own AI (MCP).
CREATE TABLE mcp_tokens(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, name text NOT NULL, token text UNIQUE NOT NULL,      -- only the hash
  created timestamptz NOT NULL DEFAULT now(), expires timestamptz NOT NULL, last_used timestamptz, revoked timestamptz,
  UNIQUE(org_id, id), CHECK (expires <= created + interval '365 days'));
CREATE INDEX mcp_tokens_user ON mcp_tokens(user_id);
-- One row per tool call. It has its own table: an AI makes many calls, and in `audit` they would push out what people did.
CREATE TABLE mcp_calls(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  token_id bigint NOT NULL, ts timestamptz NOT NULL DEFAULT now(), tool text NOT NULL,
  result text NOT NULL CHECK (result IN ('ok','not_found','bad_arguments','unknown_tool','too_many','error')),
  FOREIGN KEY (org_id, token_id) REFERENCES mcp_tokens(org_id, id) ON DELETE RESTRICT);
CREATE INDEX mcp_calls_org ON mcp_calls(org_id, id);
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON mcp_calls FOR EACH STATEMENT EXECUTE FUNCTION append_only();

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['mcp_tokens','mcp_calls'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON %I FROM PUBLIC', t);
    EXECUTE format('CREATE POLICY one_org ON %I TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org())', t);
  END LOOP;
END $$;
-- The company is not known until the token is found.
CREATE POLICY sign_in ON mcp_tokens TO ontagio_login USING (true) WITH CHECK (true);

GRANT SELECT (id, org_id, user_id, name, created, expires, last_used, revoked), UPDATE (revoked) ON mcp_tokens TO ontagio_app;     -- not the hash
GRANT SELECT, INSERT ON mcp_calls TO ontagio_app;
GRANT SELECT, INSERT, UPDATE (last_used, revoked) ON mcp_tokens TO ontagio_login;
