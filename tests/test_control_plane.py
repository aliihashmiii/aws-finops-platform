"""Engine tests: math, reconciliation and the controls that keep savings honest."""

from datetime import date

import pytest

from backend.services.config_service import ConfigService
from backend.services.finops_service import FinOpsService
from finops.aws.collector import AWSCollector, last_full_month, months_back
from finops.kubernetes.collector import parse_cpu, parse_memory_gib
from finops.models.findings import dedupe_findings, make_finding, total_savings


def service():
    return FinOpsService(config=ConfigService(), mode="demo")


# ---------------------------------------------------------------- reconciliation
def test_platform_slices_add_up_without_double_counting():
    finops = service()
    s = finops.dashboard()["summary"]
    assert s["total_monthly_spend"] == pytest.approx(s["aws_spend"] + s["kubernetes_spend"] + s["ai_spend"], abs=0.01)
    # The EKS cluster and Bedrock are inside the AWS invoice, so the total is the invoice plus
    # the AI providers that bill separately, not the invoice plus every platform.
    assert s["total_monthly_spend"] == pytest.approx(s["aws_invoice_total"] + s["direct_ai_invoices"], abs=0.01)
    assert s["overlap_removed"] == pytest.approx(s["kubernetes_spend"] + finops._bedrock_spend(), abs=0.01)


def test_aws_dimension_views_reconcile_to_the_invoice():
    costs = service().costs()
    total = costs["total_monthly_cost"]
    for key in ("by_service", "by_region", "by_team", "by_environment"):
        assert sum(costs[key].values()) == pytest.approx(total, abs=0.01), key


def test_history_ends_at_current_month_and_matches_summary():
    finops = service()
    history = finops.cost_history()["history"]
    summary = finops.dashboard()["summary"]
    assert len(history) == 12
    assert history[-1]["total"] == pytest.approx(summary["total_monthly_spend"], abs=0.05)
    for row in history:
        assert row["total"] == pytest.approx(row["AWS"] + row["Kubernetes"] + row["AI"], abs=0.02)


def test_kubernetes_namespaces_plus_unallocated_equal_cluster_cost():
    finops = service()
    cluster = finops.k8s_overview()["cluster"]
    namespaces = finops.k8s_namespaces()
    assert sum(n["monthly_cost"] for n in namespaces) + cluster["unallocated_cost"] == pytest.approx(cluster["monthly_cost"], abs=0.05)
    assert sum(n["cluster_cost_pct"] for n in namespaces) + (100 - cluster["efficiency"]) == pytest.approx(100, abs=0.3)
    nodes = finops._k8s_nodes()
    assert cluster["node_cost"] == pytest.approx(sum(n["monthly_cost"] for n in nodes), abs=0.01)


# ---------------------------------------------------------------- pricing accuracy
def test_ai_cost_is_derived_from_tokens_and_list_prices():
    finops = service()
    support = next(u for u in finops.ai_usage() if u["application"] == "Customer Support")
    expected = (420e6 * 0.88 * 2.50 + 420e6 * 0.12 * 1.25 + 80e6 * 10.00) / 1e6
    assert support["cost"] == pytest.approx(expected, abs=0.01)
    overview = finops.ai_overview()
    assert overview["total_tokens"] == overview["input_tokens"] + overview["output_tokens"]
    assert overview["monthly_spend"] == pytest.approx(sum(u["cost"] for u in finops.ai_usage()), abs=0.01)


def test_stopped_instance_saves_storage_not_compute():
    finding = next(f for f in service().all_findings() if f["id"] == "aws:i-demo004:stopped-instance")
    assert finding["estimated_monthly_savings"] == pytest.approx(10.0)  # 100 GB gp2, not the t3.xlarge price


def test_every_public_ipv4_is_billed_and_gp2_volumes_get_a_gp3_finding():
    finops = service()
    assert all(ip["monthly_cost"] == pytest.approx(3.65) for ip in finops.aws["elastic_ips"])
    gp3 = next(f for f in finops.all_findings() if f["category"] == "gp3-migration")
    assert gp3["resource_id"] == "vol-demo004" and gp3["estimated_monthly_savings"] == pytest.approx(10.0)


# ---------------------------------------------------------------- savings controls
def test_kubernetes_rightsizing_is_showback_and_node_removal_is_cash():
    findings = service().all_findings()
    rightsizing = [f for f in findings if f["category"] == "workload-rightsizing"]
    consolidation = [f for f in findings if f["category"] == "node-consolidation"]
    assert rightsizing and all(f["savings_basis"] == "allocation" for f in rightsizing)
    assert consolidation and all(f["savings_basis"] == "cash" for f in consolidation)
    assert total_savings(rightsizing) == 0


def test_cash_total_ignores_showback_findings():
    findings = service().all_findings()
    assert total_savings(findings) == total_savings([f for f in findings if f["savings_basis"] == "cash"])


def test_stacked_ai_levers_never_exceed_application_cost():
    finops = service()
    findings = finops._ai_findings()
    for app in finops.ai_applications():
        same = [f for f in findings if f["resource_id"] == app["application"] and f["estimated_monthly_savings"] > 0]
        assert total_savings(same) <= app["cost"]
        if len(same) > 1:
            assert total_savings(same) < sum(f["estimated_monthly_savings"] for f in same)


def test_commitment_advice_excludes_capacity_that_rightsizing_removes():
    finops = service()
    findings = finops.all_findings()
    plan = next(f for f in findings if f["category"] == "commitment-coverage")
    removable = sum(f["estimated_monthly_savings"] for f in findings if f["category"] in {"idle-instance", "node-consolidation"})
    commitments = finops.aws["commitments"]
    eligible = commitments["eligible_compute_monthly"] - removable
    covered = commitments["current_coverage"] * commitments["eligible_compute_monthly"]
    expected = (commitments["steady_baseline_share"] * 0.90 * eligible - covered) * 0.27
    assert plan["estimated_monthly_savings"] == pytest.approx(expected, abs=0.05)


def test_overlapping_ai_levers_combine_instead_of_stacking():
    ai = service()._ai_findings()
    support = [f for f in ai if f["resource_id"] == "Customer Support" and f["estimated_monthly_savings"] > 0]
    assert len(support) >= 2
    naive = sum(f["estimated_monthly_savings"] for f in support)
    assert total_savings(support) < naive
    assert total_savings(support) <= support[0]["baseline_cost"]


def test_savings_are_deduplicated_by_unique_identity():
    first = make_finding(platform="AWS", resource_id="i-123", resource_type="EC2", service="EC2", category="idle-instance", issue="idle", recommendation="stop", savings=100, confidence="Medium", priority="HIGH", risk="Medium", source="test", explanation="test")
    duplicate = dict(first, estimated_monthly_savings=80)
    unrelated = dict(first, id="aws:i-456:idle-instance", resource_id="i-456", estimated_monthly_savings=25)
    assert len(dedupe_findings([first, duplicate, unrelated])) == 2
    assert total_savings([first, duplicate, unrelated]) == 125


def test_kubernetes_recommendations_keep_a_safety_margin():
    workloads = service().k8s_workloads_response()["workloads"]
    checkout = next(item for item in workloads if item["name"] == "checkout-api")
    assert checkout["cpu_efficiency"] == 0.2
    assert checkout["memory_efficiency"] == 0.275
    assert checkout["recommended_cpu_request"] > checkout["cpu_usage_per_replica"]
    assert checkout["recommended_memory_request"] > checkout["memory_usage_per_replica"]


def test_aws_thresholds_are_configuration_driven():
    finops = service()
    baseline = {item["id"] for item in finops.waste()["findings"]}
    assert "aws:i-demo001:idle-instance" in baseline
    finops.config.update({"analysis": {"idle_cpu_threshold": 1.0}})
    after = {item["id"] for item in finops.waste()["findings"]}
    assert "aws:i-demo001:idle-instance" not in after


# ---------------------------------------------------------------- forecast, anomalies, unit economics
def test_forecast_fits_history_and_scenarios_are_ordered():
    forecast = service().forecast()
    assert forecast["method"] == "log-linear trend"
    assert 0 < forecast["growth_rate"] < 0.05
    for row in forecast["projections"]:
        assert row["optimized"] <= row["baseline"] <= row["upper"]


def test_anomaly_is_computed_and_explained_by_its_driver():
    result = service().ai_anomalies()
    spike = next(a for a in result["anomalies"] if "Customer Support" in a["title"])
    assert spike["drivers"]["tokens_per_request_change_pct"] > spike["drivers"]["request_change_pct"]
    assert spike["primary_cause"].lower().startswith("larger prompts")
    assert len(result["anomalies"]) == 1


def test_unit_economics_use_business_outcomes():
    finops = service()
    metrics = {m["metric"]: m for m in finops.ai_unit_economics()["metrics"]}
    ticket = metrics["Cost per ticket resolved"]
    assert ticket["value"] == pytest.approx(ticket["numerator_cost"] / ticket["denominator_count"], abs=1e-4)
    assert metrics["Cost per AI request"]["denominator_count"] == sum(u["request_count"] for u in finops.ai_usage())


def test_governance_reports_missing_tags_and_policy_gaps():
    governance = service().governance()
    assert "Environment" in governance["required_tags"]
    assert governance["aws"]["overall"] < 100
    assert "report-cron" in governance["kubernetes"]["workloads_without_requests"]
    assert governance["ai"]["budget_utilization"] > 0


# ---------------------------------------------------------------- FOCUS export
def test_focus_export_reconciles_and_uses_current_column_names():
    finops = service()
    export = finops.focus()
    summary = finops.dashboard()["summary"]
    assert export["focus_version"] == "1.3"
    assert export["total_billed_cost"] == pytest.approx(summary["total_monthly_spend"], abs=0.05)
    assert "ServiceProviderName" in export["columns"] and "ProviderName" not in export["columns"]
    assert {row["ServiceCategory"] for row in export["rows"]} >= {"Compute", "Databases", "Storage", "AI and Machine Learning"}
    assert export["rows"][0]["BillingPeriodStart"] == "2026-11-01T00:00:00Z"


# ---------------------------------------------------------------- settings
def test_saving_settings_keeps_comments_and_skips_env_overrides(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    path.write_text("application:\n  mode: demo\nanalysis:\n  idle_cpu_threshold: 5.0   # keep me\n")
    monkeypatch.setenv("FINOPS_MODE", "live")
    config = ConfigService(path)
    config.update({"analysis": {"idle_cpu_threshold": 3.0}})
    config.save()
    text = path.read_text()
    assert "idle_cpu_threshold: 3.0   # keep me" in text
    assert "mode: demo" in text


def test_settings_save_failure_is_reported_once_not_forever(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("analysis:\n  idle_cpu_threshold: 5.0\n")
    finops = FinOpsService(config=ConfigService(path), mode="demo")
    path.unlink()  # make the write fail
    first = finops.update_settings({"idle_cpu_threshold": 4.0})
    assert first["warnings"] and first["settings"]["idle_cpu_threshold"] == 4.0
    assert finops.dashboard()["warnings"] == []


# ---------------------------------------------------------------- live mode
class _FakeClient:
    def __init__(self, responses):
        self.responses = responses

    def can_paginate(self, name):
        return False

    def __getattr__(self, name):
        if name in self.responses:
            value = self.responses[name]
            return lambda **kwargs: value(**kwargs) if callable(value) else value
        raise AttributeError(name)


def _fake_clients(fail_rds=False):
    def ce(**kwargs):
        group = kwargs.get("GroupBy")
        if not group:
            return {"ResultsByTime": [{"TimePeriod": {"Start": "2026-11-01"}, "Total": {"UnblendedCost": {"Amount": "100.0"}}}]}
        key = group[0]["Key"]
        keys = {"SERVICE": ["Amazon Elastic Compute Cloud"], "REGION": ["us-east-1"], "Team": ["Team$Data", "Team$"], "Environment": ["Environment$prod"]}[key]
        share = 100.0 / len(keys)
        return {"ResultsByTime": [{"Groups": [{"Keys": [k], "Metrics": {"UnblendedCost": {"Amount": str(share)}}} for k in keys]}]}

    def rds(**kwargs):
        raise RuntimeError("AccessDenied")

    return {
        "sts": _FakeClient({"get_caller_identity": {"Account": "111122223333"}}),
        "ec2": _FakeClient({
            "describe_instances": {"Reservations": [{"Instances": [{"InstanceId": "i-live", "InstanceType": "t3.medium", "State": {"Name": "running"}, "Tags": []}]}]},
            "describe_volumes": {"Volumes": [{"VolumeId": "vol-live", "Size": 100, "VolumeType": "gp2", "State": "available", "Attachments": []}]},
            "describe_snapshots": {"Snapshots": []},
            "describe_addresses": {"Addresses": []},
        }),
        "rds": _FakeClient({"describe_db_instances": rds if fail_rds else {"DBInstances": []}}),
        "cloudwatch": _FakeClient({"get_metric_statistics": {"Datapoints": [{"Average": 1.0}]}}),
        "ce": _FakeClient({"get_cost_and_usage": ce}),
    }


def test_cost_explorer_period_is_the_last_full_month():
    assert last_full_month(date(2026, 12, 31)) == {"Start": "2026-11-01", "End": "2026-12-01"}
    assert last_full_month(date(2026, 1, 15)) == {"Start": "2025-12-01", "End": "2026-01-01"}
    assert months_back(date(2026, 3, 10), 12) == {"Start": "2025-03-01", "End": "2026-03-01"}


def test_live_collector_prices_resources_and_reads_tag_groups():
    result = AWSCollector(region="us-east-1", clients=_fake_clients(), today=date(2026, 12, 31)).collect()
    data = result["data"]
    assert result["status"] == "ok"
    assert data["billing_period"] == "2026-11"
    assert data["ec2_instances"][0]["monthly_cost"] == pytest.approx(30.37)
    assert data["ebs_volumes"][0]["monthly_cost"] == pytest.approx(10.0)
    assert data["costs_by_team"] == {"Data": 50.0, "Untagged": 50.0}


def test_live_partial_failure_keeps_live_data_and_never_falls_back_to_demo(monkeypatch):
    import finops.aws.collector as aws_module
    import finops.kubernetes.collector as k8s_module

    class FakeAWS(AWSCollector):
        def __init__(self, region="us-east-1"):
            super().__init__(region, clients=_fake_clients(fail_rds=True), today=date(2026, 12, 31))

    monkeypatch.setattr(aws_module, "AWSCollector", FakeAWS)
    monkeypatch.setattr(k8s_module.KubernetesCollector, "collect", lambda self: {"status": "partial", "error": "KubernetesClientUnavailable", "message": "not installed"})
    monkeypatch.delenv("FINOPS_AI_USAGE_FILE", raising=False)
    finops = FinOpsService(config=ConfigService(), mode="live")
    assert finops.data["account_id"] == "111122223333"
    assert [i["id"] for i in finops.aws["ec2_instances"]] == ["i-live"]
    assert any(w["service"] == "aws" and "RDS" in w["message"] for w in finops.warnings)
    assert finops.k8s["nodes"] == [] and finops.ai["usage"] == []
    summary = finops.dashboard()["summary"]
    assert summary["kubernetes_spend"] == 0 and summary["ai_spend"] == 0
    assert summary["aws_invoice_total"] == 100.0


def test_kubernetes_quantity_parsing():
    assert parse_cpu("3920m") == pytest.approx(3.92)
    assert parse_cpu("4") == 4.0
    assert parse_memory_gib("16Gi") == 16.0
    assert parse_memory_gib("16384Mi") == 16.0
    assert parse_memory_gib("15896932Ki") == pytest.approx(15.16, abs=0.01)


# ---------------------------------------------------------------- CLI
def test_cli_json_report_matches_the_engine(tmp_path):
    import json
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    out = tmp_path / "report.json"
    subprocess.run([sys.executable, str(root / "finops.py"), "--demo", "--format", "json", "--output", str(out)], cwd=root, check=True, capture_output=True)
    report = json.loads(out.read_text())
    assert report["summary"]["total_monthly_spend"] == service().dashboard()["summary"]["total_monthly_spend"]
    assert report["waste"]["findings"]


def test_every_cli_flag_runs_from_any_directory(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    cli = Path(__file__).resolve().parents[1] / "finops.py"
    for flags in (["--waste"], ["--visibility"], ["--forecast", "3"], [], ["--format", "json"]):
        result = subprocess.run([sys.executable, str(cli), "--demo", *flags], capture_output=True, text=True, cwd=tmp_path)
        assert result.returncode == 0, result.stdout + result.stderr
