-- One-time owner launch. Existing branch controls and subsequent edits remain authoritative.
INSERT INTO products (id, brand_id, name, category, price_halalas, settings)
SELECT 'enbishan-kunafa-milk-21', 'enbishan', 'كنافة الحليب المحموس', '✨ جديدنا', 2400,
       '{"enabled":true,"source_verified":true,"lifecycle":"active","name_en":"Toasted Milk Kunafa","category_en":"New arrivals","description":"٢١ حبة · قرمشة الكنافة ونكهة الحليب المحموس","description_en":"21 pieces · Crispy kunafa with the flavour of toasted milk","image_url":"/assets/enbishan-kunafa-21.jpg","option_groups":[],"variant_price_matrix":[{"options":{},"price_halalas":2400,"compare_at_halalas":3400}],"owner_approved_digest":"d013b203c3f4fcf72e4c0325015ef749285c1c8bc8bb899d127b71e8a43cae9f","owner_decision":"enbishan-kunafa-20261228"}'::jsonb
WHERE EXISTS (SELECT 1 FROM brands WHERE id='enbishan' AND active)
  AND NOT EXISTS (SELECT 1 FROM products WHERE brand_id='enbishan' AND name='كنافة الحليب المحموس')
ON CONFLICT (id) DO NOTHING;
