"""Unified FinOps engine for demo mode and live mode.

Every number the API returns is derived from collected (or demo) usage, list prices and
configuration. Nothing on screen is typed in. Three accounting rules keep totals honest:

1. No double counting across platforms. An EKS cluster and Amazon Bedrock are billed on
   the AWS invoice, so the AWS slice excludes them and they appear once, in their own slice.
2. Savings are counted once. Findings are deduplicated by identity, overlapping AI levers
   on one application combine multiplicatively, and Kubernetes request reductions are
   showback (``allocation``) until nodes are actually removed (``cash``).
3. Partial data is visible. A source that failed in live mode returns a warning and empty
   data, never silent demo numbers.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from backend import __version__
from backend.services.config_service import ConfigService
from finops.ai.anomalies import decompose_change, is_spike, percent_change, primary_driver
from finops.ai.pricing import input_cost, price, token_cost
from finops.analyzers.forecast import project
from finops.aws.pricing import EBS_GB_MONTH, RDS_HOURLY, gp3_migration_savings
from finops.demo_data import load_demo_data
from finops.kubernetes.cost_allocation import allocate, node_unit_prices
from finops.kubernetes.rightsizing import recommended_request, removable_nodes
from finops.models.findings import dedupe_findings, gross_savings, make_finding, total_savings

AWS_SERVICE_CATEGORY = {
    "EC2": "Compute", "Amazon Elastic Compute Cloud": "Compute", "Amazon EKS": "Compute", "AWS Lambda": "Compute",
    "RDS": "Databases", "Amazon Relational Database Service": "Databases", "Amazon DynamoDB": "Databases",
    "S3": "Storage", "Amazon Simple Storage Service": "Storage", "EBS": "Storage",
    "Data Transfer": "Networking", "Amazon CloudFront": "Networking", "Amazon Virtual Private Cloud": "Networking",
    "Amazon Bedrock": "AI and Machine Learning", "Amazon SageMaker": "AI and Machine Learning",
    "AmazonCloudWatch": "Management and Governance",
}
BEDROCK_PROVIDERS = {"aws bedrock", "amazon bedrock", "bedrock"}


def _round(value: float, digits: int = 2) -> float:
    return round(float(value or 0), digits)


class FinOpsService:
    """One analysis path for demo and live data, with honest partial failures."""

    def __init__(self, config: ConfigService | None = None, mode: str | None = None) -> None:
        self.config = config or ConfigService()
        configured_mode = self.config.get("application", "mode", "demo")
        self.mode = (mode or configured_mode or "demo").lower()
        if self.mode not in {"demo", "live"}:
            self.mode = "demo"
        self.warnings: List[Dict[str, str]] = []
        if self.config.load_error:
            self.warnings.append(self._warning("configuration", "ConfigLoadError", self.config.load_error))
        if self.mode == "live":
            self.data = self._empty_live_data()
            self._load_live_data()
        else:
            self.data = load_demo_data()

    # ------------------------------------------------------------------ loading
    @staticmethod
    def _warning(service: str, error: str, message: str) -> Dict[str, str]:
        return {"status": "partial", "service": service, "error": error, "message": message}

    def _empty_live_data(self) -> Dict[str, Any]:
        region = self.config.get("application", "region", "us-east-1")
        return {
            "mode": "live", "account_id": "Unknown", "region": region, "billing_period": None,
            "aws": {"ec2_instances": [], "ebs_volumes": [], "snapshots": [], "elastic_ips": [], "rds_instances": [], "costs_by_service": {}, "costs_by_region": {}, "costs_by_team": {}, "costs_by_environment": {}, "total_monthly_cost": 0.0, "history": []},
            "kubernetes": {"cluster": {}, "nodes": [], "workloads": [], "pods": []},
            "ai": {"usage": [], "previous_usage": [], "history": []},
        }

    def _load_live_data(self) -> None:
        """Use optional collectors. A failed integration stays visible as a warning and
        leaves that platform empty; demo numbers are never mixed into a live view."""
        try:
            from finops.aws.collector import AWSCollector

            result = AWSCollector(region=self.data["region"]).collect()
            if result.get("data"):
                self.data["aws"] = result["data"]
                self.data["account_id"] = result["data"].get("account_id", "Unknown")
                self.data["billing_period"] = result["data"].get("billing_period")
            if result.get("status") != "ok":
                self.warnings.append(self._warning("aws", result.get("error", "CollectionError"), result.get("message", "AWS data was not fully available.")))
        except (ImportError, RuntimeError, OSError) as exc:
            self.warnings.append(self._warning("aws", type(exc).__name__, str(exc)))
        try:
            from finops.kubernetes.collector import KubernetesCollector

            result = KubernetesCollector().collect()
            if result.get("data"):
                self.data["kubernetes"] = {"pods": [], **result["data"]}
            if result.get("status") != "ok":
                self.warnings.append(self._warning("kubernetes", result.get("error", "CollectionError"), result.get("message", "Kubernetes data is unavailable.")))
        except (ImportError, RuntimeError, OSError) as exc:
            self.warnings.append(self._warning("kubernetes", type(exc).__name__, str(exc)))
        # AI live telemetry is file-based so provider keys never reach the frontend.
        try:
            from finops.ai.usage import load_usage_from_file

            usage = load_usage_from_file()
            if usage:
                self.data["ai"]["usage"] = usage
            else:
                self.warnings.append(self._warning("ai", "TelemetryUnavailable", "Set FINOPS_AI_USAGE_FILE to a normalized AI usage JSON file for live AI analysis."))
        except (ImportError, OSError, ValueError) as exc:
            self.warnings.append(self._warning("ai", type(exc).__name__, str(exc)))

    def _envelope(self, extra_warnings: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
        warnings = [*self.warnings, *(extra_warnings or [])]
        return {"status": "partial" if warnings else "ok", "mode": self.mode, "billing_period": self.data.get("billing_period"), "last_updated": datetime.now(timezone.utc).isoformat(), "warnings": warnings}

    @property
    def aws(self) -> Dict[str, Any]:
        return self.data["aws"]

    @property
    def k8s(self) -> Dict[str, Any]:
        return self.data["kubernetes"]

    @property
    def ai(self) -> Dict[str, Any]:
        return self.data["ai"]

    def _cfg(self, section: str) -> Dict[str, Any]:
        return self.config.snapshot().get(section, {}) or {}

    # ------------------------------------------------------------------ AWS findings
    def _aws_findings(self) -> List[Dict[str, Any]]:
        analysis = self._cfg("analysis")
        idle_threshold = float(analysis.get("idle_cpu_threshold", 5.0))
        old_days = int(analysis.get("old_snapshot_days", 90))
        schedule_hours = float(analysis.get("schedule_hours_per_week", 60))
        findings: List[Dict[str, Any]] = []
        for item in self.aws.get("ec2_instances", []):
            iid, cost = item["id"], float(item.get("monthly_cost", 0))
            env = (item.get("tags") or {}).get("Environment", "").lower()
            if item.get("state") == "stopped":
                storage = float(item.get("attached_storage_monthly", cost))
                findings.append(make_finding(platform="AWS", resource_id=iid, resource_type="EC2", service="EC2", category="stopped-instance", issue=f"EC2 instance {iid} is stopped. Compute is not billed, but its attached EBS storage still is.", recommendation="Snapshot the volume if the data must be kept, then terminate the instance, or document why it stays.", savings=storage, confidence="High", priority="MEDIUM", risk="Medium", source="EC2 DescribeInstances + DescribeVolumes", explanation=f"{iid} has been stopped. A stopped instance only pays for storage, so the saving is the attached volume cost, not the instance price.", calculation=f"{item.get('attached_storage_gb', 0)} GB {item.get('attached_storage_type', 'EBS')} x ${EBS_GB_MONTH.get(item.get('attached_storage_type', 'gp2'), 0.10):.3f}/GB-month = ${storage:,.2f}/month"))
            elif item.get("cpu_avg") is not None and item["cpu_avg"] < idle_threshold and cost > 0:
                if env == "production":
                    savings, action, calc = cost * 0.5, "Rightsize one instance size down after checking memory, network and peak CPU.", f"${cost:,.2f} x 50% (one size down in the same family)"
                else:
                    share = max(0.0, 1 - schedule_hours / 168)
                    savings, action, calc = cost * share, f"Schedule it to run {schedule_hours:.0f} hours a week (business hours), or stop it if nobody uses it.", f"${cost:,.2f} x (1 - {schedule_hours:.0f}/168 hours) = ${cost * share:,.2f}"
                findings.append(make_finding(platform="AWS", resource_id=iid, resource_type="EC2", service="EC2", category="idle-instance", issue=f"EC2 instance {iid} ({item.get('type')}) averages {item['cpu_avg']:.1f}% CPU.", recommendation=action, savings=savings, confidence="Medium", priority="HIGH", risk="Low" if env != "production" else "Medium", source="EC2 + CloudWatch", explanation=f"Average CPU is below the {idle_threshold:.1f}% idle threshold over the lookback window. Low CPU alone is not proof of idleness: check memory, network and who owns it.", calculation=calc))
        for volume in self.aws.get("ebs_volumes", []):
            vid, cost = volume["id"], float(volume.get("monthly_cost", 0))
            if not volume.get("attached", True):
                findings.append(make_finding(platform="AWS", resource_id=vid, resource_type="EBS volume", service="EBS", category="unattached-volume", issue=f"EBS volume {vid} ({volume.get('size_gb')} GB {volume.get('type')}) is not attached to any instance.", recommendation="Confirm retention needs, snapshot it if required, then delete it.", savings=cost, confidence="High", priority="HIGH", risk="High", source="EC2 DescribeVolumes", explanation="An available volume is billed per provisioned GB whether or not anything uses it. Deletion is destructive, so validate retention first.", calculation=f"{volume.get('size_gb')} GB x ${EBS_GB_MONTH.get(volume.get('type'), 0):.3f}/GB-month = ${cost:,.2f}/month"))
            elif volume.get("type") == "gp2":
                delta = gp3_migration_savings("gp2", volume.get("size_gb", 0), volume.get("region", "us-east-1"))
                findings.append(make_finding(platform="AWS", resource_id=vid, resource_type="EBS volume", service="EBS", category="gp3-migration", issue=f"EBS volume {vid} is gp2. gp3 costs 20% less per GB and includes 3,000 IOPS and 125 MB/s.", recommendation="Modify the volume type to gp3 in place. No detach or downtime is needed.", savings=delta, confidence="High", priority="MEDIUM", risk="Low", source="EC2 DescribeVolumes + list price", explanation="gp3 baseline performance covers most gp2 volumes up to 1 TB. Check volumes above 1 TB, which have higher gp2 burst IOPS, before switching.", calculation=f"{volume.get('size_gb')} GB x ($0.10 - $0.08)/GB-month = ${delta:,.2f}/month"))
        for snapshot in self.aws.get("snapshots", []):
            if snapshot.get("age_days", 0) >= old_days:
                cost = float(snapshot.get("monthly_cost", 0))
                findings.append(make_finding(platform="AWS", resource_id=snapshot["id"], resource_type="EBS snapshot", service="EBS", category="old-snapshot", issue=f"Snapshot {snapshot['id']} is {snapshot['age_days']} days old.", recommendation="Check it against the backup policy and delete it if it is outside the recovery window, or move it to the snapshot archive tier.", savings=cost, confidence="Medium", priority="MEDIUM", risk="High", source="EC2 DescribeSnapshots", explanation=f"Snapshot age exceeds the {old_days}-day threshold. Snapshots are incremental, so deleting one only frees the blocks no other snapshot references.", calculation=f"{snapshot.get('billed_gb', snapshot.get('size_gb', 0))} GB x $0.05/GB-month = ${cost:,.2f}/month"))
        for address in self.aws.get("elastic_ips", []):
            if not address.get("attached", True):
                cost = float(address.get("monthly_cost", 0))
                findings.append(make_finding(platform="AWS", resource_id=address["id"], resource_type="Elastic IP", service="EC2", category="unused-eip", issue=f"Elastic IP {address['id']} is not associated with anything.", recommendation="Release the address unless it is held for an allow-listed endpoint.", savings=cost, confidence="High", priority="MEDIUM", risk="Medium", source="EC2 DescribeAddresses", explanation="AWS bills every public IPv4 address at $0.005 per hour since February 2024, associated or not. An unused one is pure waste.", calculation=f"$0.005/hour x 730 hours = ${cost:,.2f}/month"))
        for db in self.aws.get("rds_instances", []):
            if db.get("cpu_avg") is not None and db["cpu_avg"] < idle_threshold:
                cost = float(db.get("monthly_cost", 0))
                smaller = self._smaller_rds_class(db.get("type", ""))
                if smaller:
                    multiplier = 2 if db.get("multi_az") else 1
                    savings = (RDS_HOURLY[db["type"]] - RDS_HOURLY[smaller]) * 730 * multiplier
                    calc = f"({db['type']} ${RDS_HOURLY[db['type']]}/h - {smaller} ${RDS_HOURLY[smaller]}/h) x 730 h = ${savings:,.2f}/month"
                    action = f"Evaluate {smaller}, a scheduled stop for non-production, or retirement with the application owner."
                else:
                    savings, calc, action = cost * 0.5, f"${cost:,.2f} x 50%", "Evaluate a smaller class or retirement with the application owner."
                findings.append(make_finding(platform="AWS", resource_id=db["id"], resource_type="RDS", service="RDS", category="idle-rds", issue=f"RDS instance {db['id']} ({db.get('type')}) averages {db['cpu_avg']:.1f}% CPU.", recommendation=action, savings=savings, confidence="Medium", priority="MEDIUM", risk="High", source="RDS + CloudWatch", explanation="Low CPU does not prove a database is safe to shrink. Check connections, memory, IOPS and seasonality first.", calculation=calc))
        commitments = self.aws.get("commitments")
        if commitments:
            settings = self._cfg("optimization")
            discount = float(settings.get("savings_plan_discount", 0.27))
            target_share = float(settings.get("target_baseline_coverage", 0.90))
            # Commit only to compute that survives usage optimization: spend that idle
            # instance schedules and node consolidation would remove is taken out first.
            gross_eligible = float(commitments.get("eligible_compute_monthly", 0))
            removable = sum(f["estimated_monthly_savings"] for f in findings if f["category"] == "idle-instance")
            removable += sum(float(n.get("monthly_cost", 0)) for n in self._removable_nodes()) if self._k8s_billed_in_aws() else 0.0
            eligible = max(0.0, gross_eligible - removable)
            current = float(commitments.get("current_coverage", 0)) * gross_eligible / eligible if eligible else 1.0
            target = float(commitments.get("steady_baseline_share", 0)) * target_share
            if target > current and eligible > 0:
                added = (target - current) * eligible
                savings = added * discount
                findings.append(make_finding(platform="AWS", resource_id="compute-savings-plan", resource_type="Commitment", service="Savings Plans", category="commitment-coverage", issue=f"Compute Savings Plans cover {current:.0%} of the compute left after rightsizing, while about {commitments.get('steady_baseline_share', 0):.0%} of it runs around the clock.", recommendation=f"Commit to about ${added / 730:,.2f}/hour more of Compute Savings Plans, after rightsizing, to cover {target:.0%} of eligible spend.", savings=savings, confidence="Medium", priority="HIGH", risk="Medium", source="Cost Explorer coverage + utilization", explanation="This is rate optimization: the same usage at a lower price. Size the commitment to the steady baseline that remains after rightsizing, so you never pay for unused commitment. The discount rate is set in config.yaml; use your own quote.", calculation=f"(${gross_eligible:,.0f} eligible - ${removable:,.0f} removed by rightsizing) = ${eligible:,.0f}; ({target:.0%} target - {current:.0%} current coverage) x ${eligible:,.0f} x {discount:.0%} discount = ${savings:,.2f}/month"))
        return findings

    @staticmethod
    def _smaller_rds_class(instance_class: str) -> Optional[str]:
        sizes = ["micro", "small", "medium", "large", "xlarge", "2xlarge"]
        try:
            prefix, size = instance_class.rsplit(".", 1)
            idx = sizes.index(size)
        except ValueError:
            return None
        if idx == 0:
            return None
        candidate = f"{prefix}.{sizes[idx - 1]}"
        return candidate if candidate in RDS_HOURLY else None

    # ------------------------------------------------------------------ Kubernetes
    def _k8s_allocation(self) -> Dict[str, Any]:
        return allocate(self.k8s.get("nodes", []), self.k8s.get("pods", []))

    def _k8s_nodes(self) -> List[Dict[str, Any]]:
        allocation = self._k8s_allocation()["nodes"]
        nodes = []
        for raw in self.k8s.get("nodes", []):
            item = dict(raw)
            cpu_util = item.get("cpu_usage", 0) / item["cpu_capacity"] if item.get("cpu_capacity") else 0.0
            mem_util = item.get("memory_usage", 0) / item["memory_capacity"] if item.get("memory_capacity") else 0.0
            summary = allocation.get(item["node_id"], {})
            item.update({"cpu_utilization": round(cpu_util, 4), "memory_utilization": round(mem_util, 4), "utilization": round((cpu_util + mem_util) / 2, 4), "allocated_cost": _round(summary.get("allocated_cost", 0)), "idle_cost": _round(summary.get("idle_cost", item.get("monthly_cost", 0)))})
            nodes.append(item)
        return nodes

    def _k8s_workloads(self) -> List[Dict[str, Any]]:
        margin = float(self._cfg("kubernetes").get("safety_margin", 0.20))
        allocation = self._k8s_allocation()
        prices = {n["node_id"]: node_unit_prices(n) for n in self.k8s.get("nodes", [])}
        pods_by_wl: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for pod in allocation["pods"]:
            pods_by_wl[pod["workload_id"]].append(pod)
        result = []
        for raw in self.k8s.get("workloads", []):
            item = dict(raw)
            replicas = int(item.get("replicas", 0) or 0)
            cpu_req, mem_req = float(item.get("cpu_request", 0)), float(item.get("memory_request", 0))
            cpu_use, mem_use = float(item.get("cpu_usage", 0)), float(item.get("memory_usage", 0))
            cpu_eff = cpu_use / cpu_req if cpu_req else 0.0
            mem_eff = mem_use / mem_req if mem_req else 0.0
            rec_cpu = recommended_request(cpu_use, margin, 0.05)
            rec_mem = recommended_request(mem_use, margin, 0.125)
            pods = pods_by_wl.get(item["workload_id"], [])
            cost = sum(p["cost"] for p in pods) if pods else float(item.get("monthly_cost", 0))
            # Showback reduction if requests drop to the recommendation (priced per node).
            reduction = 0.0
            if item.get("has_requests", True):
                for pod in pods:
                    unit = prices.get(pod["node_id"], {"cpu": 0.0, "memory": 0.0})
                    reduction += max(0.0, cpu_req - max(rec_cpu, cpu_use)) * unit["cpu"] + max(0.0, mem_req - max(rec_mem, mem_use)) * unit["memory"]
            item.update({
                "cpu_request_per_replica": cpu_req, "memory_request_per_replica": mem_req,
                "cpu_request": round(cpu_req * replicas, 3), "memory_request": round(mem_req * replicas, 3),
                "cpu_usage": round(cpu_use * replicas, 3), "memory_usage": round(mem_use * replicas, 3),
                "cpu_usage_per_replica": cpu_use, "memory_usage_per_replica": mem_use,
                "cpu_efficiency": round(cpu_eff, 4), "memory_efficiency": round(mem_eff, 4),
                "efficiency": round((cpu_eff + mem_eff) / 2, 4) if item.get("has_requests", True) else 0.0,
                "recommended_cpu_request": rec_cpu, "recommended_memory_request": rec_mem,
                "monthly_cost": _round(cost), "estimated_savings": _round(min(reduction, cost)),
                "confidence": "High" if cpu_eff < 0.3 and mem_eff < 0.5 else "Medium",
                "risk": "High" if item.get("namespace") == "production" else "Medium",
            })
            result.append(item)
        return result

    def _k8s_cluster(self) -> Dict[str, Any]:
        cluster = dict(self.k8s.get("cluster", {}) or {})
        allocation = self._k8s_allocation()
        node_cost = sum(float(n.get("monthly_cost", 0)) for n in self.k8s.get("nodes", []))
        control_plane = float(cluster.get("control_plane_monthly", 0))
        allocated = sum(v["allocated_cost"] for v in allocation["nodes"].values())
        idle = sum(v["idle_cost"] for v in allocation["nodes"].values()) if allocation["nodes"] else node_cost
        monthly = node_cost + control_plane
        cluster.update({"monthly_cost": _round(monthly), "node_cost": _round(node_cost), "control_plane_cost": _round(control_plane), "allocated_cost": _round(allocated), "idle_cost": _round(idle), "unallocated_cost": _round(monthly - allocated), "efficiency": round(allocated / monthly * 100, 1) if monthly else 0.0})
        return cluster

    def _removable_nodes(self) -> List[Dict[str, Any]]:
        """Nodes that could be drained once workloads are rightsized, per node family."""
        headroom = float(self._cfg("kubernetes").get("consolidation_headroom", 0.25))
        workloads = {w["workload_id"]: w for w in self._k8s_workloads()}
        nodes = self._k8s_nodes()
        daemon_ids = {w["workload_id"] for w in self.k8s.get("workloads", []) if w.get("per_node") or w.get("type") == "DaemonSet"}
        reserved_cpu = sum(w.get("cpu_request", 0) for w in self.k8s.get("workloads", []) if w["workload_id"] in daemon_ids)
        reserved_mem = sum(w.get("memory_request", 0) for w in self.k8s.get("workloads", []) if w["workload_id"] in daemon_ids)
        removed: List[Dict[str, Any]] = []
        families: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for node in nodes:
            families[node.get("instance_type", "unknown").split(".")[0][0]].append({**node, "reserved_cpu": reserved_cpu, "reserved_memory": reserved_mem})
        for members in families.values():
            ids = {n["node_id"] for n in members}
            pods = []
            for pod in self.k8s.get("pods", []):
                if pod["node_id"] not in ids or pod["workload_id"] in daemon_ids:
                    continue
                wl = workloads.get(pod["workload_id"], {})
                pods.append({"cpu": max(wl.get("recommended_cpu_request", pod["cpu_usage"]), pod["cpu_usage"]), "memory": max(wl.get("recommended_memory_request", pod["memory_usage"]), pod["memory_usage"])})
            for node_id in removable_nodes(members, pods, headroom):
                removed.append(next(n for n in members if n["node_id"] == node_id))
        return removed

    def _k8s_findings(self) -> List[Dict[str, Any]]:
        settings = self._cfg("kubernetes")
        cpu_threshold = float(settings.get("cpu_efficiency_threshold", 0.40))
        mem_threshold = float(settings.get("memory_efficiency_threshold", 0.50))
        node_threshold = float(settings.get("node_utilization_threshold", 0.30))
        findings: List[Dict[str, Any]] = []
        for w in self._k8s_workloads():
            if w.get("has_requests", True) and (w["cpu_efficiency"] < cpu_threshold or w["memory_efficiency"] < mem_threshold) and w["estimated_savings"] > 0:
                findings.append(make_finding(platform="Kubernetes", resource_id=w["workload_id"], resource_type=w["type"], service="Kubernetes", category="workload-rightsizing", issue=f"{w['name']} requests more than it uses: CPU efficiency {w['cpu_efficiency']:.0%}, memory {w['memory_efficiency']:.0%}.", recommendation=f"Set requests to about {w['recommended_cpu_request']:.2f} vCPU and {w['recommended_memory_request']:.2f} GiB per replica, validated on a sustained p95 window.", savings=w["estimated_savings"], savings_basis="allocation", confidence=w["confidence"], priority="HIGH" if w["efficiency"] < 0.35 else "MEDIUM", risk=w["risk"], source="Kubernetes API + Prometheus", explanation="Lower requests reduce this team's showback straight away. The bill only drops when the freed capacity lets nodes be removed, which is counted separately under node consolidation.", calculation=f"{w['replicas']} replicas x (requested - recommended) x node unit price = ${w['estimated_savings']:,.2f}/month showback"))
            if w.get("replicas", 0) >= 5 and 0 < w["efficiency"] < 0.6 and w.get("type") != "DaemonSet":
                findings.append(make_finding(platform="Kubernetes", resource_id=w["workload_id"], resource_type=w["type"], service="Kubernetes", category="replica-efficiency", issue=f"{w['name']} runs {w['replicas']} replicas at {w['efficiency']:.0%} average efficiency.", recommendation="Review the autoscaler minimum and peak load before lowering the replica floor.", savings=0, confidence="Low", priority="LOW", risk="High", source="kube-state-metrics + Prometheus", explanation="Replica count can be deliberate for availability. Any saving overlaps with rightsizing, so it is not counted twice."))
            if not w.get("has_requests", True):
                findings.append(make_finding(platform="Kubernetes", resource_id=w["workload_id"], resource_type=w["type"], service="Kubernetes", category="missing-requests", issue=f"{w['name']} has no resource requests.", recommendation="Define CPU and memory requests so the scheduler and the allocation engine can account for it.", savings=0, confidence="High", priority="MEDIUM", risk="Medium", source="Kubernetes API", explanation="Without requests a pod is charged only for what it happens to use, and it can be evicted first under pressure."))
            if not w.get("has_limits", True):
                findings.append(make_finding(platform="Kubernetes", resource_id=w["workload_id"], resource_type=w["type"], service="Kubernetes", category="missing-limits", issue=f"{w['name']} has no resource limits.", recommendation="Set memory limits through cluster policy with the workload owner.", savings=0, confidence="High", priority="LOW", risk="Medium", source="Kubernetes API", explanation="Limits are a governance control. Set them with owners rather than inferring them from one observation."))
        removable = {n["node_id"] for n in self._removable_nodes()}
        for node in self._k8s_nodes():
            if node["node_id"] in removable:
                findings.append(make_finding(platform="Kubernetes", resource_id=node["node_id"], resource_type="Node", service="Kubernetes", category="node-consolidation", issue=f"Node {node['name']} ({node['instance_type']}) can be drained once workloads are rightsized.", recommendation="Lower the node group minimum by one after rightsizing, or let Karpenter or Cluster Autoscaler consolidate.", savings=node["monthly_cost"], confidence="Medium", priority="HIGH", risk="Medium", source="Bin-packing estimate", explanation="A first-fit check shows every rightsized pod still fits on the remaining nodes of the same family with headroom left. It ignores affinity, topology spread and disruption budgets.", calculation=f"Removed node at list price = ${node['monthly_cost']:,.2f}/month"))
            elif node["utilization"] < node_threshold:
                findings.append(make_finding(platform="Kubernetes", resource_id=node["node_id"], resource_type="Node", service="Kubernetes", category="underutilized-node", issue=f"Node {node['name']} averages {node['utilization']:.0%} CPU and memory utilization.", recommendation="Look at workload placement and node group sizing. Pods on this node do not fit elsewhere yet.", savings=0, confidence="Medium", priority="LOW", risk="Medium", source="Kubernetes API + Prometheus", explanation="Low utilization alone is not proof a node can go. The bin-packing check did not find room for its pods elsewhere."))
        cluster = self._k8s_cluster()
        if cluster.get("cluster_id"):
            findings.append(make_finding(platform="Kubernetes", resource_id=cluster["cluster_id"], resource_type="Cluster", service="Kubernetes", category="unallocated-cost", issue=f"${cluster['unallocated_cost']:,.2f} of cluster cost ({100 - cluster['efficiency']:.0f}%) is idle capacity or control plane, not owned by any workload.", recommendation="Report idle cost to the platform team, and shrink it through rightsizing and consolidation.", savings=0, confidence="High", priority="LOW", risk="Low", source="Allocation engine", explanation="Idle cost stays visible and is never silently spread into team showback or counted as savings."))
        return findings

    # ------------------------------------------------------------------ AI
    def ai_usage(self) -> List[Dict[str, Any]]:
        result = []
        for raw in self.ai.get("usage", []):
            item = dict(raw)
            item["total_tokens"] = item.get("input_tokens", 0) + item.get("output_tokens", 0)
            item["cost_per_request"] = round(item["cost"] / item["request_count"], 5) if item.get("request_count") else 0
            item["cost_per_1k_tokens"] = round(item["cost"] / item["total_tokens"] * 1000, 5) if item["total_tokens"] else 0
            result.append(item)
        return result

    def _catalog_ratio(self, item: Dict[str, Any]) -> float:
        """Scale catalog what-if prices to the billed cost, so contract discounts carry over."""
        catalog = token_cost(item["model"], item["input_tokens"], item["output_tokens"], item.get("cache_hit_rate", 0))
        return item["cost"] / catalog if catalog else 1.0

    def _ai_findings(self) -> List[Dict[str, Any]]:
        cfg = self._cfg("ai_finops")
        target_cache = float(cfg.get("target_cache_hit_rate", 0.35))
        max_input = float(cfg.get("max_input_tokens_per_request", 8000))
        high_cost = float(cfg.get("high_cost_request", 0.10))
        findings: List[Dict[str, Any]] = []
        for item in self.ai_usage():
            app, model, cost = item["application"], item["model"], float(item["cost"])
            catalog = price(model)
            if not catalog or cost <= 0:
                continue
            ratio = self._catalog_ratio(item)
            common = {"platform": "AI", "resource_id": app, "resource_type": "AI application", "service": "AI", "source": "Normalized AI usage + model price catalog", "overlap_group": f"ai:{app}", "baseline_cost": cost}
            alt = catalog.get("alternative")
            share = float(item.get("routable_share", 0) or 0)
            if catalog.get("tier") == "premium" and alt and share > 0:
                alt_cost = token_cost(alt, item["input_tokens"], item["output_tokens"], item.get("cache_hit_rate", 0)) * ratio
                savings = share * (cost - alt_cost)
                findings.append(make_finding(**common, category="model-routing", issue=f"{app} sends all traffic to {model}, but {share:.0%} of requests passed an offline evaluation on {alt}.", recommendation=f"Route the simple {share:.0%} to {alt} behind a quality gate, and keep {model} for the rest.", savings=savings, confidence="Medium", priority="HIGH", risk="High", explanation="Model routing is an evaluation, not a guaranteed saving. Track accuracy, escalation rate and latency on the routed slice before scaling it.", calculation=f"{share:.0%} x (${cost:,.2f} on {model} - ${alt_cost:,.2f} on {alt}) = ${savings:,.2f}/month"))
            cache = float(item.get("cache_hit_rate", 0) or 0)
            if cache < target_cache and catalog.get("cached_input"):
                now = input_cost(model, item["input_tokens"], cache) * ratio
                then = input_cost(model, item["input_tokens"], target_cache) * ratio
                savings = now - then
                if savings >= 1:
                    findings.append(make_finding(**common, category="prompt-caching", issue=f"{app} has a {cache:.0%} prompt cache hit rate on {model}.", recommendation=f"Put stable instructions and shared context first in the prompt so provider prompt caching can reach about {target_cache:.0%}.", savings=savings, confidence="Medium", priority="HIGH" if savings > 100 else "MEDIUM", risk="Low", explanation=f"Cached input tokens bill at ${catalog['cached_input']:.3f} instead of ${catalog['input']:.2f} per 1M on {model}. Caching does not change answers, so the risk is low.", calculation=f"input cost at {cache:.0%} hits ${now:,.2f} - at {target_cache:.0%} hits ${then:,.2f} = ${savings:,.2f}/month"))
            per_request = item["input_tokens"] / item["request_count"] if item.get("request_count") else 0
            if per_request > max_input:
                trim = input_cost(model, item["input_tokens"], cache) * ratio * 0.25
                findings.append(make_finding(**common, category="excessive-input", issue=f"{app} averages {per_request:,.0f} input tokens per request.", recommendation="Retrieve fewer, more relevant chunks and summarize long history, aiming for 25% fewer input tokens.", savings=trim, confidence="Low", priority="MEDIUM", risk="Medium", explanation="Trimming context must be checked against answer quality and retrieval recall. Long inputs are sometimes the job, as in document processing.", calculation=f"25% x input cost = ${trim:,.2f}/month"))
            out_cost = item["output_tokens"] * catalog["output"] / 1_000_000 * ratio
            if cost and out_cost / cost > 0.40:
                savings = out_cost * 0.20
                findings.append(make_finding(**common, category="output-length", issue=f"Output tokens are {out_cost / cost:.0%} of {app} spend.", recommendation="Use structured output, max token limits and shorter answer formats where the task allows.", savings=savings, confidence="Low", priority="MEDIUM", risk="Low", explanation="Output tokens cost several times more than input tokens. A 20% cut in output length is a scenario, not an invoice adjustment.", calculation=f"20% x ${out_cost:,.2f} output cost = ${savings:,.2f}/month"))
            if item.get("cost_per_request", 0) > high_cost:
                findings.append(make_finding(**common, category="high-cost-request", issue=f"{app} costs ${item['cost_per_request']:.3f} per request, above the ${high_cost:.2f} policy line.", recommendation="Review the prompt, model and retry behaviour for this application.", savings=0, confidence="High", priority="MEDIUM", risk="Low", explanation="The threshold is set in config.yaml under ai_finops.high_cost_request."))
        return findings

    # ------------------------------------------------------------------ findings and summary
    def all_findings(self) -> List[Dict[str, Any]]:
        return sorted(dedupe_findings([*self._aws_findings(), *self._k8s_findings(), *self._ai_findings()]), key=lambda x: (-x["estimated_monthly_savings"], x["priority"], x["id"]))

    def _bedrock_spend(self) -> float:
        return sum(float(u["cost"]) for u in self.ai.get("usage", []) if str(u.get("provider", "")).lower() in BEDROCK_PROVIDERS)

    def _k8s_billed_in_aws(self) -> bool:
        cluster = self.k8s.get("cluster", {}) or {}
        return bool(cluster.get("billed_in_aws", "eks" in str(cluster.get("provider", "")).lower()))

    def _spend_slices(self) -> Dict[str, float]:
        """Non-overlapping spend slices that add up to AWS invoice + direct AI invoices."""
        invoice = float(self.aws.get("total_monthly_cost", 0))
        k8s = self._k8s_cluster().get("monthly_cost", 0.0)
        ai = sum(float(u["cost"]) for u in self.ai.get("usage", []))
        bedrock = self._bedrock_spend() if invoice else 0.0
        k8s_inside = k8s if (invoice and self._k8s_billed_in_aws()) else 0.0
        aws = max(0.0, invoice - k8s_inside - bedrock)
        return {"aws_invoice": _round(invoice), "aws": _round(aws), "kubernetes": _round(k8s), "ai": _round(ai), "bedrock": _round(bedrock), "kubernetes_inside_aws": _round(k8s_inside), "direct_ai": _round(ai - bedrock), "total": _round(aws + k8s + ai)}

    def dashboard(self) -> Dict[str, Any]:
        slices = self._spend_slices()
        findings = self.all_findings()
        savings = total_savings(findings)
        total = slices["total"]
        budget = float((self._cfg("budgets") or {}).get("total", 0) or 0)
        allocation = round(sum(f["estimated_monthly_savings"] for f in findings if f.get("savings_basis") == "allocation"), 2)
        return {**self._envelope(), "account_id": self.data.get("account_id"), "region": self.data.get("region"), "summary": {
            "total_monthly_spend": total, "potential_monthly_savings": savings, "gross_savings": gross_savings(findings), "showback_savings": allocation,
            "waste_pct": round(savings / total * 100, 1) if total else 0, "aws_spend": slices["aws"], "kubernetes_spend": slices["kubernetes"], "ai_spend": slices["ai"],
            "aws_invoice_total": slices["aws_invoice"], "direct_ai_invoices": slices["direct_ai"], "overlap_removed": _round(slices["kubernetes_inside_aws"] + slices["bedrock"]),
            "finding_count": len(findings), "actionable_count": sum(1 for f in findings if f["estimated_monthly_savings"] > 0), "monthly_budget": budget, "budget_utilization": round(total / budget * 100, 1) if budget else None,
        }, "spend_basis": "AWS excludes the EKS cluster and Amazon Bedrock, which are shown in their own slices. Total = AWS invoice + AI invoices from other providers.",
            "platforms": [{"name": "AWS", "spend": slices["aws"], "savings": total_savings(self._aws_findings())}, {"name": "Kubernetes", "spend": slices["kubernetes"], "savings": total_savings(self._k8s_findings())}, {"name": "AI", "spend": slices["ai"], "savings": total_savings(self._ai_findings())}],
            "top_opportunities": [f for f in findings if f["estimated_monthly_savings"] > 0][:6], "history": self._history()}

    def costs(self) -> Dict[str, Any]:
        return {**self._envelope(), "total_monthly_cost": self.aws.get("total_monthly_cost", 0), "by_service": self.aws.get("costs_by_service", {}), "by_region": self.aws.get("costs_by_region", {}), "by_team": self.aws.get("costs_by_team", {}), "by_environment": self.aws.get("costs_by_environment", {})}

    def _history(self) -> List[Dict[str, Any]]:
        slices = self._spend_slices()
        aws_hist = {item["period"]: float(item["cost"]) for item in self.aws.get("history", [])}
        ai_hist = {item["period"]: float(item["cost"]) for item in self.ai.get("history", [])}
        periods = sorted(set(aws_hist) | set(ai_hist))
        shape = self.k8s.get("history_shape")
        k8s_hist = {p: slices["kubernetes"] * s for p, s in zip(periods[-len(shape):], shape)} if shape and periods else {}
        bedrock_share = slices["bedrock"] / slices["ai"] if slices["ai"] else 0.0
        rows = []
        for period in periods:
            invoice = aws_hist.get(period, 0.0)
            k8s = k8s_hist.get(period, 0.0)
            ai = ai_hist.get(period, 0.0)
            inside = (k8s if self._k8s_billed_in_aws() else 0.0) + ai * bedrock_share if invoice else 0.0
            aws = max(0.0, invoice - inside)
            rows.append({"period": period, "AWS": _round(aws), "Kubernetes": _round(k8s), "AI": _round(ai), "total": _round(aws + k8s + ai)})
        return rows

    def cost_history(self) -> Dict[str, Any]:
        return {**self._envelope(), "history": self._history()}

    def waste(self) -> Dict[str, Any]:
        findings = [item for item in self.all_findings() if item["estimated_monthly_savings"] > 0]
        cash = [f for f in findings if f.get("savings_basis", "cash") == "cash"]
        grouped = defaultdict(float)
        for item in cash:
            grouped[f"{item['platform']} · {item['category']}"] += item["estimated_monthly_savings"]
        return {**self._envelope(), "total_waste": total_savings(cash), "gross_waste": round(sum(grouped.values()), 2), "showback_savings": round(sum(f["estimated_monthly_savings"] for f in findings if f.get("savings_basis") == "allocation"), 2), "by_category": dict(sorted(grouped.items(), key=lambda pair: -pair[1])), "findings": findings}

    def recommendations(self) -> Dict[str, Any]:
        findings = self.all_findings()
        return {**self._envelope(), "total_potential_savings": total_savings(findings), "gross_savings": gross_savings(findings), "recommendations": findings}

    def explain(self, finding_id: str) -> Dict[str, Any]:
        match = next((item for item in self.all_findings() if item["id"] == finding_id), None)
        return {**self._envelope(), "finding": match}

    def forecast(self) -> Dict[str, Any]:
        settings = self._cfg("forecast")
        horizon = int(settings.get("horizon_months", 6))
        fallback = float(settings.get("growth_rate", 0.03))
        adoption = float(settings.get("savings_adoption", 0.6))
        ramp = int(settings.get("ramp_months", 3))
        history = self._history()
        totals = [row["total"] for row in history]
        current = self._spend_slices()["total"]
        savings = total_savings(self.all_findings())
        model = project(current, totals, horizon, savings, adoption=adoption, ramp_months=ramp, fallback_growth=fallback)
        return {**self._envelope(), "method": model["method"], "growth_rate": model["monthly_growth"], "volatility": model["volatility"], "history_points": model["history_points"], "horizon_months": horizon, "assumptions": {"identified_savings": savings, "adoption": adoption, "ramp_months": ramp, "fallback_growth_rate": fallback, "upper_band": "baseline x (1 + 1.28 x volatility x sqrt(month)), about the 90th percentile"}, "historical": history, "projections": model["projections"]}

    def governance(self) -> Dict[str, Any]:
        config = self.config.snapshot()
        required = config.get("governance", {}).get("required_tags") or config.get("tagging", {}).get("required_tags", [])
        resources = []
        for kind in ("ec2_instances", "ebs_volumes", "snapshots", "elastic_ips", "rds_instances"):
            for item in self.aws.get(kind, []):
                missing = [tag for tag in required if not (item.get("tags") or {}).get(tag)]
                resources.append({"resource_id": item["id"], "resource_type": kind[:-1], "missing_tags": missing, "compliant": not missing, "monthly_cost": item.get("monthly_cost", 0)})
        tag_scores = {tag: round(sum(1 for item in resources if tag not in item["missing_tags"]) / len(resources) * 100, 1) if resources else 100 for tag in required}
        untagged_cost = round(sum(float(r["monthly_cost"] or 0) for r in resources if not r["compliant"]), 2)
        workloads = [w for w in self._k8s_workloads() if w.get("type") != "DaemonSet"]
        k8s_requests = round(sum(1 for item in workloads if item.get("has_requests")) / len(workloads) * 100, 1) if workloads else 100
        k8s_limits = round(sum(1 for item in workloads if item.get("has_limits")) / len(workloads) * 100, 1) if workloads else 100
        ai_spend = self._spend_slices()["ai"]
        budget = float(config.get("ai_finops", {}).get("monthly_budget", 5000))
        ai_budget = round(ai_spend / budget * 100, 1) if budget else 0
        compliance = round(sum(tag_scores.values()) / len(tag_scores), 1) if tag_scores else 100
        return {**self._envelope(), "required_tags": required, "aws": {"overall": compliance, "by_tag": tag_scores, "resources": resources, "untagged_resource_cost": untagged_cost, "untagged_spend": (self.aws.get("costs_by_team") or {}).get("Untagged", 0)}, "kubernetes": {"requests_compliance": k8s_requests, "limits_compliance": k8s_limits, "workloads_without_requests": [item["name"] for item in workloads if not item.get("has_requests")], "workloads_without_limits": [item["name"] for item in workloads if not item.get("has_limits")]}, "ai": {"monthly_budget": budget, "spend": ai_spend, "budget_utilization": ai_budget, "budget_compliance": round(max(0, 100 - max(0, ai_budget - 100) * 3), 1) if ai_budget > float(config.get("ai_finops", {}).get("alert_threshold", 80)) else 100.0}}

    # ------------------------------------------------------------------ Kubernetes responses
    def k8s_overview(self) -> Dict[str, Any]:
        return {**self._envelope(), "cluster": self._k8s_cluster(), "nodes": self._k8s_nodes(), "namespaces": self.k8s_namespaces(), "workloads": self._k8s_workloads(), "recommendations": self._k8s_findings()}

    def k8s_clusters(self) -> Dict[str, Any]:
        cluster = self._k8s_cluster()
        return {**self._envelope(), "clusters": [cluster] if cluster.get("cluster_id") else []}

    def k8s_nodes_response(self) -> Dict[str, Any]:
        return {**self._envelope(), "nodes": self._k8s_nodes()}

    def k8s_namespaces(self) -> List[Dict[str, Any]]:
        cluster_cost = self._k8s_cluster().get("monthly_cost", 0)
        workloads = {w["workload_id"]: w for w in self.k8s.get("workloads", [])}
        grouped: Dict[str, Dict[str, Any]] = {}
        for pod in self._k8s_allocation()["pods"]:
            ns = pod["namespace"]
            entry = grouped.setdefault(ns, {"namespace": ns, "monthly_cost": 0.0, "cpu_cost": 0.0, "memory_cost": 0.0, "pod_count": 0, "workloads": set()})
            entry["monthly_cost"] += pod["cost"]
            entry["cpu_cost"] += pod["cpu_cost"]
            entry["memory_cost"] += pod["memory_cost"]
            entry["pod_count"] += 1
            entry["workloads"].add(pod["workload_id"])
        result = []
        for entry in grouped.values():
            names = entry.pop("workloads")
            entry["workload_count"] = len([w for w in names if w in workloads])
            for key in ("monthly_cost", "cpu_cost", "memory_cost"):
                entry[key] = _round(entry[key])
            entry["cluster_cost_pct"] = round(entry["monthly_cost"] / cluster_cost * 100, 1) if cluster_cost else 0.0
            result.append(entry)
        return sorted(result, key=lambda item: -item["monthly_cost"])

    def k8s_workloads_response(self) -> Dict[str, Any]:
        return {**self._envelope(), "workloads": self._k8s_workloads()}

    def k8s_recommendations(self) -> Dict[str, Any]:
        return {**self._envelope(), "recommendations": [item for item in self._k8s_findings() if item["estimated_monthly_savings"] > 0]}

    def k8s_history(self) -> Dict[str, Any]:
        return {**self._envelope(), "history": self._history()}

    # ------------------------------------------------------------------ AI responses
    def ai_overview(self) -> Dict[str, Any]:
        usage = self.ai_usage()
        total_input = sum(item["input_tokens"] for item in usage)
        total_output = sum(item["output_tokens"] for item in usage)
        total_tokens = total_input + total_output
        spend = round(sum(item["cost"] for item in usage), 2)
        findings = self._ai_findings()
        return {**self._envelope(), "monthly_spend": spend, "input_tokens": total_input, "output_tokens": total_output, "total_tokens": total_tokens, "cost_per_1k_tokens": round(spend / total_tokens * 1000, 4) if total_tokens else 0, "potential_savings": total_savings(findings), "gross_savings": gross_savings(findings), "usage": usage, "models": self.ai_models(), "applications": self.ai_applications(), "recommendations": findings}

    def ai_usage_response(self) -> Dict[str, Any]:
        return {**self._envelope(), "usage": self.ai_usage()}

    def ai_history(self) -> Dict[str, Any]:
        return {**self._envelope(), "history": self._history()}

    def ai_models(self) -> List[Dict[str, Any]]:
        grouped: Dict[str, Dict[str, Any]] = {}
        for item in self.ai_usage():
            key = item["model"]
            entry = grouped.setdefault(key, {"provider": item["provider"], "model": key, "requests": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cost": 0.0, "latency_ms": 0.0})
            entry["requests"] += item["request_count"]
            for field in ("input_tokens", "output_tokens", "total_tokens", "cost"):
                entry[field] += item[field]
            entry["latency_ms"] += item["latency_ms"] * item["request_count"]
        for entry in grouped.values():
            entry["cost"] = round(entry["cost"], 2)
            entry["latency_ms"] = round(entry["latency_ms"] / entry["requests"], 1) if entry["requests"] else 0
            entry["cost_per_request"] = round(entry["cost"] / entry["requests"], 5) if entry["requests"] else 0
            entry["cost_per_1k_tokens"] = round(entry["cost"] / entry["total_tokens"] * 1000, 5) if entry["total_tokens"] else 0
        return sorted(grouped.values(), key=lambda item: -item["cost"])

    def ai_applications(self) -> List[Dict[str, Any]]:
        grouped: Dict[str, Dict[str, Any]] = {}
        for item in self.ai_usage():
            key = item["application"]
            entry = grouped.setdefault(key, {"application": key, "team": item["team"], "environment": item["environment"], "requests": 0, "tokens": 0, "cost": 0.0, "cost_per_request": 0})
            entry["requests"] += item["request_count"]
            entry["tokens"] += item["total_tokens"]
            entry["cost"] += item["cost"]
        for entry in grouped.values():
            entry["cost"] = round(entry["cost"], 2)
            entry["cost_per_request"] = round(entry["cost"] / entry["requests"], 5) if entry["requests"] else 0
        return sorted(grouped.values(), key=lambda item: -item["cost"])

    def ai_recommendations(self) -> Dict[str, Any]:
        return {**self._envelope(), "recommendations": [item for item in self._ai_findings() if item["estimated_monthly_savings"] > 0]}

    def ai_anomalies(self) -> Dict[str, Any]:
        threshold = float(self._cfg("ai_finops").get("anomaly_threshold", 25.0))
        current = {u["application"]: u for u in self.ai.get("usage", [])}
        previous = {u["application"]: u for u in self.ai.get("previous_usage", [])}
        anomalies = []
        for app, now in current.items():
            before = previous.get(app)
            if not before or not is_spike(now["cost"], before["cost"], threshold):
                continue
            drivers = decompose_change(before, now)
            added = now["cost"] - before["cost"]
            anomalies.append({"id": f"ai-spend-spike:{app}".lower().replace(" ", "-"), "severity": "HIGH" if drivers["spend_change_pct"] >= threshold * 2 else "MEDIUM", "title": f"{app} AI spend up {drivers['spend_change_pct']:.1f}% month over month", "primary_cause": primary_driver(drivers).capitalize(), "detail": f"Requests {drivers['request_change_pct']:+.1f}%, tokens per request {drivers['tokens_per_request_change_pct']:+.1f}%, input tokens {drivers['input_tokens_change_pct']:+.1f}%, cost per token {drivers['unit_price_change_pct']:+.1f}% on {now['model']}.", "estimated_additional_cost": _round(added), "drivers": drivers, "status": "investigate"})
        baseline = sum(u["cost"] for u in previous.values())
        spend = sum(u["cost"] for u in current.values())
        return {**self._envelope(), "threshold_pct": threshold, "anomalies": sorted(anomalies, key=lambda a: -a["estimated_additional_cost"]), "baseline_spend": _round(baseline), "current_spend": _round(spend), "change_pct": percent_change(spend, baseline) if baseline else None}

    def ai_unit_economics(self) -> Dict[str, Any]:
        usage = self.ai_usage()
        cost = sum(item["cost"] for item in usage)
        requests = sum(item["request_count"] for item in usage)
        metrics = [{"metric": "Cost per AI request", "value": round(cost / requests, 4) if requests else 0, "unit": "USD/request", "numerator_cost": _round(cost), "denominator_count": requests}]
        for item in usage:
            outcome = item.get("business_outcome")
            if outcome and outcome.get("count"):
                metrics.append({"metric": f"Cost per {outcome['unit']}", "application": item["application"], "value": round(item["cost"] / outcome["count"], 4), "unit": f"USD/{outcome['unit']}", "numerator_cost": _round(item["cost"]), "denominator_count": outcome["count"]})
        metrics.append({"metric": "Cost per 1,000 API requests", "value": round(cost / requests * 1000, 2) if requests else 0, "unit": "USD/1K requests", "numerator_cost": _round(cost), "denominator_count": requests})
        return {**self._envelope(), "metrics": metrics}

    # ------------------------------------------------------------------ FOCUS export
    def focus(self) -> Dict[str, Any]:
        """Cost rows using FinOps Open Cost and Usage Specification (FOCUS) 1.3 column names.

        One row per AWS invoice line (by service) plus one row per AI usage record billed
        by a provider other than AWS. Bedrock usage is already inside the AWS invoice line.
        This is a FOCUS-aligned view for reporting and learning, not a conformance claim.
        """
        period = self.data.get("billing_period") or date.today().strftime("%Y-%m")
        year, month = (int(x) for x in period.split("-"))
        start = f"{year:04d}-{month:02d}-01T00:00:00Z"
        end_year, end_month = (year + 1, 1) if month == 12 else (year, month + 1)
        end = f"{end_year:04d}-{end_month:02d}-01T00:00:00Z"
        account = self.data.get("account_id") or "Unknown"
        common = {"BillingCurrency": "USD", "BillingPeriodStart": start, "BillingPeriodEnd": end, "ChargePeriodStart": start, "ChargePeriodEnd": end, "ChargeCategory": "Usage", "ChargeClass": None, "ChargeFrequency": "Usage-Based", "ListCost": None, "ContractedCost": None, "RegionId": None, "ResourceId": None, "ConsumedQuantity": None, "ConsumedUnit": None}
        rows = []
        for service, cost in (self.aws.get("costs_by_service") or {}).items():
            rows.append({**common, "BillingAccountId": account, "ServiceProviderName": "Amazon Web Services", "HostProviderName": "Amazon Web Services", "InvoiceIssuerName": "Amazon Web Services", "ServiceName": service, "ServiceCategory": AWS_SERVICE_CATEGORY.get(service, "Other"), "ChargeDescription": f"{service} usage for {period}", "BilledCost": _round(cost), "EffectiveCost": _round(cost), "Tags": {}})
        for item in self.ai_usage():
            if str(item.get("provider", "")).lower() in BEDROCK_PROVIDERS:
                continue
            rows.append({**common, "BillingAccountId": f"{item['provider']}-org", "ServiceProviderName": item["provider"], "HostProviderName": item["provider"], "InvoiceIssuerName": item["provider"], "ServiceName": f"{item['provider']} API", "ServiceCategory": "AI and Machine Learning", "ChargeDescription": f"{item['model']} tokens for {item['application']}", "BilledCost": _round(item["cost"]), "EffectiveCost": _round(item["cost"]), "ConsumedQuantity": item["total_tokens"], "ConsumedUnit": "Tokens", "Tags": {"application": item["application"], "team": item["team"], "environment": item["environment"], "model": item["model"]}})
        columns = ["BillingAccountId", "BillingCurrency", "BillingPeriodStart", "BillingPeriodEnd", "ChargePeriodStart", "ChargePeriodEnd", "ChargeCategory", "ChargeClass", "ChargeFrequency", "ChargeDescription", "ServiceProviderName", "HostProviderName", "InvoiceIssuerName", "ServiceName", "ServiceCategory", "RegionId", "ResourceId", "BilledCost", "EffectiveCost", "ListCost", "ContractedCost", "ConsumedQuantity", "ConsumedUnit", "Tags"]
        return {**self._envelope(), "focus_version": "1.3", "columns": columns, "rows": rows, "total_billed_cost": _round(sum(r["BilledCost"] for r in rows)), "notes": "FOCUS-aligned subset. EffectiveCost equals BilledCost here because commitment amortization is not modelled. ProviderName and PublisherName are deprecated in FOCUS 1.3 and are not emitted."}

    # ------------------------------------------------------------------ settings and health
    SETTINGS_MAP = {"idle_cpu_threshold": ("analysis", "idle_cpu_threshold"), "idle_days": ("analysis", "idle_days"), "old_snapshot_days": ("analysis", "old_snapshot_days"), "cpu_efficiency_threshold": ("kubernetes", "cpu_efficiency_threshold"), "memory_efficiency_threshold": ("kubernetes", "memory_efficiency_threshold"), "node_utilization_threshold": ("kubernetes", "node_utilization_threshold"), "safety_margin": ("kubernetes", "safety_margin"), "monthly_budget": ("ai_finops", "monthly_budget"), "alert_threshold": ("ai_finops", "alert_threshold"), "high_cost_request": ("ai_finops", "high_cost_request"), "forecast_horizon_months": ("forecast", "horizon_months"), "growth_rate": ("forecast", "growth_rate")}

    def settings(self, extra_warnings: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
        values = self.config.snapshot()
        out = {key: values.get(section, {}).get(name) for key, (section, name) in self.SETTINGS_MAP.items()}
        out.update({"required_tags": values.get("governance", {}).get("required_tags", []), "mode": self.mode, "region": values.get("application", {}).get("region")})
        return {**self._envelope(extra_warnings), "settings": out}

    def update_settings(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        nested: Dict[str, Dict[str, Any]] = defaultdict(dict)
        for key, value in patch.items():
            if value is not None and key in self.SETTINGS_MAP:
                section, target = self.SETTINGS_MAP[key]
                nested[section][target] = value
        warnings: List[Dict[str, str]] = []
        if nested:
            self.config.update(dict(nested))
            try:
                self.config.save()
            except OSError as exc:
                # Applied in memory for this process; reported once, not stored forever.
                warnings.append(self._warning("configuration", "ConfigSaveError", f"Applied for this session but not saved to config.yaml: {exc}"))
        return self.settings(warnings)

    def health(self) -> Dict[str, Any]:
        return {**self._envelope(), "service": "cloud-finops-control-plane", "version": __version__, "capabilities": {"aws": True, "kubernetes": True, "ai_finops": True, "focus_export": True, "demo_mode": True, "live_mode": self.mode == "live"}}
