#!/usr/bin/env python3
"""Export the deterministic control-plane demo contract for static hosting."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.services.finops_service import FinOpsService
from finops.models.findings import total_savings

OUTS = [ROOT / "frontend" / "demo-api", ROOT / "docs" / "demo-api"]


def _period_close(period: str | None) -> str:
    year, month = (int(x) for x in (period or "2000-01").split("-"))
    year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return f"{year:04d}-{month:02d}-01T00:00:00+00:00"


def _freeze(value, stamp: str):
    if isinstance(value, dict):
        return {k: (stamp if k == "last_updated" else _freeze(v, stamp)) for k, v in value.items()}
    if isinstance(value, list):
        return [_freeze(v, stamp) for v in value]
    return value


def main() -> None:
    for output in OUTS:
        output.mkdir(parents=True, exist_ok=True)
    service = FinOpsService(mode="demo")
    payloads = {
        "health": service.health(),
        "mode": {"mode": service.mode, "account_id": service.data.get("account_id"), "region": service.data.get("region"), "warnings": service.warnings},
        "dashboard": service.dashboard(),
        "costs": service.costs(),
        "cost-history": service.cost_history(),
        "waste": service.waste(),
        "recommendations": service.recommendations(),
        "recommendations-aws": {**service._envelope(), "total_potential_savings": total_savings(service._aws_findings()), "recommendations": service._aws_findings()},
        "forecast": service.forecast(),
        "governance": service.governance(),
        "settings": service.settings(),
        "kubernetes-overview": service.k8s_overview(),
        "kubernetes-clusters": service.k8s_clusters(),
        "kubernetes-nodes": service.k8s_nodes_response(),
        "kubernetes-namespaces": {**service._envelope(), "namespaces": service.k8s_namespaces()},
        "kubernetes-workloads": service.k8s_workloads_response(),
        "kubernetes-recommendations": service.k8s_recommendations(),
        "kubernetes-cost-history": service.k8s_history(),
        "ai-overview": service.ai_overview(),
        "ai-usage": service.ai_usage_response(),
        "ai-cost-history": service.ai_history(),
        "ai-models": {**service._envelope(), "models": service.ai_models()},
        "ai-applications": {**service._envelope(), "applications": service.ai_applications()},
        "ai-recommendations": service.ai_recommendations(),
        "ai-anomalies": service.ai_anomalies(),
        "ai-unit-economics": service.ai_unit_economics(),
        "focus": service.focus(),
    }
    # Fixtures must be byte-for-byte reproducible so CI can check they are current.
    stamp = _period_close(service.data.get("billing_period"))
    payloads = {name: _freeze(payload, stamp) for name, payload in payloads.items()}
    for output in OUTS:
        for name, payload in payloads.items():
            (output / f"{name}.json").write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    # Keep the GitHub Pages copy of the client identical to frontend/.
    for asset in ("index.html", "app.js", "styles.css"):
        shutil.copyfile(ROOT / "frontend" / asset, ROOT / "docs" / asset)
    shutil.copytree(ROOT / "frontend" / "vendor", ROOT / "docs" / "vendor", dirs_exist_ok=True)
    print(f"wrote {len(payloads)} fixtures to {len(OUTS)} static targets and synced docs/ client assets")


if __name__ == "__main__":
    main()
