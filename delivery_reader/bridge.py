"""Run as a separate ASGI service alongside the KPS-ORDER source tree."""
import csv
import io
import hmac
import os
import json
from hashlib import sha256
from datetime import date
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
BRANDS = {"KPS": "kps", "ANB": "enbishan"}
TABLES = {"orders", "items", "payments", "tasks", "shifts", "invoices"}
QUERY = """
SELECT DISTINCT s.id shift_id, s.brand_id, s.shift_no,
       COALESCE(l.workday_id,'solo:'||s.id) wid,
       COALESCE(s.reporting_operational_date,s.delivery_operational_date) opday,
       s.closed_at ended
FROM shifts s LEFT JOIN central_workday_legs l
ON l.shift_id=s.id AND l.brand_id=s.brand_id
WHERE s.kind='manager' AND s.status='closed' AND s.approved_by IS NOT NULL
AND s.closed_at IS NOT NULL AND s.shift_no IS NOT NULL
AND s.brand_id=%s AND COALESCE(s.reporting_operational_date,s.delivery_operational_date)=%s
ORDER BY shift_id
"""

@app.get("/healthz")
def health():
    return {"status":"up","version":"1.0"}

def parse(files, brand, day, sid):
    if set(files) != TABLES:
        raise ValueError("schema")
    data = {}
    for key, raw in files.items():
        rows = csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
        fields = next(rows)
        if fields[:3] != ["البراند","يوم التشغيل","شفت المدير"] or len(set(fields)) != len(fields):
            raise ValueError("header")
        vals = []
        for r in rows:
            if len(r) != len(fields) or r[:3] != [brand,day,sid]:
                raise ValueError("scope")
            vals.append(r[3:])
        data[key] = {"fields":fields[3:], "rows":sorted(vals)}
    return data

def load_day(brand, day):
    import psycopg
    from psycopg.rows import dict_row
    from app.delivery_close_mail import collect, report_files
    shifts, held, seen = [], [], set()
    with psycopg.connect(os.environ["DELIVERY_READ_DSN"],row_factory=dict_row,
                        connect_timeout=5) as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        c.execute("SET LOCAL statement_timeout = '12s'")
        if c.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"] != "on":
            raise ValueError("read-only required")
        for row in c.execute(QUERY,(brand,day)).fetchall():
            sid = str(row["shift_id"])
            if sid in seen:
                raise ValueError("ambiguous workday")
            seen.add(sid)
            try:
                docs = collect(c,row)
                data = parse(report_files(row["snapshot"],docs),brand,day.isoformat(),sid)
                shifts.append(dict(id=sid,number=str(row["shift_no"]),workday=str(row["wid"]),
                                   closed_at=row["ended"].isoformat(),tables=data))
            except (ValueError,KeyError,TypeError,csv.Error,StopIteration):
                held.append(sid)
    return shifts,held

@app.get("/v1/delivery/{brand}/{day}")
def delivery(brand:str,day:date,request:Request):
    digest = os.environ.get("DELIVERY_TOKEN_SHA256","")
    auth = request.headers.get("authorization","")
    if (not auth.startswith("Bearer ") or len(auth)<47 or len(digest)!=64
        or not hmac.compare_digest(sha256(auth[7:].encode()).hexdigest(),digest)):
        raise HTTPException(401,"unauthorized")
    if brand not in BRANDS or day<date(2026,12,23):
        raise HTTPException(400,"out of scope")
    try:
        shifts, held = load_day(BRANDS[brand],day)
    except Exception:
        raise HTTPException(503,"source unavailable or inconsistent") from None
    if not shifts and not held:
        return Response(status_code=204,headers={"Cache-Control":"no-store"})
    doc = dict(schema=1,brand=brand,day=day.isoformat(),shifts=shifts,held=held,
               scope="approved_closed_manager_shifts_only",amounts="halalas")
    tag='"'+sha256(json.dumps(doc,sort_keys=True).encode()).hexdigest()+'"'
    headers={"ETag":tag,"Cache-Control":"private, no-store"}
    if request.headers.get("if-none-match")==tag:
        return Response(status_code=304,headers=headers)
    return JSONResponse(doc,headers=headers)
