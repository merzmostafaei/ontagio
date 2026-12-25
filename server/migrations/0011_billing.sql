-- Plans and payment (billing.py). Money in whole cents. No card data, no name and no address is ever stored here.
-- The company of a payment is found by the reference of its checkout, before a company is set, so ontagio_login does all the
-- writing (it is also the only role that may change orgs.plan). ontagio_app only looks, at one company.

-- What a person asked to pay for: a payment message counts only if it matches one of these. ref goes to the provider and comes back.
CREATE TABLE billing_checkouts(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, ref text UNIQUE NOT NULL,
  plan text NOT NULL CHECK (plan IN ('basico','aepd','dora')), amount bigint NOT NULL CHECK (amount > 0),
  currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  created timestamptz NOT NULL DEFAULT now(), expires timestamptz NOT NULL, UNIQUE(org_id, id));

-- Every verified message of the provider, once. org_id NULL: it names no checkout of ours. plan, amount and currency are what the
-- message said, also when that was wrong. result: what it did when it arrived. The state of a company is always worked out again from
-- all its messages in the order of `at` (settle in billing.py), except those with the result mismatch.
CREATE TABLE billing_events(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, org_id bigint REFERENCES orgs(id) ON DELETE RESTRICT,
  checkout_id bigint, event text UNIQUE NOT NULL, type text NOT NULL CHECK (type IN ('payment.succeeded','payment.failed','subscription.ended')),
  at timestamptz NOT NULL, period_end timestamptz, plan text NOT NULL, amount bigint NOT NULL, currency text NOT NULL,
  result text NOT NULL CHECK (result IN ('applied','old','ended','mismatch','unknown_checkout','second_payment','not_current')),
  received timestamptz NOT NULL DEFAULT now(), CHECK ((type = 'payment.succeeded') = (period_end IS NOT NULL)),
  CHECK ((org_id IS NULL) = (checkout_id IS NULL)), CHECK ((org_id IS NULL) = (result = 'unknown_checkout')),
  FOREIGN KEY (org_id, checkout_id) REFERENCES billing_checkouts(org_id, id) ON DELETE RESTRICT);
CREATE INDEX billing_events_checkout ON billing_events(checkout_id);
CREATE INDEX billing_events_org ON billing_events(org_id);

-- Who cancelled which subscription. It stays with its checkout, whatever the provider's messages do to the account.
CREATE TABLE billing_cancellations(
  checkout_id bigint PRIMARY KEY, org_id bigint NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT, at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (org_id, checkout_id) REFERENCES billing_checkouts(org_id, id) ON DELETE RESTRICT);

-- Where a company stands now. No row: it never started a payment.
CREATE TABLE billing_accounts(
  org_id bigint PRIMARY KEY REFERENCES orgs(id) ON DELETE RESTRICT,
  state text NOT NULL CHECK (state IN ('none','waiting','active','past_due','cancelled')), checkout_id bigint NOT NULL,
  period_end timestamptz, cancel_at timestamptz, cancel_by bigint REFERENCES users(id) ON DELETE RESTRICT,
  CHECK (state NOT IN ('active','past_due') OR period_end IS NOT NULL), CHECK ((cancel_at IS NULL) = (cancel_by IS NULL)),
  FOREIGN KEY (org_id, checkout_id) REFERENCES billing_checkouts(org_id, id) ON DELETE RESTRICT);

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['billing_checkouts','billing_events','billing_cancellations'] LOOP
    EXECUTE format('CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION append_only()', t);
  END LOOP;
  FOREACH t IN ARRAY ARRAY['billing_checkouts','billing_events','billing_cancellations','billing_accounts'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON %I FROM PUBLIC', t);
    EXECUTE format('CREATE POLICY one_org ON %I TO ontagio_app USING (org_id = current_org()) WITH CHECK (org_id = current_org())', t);
    EXECUTE format('CREATE POLICY sign_in ON %I TO ontagio_login USING (true) WITH CHECK (true)', t);
    EXECUTE format('GRANT SELECT ON %I TO ontagio_app', t);
    EXECUTE format('GRANT SELECT, INSERT ON %I TO ontagio_login', t);
  END LOOP;
END $$;
GRANT UPDATE (state, checkout_id, period_end, cancel_at, cancel_by) ON billing_accounts TO ontagio_login;
