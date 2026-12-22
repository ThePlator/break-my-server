-- Starting data for every sandbox. Dates are relative, so a new sandbox always
-- looks like a shop that has been running for a while.

BEGIN;

INSERT INTO products (name, price_paise) VALUES
  ('Filter coffee, 250 g',      34900),
  ('Masala chai, 100 bags',     27500),
  ('Steel tumbler set',         59900),
  ('Cotton tote bag',           24900),
  ('Ruled notebook, A5',        14900),
  ('Gel pens, pack of 10',      12000),
  ('Ceramic mug',               32900),
  ('Desk lamp',                129900),
  ('Water bottle, 1 litre',     49900),
  ('Phone stand',               19900),
  ('Handwoven table runner',    74900),
  ('Beeswax candle',            29900);

INSERT INTO feature_flags (name, enabled, changed_at) VALUES
  ('cart_cache_v2',    false, now() - interval '9 days'),
  ('show_stock_badge', true,  now() - interval '21 days'),
  ('new_footer',       false, now() - interval '34 days');

INSERT INTO releases (version, deployed_at) VALUES
  ('v0.8', now() - interval '40 days'),
  ('v0.9', now() - interval '23 days'),
  ('v1',   now() - interval '6 days');

COMMIT;
