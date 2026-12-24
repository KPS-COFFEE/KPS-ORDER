"""Owner-approved Cloud combo, installed once after brand seeding.

Uses the canonical catalog and banner system. Does not enable advertising,
change gift eligibility, or reset later owner edits on subsequent boots.
"""
from . import db

DECISION = 'owner-cloud-combo-20261224'
PRODUCT = 'kps-cloud-cake-combo'
BANNER = 'kps-cloud-cake-20261224'


CITIES = ['حفر الباطن', 'القيصومة', 'الذيبية']


def apply(conn):
    if not conn.execute("SELECT 1 FROM brands WHERE id='kps'").fetchone():
        return
    row = conn.execute("SELECT settings FROM app_settings WHERE brand_id='kps' FOR UPDATE").fetchone()
    if not row:
        return
    configuration = row['settings']
    decisions = configuration.get('owner_campaign_decisions') or {}
    if decisions.get(DECISION):
        return
    settings = {
        'enabled': True, 'source_verified': True, 'lifecycle': 'active',
        'image_url': '/assets/cloud-cake-combo.webp',
        'name_en': 'Cloud Cake with Coffee of the Day', 'category_en': 'New Arrivals',
        'description': 'كيكة الغيمة مع قهوة اليوم حار أو بارد — 16 ريال بدل 22 ريال.',
        'description_en': 'Cloud cake with hot or iced coffee of the day — SAR 16 instead of SAR 22.',
        'owner_decision': DECISION, 'available_cities': CITIES, 'original_price_halalas': 2200,
        'option_groups': [{
            'code': 'COFFEE_TYPE', 'name': 'قهوة اليوم', 'name_en': 'Coffee of the Day',
            'type': 'select', 'required': True, 'min_select': 1, 'max_select': 1,
            'values': [
                {'code': 'HOT', 'name': 'حار', 'name_en': 'Hot', 'price_delta_halalas': 0},
                {'code': 'ICED', 'name': 'بارد', 'name_en': 'Iced', 'price_delta_halalas': 0},
            ],
        }],
    }
    conn.execute(
        'INSERT INTO products(id,brand_id,name,category,price_halalas,settings) '
        "VALUES(%s,'kps',%s,%s,1600,%s)",
        (PRODUCT, 'كيكة الغيمة مع قهوة اليوم', '✨ جديدنا', db.json(settings)))
    conn.execute(
        'INSERT INTO banners(id,brand_id,title,body,button_label,destination,active,sort_order,cities) '
        "VALUES(%s,'kps',%s,%s,%s,%s,true,-20,%s)",
        (BANNER, 'كيكة الغيمة مع قهوة اليوم', '16 ريال بدل 22 ريال', 'اطلب الآن',
         db.json({'kind': 'product', 'id': PRODUCT}), db.json(CITIES)))
    conn.execute("UPDATE app_settings SET settings=%s,updated_at=now() WHERE brand_id='kps'",
                 (db.json(configuration | {'owner_campaign_decisions': decisions | {
                     DECISION: {'product_id': PRODUCT, 'banner_id': BANNER, 'applied': True}}}),))
    db.audit(conn, None, 'catalog.owner_campaign_installed', 'product', PRODUCT,
             {'decision_id': DECISION, 'price_halalas': 1600, 'advertising_policy_unchanged': True,
              'gift_policy_unchanged': True})
