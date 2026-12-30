-- parkable
-- A device connected with one code: the signed call that Ontagio sends to it until it answers, and the answer that counts (server/ontagio/pairing.py).
-- Neither is a secret: the one-time secret of the code itself is not kept. Empty as soon as the device is in. Only additions.
ALTER TABLE agents ADD COLUMN knock text NOT NULL DEFAULT '';
GRANT SELECT (knock) ON agents TO ontagio_login;
