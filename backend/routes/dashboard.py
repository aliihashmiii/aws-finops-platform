import os

from fastapi import APIRouter, Depends, HTTPException

from backend.api_state import get_service
from backend.schemas.models import SettingsPatch
from backend.services.finops_service import FinOpsService

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/health")
def health(service: FinOpsService = Depends(get_service)):
    return service.health()


@router.get("/mode")
def mode(service: FinOpsService = Depends(get_service)):
    return {"mode": service.mode, "account_id": service.data.get("account_id"), "region": service.data.get("region"), "warnings": service.warnings}


@router.get("/dashboard")
def dashboard(service: FinOpsService = Depends(get_service)):
    return service.dashboard()


@router.get("/settings")
def settings(service: FinOpsService = Depends(get_service)):
    return service.settings()


def settings_writable(service: FinOpsService) -> bool:
    """Settings change every number on screen, so a public live deployment is read-only
    unless the owner opts in with FINOPS_SETTINGS_WRITABLE=true."""
    flag = os.getenv("FINOPS_SETTINGS_WRITABLE")
    if flag is not None:
        return flag.strip().lower() in {"1", "true", "yes"}
    return service.mode == "demo"


@router.patch("/settings")
def update_settings(patch: SettingsPatch, service: FinOpsService = Depends(get_service)):
    if not settings_writable(service):
        raise HTTPException(status_code=403, detail="Settings are read-only on this deployment. Set FINOPS_SETTINGS_WRITABLE=true to allow changes.")
    return service.update_settings(patch.model_dump(exclude_unset=True))


@router.post("/analyze")
def analyze(service: FinOpsService = Depends(get_service)):
    return service.dashboard()
