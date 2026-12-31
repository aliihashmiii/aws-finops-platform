"""Deterministic demo data used by the same engine as live collectors.

The dataset is built so that every view reconciles:

* AWS resource costs come from public on-demand list prices (``finops.aws.pricing``).
* Kubernetes nodes are EC2 instances priced the same way, and pods are placed on them,
  so cluster cost, workload cost and idle cost add up.
* AI usage cost is computed from token counts and the model price catalog
  (``finops.ai.pricing``), not typed in.
* The EKS cluster and Amazon Bedrock are part of the AWS invoice. The engine reports them
  as their own slices and subtracts them from the AWS slice, so nothing is counted twice.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List

from finops.ai.pricing import token_cost
from finops.aws.pricing import (
    ebs_monthly,
    ec2_monthly,
    eks_control_plane_monthly,
    public_ipv4_monthly,
    rds_monthly,
    snapshot_monthly,
)

# Twelve closed billing months ending with the latest full month.
PERIODS = [
    "2025-12", "2026-01", "2026-02", "2026-03", "2026-04", "2026-05",
    "2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11",
]
# Relative AWS invoice shape over the year (last month = 1.0).
AWS_SHAPE = [0.842, 0.862, 0.885, 0.899, 0.919, 0.931, 0.946, 0.966, 0.984, 0.993, 0.989, 1.0]
AWS_INVOICE_TOTAL = 45234.50


def _ec2(instance_id: str, instance_type: str, state: str, region: str, cpu: float, tags: Dict[str, str], root_gb: int = 0, root_type: str = "gp3") -> Dict[str, Any]:
    on_demand = ec2_monthly(instance_type, region) or 0.0
    storage = (ebs_monthly(root_type, root_gb, region) or 0.0) if root_gb else 0.0
    # A stopped instance is not billed for compute. Its EBS volumes are still billed.
    compute = on_demand if state == "running" else 0.0
    return {
        "id": instance_id, "type": instance_type, "state": state, "region": region, "cpu_avg": cpu,
        "on_demand_monthly": on_demand, "attached_storage_gb": root_gb, "attached_storage_type": root_type,
        "attached_storage_monthly": storage, "monthly_cost": round(compute + storage, 2), "tags": tags,
    }


def _aws_resources() -> Dict[str, Any]:
    eng_dev = {"Environment": "development", "Team": "Engineering", "CostCenter": "ENG-100"}
    prod_be = {"Environment": "production", "Team": "Backend", "CostCenter": "BE-300"}
    ec2 = [
        _ec2("i-demo001", "t3.medium", "running", "us-east-1", 2.3, eng_dev),
        _ec2("i-demo002", "m5.large", "running", "us-east-1", 1.1, {"Environment": "staging", "Team": "Data", "CostCenter": "DATA-200"}),
        _ec2("i-demo003", "t3.large", "running", "us-west-2", 3.5, eng_dev),
        _ec2("i-demo004", "t3.xlarge", "stopped", "us-east-1", 0.0, {"Environment": "development", "Team": "Engineering"}, root_gb=100, root_type="gp2"),
        _ec2("i-prod001", "m5.2xlarge", "running", "us-east-1", 65.3, prod_be),
        _ec2("i-prod002", "c5.xlarge", "running", "us-west-2", 78.2, prod_be),
    ]
    volumes = []
    for vid, size, vtype, attached, region, tags in [
        ("vol-demo001", 100, "gp2", False, "us-east-1", {}),
        ("vol-demo002", 50, "gp2", False, "us-east-1", {}),
        ("vol-demo003", 200, "gp3", True, "us-west-2", prod_be),
        ("vol-demo004", 500, "gp2", True, "us-east-1", prod_be),
    ]:
        volumes.append({"id": vid, "size_gb": size, "type": vtype, "state": "in-use" if attached else "available", "attached": attached, "region": region, "monthly_cost": ebs_monthly(vtype, size, region), "tags": tags})
    snapshots = []
    for sid, billed_gb, age, region, tags in [
        ("snap-demo001", 80, 120, "us-east-1", {}),
        ("snap-demo002", 100, 150, "us-east-1", {}),
        ("snap-demo003", 50, 200, "us-west-2", {}),
        ("snap-demo004", 30, 45, "us-west-2", {"Backup": "weekly"}),
    ]:
        snapshots.append({"id": sid, "size_gb": billed_gb, "billed_gb": billed_gb, "age_days": age, "region": region, "monthly_cost": snapshot_monthly(billed_gb, region), "tags": tags})
    ipv4 = public_ipv4_monthly()
    eips = [
        # Since February 2024 AWS bills every public IPv4 address, attached or not.
        {"id": "eip-demo001", "ip": "54.123.45.67", "attached": False, "region": "us-east-1", "monthly_cost": ipv4, "tags": {}},
        {"id": "eip-demo002", "ip": "52.98.76.54", "attached": True, "region": "us-west-2", "monthly_cost": ipv4, "tags": prod_be},
    ]
    rds = [
        {"id": "db-demo001", "type": "db.t3.medium", "engine": "postgres", "cpu_avg": 2.1, "state": "available", "region": "us-east-1", "multi_az": False, "storage_gb": 50, "storage_type": "gp2", "tags": eng_dev},
        {"id": "db-prod001", "type": "db.r5.large", "engine": "mysql", "cpu_avg": 45.3, "state": "available", "region": "us-east-1", "multi_az": False, "storage_gb": 100, "storage_type": "gp3", "tags": prod_be},
    ]
    for db in rds:
        db["monthly_cost"] = rds_monthly(db["type"], db["region"], db["multi_az"], db["storage_gb"], db["storage_type"])
    return {"ec2_instances": ec2, "ebs_volumes": volumes, "snapshots": snapshots, "elastic_ips": eips, "rds_instances": rds}


def _kubernetes() -> Dict[str, Any]:
    """An EKS cluster whose nodes are priced EC2 instances and whose pods are placed on them."""
    node_specs = [
        ("node-001", "ip-10-0-3-42", "m5.2xlarge", 8.0, 32.0),
        ("node-002", "ip-10-0-4-17", "m5.2xlarge", 8.0, 32.0),
        ("node-003", "ip-10-0-4-58", "m5.2xlarge", 8.0, 32.0),
        ("node-004", "ip-10-0-5-21", "m5.2xlarge", 8.0, 32.0),
        ("node-005", "ip-10-0-5-09", "r6i.2xlarge", 8.0, 64.0),
        ("node-006", "ip-10-0-6-33", "r6i.2xlarge", 8.0, 64.0),
        ("node-007", "ip-10-0-6-11", "m5.xlarge", 4.0, 16.0),
        ("node-008", "ip-10-0-7-02", "m5.xlarge", 4.0, 16.0),
    ]
    nodes = [{"node_id": nid, "name": name, "instance_type": itype, "cpu_capacity": cpu, "memory_capacity": mem, "monthly_cost": ec2_monthly(itype, "us-east-1")} for nid, name, itype, cpu, mem in node_specs]

    # Per-replica requests and observed usage (vCPU, GiB).
    workloads = [
        {"workload_id": "wl-checkout", "name": "checkout-api", "namespace": "production", "type": "Deployment", "replicas": 6, "cpu_request": 1.0, "memory_request": 2.0, "cpu_usage": 0.2, "memory_usage": 0.55, "has_requests": True, "has_limits": True},
        {"workload_id": "wl-payments", "name": "payments", "namespace": "production", "type": "Deployment", "replicas": 4, "cpu_request": 1.0, "memory_request": 2.0, "cpu_usage": 0.7, "memory_usage": 1.55, "has_requests": True, "has_limits": True},
        {"workload_id": "wl-gateway", "name": "api-gateway", "namespace": "production", "type": "Deployment", "replicas": 4, "cpu_request": 0.75, "memory_request": 1.5, "cpu_usage": 0.5, "memory_usage": 1.0, "has_requests": True, "has_limits": True},
        {"workload_id": "wl-features", "name": "feature-store", "namespace": "production", "type": "StatefulSet", "replicas": 2, "cpu_request": 2.0, "memory_request": 24.0, "cpu_usage": 1.4, "memory_usage": 19.0, "has_requests": True, "has_limits": True, "node_pool": "memory"},
        {"workload_id": "wl-search", "name": "search-indexer", "namespace": "staging", "type": "StatefulSet", "replicas": 3, "cpu_request": 1.5, "memory_request": 8.0, "cpu_usage": 0.35, "memory_usage": 2.4, "has_requests": True, "has_limits": False},
        {"workload_id": "wl-worker", "name": "async-worker", "namespace": "staging", "type": "Deployment", "replicas": 8, "cpu_request": 0.5, "memory_request": 1.0, "cpu_usage": 0.28, "memory_usage": 0.5, "has_requests": True, "has_limits": True},
        {"workload_id": "wl-portal", "name": "internal-portal", "namespace": "development", "type": "Deployment", "replicas": 3, "cpu_request": 0.5, "memory_request": 1.0, "cpu_usage": 0.1, "memory_usage": 0.33, "has_requests": True, "has_limits": True},
        {"workload_id": "wl-cron", "name": "report-cron", "namespace": "development", "type": "CronJob", "replicas": 1, "cpu_request": 0.0, "memory_request": 0.0, "cpu_usage": 0.12, "memory_usage": 0.4, "has_requests": False, "has_limits": False},
        {"workload_id": "wl-system", "name": "node-daemons", "namespace": "kube-system", "type": "DaemonSet", "replicas": len(nodes), "cpu_request": 0.25, "memory_request": 0.5, "cpu_usage": 0.15, "memory_usage": 0.4, "has_requests": True, "has_limits": True, "per_node": True},
    ]

    # Deterministic placement: DaemonSets get one pod per node, other replicas go to the
    # eligible node with the most free requested CPU (a simple spread scheduler).
    free = {n["node_id"]: [n["cpu_capacity"], n["memory_capacity"]] for n in nodes}
    pods: List[Dict[str, Any]] = []

    def place(workload: Dict[str, Any], node_id: str, index: int) -> None:
        free[node_id][0] -= max(workload["cpu_request"], workload["cpu_usage"])
        free[node_id][1] -= max(workload["memory_request"], workload["memory_usage"])
        pods.append({"pod": f"{workload['name']}-{index}", "workload_id": workload["workload_id"], "namespace": workload["namespace"], "node_id": node_id, "cpu_request": workload["cpu_request"], "memory_request": workload["memory_request"], "cpu_usage": workload["cpu_usage"], "memory_usage": workload["memory_usage"]})

    for wl in workloads:
        if wl.get("per_node"):
            for i, node in enumerate(nodes):
                place(wl, node["node_id"], i)
    for wl in workloads:
        if wl.get("per_node"):
            continue
        memory_pool = wl.get("node_pool") == "memory"
        pool = [n for n in nodes if n["instance_type"].startswith("r") == memory_pool]
        for i in range(wl["replicas"]):
            need_cpu = max(wl["cpu_request"], wl["cpu_usage"])
            need_mem = max(wl["memory_request"], wl["memory_usage"])
            options = [n for n in pool if free[n["node_id"]][0] >= need_cpu and free[n["node_id"]][1] >= need_mem]
            target = max(options, key=lambda n: (free[n["node_id"]][0], n["node_id"]))
            place(wl, target["node_id"], i)

    for node in nodes:
        mine = [p for p in pods if p["node_id"] == node["node_id"]]
        node["cpu_requested"] = round(sum(p["cpu_request"] for p in mine), 2)
        node["memory_requested"] = round(sum(p["memory_request"] for p in mine), 2)
        node["cpu_usage"] = round(sum(p["cpu_usage"] for p in mine), 2)
        node["memory_usage"] = round(sum(p["memory_usage"] for p in mine), 2)
        node["pod_count"] = len(mine)

    return {
        "cluster": {"cluster_id": "cluster-demo", "name": "finops-demo", "provider": "Amazon EKS", "region": "us-east-1", "control_plane_monthly": eks_control_plane_monthly()},
        "nodes": nodes,
        "workloads": workloads,
        "pods": pods,
    }


def _ai_usage() -> Dict[str, Any]:
    """One month of normalized AI usage plus the month before it, costed from tokens."""
    rows = [
        # provider, model, application, team, env, input, output, requests, latency, cache hit rate, previous month (input, output, requests)
        ("OpenAI", "gpt-4o", "Customer Support", "Support", "production", 420_000_000, 80_000_000, 125_000, 740.0, 0.12, (260_000_000, 74_000_000, 118_000)),
        ("Anthropic", "claude-3-5-sonnet", "Search", "Engineering", "production", 210_000_000, 20_000_000, 80_000, 610.0, 0.08, (205_000_000, 19_500_000, 78_000)),
        ("OpenAI", "gpt-4o-mini", "Internal Tools", "Engineering", "development", 900_000_000, 180_000_000, 170_000, 290.0, 0.22, (860_000_000, 172_000_000, 163_000)),
        ("Google", "gemini-1.5-pro", "Document Processing", "Operations", "production", 700_000_000, 60_000_000, 54_000, 820.0, 0.05, (690_000_000, 59_000_000, 53_500)),
        ("AWS Bedrock", "amazon.nova-lite", "Marketing", "Marketing", "staging", 1_200_000_000, 300_000_000, 40_000, 350.0, 0.18, (1_150_000_000, 290_000_000, 38_500)),
    ]
    # Business outcomes per application, used for unit economics (cost per ticket, per document).
    outcomes = {
        "Customer Support": {"unit": "ticket resolved", "count": 41_000},
        "Document Processing": {"unit": "document processed", "count": 62_000},
        "Search": {"unit": "search session", "count": 52_000},
    }
    # Share of each application's traffic that an offline evaluation found simple enough
    # to route to a cheaper model. Only premium models are routing candidates.
    routable = {"Customer Support": 0.40, "Search": 0.25, "Document Processing": 0.30}
    usage, previous = [], []
    for provider, model, app, team, env, inp, out, req, latency, cache, prev in rows:
        base = {"provider": provider, "model": model, "application": app, "team": team, "environment": env}
        usage.append({**base, "timestamp": f"{PERIODS[-1]}-01", "input_tokens": inp, "output_tokens": out, "request_count": req, "latency_ms": latency, "cost": token_cost(model, inp, out, cache), "cache_hit_rate": cache, "routable_share": routable.get(app, 0.0), "business_outcome": outcomes.get(app)})
        p_in, p_out, p_req = prev
        previous.append({**base, "timestamp": f"{PERIODS[-2]}-01", "input_tokens": p_in, "output_tokens": p_out, "request_count": p_req, "latency_ms": latency, "cost": token_cost(model, p_in, p_out, cache), "cache_hit_rate": cache})
    return {"usage": usage, "previous_usage": previous}


def load_demo_data() -> Dict[str, Any]:
    resources = _aws_resources()
    k8s = _kubernetes()
    ai = _ai_usage()
    bedrock = round(sum(u["cost"] for u in ai["usage"] if u["provider"] == "AWS Bedrock"), 2)
    eks = k8s["cluster"]["control_plane_monthly"]

    services = {"EC2": 18450.0, "RDS": 12300.0, "S3": 5670.0, "Data Transfer": 4890.0, "EBS": 2100.0, "Amazon EKS": eks, "Amazon Bedrock": bedrock}
    services["Other"] = round(AWS_INVOICE_TOTAL - sum(services.values()), 2)
    by_region = {"us-east-1": round(AWS_INVOICE_TOTAL - 14814.50, 2), "us-west-2": 14814.50}
    # Tag-based views keep untagged spend visible instead of hiding it inside a team.
    by_team = {"Engineering": 20100.0, "Data": 15670.0, "Backend": 7464.5}
    by_team["Untagged"] = round(AWS_INVOICE_TOTAL - sum(by_team.values()), 2)
    by_env = {"production": 31650.0, "staging": 9050.0, "development": 3534.5}
    by_env["Untagged"] = round(AWS_INVOICE_TOTAL - sum(by_env.values()), 2)

    aws = {
        **resources,
        "costs_by_service": services,
        "costs_by_region": by_region,
        "costs_by_team": by_team,
        "costs_by_environment": by_env,
        "total_monthly_cost": AWS_INVOICE_TOTAL,
        "history": [{"period": p, "cost": round(AWS_INVOICE_TOTAL * s, 2), "platform": "AWS"} for p, s in zip(PERIODS, AWS_SHAPE)],
        # Compute Savings Plans inputs: on-demand compute spend that is eligible for a
        # commitment, the share already covered, and the steady baseline share of usage.
        "commitments": {"eligible_compute_monthly": 18450.0, "current_coverage": 0.38, "steady_baseline_share": 0.72},
    }
    ai_current = sum(u["cost"] for u in ai["usage"])
    ai_previous = sum(u["cost"] for u in ai["previous_usage"])
    ai_history = []
    for i, period in enumerate(PERIODS):
        if i == len(PERIODS) - 1:
            value = ai_current
        elif i == len(PERIODS) - 2:
            value = ai_previous
        else:
            value = ai_previous * (0.55 + 0.45 * i / (len(PERIODS) - 2))
        ai_history.append({"period": period, "cost": round(value, 2), "platform": "AI"})
    ai["history"] = ai_history
    return {
        "mode": "demo",
        "account_id": "DEMO-123456789",
        "region": "us-east-1",
        "billing_period": PERIODS[-1],
        "collected_at": f"{date.today().isoformat()}T12:00:00",
        "aws": aws,
        "kubernetes": {**k8s, "history_shape": AWS_SHAPE},
        "ai": ai,
    }
