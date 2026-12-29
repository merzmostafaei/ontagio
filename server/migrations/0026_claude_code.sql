-- parkable
-- The small program that runs as the person and asks their own Claude Code (helper/ontagio_claude.py). It signs in at Ontagio with a key that Ontagio
-- made; here is only the hash of that key. Nothing of the person's Claude login is ever sent here. Only additions.
ALTER TABLE model_connections ADD COLUMN helper text NOT NULL DEFAULT '';
GRANT UPDATE (helper) ON model_connections TO ontagio_app;
