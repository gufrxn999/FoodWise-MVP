from datetime import datetime, timedelta
from statistics import mean
from datetime import date
from fastapi import Request
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload
from app.db.models import (Donation, DonationRequest, FoodItem, Organization,
    ProductionRecord, WasteRecord, DeliveryRecord)
from app.db.session import get_db

router = APIRouter(prefix="/api", tags=["Food operations"])

class OrganizationIn(BaseModel):
    name: str = Field(min_length=2)
    type: str = "donor"
    email: str | None = None
    city: str | None = None

class FoodItemIn(BaseModel):
    organization_id: int
    name: str = Field(min_length=2)
    category: str = "prepared"
    shelf_life_hours: float = Field(default=6, gt=0)

class ProductionIn(BaseModel):
    food_item_id: int
    quantity: float = Field(gt=0)
    produced_at: datetime | None = None

class WasteIn(BaseModel):
    food_item_id: int
    quantity: float = Field(gt=0)
    reason: str = Field(min_length=2)

class DonationIn(BaseModel):
    food_item_id: int
    quantity: float = Field(gt=0)
    available_until: datetime
    safety_confirmed: bool = False

class DonationRequestIn(BaseModel):
    donation_id: int
    ngo_id: int
    requested_qty: float = Field(gt=0)

def _org(o: Organization):
    return {"id": o.id, "name": o.name, "type": o.type, "email": o.email, "city": o.city}

def _item(i: FoodItem):
    return {"id": i.id, "organization_id": i.organization_id, "name": i.name, "category": i.category, "shelf_life_hours": i.shelf_life_hours}

@router.get("/organizations")
def organizations(db: Session = Depends(get_db)):
    return [_org(o) for o in db.scalars(select(Organization).order_by(Organization.name)).all()]

@router.post("/organizations", status_code=201)
def create_organization(payload: OrganizationIn, db: Session = Depends(get_db)):
    obj = Organization(**payload.model_dump()); db.add(obj); db.commit(); db.refresh(obj); return _org(obj)

@router.get("/food-items")
def food_items(db: Session = Depends(get_db)):
    return [_item(i) for i in db.scalars(select(FoodItem).order_by(FoodItem.name)).all()]

@router.post("/food-items", status_code=201)
def create_food_item(payload: FoodItemIn, db: Session = Depends(get_db)):
    if not db.get(Organization, payload.organization_id): raise HTTPException(404, "Organization not found")
    obj = FoodItem(**payload.model_dump()); db.add(obj); db.commit(); db.refresh(obj); return _item(obj)

@router.post("/production-records", status_code=201)
def create_production(payload: ProductionIn, db: Session = Depends(get_db)):
    item = db.get(FoodItem, payload.food_item_id)
    if not item: raise HTTPException(404, "Food item not found")
    produced = payload.produced_at or datetime.utcnow()
    obj = ProductionRecord(food_item_id=item.id, quantity=payload.quantity, produced_at=produced,
                           safe_until=produced + timedelta(hours=item.shelf_life_hours))
    db.add(obj); db.commit(); db.refresh(obj)
    return {"id": obj.id, "food_item_id": obj.food_item_id, "item": item.name, "quantity": obj.quantity, "produced_at": obj.produced_at, "safe_until": obj.safe_until}

@router.post("/waste-records", status_code=201)
def create_waste(payload: WasteIn, db: Session = Depends(get_db)):
    if not db.get(FoodItem, payload.food_item_id): raise HTTPException(404, "Food item not found")
    obj = WasteRecord(**payload.model_dump()); db.add(obj); db.commit(); db.refresh(obj)
    return {"id": obj.id, "food_item_id": obj.food_item_id, "quantity": obj.quantity, "reason": obj.reason, "recorded_at": obj.recorded_at}

@router.get("/inventory")
def inventory(db: Session = Depends(get_db)):
    produced = select(func.coalesce(func.sum(ProductionRecord.quantity), 0)).where(ProductionRecord.food_item_id == FoodItem.id).scalar_subquery()
    wasted = select(func.coalesce(func.sum(WasteRecord.quantity), 0)).where(WasteRecord.food_item_id == FoodItem.id).scalar_subquery()
    rows = db.execute(select(FoodItem, produced, wasted).order_by(FoodItem.name)).all()
    return [{"id": i.id, "name": i.name, "produced": float(p or 0), "wasted": float(w or 0), "remaining": max(float(p or 0) - float(w or 0), 0)} for i,p,w in rows]

@router.post("/donations", status_code=201)
def create_donation(payload: DonationIn, db: Session = Depends(get_db)):
    if not payload.safety_confirmed:
        raise HTTPException(400, "Confirm the food is safe and suitable before listing it")
    item = db.get(FoodItem, payload.food_item_id)
    if not item: raise HTTPException(404, "Food item not found")
    if payload.available_until <= datetime.utcnow():
        raise HTTPException(400, "Availability must end in the future")
    produced = db.scalar(select(func.coalesce(func.sum(ProductionRecord.quantity), 0)).where(ProductionRecord.food_item_id == item.id)) or 0
    wasted = db.scalar(select(func.coalesce(func.sum(WasteRecord.quantity), 0)).where(WasteRecord.food_item_id == item.id)) or 0
    already_listed = db.scalar(select(func.coalesce(func.sum(Donation.quantity), 0)).where(Donation.food_item_id == item.id, Donation.status.in_(["available", "requested"]))) or 0
    available = max(float(produced) - float(wasted) - float(already_listed), 0)
    if payload.quantity > available:
        raise HTTPException(400, f"Only {available:g} kg is currently available to donate")
    obj = Donation(**payload.model_dump(exclude={"safety_confirmed"})); db.add(obj); db.commit(); db.refresh(obj)
    return {"id": obj.id, "item": item.name, "food_item_id": obj.food_item_id, "quantity": obj.quantity, "available_until": obj.available_until, "status": obj.status}

@router.get("/donations")
def donations(status: str | None = Query(None), db: Session = Depends(get_db)):
    query = select(Donation).options(joinedload(Donation.food_item)).order_by(Donation.created_at.desc())
    if status: query = query.where(Donation.status == status)
    return [{"id": d.id, "item": d.food_item.name, "food_item_id": d.food_item_id, "quantity": d.quantity, "available_until": d.available_until, "status": d.status} for d in db.scalars(query).all()]

@router.post("/donation-requests", status_code=201)
def create_request(payload: DonationRequestIn, db: Session = Depends(get_db)):
    donation = db.get(Donation, payload.donation_id); ngo = db.get(Organization, payload.ngo_id)
    if not donation or not ngo or ngo.type != "ngo": raise HTTPException(404, "Donation or NGO not found")
    if donation.available_until <= datetime.utcnow(): raise HTTPException(400, "This donation has passed its safe availability window")
    if donation.status != "available" or payload.requested_qty > donation.quantity: raise HTTPException(400, "Donation is unavailable or quantity is too high")
    obj = DonationRequest(**payload.model_dump()); donation.status = "requested"; db.add(obj); db.commit(); db.refresh(obj)
    return {"id": obj.id, "donation_id": obj.donation_id, "ngo_id": obj.ngo_id, "requested_qty": obj.requested_qty, "status": obj.status}

@router.get("/donation-requests")
def donation_requests(db: Session = Depends(get_db)):
    rows = db.scalars(select(DonationRequest).options(
        joinedload(DonationRequest.donation).joinedload(Donation.food_item),
        joinedload(DonationRequest.ngo), joinedload(DonationRequest.delivery),
    ).order_by(DonationRequest.created_at.desc())).all()
    return [{"id": r.id, "item": r.donation.food_item.name, "donor": r.donation.food_item.organization.name,
             "ngo": r.ngo.name, "quantity": r.requested_qty, "status": r.status,
             "delivery_status": r.delivery.status if r.delivery else "requested",
             "available_until": r.donation.available_until} for r in rows]

@router.patch("/deliveries/{request_id}")
def update_delivery(request_id: int, status: str = Query(..., pattern="^(scheduled|picked_up|delivered|cancelled)$"), db: Session = Depends(get_db)):
    req = db.get(DonationRequest, request_id)
    if not req: raise HTTPException(404, "Request not found")
    allowed = {"requested": {"scheduled", "cancelled"}, "scheduled": {"picked_up", "cancelled"},
               "picked_up": {"delivered", "cancelled"}, "delivered": set(), "cancelled": set()}
    current = req.delivery.status if req.delivery else "requested"
    if status not in allowed[current]: raise HTTPException(400, f"Cannot move a {current} request to {status}")
    delivery = req.delivery or DeliveryRecord(request_id=req.id)
    delivery.status = status; delivery.pickup_time = delivery.pickup_time or datetime.utcnow()
    if status == "delivered": delivery.delivered_at = datetime.utcnow(); req.status = "fulfilled"; req.donation.status = "distributed"
    elif status == "cancelled": req.status = "cancelled"; req.donation.status = "available"
    db.add(delivery); db.commit(); db.refresh(delivery)
    return {"request_id": request_id, "status": delivery.status, "delivered_at": delivery.delivered_at}

@router.get("/analytics/summary")
def summary(db: Session = Depends(get_db)):
    produced = float(db.scalar(select(func.coalesce(func.sum(ProductionRecord.quantity), 0))) or 0)
    wasted = float(db.scalar(select(func.coalesce(func.sum(WasteRecord.quantity), 0))) or 0)
    donated = float(db.scalar(select(func.coalesce(func.sum(Donation.quantity), 0)).where(Donation.status == "distributed")) or 0)
    return {"produced_kg": round(produced, 2), "wasted_kg": round(wasted, 2), "donated_kg": round(donated, 2), "waste_rate": round(wasted / produced * 100, 1) if produced else 0, "meals_saved": round(donated * 4)}

@router.get("/analytics/waste-trend")
def waste_trend(db: Session = Depends(get_db)):
    rows = db.execute(select(func.date(WasteRecord.recorded_at), func.sum(WasteRecord.quantity)).group_by(func.date(WasteRecord.recorded_at)).order_by(func.date(WasteRecord.recorded_at))).all()
    return [{"date": str(day), "quantity": round(float(qty), 2)} for day, qty in rows]

@router.get("/predictions/waste")
def prediction(request: Request, food_item_id: int | None = None, db: Session = Depends(get_db)):
    item = db.get(FoodItem, food_item_id) if food_item_id else db.scalar(select(FoodItem).order_by(FoodItem.id))
    if not item:
        return {"food_item_id": food_item_id, "predicted_demand_kg": 0, "recommended_production_kg": 0, "predicted_waste_kg": 0, "method": "waiting for food item", "model_status": "no data", "training_rows": 0}
    records = db.scalars(select(ProductionRecord).where(ProductionRecord.food_item_id == item.id).order_by(ProductionRecord.produced_at.desc()).limit(7)).all()
    history = [float(row.quantity) for row in reversed(records)]
    predictor = getattr(request.app.state, "predictor", None)
    if predictor and len(history) == 7:
        try:
            forecast = predictor.predict_next_day(item.name, date.today().strftime("%A"), False, history)
            return {"food_item_id": item.id, "item": item.name, "predicted_demand_kg": forecast["demand"], "recommended_production_kg": forecast["cook"], "predicted_waste_kg": forecast["expected_waste"], "method": f"trained {predictor.model_name} model", "model_status": "ready", "training_rows": len(records)}
        except (ValueError, KeyError):
            pass
    baseline = mean(history) if history else 0
    return {"food_item_id": item.id, "item": item.name, "predicted_demand_kg": round(baseline, 2), "recommended_production_kg": round(baseline, 2), "predicted_waste_kg": 0, "method": "recent production baseline", "model_status": "need 7 records or compatible item name", "training_rows": len(records)}

