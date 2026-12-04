"""Feature readiness built from local state."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import CapabilitiesResponse, NotebookLMCapability
from app.services.capabilities import get_capabilities, recheck_notebooklm

router = APIRouter(prefix="/api/capabilities", tags=["capabilities"])


@router.get("", response_model=CapabilitiesResponse)
async def read_capabilities(db: AsyncSession = Depends(get_db)):
    return await get_capabilities(db)


@router.post("/notebooklm/recheck", response_model=NotebookLMCapability)
async def refresh_notebooklm():
    return await recheck_notebooklm()
