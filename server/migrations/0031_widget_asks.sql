-- parkable
-- A person asks their model about one widget of the panel (server/ontagio/asks.py). Only additions.
-- One row per question, like agent_duties: what was reserved before asking, what was sent, and the answer. The texts are emptied after 30 days.
CREATE TABLE widget_asks(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT, user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  connection_id bigint NOT NULL, model text NOT NULL, simulated boolean NOT NULL, widget text NOT NULL CHECK (length(widget) <= 20), question text NOT NULL DEFAULT '' CHECK (length(question) <= 500),
  asked_at timestamptz NOT NULL DEFAULT now(), deadline timestamptz NOT NULL, finished_at timestamptz, month date NOT NULL,
  reserved_money bigint NOT NULL CHECK (reserved_money >= 0), reserved_tokens bigint NOT NULL CHECK (reserved_tokens >= 0), money bigint CHECK (money >= 0), tokens bigint CHECK (tokens >= 0),
  state text NOT NULL DEFAULT 'asked' CHECK (state IN ('asked','answered','failed')), error text NOT NULL DEFAULT '', answer jsonb, sent text NOT NULL DEFAULT '', names jsonb NOT NULL DEFAULT '{}',
  UNIQUE (org_id, id), FOREIGN KEY (org_id, connection_id) REFERENCES model_connections(org_id, id) ON DELETE RESTRICT);
CREATE INDEX widget_asks_month ON widget_asks(org_id, connection_id, month);
CREATE INDEX widget_asks_last ON widget_asks(org_id, widget, id);
ALTER TABLE widget_asks ENABLE ROW LEVEL SECURITY;
ALTER TABLE widget_asks FORCE ROW LEVEL SECURITY;
REVOKE ALL ON widget_asks FROM PUBLIC;
CREATE POLICY one_org ON widget_asks TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org());
GRANT SELECT, INSERT, UPDATE (question, finished_at, money, tokens, state, error, answer, sent, names) ON widget_asks TO ontagio_app;
CREATE TRIGGER ai_limits BEFORE INSERT OR UPDATE ON widget_asks FOR EACH ROW EXECUTE FUNCTION ai_limits();
