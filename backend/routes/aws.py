import csv
import io
import json

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from backend.api_state import get_service
from backend.services.finops_service import FinOpsService

router = APIRouter(prefix="/api", tags=["aws"])


@router.get("/costs")
def costs(service: FinOpsService = Depends(get_service)):
    return service.costs()


@router.get("/cost-history")
def cost_history(service: FinOpsService = Depends(get_service)):
    return service.cost_history()


@router.get("/waste")
def waste(service: FinOpsService = Depends(get_service)):
    return service.waste()


@router.get("/recommendations")
def recommendations(platform: str | None = Query(default=None), service: FinOpsService = Depends(get_service)):
    items = service.recommendations()
    if platform:
        items["recommendations"] = [item for item in items["recommendations"] if item["platform"].lower() == platform.lower()]
    return items


@router.get("/forecast")
def forecast(service: FinOpsService = Depends(get_service)):
    return service.forecast()


@router.get("/governance")
def governance(service: FinOpsService = Depends(get_service)):
    return service.governance()


@router.get("/recommendations/{recommendation_id}")
def explain_recommendation(recommendation_id: str, service: FinOpsService = Depends(get_service)):
    result = service.explain(recommendation_id)
    if result["finding"] is None:
        raise HTTPException(status_code=404, detail=f"No finding with id {recommendation_id}")
    return result


@router.get("/focus")
def focus(format: str = Query(default="json", pattern="^(json|csv)$"), service: FinOpsService = Depends(get_service)):
    """Cost rows with FOCUS 1.3 column names, as JSON or as a CSV download."""
    export = service.focus()
    if format == "json":
        return export
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=export["columns"], extrasaction="ignore")
    writer.writeheader()
    for row in export["rows"]:
        writer.writerow({**row, "Tags": json.dumps(row.get("Tags") or {}, sort_keys=True)})
    filename = f"focus-{export.get('billing_period') or 'latest'}.csv"
    return Response(content=buffer.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'})
