-- Moves the map pins to the new Fern Tangle Fold map (1318 x 736). Site numbers and reservations are not touched.
-- Run once, against the campground database:
--   docker exec -i app-db sh -c 'psql -U "$POSTGRES_USER" -d campground' < ~/hatfieldcamping/deploy/move_pins.sql
-- (the single quotes matter: $POSTGRES_USER must be read inside the container, not by your shell)
BEGIN;
UPDATE sites SET x_pct = v.x_pct, y_pct = v.y_pct
FROM (VALUES
  ('1', 49.85, 22.69),
  ('2', 47.88, 66.03),
  ('3', 51.06, 71.06),
  ('4', 84.75, 51.22),
  ('5', 78.07, 61.68),
  ('6', 89.61, 64.40),
  ('7', 79.14, 73.23),
  ('8', 87.33, 73.37),
  ('RV', 58.27, 16.30)
) AS v(label, x_pct, y_pct)
WHERE sites.label = v.label;
SELECT label, x_pct, y_pct FROM sites ORDER BY sort;
COMMIT;
