"""One fixed handover batch. No dispatch, customer contact or payment initiation."""
from datetime import date
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, StrictBool
from . import auth, db, operations as ops, manager_handover_scope as scope
from .collected_order_authority import current_actor, has_recorded_collection
from .order_amendments import guard, balance
from .order_financial_treatments import effective_claim
from .prior_deliveries import day_of

router = APIRouter()
DAY = date(2027, 1, 1)
AMOUNTS = dict(zip(['HFR2-270101-' + str(n) for n in range(2782, 2786)],
                   [2200, 2300, 2250, 2650], strict=True))
CONTROL = 'HFR2-270101-2786'
NOTE = 'أقر المالك بالتسليم السابق والتحصيل الكامل شبكة. وقت التسليم ومرجع الشبكة غير متوفرين.'


class Approval(BaseModel):
    model_config = ConfigDict(extra='forbid')
    preview: str
    confirmed: StrictBool


def require(ok, msg):
    if not ok:
        raise db.error(409, 'HANDOVER_RECORD_BLOCKED', msg)


def owner(user=Depends(auth.current_user)):
    ops.roles(user, 'owner')
    if user['brand_id'] != 'kps' or user.get('_morning_manager_context'):
        raise db.error(403, 'KPS_OWNER_REQUIRED', 'يلزم حساب مالك كبز.')
    return user


def pending(o, amount):
    return (o['service'] == 'delivery' and o['brand_id'] == 'kps'
            and o['total_halalas'] == amount and o['payment_status'] == 'unpaid'
            and not o.get('completed_at') and not o.get('test_void')
            and not o['snapshot'].get('complimentary') and not o['snapshot'].get('legacy_invoice')
            and o.get('delivery_operational_date') in (None, DAY)
            and o['delivery_status'] not in ('assigned','cancelled','delivered','picked_up')
            and o['preparation_status'] not in ('new','completed','rejected','cancelled'))


def batch(c, user):
    rows = c.execute("""SELECT * FROM orders WHERE brand_id='kps'
        AND snapshot->>'order_reference'=ANY(%s) ORDER BY id FOR UPDATE""",
        ([*AMOUNTS, CONTROL],)).fetchall()
    orders = {o['snapshot']['order_reference']:o for o in rows}
    require(len(rows) == len(orders) == 5, 'تعذر تحديد الطلبات الخمسة بدقة.')
    actor = owner(current_actor(c, user, 'kps', lock=True))
    for o in rows:
        ops.order_access(c, actor, o)
    ref = orders[CONTROL]
    drivers = c.execute("""SELECT s.* FROM shifts s JOIN effective_driver_tasks t
        ON t.shift_id=s.id AND t.driver_id=s.user_id WHERE t.order_id=%s
        AND t.status='delivered' AND s.kind='driver' AND s.brand_id='kps'
        AND s.shift_no=2051 FOR UPDATE OF s""", (ref['id'],)).fetchall()
    require(len(drivers)==1 and ref['payment_status']=='paid', 'تحقق من شفت الطلب ٢٧٨٦.')
    s = drivers[0]
    m = ops.lock_shift(c, s['manager_shift_id'])
    require(m and m['kind']=='manager' and m['brand_id']=='kps'
            and s['status']==m['status']=='open' and day_of(s)==DAY
            and not s.get('staffing_ended_at') and not m.get('staffing_ended_at'),
            'يجب أن يكون شفت السائق ومديره مفتوحين لنفس الدوام.')
    ops.shift_access(c, actor, s)
    ops.shift_access(c, actor, m, manager=True)
    d = scope.live_principal(c,s)
    a = scope.live_principal(c,m)
    require(d and a and d['active'] and d['role']=='driver' and a['active']
            and a['role']=='delivery_manager', 'تعذر التحقق من صلاحيات الشفت.')
    require(c.execute("""SELECT 1 FROM shifts x WHERE x.shift_no=2037 AND x.user_id=%s
        AND x.kind='manager' AND (x.id=%s OR EXISTS (SELECT 1 FROM central_workday_legs l
        JOIN central_workday_legs k USING(workday_id) WHERE l.shift_id=x.id AND k.shift_id=%s))""",
        (m['user_id'],m['id'],m['id'])).fetchone(), 'تغير مدير المناوبة المستلم.')
    require(not c.execute("SELECT 1 FROM closure_reports WHERE shift_id=ANY(%s)",
                          ([s['id'],m['id']],)).fetchone(), 'صدرت تقفيلة مسبقًا.')
    for key, amount in AMOUNTS.items():
        o = orders[key]
        require(pending(o,amount) and o['branch_id']==ref['branch_id']
                and o['branch_id'] in s['branch_ids'] and o['branch_id'] in d['branch_ids'],
                key+' تغير المبلغ أو حالة الطلب أو الفرع.')
        require(scope.accepted_order(c,a,o,shift_id=m['id']), key+' خارج التحويل المقبول.')
        require(c.execute("""SELECT 1 FROM manager_handovers WHERE to_shift_id=%s
            AND status='accepted' AND driver_shift_ids ? %s AND branch_ids ? %s
            AND operational_snapshot->'order_ids' ? %s""",
            (m['id'],s['id'],o['branch_id'],o['id'])).fetchone(), key+' خارج شفت السائق المحول.')
        guard(c,o,driver_id=d['id'])
        require(not has_recorded_collection(c,o) and not balance(c,o)
                and effective_claim(c,o)==amount and not c.execute(
                    "SELECT 1 FROM driver_tasks WHERE order_id=%s AND status NOT IN ('cancelled','transferred','reassigned')",
                    (o['id'],)).fetchone(), key+' توجد مهمة أو حركة مالية سابقة.')
    info = dict(driver=d['display_name'],manager=a['display_name'],driver_no=s['shift_no'],
                manager_no=m['shift_no'],orders=AMOUNTS,
                preview=db.digest([actor['id'],s['id'],m['id'],s['user_id'],m['user_id'],
                                   [(o['id'],o['version']) for o in rows],AMOUNTS]))
    return info, orders, s, actor


@router.get('/api/handover-record')
def preview(user=Depends(owner)):
    with db.tx() as c:
        return batch(c,user)[0]


def record(c, user, body):
    from .fiscal_issuance import issue_sale
    info, orders, s, actor = batch(c,user)
    require(body.confirmed and body.preview==info['preview'], 'تغيرت المعاينة.')
    sid, driver, uid = s['id'], s['user_id'], actor['id']
    for key, amount in AMOUNTS.items():
        o = orders[key]
        oid, tid, cid = o['id'], ops.uid(), ops.uid()
        aid = db.new_id('delivery_attestation_')
        c.execute("""INSERT INTO driver_tasks(id,order_id,driver_id,shift_id,assigned_by,status,reason)
            VALUES(%s,%s,%s,%s,%s,'delivered',%s)""",(tid,oid,driver,sid,uid,NOTE))
        details = dict(source='owner_confirmation',actual_delivery_time=None,card_reference=None,
                       task_id=tid,driver_id=driver,shift_id=sid,manager_shift_id=s['manager_shift_id'],
                       recorded_by=uid,attestation_id=aid,amount_halalas=amount,method='card',
                       collection_ids=[cid],reason=NOTE,previous_version=o['version'])
        c.execute("""INSERT INTO legacy_delivery_attestations
            (id,order_id,task_id,shift_id,brand_id,operational_date,actor_id,reason,original)
            VALUES(%s,%s,%s,%s,'kps',%s,%s,%s,%s)""",
            (aid,oid,tid,sid,DAY,uid,NOTE,db.json({**details,'order':ops.safe(o),'task':None})))
        c.execute("""INSERT INTO collections(id,order_id,shift_id,collector_id,method,amount_halalas,
            change_halalas,reference,amendment_revision,payment_piece)
            VALUES(%s,%s,%s,%s,'card',%s,0,'',%s,%s)""",
            (cid,oid,sid,driver,amount,o.get('amendment_revision',0),cid))
        c.execute("""UPDATE orders SET preparation_status='completed',delivery_status='delivered',
            payment_status='paid',payment_method='card',delivery_operational_date=%s,version=version+1
            WHERE id=%s""",(DAY,oid))
        db.event(c,oid,uid,'order.prior_delivery_recorded',details)
        db.audit(c,uid,'order.prior_delivery_recorded','order',oid,details)
        issue_sale(c,oid,actor)
    verified = c.execute("""SELECT t.order_id,p.amount_halalas FROM effective_driver_tasks t
        JOIN effective_collections p ON p.order_id=t.order_id AND p.shift_id=t.shift_id
        WHERE t.shift_id=%s AND t.driver_id=%s AND t.status='delivered' AND p.method='card'
        AND t.order_id=ANY(%s)""",(sid,driver,[orders[k]['id'] for k in AMOUNTS])).fetchall()
    require(len(verified)==4 and {v['order_id']:v['amount_halalas'] for v in verified}
            == {orders[k]['id']:amt for k,amt in AMOUNTS.items()}, 'فشل التحقق من كشف الشفت.')
    return dict(info, recorded=True)


@router.post('/api/handover-record')
def confirm(body: Approval, request: Request, user=Depends(owner)):
    with db.tx() as c:
        c.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', ('operations:kps',))
        return db.idempotent(c,user['id'],request.headers.get('Idempotency-Key'),
                             'handover.record.270101',body.model_dump(),lambda: record(c,user,body))


@router.get('/ops/handover-record', response_class=HTMLResponse)
def page():
    return """<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>تسجيل طلبات سابقة</title><style>body{font:18px/1.8 system-ui;max-width:34em;margin:5vh auto;padding:1em}
    button{font:inherit;background:#065746;color:white;border:0;border-radius:12px;padding:.7em}
    p{white-space:pre-line}button:disabled{opacity:.45}</style><h2>كبز · تسجيل طلبات سابقة</h2>
    <p id="result">جارٍ التحقق</p><button hidden>اعتماد التسليم والتحصيل السابق شبكة</button>
    <p><a href="/ops">مركز التوصيل</a></p><script src="/ops/handover-record.js"></script></html>"""


@router.get('/ops/handover-record.js')
def script():
    return Response(r"""
const result=document.querySelector('#result'), button=document.querySelector('button');
const headers={'X-KPS-Context':'work'};
async function get(path,opts={}) {
 const res=await fetch(path,{headers,cache:'no-store',...opts});
 const data=await res.json();
 if(!res.ok) throw Error(data.detail?.message||data.error?.message||data.message||String(res.status));
 return data;
}
function display(v) {
 result.textContent=[v.recorded?'تم التحقق من تسجيل الأربعة في كشف الشفت':'معاينة قبل الاعتماد',
 v.driver+' · '+v.driver_no+' مع '+v.manager+' · '+v.manager_no,
 ...Object.entries(v.orders).map(([k,a])=>k+'   '+(a/100).toFixed(2)+' ريال'),
 '٩٤ ريال شبكة · صفر نقدي','إقرار المالك بالتسليم والتحصيل السابق دون إعادة الإرسال. وقت التسليم ومرجع الشبكة غير متوفرين.'].join('\n');
}
async function start(){
 const path='/api/handover-record';
 const session=await get('/api/session');
 if(!session.csrf_token||session.user?.role!=='owner') throw Error('يلزم دخول المالك');
 const v=await get(path);
 display(v);
 button.hidden=false;
 button.onclick=async()=>{
   button.disabled=true;
   try {
     const done=await get(path,{method:'POST',headers:{...headers,'Content-Type':'application/json',
       'X-CSRF-Token':session.csrf_token,'Idempotency-Key':'handover.'+v.preview},
       body:JSON.stringify({confirmed:true,preview:v.preview})});
     display(done);button.hidden=true;
   } catch(e){result.textContent=e.message;}
 };
}
start().catch(e=>{result.textContent=e.message});
""", media_type='application/javascript')
