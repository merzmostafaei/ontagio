-- Payment messages that somebody of Ontagio must look at (docs/payments.md). An admin sees that they exist, never an amount, and can change nothing.
-- A message that names no checkout of ours belongs to no company. The others have a line in the company's audit, also when a later message
-- turned an earlier payment into a second one; so the audit is read, not `result`.
CREATE POLICY staff_reads ON billing_events FOR SELECT TO ontagio_staff USING ((SELECT staff_role()) = 'admin' AND result = 'unknown_checkout');
GRANT SELECT (id, org_id, event, type, result, received) ON billing_events TO ontagio_staff;
CREATE POLICY staff_payments ON audit FOR SELECT TO ontagio_staff USING ((SELECT staff_role()) = 'admin' AND actor = 'billing' AND action = 'billing.message_refused');
CREATE INDEX audit_payments ON audit(id) WHERE action = 'billing.message_refused';
CREATE INDEX alert_sends_failed ON alert_sends(done) WHERE state = 'failed';
