"""
Database test endpoints. Every query here is READ-ONLY (SELECT only).
"""
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.schema import EXPECTED_TABLES, EXPECTED_VIEWS
from app.db.session import get_db

router = APIRouter(prefix="/db", tags=["Database"])


def _db_error_response(exc: SQLAlchemyError) -> JSONResponse:
    """Friendly error message (the password is never included)."""
    reason = str(getattr(exc, "orig", exc))
    return JSONResponse(
        status_code=503,
        content={"connected": False, "error": reason},
    )


@router.get("/test")
def test_database_connection(db: Session = Depends(get_db)):
    """Connects to MySQL and returns the current database name and MySQL version."""
    try:
        row = db.execute(text("SELECT DATABASE() AS db_name, VERSION() AS mysql_version")).one()
    except SQLAlchemyError as exc:
        return _db_error_response(exc)

    return {
        "connected": True,
        "database": row.db_name,
        "mysql_version": row.mysql_version,
    }


@router.get("/schema-check")
def check_existing_schema(db: Session = Depends(get_db)):
    """
    Confirms that all tables and views of the existing foodwise_db are present
    and returns the row count of every table.
    """
    try:
        found = db.execute(
            text(
                "SELECT TABLE_NAME, TABLE_TYPE FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE()"
            )
        ).all()
        found_tables = {r.TABLE_NAME for r in found if r.TABLE_TYPE == "BASE TABLE"}
        found_views = {r.TABLE_NAME for r in found if r.TABLE_TYPE == "VIEW"}

        row_counts = {}
        for table in EXPECTED_TABLES:
            if table in found_tables:
                # Table names come from our fixed list above, never from user input.
                row_counts[table] = db.execute(text(f"SELECT COUNT(*) FROM `{table}`")).scalar()
    except SQLAlchemyError as exc:
        return _db_error_response(exc)

    missing_tables = [t for t in EXPECTED_TABLES if t not in found_tables]
    missing_views = [v for v in EXPECTED_VIEWS if v not in found_views]

    return {
        "schema_ok": not missing_tables and not missing_views,
        "tables_found": len(EXPECTED_TABLES) - len(missing_tables),
        "tables_expected": len(EXPECTED_TABLES),
        "views_found": len(EXPECTED_VIEWS) - len(missing_views),
        "views_expected": len(EXPECTED_VIEWS),
        "missing_tables": missing_tables,
        "missing_views": missing_views,
        "row_counts": row_counts,
    }
