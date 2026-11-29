from datetime import datetime
from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    type: Mapped[str] = mapped_column(String(20), default="donor")
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    food_items: Mapped[list["FoodItem"]] = relationship(back_populates="organization")


class FoodItem(Base):
    __tablename__ = "food_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    name: Mapped[str] = mapped_column(String(160))
    category: Mapped[str] = mapped_column(String(80), default="prepared")
    shelf_life_hours: Mapped[float] = mapped_column(Float, default=6)
    organization: Mapped[Organization] = relationship(back_populates="food_items")
    production_records: Mapped[list["ProductionRecord"]] = relationship(back_populates="food_item")
    waste_records: Mapped[list["WasteRecord"]] = relationship(back_populates="food_item")
    donations: Mapped[list["Donation"]] = relationship(back_populates="food_item")


class ProductionRecord(Base):
    __tablename__ = "production_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    food_item_id: Mapped[int] = mapped_column(ForeignKey("food_items.id"))
    quantity: Mapped[float] = mapped_column(Float)
    produced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    safe_until: Mapped[datetime] = mapped_column(DateTime)
    food_item: Mapped[FoodItem] = relationship(back_populates="production_records")


class WasteRecord(Base):
    __tablename__ = "waste_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    food_item_id: Mapped[int] = mapped_column(ForeignKey("food_items.id"))
    quantity: Mapped[float] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(String(160))
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    food_item: Mapped[FoodItem] = relationship(back_populates="waste_records")


class Donation(Base):
    __tablename__ = "donations"
    id: Mapped[int] = mapped_column(primary_key=True)
    food_item_id: Mapped[int] = mapped_column(ForeignKey("food_items.id"))
    quantity: Mapped[float] = mapped_column(Float)
    available_until: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(30), default="available")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    food_item: Mapped[FoodItem] = relationship(back_populates="donations")
    requests: Mapped[list["DonationRequest"]] = relationship(back_populates="donation")


class DonationRequest(Base):
    __tablename__ = "donation_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    donation_id: Mapped[int] = mapped_column(ForeignKey("donations.id"))
    ngo_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    requested_qty: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(30), default="requested")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    donation: Mapped[Donation] = relationship(back_populates="requests")
    ngo: Mapped[Organization] = relationship()
    delivery: Mapped["DeliveryRecord | None"] = relationship(back_populates="request", uselist=False)


class DeliveryRecord(Base):
    __tablename__ = "delivery_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("donation_requests.id"), unique=True)
    pickup_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="scheduled")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    request: Mapped[DonationRequest] = relationship(back_populates="delivery")
