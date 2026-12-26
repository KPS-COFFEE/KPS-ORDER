"""Terms for the confirmed Sami delivery seller, based on the date of supply."""
from datetime import datetime, timedelta, timezone

RIYADH = timezone(timedelta(hours=3))
EFFECTIVE = datetime(2027, 1, 1, tzinfo=RIYADH)


def sale_terms(order, seller, *, registered_cr, registered_vat):
    """Never use invoice creation time or the previous seller's VAT profile."""
    if order.get('brand_id') != 'enbishan' or order.get('service') != 'delivery':
        raise ValueError('Outside Enbishan delivery')
    if seller.get('entity_id') != 'sami' or not registered_cr or seller.get('cr') != registered_cr or not all(
            (seller.get(k) or '').strip() for k in ('legal_name', 'address')):
        raise ValueError('Explicit Sami identity required')
    supplied = order.get('completed_at')
    if (not isinstance(supplied, datetime) or supplied.utcoffset() is None
            or order.get('delivery_status') != 'delivered' or order.get('payment_status') != 'paid'):
        raise ValueError('Confirmed supply and collection required')
    if (order.get('test_void') is not None or order['snapshot'].get('complimentary')
            or order['snapshot'].get('legacy_invoice') or order['total_halalas'] <= 0):
        raise ValueError('Not a new sale')
    taxable = supplied >= EFFECTIVE
    profile = {k: seller[k] for k in ('entity_id', 'legal_name', 'address', 'cr')}
    if taxable:
        number = seller.get('vat_number', '')
        if not (number == registered_vat and len(number) == 15 and number.isascii() and number.isdigit() and number.startswith('3') and number.endswith('3')
                and seller.get('vat_enabled') is True):
            raise ValueError('Registered seller required')
        profile['vat_number'] = number
    elif any(source.get('tax_halalas') or source.get('vat_halalas')
             for source in (order, order['snapshot'])):
        raise ValueError('Existing tax requires review')
    profile['vat_enabled'] = taxable
    return profile
