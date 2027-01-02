-- One-time owner launch. Existing branch controls and subsequent edits remain authoritative.
INSERT INTO products (id, brand_id, name, category, price_halalas, settings)
SELECT 'enbishan-zaatar-crisps', 'enbishan', 'مقرمشات الزعتر', '✨ جديدنا', 1650,
       '{"enabled":true,"source_verified":true,"lifecycle":"active","name_en":"Za’atar Crisps","category_en":"New arrivals","image_url":"/assets/enbishan-zaatar-crisps.jpg","option_groups":[],"variant_price_matrix":[{"options":{},"price_halalas":1650,"compare_at_halalas":2200}],"owner_approved_digest":"67a867bf122ba22134f9a34018b183b045bad662521af0e3a3cb8f067eee7e22","owner_decision":"enbishan-zaatar-20261228"}'::jsonb
WHERE EXISTS (SELECT 1 FROM brands WHERE id='enbishan' AND active)
  AND NOT EXISTS (SELECT 1 FROM products WHERE brand_id='enbishan' AND name='مقرمشات الزعتر')
ON CONFLICT (id) DO NOTHING;
