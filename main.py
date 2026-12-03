import hashlib
import os
import secrets
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, Optional

import mysql.connector
import numpy as np
import pandas as pd
from fastapi import Depends, FastAPI, Header, HTTPException
from mysql.connector import Error, pooling
from pydantic import BaseModel

try:
    import joblib
except ImportError:
    joblib = None

app = FastAPI(title="FoodWise API (prototype)", version="3.2")

DB = dict(
    host=os.getenv("DB_HOST", "127.0.0.1"),            # 127.0.0.1 is faster than "localhost" on Windows
    port=int(os.getenv("DB_PORT", "3306")),
    user=os.getenv("DB_USER", "root"),
    password=os.getenv("DB_PASSWORD", ""),         # <- your MySQL password
    database=os.getenv("DB_NAME", "foodwise_db"),
)
MODEL_PATH = os.getenv("MODEL_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "model", "foodwise_model.joblib"))
MEALS = {"BREAKFAST", "LUNCH", "SNACKS", "DINNER"}
REASONS = {"OVERPRODUCTION", "SPOILAGE", "PLATE_WASTE", "PREPARATION", "EXPIRED", "OTHER"}

# Menu shown to the owner -> candidate names in the team's food_items table -> name used by the ML model
MENU = [
    ("Veg Biryani",   ["Veg Biryani"],                     "Veg biriyani"),
    ("Dal Makhani",   ["Dal Makhani", "Dal Tadka"],        "Dal makhani"),
    ("Fresh Chapati", ["Fresh Chapati", "Chapati (Roti)"], "Fresh chapati"),
]


# ----------------------------- DB helpers (connection pool = much faster) -----------------------------
_POOL = None


def conn():
    global _POOL
    try:
        if _POOL is None:
            _POOL = pooling.MySQLConnectionPool(pool_name="foodwise", pool_size=16, pool_reset_session=False, **DB)
        return _POOL.get_connection()
    except Error as e:
        raise HTTPException(503, f"Database connection failed: {e.msg}")


def run(sql: str, params: tuple = ()):
    """SELECT -> list of dicts; others -> affected rows + last id. DB triggers/constraints surface as 400."""
    cn = conn()
    try:
        cur = cn.cursor(dictionary=True)
        cur.execute(sql, params)
        out = cur.fetchall() if cur.with_rows else {"affected": cur.rowcount, "last_id": cur.lastrowid}
        cn.commit()
        return out
    except Error as e:
        cn.rollback()
        raise HTTPException(400, e.msg)
    finally:
        cn.close()


def call_proc(name: str, args: tuple):
    cn = conn()
    try:
        cur = cn.cursor()
        cur.callproc(name, args)
        cn.commit()
    except Error as e:
        cn.rollback()
        raise HTTPException(400, e.msg)
    finally:
        cn.close()


@app.get("/health")
def health():
    run("SELECT 1")
    return {"status": "ok", "database": DB["database"]}


# ----------------------------- Menu helpers (cached for 60 s) -----------------------------
_MENU_CACHE: Dict[str, Any] = {"t": 0.0, "v": None}


def menu_rows():
    if _MENU_CACHE["v"] is not None and time.time() - _MENU_CACHE["t"] < 60:
        return _MENU_CACHE["v"]
    cands = sorted({c for _, cs, _ in MENU for c in cs})
    marks = ",".join(["%s"] * len(cands))
    rows = run(f"""SELECT fi.item_id, fi.item_name, fi.unit, fi.cost_per_unit, fc.shelf_life_hours
                   FROM food_items fi JOIN food_categories fc ON fc.category_id = fi.category_id
                   WHERE fi.is_active = TRUE AND fi.item_name IN ({marks})""", tuple(cands))
    by_name = {r["item_name"]: r for r in rows}
    out, missing = [], []
    for label, cs, model_name in MENU:
        hit = next((by_name[c] for c in cs if c in by_name), None)
        if not hit:
            missing.append(label)
            continue
        out.append({"item_id": hit["item_id"], "name": label, "db_name": hit["item_name"], "model_name": model_name,
                    "unit": hit["unit"], "cost_per_unit": float(hit["cost_per_unit"]),
                    "shelf_life_hours": hit["shelf_life_hours"]})
    if missing:
        raise HTTPException(500, f"These items are missing in food_items: {', '.join(missing)}")
    _MENU_CACHE.update(t=time.time(), v=out)
    return out


def menu_map():
    return {m["item_id"]: m for m in menu_rows()}


def ids_sql(mm) -> str:
    return ",".join(str(int(i)) for i in mm)


@app.get("/menu")
def menu():
    return menu_rows()


# ----------------------------- Auth / current user -----------------------------
# Prototype mode: no sign-in. Every request runs as one fixed demo restaurant owner (team's sample data).
# Set REQUIRE_LOGIN = True later to switch sign-in back on (the /auth endpoints below already work).
REQUIRE_LOGIN = False
DEMO_ORG_ID = int(os.getenv("DEMO_ORG_ID", "1"))       # Spice Garden Restaurant
DEMO_USER_ID = int(os.getenv("DEMO_USER_ID", "2"))     # MANAGER of org 1

SESSIONS: Dict[str, Dict[str, Any]] = {}               # token -> {user_id, org_id}  (in memory)


def hash_pw(pw: str) -> str:
    return hashlib.sha256(pw.encode()).hexdigest()      # same as the team's SHA2(pw, 256)


def auth(authorization: Optional[str] = Header(None)) -> Dict[str, Any]:
    if not REQUIRE_LOGIN:
        return {"user_id": DEMO_USER_ID, "org_id": DEMO_ORG_ID}
    s = SESSIONS.get((authorization or "").replace("Bearer ", "").strip())
    if not s:
        raise HTTPException(401, "Please sign in again")
    return s


def new_session(user_id, org_id, user_name, org_name):
    token = secrets.token_hex(24)
    SESSIONS[token] = {"user_id": user_id, "org_id": org_id}
    return {"token": token, "user_name": user_name, "org_name": org_name}


class SignupIn(BaseModel):
    org_name: str
    org_type: str = "RESTAURANT"          # RESTAURANT | HOTEL | COLLEGE_CANTEEN
    registration_no: str
    address: str
    city: str
    pincode: str
    phone: str
    owner_name: str
    email: str
    password: str


@app.post("/auth/signup")
def signup(s: SignupIn):
    email = s.email.strip().lower()
    if "@" not in email:
        raise HTTPException(400, "Enter a valid email")
    if len(s.password) < 6:
        raise HTTPException(400, "Password must be at least 6 characters")
    if not (s.pincode.isdigit() and len(s.pincode) == 6):
        raise HTTPException(400, "Pincode must be 6 digits")
    if s.org_type not in ("RESTAURANT", "HOTEL", "COLLEGE_CANTEEN"):
        raise HTTPException(400, "Invalid business type")
    if len(s.phone.strip()) > 15:
        raise HTTPException(400, "Phone number is too long")
    for label, v in [("Business name", s.org_name), ("Registration no.", s.registration_no), ("Address", s.address),
                     ("City", s.city), ("Phone", s.phone), ("Owner name", s.owner_name)]:
        if not v.strip():
            raise HTTPException(400, f"{label} is required")
    cn = conn()
    try:
        cur = cn.cursor()
        cur.execute("""INSERT INTO organizations (org_name, org_type, registration_no, address, city, pincode, phone, email)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (s.org_name.strip(), s.org_type, s.registration_no.strip(), s.address.strip(), s.city.strip(),
                     s.pincode, s.phone.strip(), email))
        org_id = cur.lastrowid
        cur.execute("""INSERT INTO users (org_id, full_name, email, phone, password_hash, role)
                       VALUES (%s,%s,%s,%s,%s,'MANAGER')""",
                    (org_id, s.owner_name.strip(), email, s.phone.strip(), hash_pw(s.password)))
        user_id = cur.lastrowid
        cn.commit()
    except Error as e:
        cn.rollback()
        if e.errno == 1062:
            raise HTTPException(400, "An account with this email or registration number already exists")
        raise HTTPException(400, e.msg)
    finally:
        cn.close()
    return new_session(user_id, org_id, s.owner_name.strip(), s.org_name.strip())


class LoginIn(BaseModel):
    email: str
    password: str


@app.post("/auth/login")
def login(l: LoginIn):
    rows = run("""SELECT u.user_id, u.org_id, u.full_name, o.org_name FROM users u
                  JOIN organizations o ON o.org_id = u.org_id
                  WHERE u.email=%s AND u.password_hash=%s AND u.is_active=TRUE
                    AND u.role IN ('MANAGER','STAFF') AND o.org_type <> 'NGO'""",
               (l.email.strip().lower(), hash_pw(l.password)))
    if not rows:
        raise HTTPException(401, "Wrong email or password")
    r = rows[0]
    return new_session(r["user_id"], r["org_id"], r["full_name"], r["org_name"])


@app.get("/me")
def me_info(me: Dict = Depends(auth)):
    r = run("""SELECT u.full_name, o.org_name FROM users u JOIN organizations o ON o.org_id = u.org_id
               WHERE u.user_id=%s AND u.org_id=%s""", (me["user_id"], me["org_id"]))
    if not r:
        raise HTTPException(404, "Demo user not found. Check DEMO_USER_ID and DEMO_ORG_ID")
    return {"user_name": r[0]["full_name"], "org_name": r[0]["org_name"]}


# ----------------------------- POST/GET/PUT/DELETE /production-records -----------------------------
class ProductionIn(BaseModel):
    item_id: int
    quantity_produced: float = 0
    quantity_consumed: float = 0
    meal_type: str = "LUNCH"
    production_date: Optional[date] = None
    customers_served: Optional[int] = None


@app.post("/production-records")
def create_production(p: ProductionIn, me: Dict = Depends(auth)):
    if p.item_id not in menu_map():
        raise HTTPException(400, "Item is not on the menu")
    if p.quantity_produced < 0 or p.quantity_consumed < 0 or p.quantity_produced + p.quantity_consumed <= 0:
        raise HTTPException(400, "Enter a quantity greater than 0")
    meal = p.meal_type.upper()
    if meal not in MEALS:
        raise HTTPException(400, "Invalid meal type")
    d = p.production_date or date.today()
    ex = run("""SELECT quantity_produced, quantity_consumed, customers_served FROM production_records
                WHERE org_id=%s AND item_id=%s AND production_date=%s AND meal_type=%s""",
             (me["org_id"], p.item_id, d.isoformat(), meal))
    prod = p.quantity_produced + (float(ex[0]["quantity_produced"]) if ex else 0)
    cons = p.quantity_consumed + (float(ex[0]["quantity_consumed"]) if ex else 0)
    if prod <= 0:
        raise HTTPException(400, "Log what was produced first, then what was consumed")
    if cons > prod:
        raise HTTPException(400, f"Consumed ({cons:g}) cannot be more than produced ({prod:g})")
    cust = p.customers_served if p.customers_served is not None else (ex[0]["customers_served"] if ex else None)
    call_proc("sp_record_production", (me["org_id"], p.item_id, d, meal, prod, cons, cust,
                                       me["user_id"], "Logged from FoodWise"))
    return {"produced": prod, "consumed": cons, "surplus": round(prod - cons, 2)}


@app.get("/production-records")
def list_production(limit: int = 100, me: Dict = Depends(auth)):
    mm = menu_map()
    rows = run(f"""SELECT production_id, production_date, item_id, meal_type, quantity_produced,
                          quantity_consumed, quantity_surplus, customers_served
                   FROM production_records WHERE org_id=%s AND item_id IN ({ids_sql(mm)})
                   ORDER BY production_date DESC, production_id DESC LIMIT %s""", (me["org_id"], limit))
    for r in rows:
        r["item"] = mm[r["item_id"]]["name"]
    return rows


class ProductionUpdate(BaseModel):
    quantity_produced: float
    quantity_consumed: float


@app.put("/production-records/{production_id}")
def update_production(production_id: int, b: ProductionUpdate, me: Dict = Depends(auth)):
    if not run("SELECT 1 FROM production_records WHERE production_id=%s AND org_id=%s", (production_id, me["org_id"])):
        raise HTTPException(404, "Record not found")
    if b.quantity_produced <= 0 or b.quantity_consumed < 0 or b.quantity_consumed > b.quantity_produced:
        raise HTTPException(400, "Produced must be > 0 and consumed cannot exceed produced")
    run("UPDATE production_records SET quantity_produced=%s, quantity_consumed=%s WHERE production_id=%s",
        (b.quantity_produced, b.quantity_consumed, production_id))
    return {"updated": production_id}


@app.delete("/production-records/{production_id}")
def delete_production(production_id: int, me: Dict = Depends(auth)):
    if not run("SELECT 1 FROM production_records WHERE production_id=%s AND org_id=%s", (production_id, me["org_id"])):
        raise HTTPException(404, "Record not found")
    run("DELETE FROM production_records WHERE production_id=%s", (production_id,))
    return {"deleted": production_id}


# ----------------------------- GET /inventory (stock, expiry, surplus flag) -----------------------------
@app.get("/inventory")
def inventory(me: Dict = Depends(auth)):
    mm = menu_map()
    rows = run(f"""SELECT pr.item_id, pr.quantity_produced, pr.quantity_consumed, pr.quantity_surplus,
                          DATE_ADD(pr.created_at, INTERVAL fc.shelf_life_hours HOUR) AS safe_until,
                          TIMESTAMPDIFF(MINUTE, NOW(), DATE_ADD(pr.created_at, INTERVAL fc.shelf_life_hours HOUR)) AS minutes_left
                   FROM production_records pr
                   JOIN food_items fi ON fi.item_id = pr.item_id
                   JOIN food_categories fc ON fc.category_id = fi.category_id
                   WHERE pr.org_id=%s AND pr.production_date=%s AND pr.item_id IN ({ids_sql(mm)})""",
               (me["org_id"], date.today().isoformat()))
    out = []
    for iid, m in mm.items():
        rs = [r for r in rows if r["item_id"] == iid]
        produced = sum(float(r["quantity_produced"]) for r in rs)
        consumed = sum(float(r["quantity_consumed"]) for r in rs)
        remaining = round(produced - consumed, 2)
        open_rows = [r for r in rs if float(r["quantity_surplus"]) > 0]
        safe_until = min((r["safe_until"] for r in open_rows), default=None)
        mins = min((r["minutes_left"] for r in open_rows), default=None)
        if not rs:
            status, action = "Nothing logged today", "Log production"
        elif remaining <= 0:
            status, action = "All consumed", "None"
        elif mins is not None and mins <= 0:
            status, action = "Safe window passed", "Record as waste"
        else:
            status, action = "Surplus risk", "Donate or discard"
        out.append({"item_id": iid, "name": m["name"], "unit": m["unit"], "produced": produced,
                    "consumed": consumed, "remaining": remaining, "safe_until": safe_until,
                    "minutes_left": mins, "status": status, "action": action,
                    "produced_value": round(produced * m["cost_per_unit"]),
                    "surplus_value": round(max(remaining, 0) * m["cost_per_unit"])})
    return out


# ----------------------------- POST/GET/DELETE /waste-records -----------------------------
class WasteIn(BaseModel):
    item_id: int
    quantity_wasted: float
    reason: str = "OVERPRODUCTION"
    waste_date: Optional[date] = None


@app.post("/waste-records")
def create_waste(w: WasteIn, me: Dict = Depends(auth)):
    if w.item_id not in menu_map():
        raise HTTPException(400, "Item is not on the menu")
    if w.quantity_wasted <= 0:
        raise HTTPException(400, "Enter a quantity greater than 0")
    reason = w.reason.upper()
    if reason not in REASONS:
        raise HTTPException(400, "Invalid waste reason")
    d = (w.waste_date or date.today()).isoformat()
    prod = run("""SELECT production_id FROM production_records WHERE org_id=%s AND item_id=%s AND production_date=%s
                  ORDER BY production_id DESC LIMIT 1""", (me["org_id"], w.item_id, d))
    # estimated_cost is left empty on purpose: the team's trigger fills it
    return run("""INSERT INTO waste_records (production_id, org_id, item_id, waste_date, quantity_wasted,
                                             waste_reason, recorded_by, notes)
                  VALUES (%s,%s,%s,%s,%s,%s,%s,'Logged from FoodWise')""",
               (prod[0]["production_id"] if prod else None, me["org_id"], w.item_id, d, w.quantity_wasted,
                reason, me["user_id"]))


@app.get("/waste-records")
def list_waste(limit: int = 100, me: Dict = Depends(auth)):
    mm = menu_map()
    rows = run(f"""SELECT waste_id, waste_date, item_id, quantity_wasted, waste_reason, estimated_cost
                   FROM waste_records WHERE org_id=%s AND item_id IN ({ids_sql(mm)})
                   ORDER BY waste_date DESC, waste_id DESC LIMIT %s""", (me["org_id"], limit))
    for r in rows:
        r["item"] = mm[r["item_id"]]["name"]
    return rows


@app.delete("/waste-records/{waste_id}")
def delete_waste(waste_id: int, me: Dict = Depends(auth)):
    if not run("SELECT 1 FROM waste_records WHERE waste_id=%s AND org_id=%s", (waste_id, me["org_id"])):
        raise HTTPException(404, "Record not found")
    run("DELETE FROM waste_records WHERE waste_id=%s", (waste_id,))
    return {"deleted": waste_id}


# ----------------------------- GET /analytics/waste-trend -----------------------------
@app.get("/analytics/waste-trend")
def waste_trend(me: Dict = Depends(auth)):
    ids = ids_sql(menu_map())
    waste = run(f"""SELECT waste_date, ROUND(SUM(quantity_wasted),2) AS quantity, ROUND(SUM(estimated_cost),2) AS cost
                    FROM waste_records WHERE org_id=%s AND item_id IN ({ids})
                    GROUP BY waste_date ORDER BY waste_date DESC LIMIT 7""", (me["org_id"],))
    prod = run(f"""SELECT pr.production_date, ROUND(SUM(pr.quantity_produced * fi.cost_per_unit),0) AS prepared,
                          ROUND(SUM(pr.quantity_surplus * fi.cost_per_unit),0) AS surplus
                   FROM production_records pr JOIN food_items fi ON fi.item_id = pr.item_id
                   WHERE pr.org_id=%s AND pr.item_id IN ({ids})
                   GROUP BY pr.production_date ORDER BY pr.production_date DESC LIMIT 7""", (me["org_id"],))
    return {"waste": list(reversed(waste)), "production": list(reversed(prod))}


# ----------------------------- POST/GET/DELETE /donations -----------------------------
class DonationIn(BaseModel):
    item_id: int
    quantity: float
    available_until: datetime
    safe_confirmed: bool


@app.post("/donations")
def create_donation(d: DonationIn, me: Dict = Depends(auth)):
    if not d.safe_confirmed:
        raise HTTPException(400, "Please confirm the food is safe and suitable to donate")
    if d.item_id not in menu_map():
        raise HTTPException(400, "Item is not on the menu")
    if d.quantity <= 0:
        raise HTTPException(400, "Enter a quantity greater than 0")
    now = datetime.now()
    if d.available_until <= now:
        raise HTTPException(400, "'Available until' must be in the future")
    cn = conn()
    try:
        cur = cn.cursor()
        cur.execute("""INSERT INTO donations (donor_org_id, donation_date, pickup_start, pickup_end, created_by, notes)
                       VALUES (%s,%s,%s,%s,%s,'Listed from FoodWise')""",
                    (me["org_id"], now.date(), now, d.available_until, me["user_id"]))
        did = cur.lastrowid
        cur.execute("""INSERT INTO donation_items (donation_id, item_id, quantity, prepared_at, best_before)
                       VALUES (%s,%s,%s,%s,%s)""",
                    (did, d.item_id, d.quantity, now - timedelta(hours=1), d.available_until))
        cn.commit()
        return {"donation_id": did}
    except Error as e:
        cn.rollback()
        raise HTTPException(400, e.msg)
    finally:
        cn.close()


@app.get("/donations")
def list_donations(me: Dict = Depends(auth)):
    mm = menu_map()
    ds = run("""SELECT d.donation_id, d.status, d.pickup_start, d.pickup_end,
                       (SELECT COUNT(*) FROM donation_requests dr WHERE dr.donation_id = d.donation_id) AS requests
                FROM donations d WHERE d.donor_org_id=%s ORDER BY d.donation_id DESC""", (me["org_id"],))
    if not ds:
        return []
    marks = ",".join(str(int(d["donation_id"])) for d in ds)
    items = run(f"""SELECT di.donation_id, di.item_id, di.quantity, fi.item_name, fi.unit
                    FROM donation_items di JOIN food_items fi ON fi.item_id = di.item_id
                    WHERE di.donation_id IN ({marks})""")
    for d in ds:
        parts = [f"{mm[i['item_id']]['name'] if i['item_id'] in mm else i['item_name']} - {float(i['quantity']):g} {i['unit']}"
                 for i in items if i["donation_id"] == d["donation_id"]]
        d["items"] = "; ".join(parts)
    return ds


@app.delete("/donations/{donation_id}")
def cancel_donation(donation_id: int, me: Dict = Depends(auth)):
    row = run("""SELECT status, (SELECT COUNT(*) FROM donation_requests r WHERE r.donation_id = d.donation_id) AS n
                 FROM donations d WHERE donation_id=%s AND donor_org_id=%s""", (donation_id, me["org_id"]))
    if not row:
        raise HTTPException(404, "Donation not found")
    if row[0]["status"] != "AVAILABLE" or row[0]["n"] > 0:
        raise HTTPException(400, "Only a donation nobody has requested yet can be cancelled")
    run("UPDATE donations SET status='CANCELLED' WHERE donation_id=%s", (donation_id,))
    return {"cancelled": donation_id}


@app.get("/ngos")
def ngos():
    return run("SELECT org_id, org_name, city FROM organizations WHERE org_type='NGO' AND is_active=TRUE ORDER BY org_name")


# ----------------------------- POST/GET/PATCH /donation-requests -----------------------------
class RequestIn(BaseModel):
    donation_id: int
    ngo_org_id: int
    people_to_serve: int
    remarks: Optional[str] = None


@app.post("/donation-requests")
def create_request(r: RequestIn, me: Dict = Depends(auth)):
    """NGO action. In this prototype the owner can simulate a partner's request."""
    if not run("SELECT 1 FROM donations WHERE donation_id=%s AND donor_org_id=%s", (r.donation_id, me["org_id"])):
        raise HTTPException(404, "Donation not found")
    u = run("SELECT user_id FROM users WHERE org_id=%s AND role='NGO_COORDINATOR' AND is_active=TRUE LIMIT 1",
            (r.ngo_org_id,))
    if not u:
        raise HTTPException(400, "This partner has no coordinator account")
    return run("""INSERT INTO donation_requests (donation_id, ngo_org_id, requested_by, people_to_serve, remarks)
                  VALUES (%s,%s,%s,%s,%s)""",
               (r.donation_id, r.ngo_org_id, u[0]["user_id"], r.people_to_serve, r.remarks))   # trigger validates


@app.get("/donation-requests")
def list_requests(me: Dict = Depends(auth)):
    return run("""SELECT dr.request_id, dr.donation_id, n.org_name AS partner, dr.people_to_serve, dr.status, dr.requested_at
                  FROM donation_requests dr
                  JOIN donations d ON d.donation_id = dr.donation_id
                  JOIN organizations n ON n.org_id = dr.ngo_org_id
                  WHERE d.donor_org_id=%s ORDER BY dr.request_id DESC""", (me["org_id"],))


class RequestPatch(BaseModel):
    status: str       # APPROVED | REJECTED


@app.patch("/donation-requests/{request_id}")
def patch_request(request_id: int, b: RequestPatch, me: Dict = Depends(auth)):
    r = run("""SELECT dr.ngo_org_id FROM donation_requests dr JOIN donations d ON d.donation_id = dr.donation_id
               WHERE dr.request_id=%s AND d.donor_org_id=%s""", (request_id, me["org_id"]))
    if not r:
        raise HTTPException(404, "Request not found")
    s = b.status.upper()
    if s == "APPROVED":
        vol = run("""SELECT user_id FROM users WHERE role='VOLUNTEER' AND is_active=TRUE
                     ORDER BY (org_id = %s) DESC, user_id LIMIT 1""", (r[0]["ngo_org_id"],))
        if not vol:
            raise HTTPException(400, "No volunteer available")
        call_proc("sp_approve_request", (request_id, vol[0]["user_id"]))   # team's procedure creates the delivery
    elif s == "REJECTED":
        run("UPDATE donation_requests SET status='REJECTED', responded_at=NOW() WHERE request_id=%s AND status='PENDING'",
            (request_id,))
    else:
        raise HTTPException(400, "Status must be APPROVED or REJECTED")
    return {"request_id": request_id, "status": s}


# ----------------------------- GET / PATCH /deliveries/{id} -----------------------------
@app.get("/deliveries")
def list_deliveries(me: Dict = Depends(auth)):
    return run("""SELECT dl.delivery_id, dr.donation_id, u.full_name AS volunteer, dl.status,
                         dl.pickup_time, dl.delivery_time, dl.distance_km
                  FROM delivery_records dl
                  JOIN donation_requests dr ON dr.request_id = dl.request_id
                  JOIN donations d ON d.donation_id = dr.donation_id
                  JOIN users u ON u.user_id = dl.volunteer_id
                  WHERE d.donor_org_id=%s ORDER BY dl.delivery_id DESC""", (me["org_id"],))


class DeliveryPatch(BaseModel):
    status: str       # PICKED_UP | DELIVERED | FAILED
    distance_km: Optional[float] = None


@app.patch("/deliveries/{delivery_id}")
def patch_delivery(delivery_id: int, b: DeliveryPatch, me: Dict = Depends(auth)):
    if not run("""SELECT 1 FROM delivery_records dl
                  JOIN donation_requests dr ON dr.request_id = dl.request_id
                  JOIN donations d ON d.donation_id = dr.donation_id
                  WHERE dl.delivery_id=%s AND d.donor_org_id=%s""", (delivery_id, me["org_id"])):
        raise HTTPException(404, "Delivery not found")
    if b.status.upper() not in ("PICKED_UP", "DELIVERED", "FAILED"):
        raise HTTPException(400, "Invalid status")
    run("UPDATE delivery_records SET status=%s, distance_km=COALESCE(%s, distance_km) WHERE delivery_id=%s",
        (b.status.upper(), b.distance_km, delivery_id))    # team's triggers set times + donation status
    return {"delivery_id": delivery_id, "status": b.status.upper()}


# ----------------------------- GET /predictions/waste (notebook model) -----------------------------
_MODEL: Dict[str, Any] = {"tried": False, "obj": None}


def load_model():
    if not _MODEL["tried"]:
        _MODEL["tried"] = True
        if joblib and os.path.exists(MODEL_PATH):
            try:
                _MODEL["obj"] = joblib.load(MODEL_PATH)
            except Exception as e:                       # version mismatch etc.
                print("Could not load model:", e)
    return _MODEL["obj"]


def predict_next_day(item, weekday, is_holiday, last7):
    """Same logic as the notebook's predict_next_day(). last7: oldest first."""
    saved = load_model()
    roll = float(np.mean(last7))
    if saved:
        row = {"item": item, "weekday": weekday, "is_holiday_num": int(is_holiday)}
        for k in range(1, 8):
            row[f"rel_lag_{k}"] = last7[-k] / roll
        demand = float(saved["model"].predict(pd.DataFrame([row])[saved["features"]])[0]) * roll
        buffer, source = float(saved["buffer"]), "XGBoost model (notebook)"      # <- BUFFER comes from the model file (11.4%)
    else:
        demand, buffer, source = roll, 0.114, "7-day average + 11.4% buffer (model file not found)"   # <- fallback BUFFER
    cook = demand * (1 + buffer)                                                  # <- BUFFER is applied here
    if item == "Fresh chapati":
        demand, cook = round(demand), int(np.ceil(cook))
        return {"demand": demand, "cook": cook, "expected_waste": cook - demand, "unit": "count", "source": source}
    return {"demand": round(demand, 1), "cook": round(cook, 1), "expected_waste": round(cook - demand, 1),
            "unit": "kg", "source": source}


@app.get("/predictions/waste")
def predictions_waste(is_holiday: Optional[bool] = None, me: Dict = Depends(auth)):
    tomorrow = date.today() + timedelta(days=1)
    weekday = tomorrow.strftime("%A")
    holiday = is_holiday if is_holiday is not None else weekday in ("Saturday", "Sunday")
    items, source = [], None
    for m in menu_rows():
        rows = run("""SELECT production_date, SUM(quantity_consumed) AS demand FROM production_records
                      WHERE org_id=%s AND item_id=%s GROUP BY production_date
                      ORDER BY production_date DESC LIMIT 7""", (me["org_id"], m["item_id"]))
        last7 = [float(r["demand"]) for r in reversed(rows)]
        if len(last7) < 7 or sum(last7) <= 0:
            items.append({"item_id": m["item_id"], "name": m["name"], "ready": False,
                          "days_logged": len(last7), "days_needed": 7})
            continue
        p = predict_next_day(m["model_name"], weekday, holiday, last7)
        source = p["source"]
        items.append({"item_id": m["item_id"], "name": m["name"], "ready": True, **p})
    return {"for_date": tomorrow.isoformat(), "weekday": weekday, "is_holiday": holiday,
            "source": source, "items": items}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)