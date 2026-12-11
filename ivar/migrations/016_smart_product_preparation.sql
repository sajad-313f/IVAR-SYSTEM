-- Smart category preparation defaults and learned product-name classification.
ALTER TABLE categories ADD COLUMN templates_initialized INTEGER NOT NULL DEFAULT 0;

CREATE TABLE category_ingredient_templates(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  category_id INTEGER NOT NULL REFERENCES categories(id),
  item_id INTEGER NOT NULL REFERENCES inventory_items(id),
  sort INTEGER NOT NULL DEFAULT 0,
  UNIQUE(tenant_id, category_id, item_id)
);
CREATE INDEX category_ingredient_templates_idx
  ON category_ingredient_templates(tenant_id, category_id, sort);

CREATE TABLE product_category_aliases(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  normalized_name TEXT NOT NULL,
  category_id INTEGER NOT NULL REFERENCES categories(id),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(tenant_id, normalized_name)
);
CREATE INDEX product_category_aliases_category_idx
  ON product_category_aliases(tenant_id, category_id);
