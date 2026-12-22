-- Shop tables and permissions (LLD section 5).

CREATE TABLE products (
  id serial PRIMARY KEY, name text NOT NULL,
  price_paise int NOT NULL CHECK (price_paise > 0)
);
CREATE TABLE carts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE cart_items (
  cart_id uuid REFERENCES carts(id) ON DELETE CASCADE,
  product_id int REFERENCES products(id),
  qty int NOT NULL CHECK (qty BETWEEN 1 AND 10),
  PRIMARY KEY (cart_id, product_id)
);
CREATE TABLE orders (
  id bigserial PRIMARY KEY, cart_id uuid NOT NULL,
  amount_paise int NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE feature_flags (
  name text PRIMARY KEY, enabled boolean NOT NULL,
  changed_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE releases (
  id serial PRIMARY KEY, version text NOT NULL,
  deployed_at timestamptz NOT NULL DEFAULT now()
);

-- The shop API's login.
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO shop_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO shop_app;

-- The gateway's login. It sees and ends sessions, but cannot read orders or carts.
GRANT pg_monitor, pg_signal_backend TO shop_ops;
GRANT SELECT ON feature_flags, releases TO shop_ops;
GRANT UPDATE (enabled, changed_at) ON feature_flags TO shop_ops;
GRANT INSERT ON releases TO shop_ops;
GRANT USAGE ON SEQUENCE releases_id_seq TO shop_ops;
