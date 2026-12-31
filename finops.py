#!/usr/bin/env python3
"""Command-line interface for the Cloud FinOps Control Plane.

The CLI runs the same engine as the API and dashboard, so a number printed here matches
the number on screen.

Usage:
    python finops.py --demo                  # full analysis on the demo dataset
    python finops.py --waste                 # live AWS waste findings (read-only)
    python finops.py --forecast 12 --demo    # 12-month forecast
    python finops.py --demo --format json --output report.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from typing import Any, Dict, List

from backend import __version__


def money(value: float) -> str:
    return f"${value:,.2f}"


def build_report(service: Any, args: argparse.Namespace) -> Dict[str, Any]:
    report: Dict[str, Any] = {"generated_at": datetime.now().isoformat(timespec="seconds"), "mode": service.mode, "account_id": service.data.get("account_id"), "billing_period": service.data.get("billing_period"), "warnings": service.warnings}
    if args.analyze or args.visibility:
        report["summary"] = service.dashboard()["summary"]
        report["costs"] = {k: v for k, v in service.costs().items() if k.startswith("by_") or k == "total_monthly_cost"}
    if args.analyze or args.waste:
        waste = service.waste()
        report["waste"] = {"total_cash_savings": waste["total_waste"], "showback_savings": waste["showback_savings"], "findings": waste["findings"]}
    if args.analyze:
        report["governance"] = {k: v for k, v in service.governance().items() if k in {"required_tags", "aws", "kubernetes", "ai"}}
    if args.forecast or args.analyze:
        if args.forecast:
            service.config.update({"forecast": {"horizon_months": args.forecast}})
        forecast = service.forecast()
        report["forecast"] = {k: forecast[k] for k in ("method", "growth_rate", "horizon_months", "projections")}
    return report


def render_text(report: Dict[str, Any]) -> str:
    lines: List[str] = []
    rule = "-" * 72
    lines += ["=" * 72, f"CLOUD FINOPS REPORT   v{__version__}", f"Mode: {report['mode']}   Account: {report['account_id']}   Period: {report.get('billing_period') or 'n/a'}", "=" * 72]
    for warning in report.get("warnings") or []:
        lines.append(f"! Partial data from {warning['service']}: {warning['message']}")
    summary = report.get("summary")
    if summary:
        lines += ["", "SPEND", rule]
        lines.append(f"Total cloud + AI spend    {money(summary['total_monthly_spend']):>14}")
        lines.append(f"  AWS (excl. EKS, Bedrock) {money(summary['aws_spend']):>14}")
        lines.append(f"  Kubernetes (EKS)         {money(summary['kubernetes_spend']):>14}")
        lines.append(f"  AI (all providers)       {money(summary['ai_spend']):>14}")
        if summary.get("monthly_budget"):
            lines.append(f"Budget used               {summary['budget_utilization']:>13.1f}% of {money(summary['monthly_budget'])}")
        costs = report.get("costs", {})
        total = costs.get("total_monthly_cost") or 1
        for title, key in (("By service", "by_service"), ("By team", "by_team"), ("By environment", "by_environment")):
            items = sorted((costs.get(key) or {}).items(), key=lambda kv: -kv[1])
            if items:
                lines += ["", f"{title}:"]
                lines += [f"  {name:<24}{money(value):>14}  {value / total * 100:5.1f}%" for name, value in items]
    waste = report.get("waste")
    if waste:
        lines += ["", "OPTIMIZATION", rule, f"Cash savings (deduplicated, overlap aware): {money(waste['total_cash_savings'])}/month", f"Showback reductions (not cash until nodes go): {money(waste['showback_savings'])}/month", ""]
        for item in waste["findings"][:15]:
            basis = "" if item.get("savings_basis") == "cash" else "  [showback]"
            lines.append(f"  {money(item['estimated_monthly_savings']):>11}  {item['platform']:<10} {item['category']:<22} {item['resource_id']}{basis}")
        if len(waste["findings"]) > 15:
            lines.append(f"  ... and {len(waste['findings']) - 15} more (use --format json for all)")
    governance = report.get("governance")
    if governance:
        lines += ["", "GOVERNANCE", rule, f"AWS required tag coverage: {governance['aws']['overall']:.1f}% ({', '.join(governance['required_tags'])})", f"Kubernetes workloads with requests: {governance['kubernetes']['requests_compliance']:.1f}%", f"AI budget used: {governance['ai']['budget_utilization']:.1f}%"]
    forecast = report.get("forecast")
    if forecast:
        lines += ["", f"FORECAST ({forecast['method']}, {forecast['growth_rate'] * 100:.2f}% a month)", rule, f"  {'Month':<8}{'Baseline':>14}{'Optimized':>14}{'Upper (p90)':>14}"]
        lines += [f"  +{p['month']:<7}{money(p['baseline']):>14}{money(p['optimized']):>14}{money(p['upper']):>14}" for p in forecast["projections"]]
    return "\n".join(lines) + "\n"


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Cloud FinOps Control Plane CLI (AWS, Kubernetes and AI).")
    parser.add_argument("--demo", action="store_true", help="use the built-in demo dataset (no credentials needed)")
    parser.add_argument("--analyze", action="store_true", help="full analysis (default)")
    parser.add_argument("--visibility", action="store_true", help="spend and allocation views only")
    parser.add_argument("--waste", action="store_true", help="optimization findings only")
    parser.add_argument("--forecast", type=int, metavar="MONTHS", help="forecast N months ahead")
    parser.add_argument("--region", default=None, help="AWS region for live mode (default from config.yaml)")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    parser.add_argument("--output", help="write the report to this file ('auto' picks a name)")
    parser.add_argument("--version", action="version", version=f"Cloud FinOps Control Plane {__version__}")
    args = parser.parse_args(argv)
    if not any([args.analyze, args.visibility, args.waste, args.forecast]):
        args.analyze = True
    if args.region:
        os.environ["FINOPS_AWS_REGION"] = args.region

    from backend.services.finops_service import FinOpsService

    service = FinOpsService(mode="demo" if args.demo else "live")
    report = build_report(service, args)
    output = json.dumps(report, indent=2, default=str) + "\n" if args.format == "json" else render_text(report)
    if args.output:
        filename = args.output
        if filename == "auto":
            filename = f"finops_report_{datetime.now():%Y%m%d_%H%M%S}.{'json' if args.format == 'json' else 'txt'}"
        with open(filename, "w", encoding="utf-8") as handle:
            handle.write(output)
        print(f"Report saved to {filename}")
    else:
        sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
