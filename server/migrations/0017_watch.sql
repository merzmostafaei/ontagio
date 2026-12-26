-- What a service has (ticks of the person), and which kinds of facts have really arrived from it. The words and rules are in web/watch.json.
ALTER TABLE agents
  ADD COLUMN has jsonb NOT NULL DEFAULT '[]', ADD COLUMN other text NOT NULL DEFAULT '' CHECK (length(other) <= 200), ADD COLUMN other_at timestamptz,
  ADD COLUMN not_has jsonb NOT NULL DEFAULT '[]',          -- suggestions that the person answered with "no"
  ADD COLUMN seen jsonb NOT NULL DEFAULT '{}';             -- kind of event: day on which it last arrived or was announced
UPDATE agents SET seen=COALESCE((SELECT jsonb_object_agg(kind,day) FROM (SELECT kind,to_char(max(ts),'YYYY-MM-DD') AS day FROM events e WHERE e.agent_id=agents.id GROUP BY kind) x),'{}');
