"""Optional read-only Kubernetes discovery adapter.

Discovery reads nodes, namespaces and pods. Node cost is a list-price estimate from the
node's instance-type label. Usage-grade allocation still needs Prometheus and
kube-state-metrics, so the result is reported as partial until those are wired in.
"""

from __future__ import annotations

import re
from typing import Any, Dict

from finops.aws.pricing import ec2_monthly

_SUFFIX = {"Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "k": 1e3}


def parse_cpu(value: Any) -> float:
    """'4' -> 4.0 cores, '3920m' -> 3.92 cores."""
    text = str(value or "0")
    return float(text[:-1]) / 1000 if text.endswith("m") else float(text)


def parse_memory_gib(value: Any) -> float:
    """'16Gi' -> 16.0, '16384Mi' -> 16.0, '17179869184' -> 16.0 (GiB)."""
    match = re.fullmatch(r"([0-9.]+)([A-Za-z]*)", str(value or "0"))
    if not match:
        return 0.0
    number, suffix = float(match.group(1)), match.group(2)
    return round(number * _SUFFIX.get(suffix, 1) / 2**30, 3)


class KubernetesCollector:
    def collect(self) -> Dict[str, Any]:
        try:
            from kubernetes import client, config
        except ImportError:
            return {"status": "partial", "error": "KubernetesClientUnavailable", "message": "Install the kubernetes package and configure kubeconfig or in-cluster credentials for live Kubernetes analysis."}
        try:
            try:
                config.load_incluster_config()
            except config.ConfigException:
                config.load_kube_config()
            core = client.CoreV1Api()
            data: Dict[str, Any] = {"cluster": {"cluster_id": "live-cluster", "name": "Kubernetes cluster", "provider": "Kubernetes", "region": "unknown"}, "nodes": [], "workloads": [], "pods": []}
            for node in core.list_node().items:
                labels = node.metadata.labels or {}
                capacity = node.status.allocatable or node.status.capacity or {}
                instance_type = labels.get("node.kubernetes.io/instance-type", "unknown")
                region = labels.get("topology.kubernetes.io/region", "us-east-1")
                if "eks.amazonaws.com/nodegroup" in labels or labels.get("eks.amazonaws.com/compute-type"):
                    data["cluster"]["provider"] = "Amazon EKS"
                    data["cluster"]["region"] = region
                data["nodes"].append({"node_id": node.metadata.uid or node.metadata.name, "name": node.metadata.name, "instance_type": instance_type, "cpu_capacity": parse_cpu(capacity.get("cpu")), "memory_capacity": parse_memory_gib(capacity.get("memory")), "cpu_requested": 0.0, "memory_requested": 0.0, "cpu_usage": 0.0, "memory_usage": 0.0, "monthly_cost": ec2_monthly(instance_type, region) or 0.0})
            for namespace in core.list_namespace().items:
                data["workloads"].append({"workload_id": namespace.metadata.uid or namespace.metadata.name, "name": namespace.metadata.name, "namespace": namespace.metadata.name, "type": "Namespace", "replicas": 0, "cpu_request": 0.0, "cpu_usage": 0.0, "memory_request": 0.0, "memory_usage": 0.0, "monthly_cost": 0.0, "has_requests": True, "has_limits": True})
            return {"status": "partial", "error": "UsageTelemetryUnavailable", "message": "Kubernetes discovery worked and node cost is estimated from list prices. Prometheus and kube-state-metrics are needed for pod-level allocation and utilization.", "data": data}
        except Exception as exc:
            return {"status": "partial", "error": type(exc).__name__, "message": str(exc)}
