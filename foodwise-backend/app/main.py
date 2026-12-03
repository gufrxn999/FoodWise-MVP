"""
FoodWise API - entry point.

Run from the foodwise-backend folder with:
    uvicorn app.main:app --reload
"""
from contextlib import asynccontextmanager
from pathlib import Path
from datetime import datetime, timedelta
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from app.api.routes import database, health, operations
from app.core.config import settings
from app.db.models import Base, FoodItem, Organization, ProductionRecord
from app.db.session import engine, SessionLocal
from app.core.config import BASE_DIR
from foodwise_model import FoodwisePredictor

FRONTEND_DIR = Path(__file__).resolve().parents[1] / "frontend"

def seed_demo_data():
    with SessionLocal() as db:
        if db.scalar(select(Organization.id).limit(1)):
            return
        donor = Organization(name="Green Spoon Kitchen", type="donor", email="hello@greenspoon.example", city="Bengaluru")
        ngo = Organization(name="Community Food Network", type="ngo", email="impact@cfn.example", city="Bengaluru")
        db.add_all([donor, ngo]); db.flush()
        items = [FoodItem(organization_id=donor.id, name="Veg biryani", category="prepared", shelf_life_hours=6), FoodItem(organization_id=donor.id, name="Dal makhani", category="prepared", shelf_life_hours=5), FoodItem(organization_id=donor.id, name="Fresh chapati", category="bakery", shelf_life_hours=8)]
        db.add_all(items); db.flush()
        # Seven days of clearly labeled demo history makes the trained forecast usable on first launch.
        now = datetime.utcnow()
        for index, item in enumerate(items):
            for day in range(7, 0, -1):
                qty = [38, 41, 36, 44, 47, 42, 40][(day + index) % 7] * (1 + index * 0.3)
                produced = now - timedelta(days=day)
                db.add(ProductionRecord(food_item_id=item.id, quantity=qty, produced_at=produced, safe_until=produced + timedelta(hours=item.shelf_life_hours)))
        db.commit()

@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    seed_demo_data()
    artifact = BASE_DIR / "model" / "foodwise_model.joblib"
    app.state.predictor = FoodwisePredictor.load(artifact) if artifact.exists() else None
    yield

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Backend for the FoodWise Food Waste Prediction and Redistribution Management System.",
    lifespan=lifespan,
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# Register route groups here. Future modules (organizations, donations, ...) go in the same way.
app.include_router(health.router)
app.include_router(database.router)
app.include_router(operations.router)

if FRONTEND_DIR.exists():
    app.mount("/ui", StaticFiles(directory=FRONTEND_DIR, html=True), name="ui")


@app.get("/", tags=["Root"], include_in_schema=False)
def root():
    if FRONTEND_DIR.exists():
        return FileResponse(FRONTEND_DIR / "index.html")
    return {"message": "Welcome to the FoodWise API", "docs": "/docs"}

