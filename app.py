import html as _html
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="FoodWise — good food, shared well", page_icon="🌿",
                   layout="wide", initial_sidebar_state="collapsed")

esc = _html.escape
ULBL = {"KG": "kg", "PIECE": "pcs", "LITRE": "L", "count": "pcs", "kg": "kg"}
MEALS = ["BREAKFAST", "LUNCH", "SNACKS", "DINNER"]

LEAF = ('<svg width="30" height="30" viewBox="0 0 24 24" style="vertical-align:-6px;margin-right:6px">'
        '<path d="M4 20C4 11 10 4 20 4c0 10-6 16-16 16z" fill="#2f5d46"/>'
        '<path d="M5 19L15 9" stroke="#f5f4ec" stroke-width="1.5" stroke-linecap="round"/></svg>')
BRAND = f'<div class="brand">{LEAF}foodwise<span>.</span></div>'

# st.fragment: widgets inside a fragment rerun only that box, not the whole page (faster)
fragment = getattr(st, "fragment", None) or getattr(st, "experimental_fragment", None)
if fragment is None:
    def fragment(f):
        return f


def H(s):
    return "".join(line.strip() for line in s.splitlines())


def md(s):
    st.markdown(H(s), unsafe_allow_html=True)


md("""<style>
@import url('https://fonts.googleapis.com/css2?family=Fraunces:ital,wght@0,500;0,600;1,500&family=Inter:wght@400;500;600&display=swap');
:root{--bg:#f5f4ec;--ink:#1f2a24;--muted:#6b7468;--green:#2f5d46;--soft:#e2eadb;--accent:#e2793f;--card:#fffdf7;--line:#e3e0d2;}
.stApp{background:var(--bg);color:var(--ink);font-family:'Inter',sans-serif;}
header[data-testid="stHeader"]{background:transparent;}
#MainMenu,footer{visibility:hidden;}
.block-container{max-width:1180px;padding-top:1.2rem;padding-bottom:4rem;}
.brand{font-family:'Fraunces',serif;font-size:1.7rem;font-weight:600;color:var(--green);}
.brand span{color:var(--accent);}
.eyebrow{font-size:.72rem;letter-spacing:.14em;text-transform:uppercase;color:var(--accent);font-weight:600;margin-bottom:.3rem;}
.h2{font-family:'Fraunces',serif;font-size:2.3rem;line-height:1.1;font-weight:500;margin:.2rem 0 .6rem;}
.h3{font-family:'Fraunces',serif;font-size:1.5rem;font-weight:500;margin:0 0 .6rem;}
em{color:var(--green);}
.lead{color:var(--muted);font-size:1.05rem;max-width:36rem;line-height:1.55;}
.muted{color:var(--muted);font-size:.88rem;}
.pill{display:inline-block;padding:.5rem 1.1rem;border-radius:999px;border:1px solid var(--line);color:var(--ink)!important;text-decoration:none!important;font-size:.9rem;background:var(--card);}
.rule{height:1px;background:var(--line);margin:.6rem 0 1.6rem;}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:20px;padding:1rem 1.2rem;}
.kpi small{color:var(--muted);font-size:.72rem;text-transform:uppercase;letter-spacing:.08em;display:block;}
.kpi b{font-family:'Fraunces',serif;font-size:1.9rem;color:var(--green);font-weight:500;}
[data-testid="stVerticalBlockBorderWrapper"]{background:var(--card);border-radius:24px;border-color:var(--line)!important;}
.row{display:flex;justify-content:space-between;align-items:center;gap:1rem;padding:.7rem 0;border-bottom:1px dashed var(--line);}
.name{font-weight:600;} .sub{color:var(--muted);font-size:.82rem;}
.big{font-family:'Fraunces',serif;font-size:1.6rem;color:var(--green);text-align:right;}
.big small{font-size:.8rem;color:var(--muted);font-family:'Inter',sans-serif;}
.badge{border-radius:999px;padding:.15rem .7rem;font-size:.72rem;font-weight:600;background:var(--soft);color:var(--green);white-space:nowrap;}
.badge.warn{background:#fbe6d6;color:#b0551c;} .badge.bad{background:#f6d9d6;color:#a4332a;}
.empty{color:var(--muted);font-size:.92rem;padding:.8rem 0;}
.stButton>button,[data-testid^="stBaseButton"]{border-radius:999px!important;padding:.45rem 1.3rem!important;}
.stButton>button[kind="primary"],button[data-testid="stBaseButton-primary"],button[data-testid="stBaseButton-primaryFormSubmit"]{background:var(--green)!important;border-color:var(--green)!important;color:#fff!important;}
div[role="radiogroup"]{gap:.4rem;}
</style>""")

API = st.sidebar.text_input("FastAPI URL", "http://127.0.0.1:8000")


# ----------------------------- API helpers (one shared HTTP session, parallel loading) -----------------------------
@st.cache_resource
def get_session():
    return requests.Session()


SESS = get_session()


def api(method, path, **kw):
    """Plain HTTP call. Returns (data, error). No Streamlit calls inside, so it is safe in threads."""
    try:
        r = SESS.request(method, API + path, timeout=120, **kw)
    except requests.RequestException as e:
        return None, f"Cannot reach the API: {e}"
    if r.status_code >= 400:
        try:
            return None, str(r.json().get("detail", r.text))
        except Exception:
            return None, r.text
    return r.json(), None


def call(method, path, **kw):
    data, err = api(method, path, **kw)
    if err:
        st.error(err)
        return None
    return data


def fetch_all(paths):
    """Load several GET endpoints at the same time."""
    with ThreadPoolExecutor(max_workers=len(paths)) as ex:
        futs = {p: ex.submit(api, "GET", p) for p in paths}
        out, errs = {}, set()
        for p, f in futs.items():
            data, err = f.result()
            if err:
                errs.add(err)
            out[p] = data
    for e in errs:
        st.error(e)
    return out


@st.cache_data(ttl=300, show_spinner=False)
def cached_get(url):
    r = requests.get(url, timeout=30)
    if r.status_code >= 400:
        try:
            d = r.json().get("detail", r.text)
        except Exception:
            d = r.text
        raise RuntimeError(d)
    return r.json()


def lookup(path):
    """Cached GET for data that rarely changes (menu, restaurant name, partner list)."""
    try:
        return cached_get(API + path)
    except Exception as e:
        st.error(str(e))
        return None


def flash(msg):
    st.session_state["flash"] = msg
    st.rerun()


# ----------------------------- Header -----------------------------
me = lookup("/me")
if not me:
    st.stop()

h1, h2, h3 = st.columns([1.2, 2.2, 1.6])
h1.markdown(BRAND, unsafe_allow_html=True)
page = h2.radio("Navigate", ["Workspace", "Records"], horizontal=True, label_visibility="collapsed")
h3.markdown(f'<div style="text-align:right"><span class="muted" style="margin-right:.8rem">{esc(me["org_name"])}</span>'
            f'<a class="pill" href="{API}/docs" target="_blank">API docs ↗</a></div>', unsafe_allow_html=True)
md('<div class="rule"></div>')

menu = lookup("/menu")
if not menu:
    st.stop()
MENU = {m["item_id"]: m for m in menu}
NAMES = {i: m["name"] for i, m in MENU.items()}


# =====================================================================
# Workspace boxes that change often are fragments (they rerun alone)
# =====================================================================
@fragment
def log_card():
    with st.container(border=True):
        md('<div class="eyebrow">Operations</div><div class="h3">Log today’s activity</div>')
        iid = st.selectbox("Food item", list(NAMES), format_func=lambda x: NAMES[x])
        unit = ULBL[MENU[iid]["unit"]]
        c1, c2 = st.columns(2)
        qty = c1.number_input(f"Quantity ({unit})", min_value=0.0, value=0.0, step=1.0)
        meal = c2.selectbox("Meal", MEALS, index=1, format_func=str.title)
        action = st.radio("Action", ["Produced", "Consumed", "Wasted"], horizontal=True)
        reason = None
        if action == "Wasted":
            reason = st.selectbox("Reason", ["OVERPRODUCTION", "SPOILAGE", "PLATE_WASTE", "PREPARATION", "EXPIRED", "OTHER"],
                                  format_func=lambda x: x.replace("_", " ").title())
        if st.button("Save activity →", type="primary"):
            if qty <= 0:
                st.warning("Enter a quantity greater than 0.")
            else:
                if action == "Produced":
                    r = call("POST", "/production-records", json={"item_id": iid, "quantity_produced": qty, "meal_type": meal})
                elif action == "Consumed":
                    r = call("POST", "/production-records", json={"item_id": iid, "quantity_consumed": qty, "meal_type": meal})
                else:
                    r = call("POST", "/waste-records", json={"item_id": iid, "quantity_wasted": qty, "reason": reason})
                if r:
                    flash(f"Saved: {action.lower()} {qty:g} {unit} of {NAMES[iid]}.")


@fragment
def surplus_card():
    with st.container(border=True):
        md('<div class="eyebrow">A good next step</div><div class="h3">List safe surplus</div>')
        siid = st.selectbox("Food item", list(NAMES), format_func=lambda x: NAMES[x], key="s_item")
        su = ULBL[MENU[siid]["unit"]]
        sq = st.number_input(f"Quantity ({su})", min_value=0.0, value=0.0, step=1.0, key="s_qty")
        t1, t2 = st.columns(2)
        ud = t1.date_input("Available until (date)", date.today(), key="s_d")
        ut = t2.time_input("Time", (datetime.now() + timedelta(hours=3)).time().replace(second=0, microsecond=0), key="s_t")
        safe_ok = st.checkbox("I confirm this food is safe and suitable to donate.")
        if st.button("Publish surplus →", type="primary", disabled=not safe_ok):
            r = call("POST", "/donations", json={"item_id": siid, "quantity": sq,
                                                 "available_until": datetime.combine(ud, ut).isoformat(),
                                                 "safe_confirmed": safe_ok})
            if r:
                flash(f"Surplus listed as donation #{r['donation_id']}.")


@fragment
def donations_card(dons):
    with st.container(border=True):
        md('<div class="eyebrow">Ready to be shared</div><div class="h3">Your donations</div>')
        if not dons:
            md('<div class="empty">No donations listed yet.</div>')
        for x in dons:
            cls = "warn" if x["status"] == "REQUESTED" else ""
            md(f'<div class="row"><div><div class="name">#{x["donation_id"]} · {esc(x["items"])}</div>'
               f'<div class="sub">Pickup until {str(x["pickup_end"])[:16].replace("T", " ")} · {x["requests"]} request(s)</div></div>'
               f'<span class="badge {cls}">{x["status"].title()}</span></div>')
        open_d = [x for x in dons if x["status"] in ("AVAILABLE", "REQUESTED")]
        if open_d:
            with st.expander("Partner requests (simulate a community partner)"):
                ngos = lookup("/ngos") or []
                if ngos:
                    did = st.selectbox("Donation", [x["donation_id"] for x in open_d], format_func=lambda i: f"#{i}")
                    ngo = st.selectbox("Community partner", [n["org_id"] for n in ngos],
                                       format_func=lambda i: next(n["org_name"] for n in ngos if n["org_id"] == i))
                    ppl = st.number_input("People to serve", 1, 1000, 50)
                    if st.button("Send request as partner"):
                        if call("POST", "/donation-requests", json={"donation_id": did, "ngo_org_id": ngo,
                                                                    "people_to_serve": int(ppl)}):
                            flash("Partner request received.")


@fragment
def delivery_card():
    d = fetch_all(["/donation-requests", "/deliveries"])
    reqs, dl = d["/donation-requests"] or [], d["/deliveries"] or []
    with st.container(border=True):
        md('<div class="eyebrow">On the way</div><div class="h3">Pickup &amp; delivery</div>')
        p1, p2 = st.columns(2, gap="large")
        with p1:
            st.caption("Requests on your donations")
            if reqs:
                st.dataframe(pd.DataFrame(reqs)[["request_id", "donation_id", "partner", "people_to_serve", "status"]],
                             use_container_width=True, hide_index=True)
                pend = [r["request_id"] for r in reqs if r["status"] == "PENDING"]
                if pend:
                    rid = st.selectbox("Pending request", pend)
                    x1, x2 = st.columns(2)
                    if x1.button("Approve", type="primary"):
                        if call("PATCH", f"/donation-requests/{rid}", json={"status": "APPROVED"}):
                            flash("Approved. A pickup was assigned.")
                    if x2.button("Reject"):
                        if call("PATCH", f"/donation-requests/{rid}", json={"status": "REJECTED"}):
                            flash("Request rejected.")
            else:
                md('<div class="empty">No requests yet.</div>')
        with p2:
            st.caption("Deliveries")
            if dl:
                st.dataframe(pd.DataFrame(dl)[["delivery_id", "donation_id", "volunteer", "status", "distance_km"]],
                             use_container_width=True, hide_index=True)
                q1, q2 = st.columns(2)
                did2 = q1.selectbox("Delivery", [x["delivery_id"] for x in dl])
                stt = q2.selectbox("New status", ["PICKED_UP", "DELIVERED", "FAILED"])
                if st.button("Update delivery"):
                    if call("PATCH", f"/deliveries/{did2}", json={"status": stt}):
                        flash("Delivery updated.")
            else:
                md('<div class="empty">No deliveries yet.</div>')


# =====================================================================
# WORKSPACE
# =====================================================================
if page == "Workspace":
    if st.session_state.get("flash"):
        st.success(st.session_state.pop("flash"))
    md(f"""<div class="eyebrow">{esc(me["org_name"])}</div>
    <div class="h2">Welcome</div>
    <p class="lead">Log today’s activity and your kitchen’s numbers will appear here.</p>""")

    data = fetch_all(["/inventory", "/analytics/waste-trend", "/donations", "/predictions/waste"])
    inv = data["/inventory"] or []
    trend = data["/analytics/waste-trend"] or {"waste": [], "production": []}
    dons = data["/donations"] or []
    pred = data["/predictions/waste"]

    k = st.columns(4)
    kpis = [("Prepared today (₹)", sum(i["produced_value"] for i in inv)),
            ("Surplus today (₹)", sum(i["surplus_value"] for i in inv)),
            ("Waste, last 7 days (₹)", round(sum(float(w["cost"] or 0) for w in trend["waste"]))),
            ("Donations listed", len(dons))]
    for col, (label, val) in zip(k, kpis):
        col.markdown(H(f'<div class="kpi"><small>{label}</small><b>{val:,}</b></div>'), unsafe_allow_html=True)
    md('<div style="height:1rem"></div>')

    # ---- Row 1: log activity + planning hint ----
    a, b = st.columns([1.2, 1], gap="large")
    with a:
        log_card()
    with b:
        with st.container(border=True):
            md('<div class="eyebrow">A heads-up for tomorrow</div><div class="h3">Planning hint</div>')
            if pred:
                rows = ""
                for i in pred["items"]:
                    if i["ready"]:
                        u = ULBL[i["unit"]]
                        rows += (f'<div class="row"><div><div class="name">{esc(i["name"])}</div>'
                                 f'<div class="sub">expected demand {i["demand"]:g} {u} · extra {i["expected_waste"]:g} {u} as buffer</div></div>'
                                 f'<div class="big">{i["cook"]:g}<small> {u} to cook</small></div></div>')
                    else:
                        rows += (f'<div class="row"><div><div class="name">{esc(i["name"])}</div>'
                                 f'<div class="sub">Needs {i["days_needed"]} days of consumption records</div></div>'
                                 f'<span class="badge">{i["days_logged"]}/{i["days_needed"]} days</span></div>')
                md(f'<div class="muted">Plan for <b>{pred["weekday"]}</b>, from your own records</div>{rows}')
                if pred["source"]:
                    st.caption(f"Model: {pred['source']}")

    # ---- Row 2: food at a glance (inventory) + waste trend ----
    c, d = st.columns([1.2, 1], gap="large")
    with c:
        with st.container(border=True):
            md('<div class="eyebrow">In your kitchen</div><div class="h3">Food at a glance</div>')
            if not any(i["produced"] for i in inv):
                md('<div class="empty">Nothing logged today. Log production above to see stock, safe time and surplus here.</div>')
            for i in inv:
                u = ULBL[i["unit"]]
                cls = {"Surplus risk": "warn", "Safe window passed": "bad"}.get(i["status"], "")
                safe = ""
                if i["safe_until"]:
                    left_m = i["minutes_left"]
                    safe = (f' · safe until {i["safe_until"][11:16]} ({left_m // 60}h {left_m % 60}m left)'
                            if left_m > 0 else f' · safe window ended {i["safe_until"][11:16]}')
                md(f'<div class="row"><div><div class="name">{esc(i["name"])}</div>'
                   f'<div class="sub">Produced {i["produced"]:g} · consumed {i["consumed"]:g} · remaining {i["remaining"]:g} {u}{safe}</div>'
                   f'<div class="sub">Action: {esc(i["action"])}</div></div>'
                   f'<span class="badge {cls}">{esc(i["status"])}</span></div>')
    with d:
        with st.container(border=True):
            md('<div class="eyebrow">Waste trend</div><div class="h3">Where waste adds up</div>')
            if trend["waste"]:
                df = pd.DataFrame(trend["waste"])
                df["day"] = pd.to_datetime(df["waste_date"]).dt.strftime("%d %b")
                st.bar_chart(df.set_index("day")["cost"].astype(float), color="#e2793f", height=230)
                st.caption("Waste cost (₹) per day, latest 7 days with records")
            else:
                md('<div class="empty">No waste logged yet.</div>')

    # ---- Row 3: list surplus + my donations ----
    e, g = st.columns([1, 1.2], gap="large")
    with e:
        surplus_card()
    with g:
        donations_card(dons)

    # ---- Row 4: pickup & delivery ----
    delivery_card()

# =====================================================================
# RECORDS (read / update / delete your own data)
# =====================================================================
else:
    if st.session_state.get("flash"):
        st.success(st.session_state.pop("flash"))