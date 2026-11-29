from fastapi import APIRouter

from app.core.config import settings

router = APIRouter(tags=["Health"])


@router.get("/health")
def health_check():
    """Checks that the API itself is running (does not touch the database)."""
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.app_version,
    }
