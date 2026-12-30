-- parkable
-- A service on the computer of Ontagio itself: its agent talks to the console's own port, without a tunnel. Only additions.
ALTER TABLE agents ADD COLUMN here boolean NOT NULL DEFAULT false;
