"""
MySQL connection using SQLAlchemy.

Creating the engine does NOT open a connection, so the API can start even if
MySQL is temporarily down. A connection is only made when a query is executed.
"""
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

# URL.create() safely handles special characters (@, #, / ...) in the password.
DATABASE_URL = settings.database_url
if DATABASE_URL.startswith("mysql"):
    DATABASE_URL = URL.create(
        drivername="mysql+pymysql",
        username=settings.db_user,
        password=settings.db_password,
        host=settings.db_host,
        port=settings.db_port,
        database=settings.db_name,
        query={"charset": "utf8mb4"},
    )

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,   # test connections before use (avoids "MySQL has gone away")
    pool_recycle=3600,    # refresh connections older than 1 hour
    echo=settings.debug,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db():
    """FastAPI dependency: gives each request its own DB session and always closes it."""
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()
