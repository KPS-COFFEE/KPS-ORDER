"""Read-only, pending duties only. Never attribute a joint shortage to one brand."""
from collections import defaultdict


def evidence(c, shifts):
    if not shifts:
        return {}
    ids=list(shifts)
    result={sid:dict(cash=0,card=0,refund_cash=0,refund_card=0,delivered=0,cancelled=0,
        gross=0,orders_off=0,voids=0,other=0,adjustments=0,adjustment_sum=0,claims=0,
        card_entries=0,tender_changes=0,proposals=0,reattributed=0,settlements=0,
        revisions=0,ledger=0,non_sale=0,actors=[],exceptions=[]) for sid in ids}
    orders=defaultdict(dict)
    for r in c.execute("""SELECT DISTINCT t.shift_id,o.id,o.order_no,o.total_halalas,o.test_void IS NOT NULL voided,
            o.preparation_status IN ('cancelled','rejected') OR o.delivery_status='cancelled' cancelled,
            bool_or(t.status='delivered') delivered
        FROM effective_driver_tasks t JOIN orders o ON o.id=t.order_id
        JOIN shifts s ON s.id=t.shift_id AND s.brand_id=o.brand_id
        WHERE t.shift_id=ANY(%s) GROUP BY t.shift_id,o.id""",(ids,)).fetchall():
        sid=r['shift_id']
        if r['voided']:
            result[sid]['voids']+=1
            continue
        result[sid]['cancelled']+=int(bool(r['cancelled']))
        if r['delivered'] and not r['cancelled']:
            result[sid]['delivered']+=1
            result[sid]['gross']+=r['total_halalas']
            orders[sid][r['id']]=[r['order_no'],r['total_halalas'],0]
    for r in c.execute("""SELECT e.shift_id,e.order_id,e.method,e.amount_halalas,o.order_no,
           o.test_void IS NOT NULL voided,
           EXISTS(SELECT 1 FROM bank_reconciliation_source_claims b WHERE b.source_kind='collection'
                  AND b.source_id=e.id) claimed
        FROM effective_collections e JOIN orders o ON o.id=e.order_id
        JOIN shifts s ON s.id=e.shift_id AND s.brand_id=o.brand_id WHERE e.shift_id=ANY(%s)""",(ids,)).fetchall():
        sid=r['shift_id']; item=result[sid]
        if r['voided']:continue
        item[r['method'] if r['method'] in ('cash','card') else 'other']+=r['amount_halalas']
        if r['method']=='card':
            item['card_entries']+=1
            item['claims']+=int(r['claimed'])
        orders[sid].setdefault(r['order_id'],[r['order_no'],0,0])[2]+=r['amount_halalas']
    for sid,rows in orders.items():
        for number,expected,paid in rows.values():
            if expected!=paid:
                result[sid]['orders_off']+=1
                result[sid]['exceptions'].append(str(number))
    for r in c.execute("""SELECT f.shift_id,f.method,f.amount_halalas FROM refunds f
        JOIN orders o ON o.id=f.order_id JOIN shifts s ON s.id=f.shift_id AND s.brand_id=o.brand_id
        WHERE f.shift_id=ANY(%s) AND o.test_void IS NULL""",(ids,)).fetchall():
        item=result[r['shift_id']]
        if r['method'] in ('cash','card'):item['refund_'+r['method']]+=r['amount_halalas']
        else:item['other']+=abs(r['amount_halalas'])
    for r in c.execute("""SELECT e.shift_id,e.kind,e.amount_halalas,u.display_name FROM custody_events e
        LEFT JOIN users u ON u.id=e.actor_id WHERE e.shift_id=ANY(%s)""",(ids,)).fetchall():
        item=result[r['shift_id']]
        item['ledger']+=r['amount_halalas']
        if r['kind'] not in ('collection','refund'):item['non_sale']+=r['amount_halalas']
        if r['kind']=='adjustment':
            item['adjustments']+=1
            item['adjustment_sum']+=r['amount_halalas']
            item['actors'].append(r['display_name'])
    for r in c.execute("""SELECT e.shift_id,p.id,u.display_name,a.id approved
        FROM effective_collections e JOIN collection_tender_correction_proposals p ON p.collection_id=e.id
        JOIN users u ON u.id=p.requested_by LEFT JOIN collection_tender_corrections a ON a.proposal_id=p.id
        WHERE e.shift_id=ANY(%s)""",(ids,)).fetchall():
        item=result[r['shift_id']]
        item['proposals']+=1
        item['tender_changes']+=int(bool(r['approved']))
        item['actors'].append(r['display_name'])
    for r in c.execute("""SELECT source_shift_id,target_shift_id FROM order_driver_attribution_corrections
            WHERE source_shift_id=ANY(%s) OR target_shift_id=ANY(%s)""",(ids,ids)).fetchall():
        for sid in {r['source_shift_id'],r['target_shift_id']} & result.keys():result[sid]['reattributed']+=1
    for r in c.execute("""SELECT cr.shift_id,d.revision,u.display_name FROM closure_reports cr
        JOIN driver_accounting_settlements d ON d.report_id=cr.id JOIN users u ON u.id=d.actor_id
        WHERE cr.shift_id=ANY(%s)""",(ids,)).fetchall():
        item=result[r['shift_id']]
        item['settlements']+=1
        item['revisions']+=int(r['revision']>1)
        item['actors'].append(r['display_name'])
    for r in c.execute("""SELECT s.id,s.shift_no,s.opening_halalas,
        coalesce(m.reporting_operational_date,m.delivery_operational_date,
        (m.opened_at AT TIME ZONE 'Asia/Riyadh'-interval '4 hours')::date) AS day
        FROM shifts s JOIN shifts m ON m.id=s.manager_shift_id WHERE s.id=ANY(%s)""",(ids,)).fetchall():
        sid=r['id'];s=shifts[sid]
        result[sid].update(number=r['shift_no'],day=r['day'],opening=r['opening_halalas'],
                           external_card=(s.get('external_enbishan') or {}).get('card_halalas',0))
    return result
