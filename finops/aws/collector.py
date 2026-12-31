"""Read-only AWS collector with structured partial-error reporting.

Every call is a read (Describe*, Get*). Resource costs are list-price estimates from
``finops.aws.pricing``; Cost Explorer stays the source of truth for actual spend.
A failure in one API is recorded and the rest of the collection still returns.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from finops.aws.pricing import ebs_monthly, ec2_monthly, public_ipv4_monthly, rds_monthly, snapshot_monthly

LOOKBACK_DAYS = 14


def last_full_month(today: Optional[date] = None) -> Dict[str, str]:
    """Cost Explorer's End is exclusive, so a full month is [first of last month, first of this month)."""
    today = today or datetime.now(timezone.utc).date()
    first_this = today.replace(day=1)
    first_last = (first_this - timedelta(days=1)).replace(day=1)
    return {"Start": first_last.isoformat(), "End": first_this.isoformat()}


def months_back(today: Optional[date], count: int) -> Dict[str, str]:
    today = today or datetime.now(timezone.utc).date()
    end = today.replace(day=1)
    year, month = end.year, end.month - count
    while month <= 0:
        month += 12
        year -= 1
    return {"Start": date(year, month, 1).isoformat(), "End": end.isoformat()}


class AWSCollector:
    def __init__(self, region: str = "us-east-1", clients: Optional[Dict[str, Any]] = None, today: Optional[date] = None) -> None:
        self.region = region
        self.today = today
        if clients is None:
            try:
                import boto3
            except ImportError as exc:
                raise RuntimeError("boto3 is required for live AWS mode. Install it with pip install boto3.") from exc
            clients = {
                "ec2": boto3.client("ec2", region_name=region),
                "rds": boto3.client("rds", region_name=region),
                "cloudwatch": boto3.client("cloudwatch", region_name=region),
                # Cost Explorer is a global service served from us-east-1.
                "ce": boto3.client("ce", region_name="us-east-1"),
                "sts": boto3.client("sts"),
            }
        self.ec2 = clients["ec2"]
        self.rds = clients["rds"]
        self.cloudwatch = clients["cloudwatch"]
        self.ce = clients["ce"]
        self.sts = clients["sts"]

    @staticmethod
    def _tags(raw: Optional[List[Dict[str, str]]]) -> Dict[str, str]:
        return {item["Key"]: item["Value"] for item in (raw or []) if "Key" in item and "Value" in item}

    @staticmethod
    def _pages(client: Any, operation: str, result_key: str, **kwargs: Any) -> Iterable[Dict[str, Any]]:
        """Iterate every item across pages; Describe* calls truncate large accounts otherwise."""
        if hasattr(client, "get_paginator") and client.can_paginate(operation):
            for page in client.get_paginator(operation).paginate(**kwargs):
                yield from page.get(result_key, [])
        else:
            yield from getattr(client, operation)(**kwargs).get(result_key, [])

    def _average(self, namespace: str, dimension: str, value: str) -> Optional[float]:
        end = datetime.now(timezone.utc)
        response = self.cloudwatch.get_metric_statistics(Namespace=namespace, MetricName="CPUUtilization", Dimensions=[{"Name": dimension, "Value": value}], StartTime=end - timedelta(days=LOOKBACK_DAYS), EndTime=end, Period=86400, Statistics=["Average"])
        points = response.get("Datapoints", [])
        return round(sum(point["Average"] for point in points) / len(points), 2) if points else None

    def _cost_groups(self, period: Dict[str, str], group_by: List[Dict[str, str]]) -> Dict[str, float]:
        totals: Dict[str, float] = {}
        token = None
        while True:
            kwargs: Dict[str, Any] = {"TimePeriod": period, "Granularity": "MONTHLY", "Metrics": ["UnblendedCost"], "GroupBy": group_by}
            if token:
                kwargs["NextPageToken"] = token
            response = self.ce.get_cost_and_usage(**kwargs)
            for result in response.get("ResultsByTime", []):
                for group in result.get("Groups", []):
                    key = group["Keys"][0]
                    if "$" in key:  # Tag groups come back as "Team$Engineering"; "Team$" is untagged.
                        key = key.split("$", 1)[1] or "Untagged"
                    totals[key] = totals.get(key, 0.0) + float(group["Metrics"]["UnblendedCost"]["Amount"])
            token = response.get("NextPageToken")
            if not token:
                return {k: round(v, 2) for k, v in totals.items()}

    def collect(self) -> Dict[str, Any]:
        month = last_full_month(self.today)
        data: Dict[str, Any] = {"account_id": "Unknown", "region": self.region, "billing_period": month["Start"][:7], "collected_at": datetime.now(timezone.utc).isoformat(), "ec2_instances": [], "ebs_volumes": [], "snapshots": [], "elastic_ips": [], "rds_instances": [], "costs_by_service": {}, "costs_by_region": {}, "costs_by_team": {}, "costs_by_environment": {}, "total_monthly_cost": 0.0, "history": [], "price_basis": "On-demand list price estimates; Cost Explorer for actual spend"}
        errors: List[str] = []

        def attempt(label: str, fn) -> None:
            try:
                fn()
            except Exception as exc:  # AWS SDK exceptions vary by botocore version.
                errors.append(f"{label}: {type(exc).__name__}: {exc}")

        def identity() -> None:
            data["account_id"] = self.sts.get_caller_identity()["Account"]

        volumes_by_instance: Dict[str, float] = {}
        storage_gb_by_instance: Dict[str, int] = {}

        def volumes() -> None:
            for volume in self._pages(self.ec2, "describe_volumes", "Volumes"):
                vtype, size = volume.get("VolumeType", "gp3"), volume.get("Size", 0)
                cost = ebs_monthly(vtype, size, self.region) or 0.0
                attachments = volume.get("Attachments") or []
                for att in attachments:
                    iid = att.get("InstanceId")
                    if iid:
                        volumes_by_instance[iid] = volumes_by_instance.get(iid, 0.0) + cost
                        storage_gb_by_instance[iid] = storage_gb_by_instance.get(iid, 0) + size
                data["ebs_volumes"].append({"id": volume["VolumeId"], "size_gb": size, "type": vtype, "state": volume.get("State", "unknown"), "attached": bool(attachments), "region": self.region, "monthly_cost": cost, "tags": self._tags(volume.get("Tags"))})

        def instances() -> None:
            for reservation in self._pages(self.ec2, "describe_instances", "Reservations"):
                for instance in reservation.get("Instances", []):
                    iid, itype = instance["InstanceId"], instance.get("InstanceType", "unknown")
                    state = instance.get("State", {}).get("Name", "unknown")
                    cpu = None
                    if state == "running":
                        try:
                            cpu = self._average("AWS/EC2", "InstanceId", iid)
                        except Exception as exc:
                            errors.append(f"CloudWatch {iid}: {type(exc).__name__}: {exc}")
                    on_demand = ec2_monthly(itype, self.region)
                    storage = volumes_by_instance.get(iid, 0.0)
                    compute = (on_demand or 0.0) if state == "running" else 0.0
                    data["ec2_instances"].append({"id": iid, "type": itype, "state": state, "region": self.region, "cpu_avg": cpu, "on_demand_monthly": on_demand, "attached_storage_gb": storage_gb_by_instance.get(iid, 0), "attached_storage_type": "EBS", "attached_storage_monthly": round(storage, 2), "monthly_cost": round(compute + storage, 2), "price_known": on_demand is not None, "tags": self._tags(instance.get("Tags"))})

        def snapshots() -> None:
            now = datetime.now(timezone.utc)
            for snapshot in self._pages(self.ec2, "describe_snapshots", "Snapshots", OwnerIds=["self"]):
                started = snapshot.get("StartTime")
                age = (now - started).days if started else 0
                size = snapshot.get("VolumeSize", 0)
                # The API exposes volume size, which is an upper bound of billed snapshot storage.
                data["snapshots"].append({"id": snapshot["SnapshotId"], "size_gb": size, "billed_gb": size, "age_days": age, "region": self.region, "monthly_cost": snapshot_monthly(size, self.region), "cost_is_upper_bound": True, "tags": self._tags(snapshot.get("Tags"))})

        def addresses() -> None:
            for address in self.ec2.describe_addresses().get("Addresses", []):
                data["elastic_ips"].append({"id": address.get("AllocationId", address.get("PublicIp", "unknown")), "ip": address.get("PublicIp", "unknown"), "attached": bool(address.get("AssociationId")), "region": self.region, "monthly_cost": public_ipv4_monthly(), "tags": self._tags(address.get("Tags"))})

        def databases() -> None:
            for db in self._pages(self.rds, "describe_db_instances", "DBInstances"):
                dbid = db["DBInstanceIdentifier"]
                cpu = None
                try:
                    cpu = self._average("AWS/RDS", "DBInstanceIdentifier", dbid)
                except Exception as exc:
                    errors.append(f"CloudWatch {dbid}: {type(exc).__name__}: {exc}")
                cls = db.get("DBInstanceClass", "unknown")
                multi_az = bool(db.get("MultiAZ"))
                cost = rds_monthly(cls, self.region, multi_az, db.get("AllocatedStorage", 0), db.get("StorageType", "gp2"))
                data["rds_instances"].append({"id": dbid, "type": cls, "engine": db.get("Engine", "unknown"), "cpu_avg": cpu, "state": db.get("DBInstanceStatus", "unknown"), "region": self.region, "multi_az": multi_az, "storage_gb": db.get("AllocatedStorage", 0), "monthly_cost": cost or 0.0, "price_known": cost is not None, "tags": self._tags(db.get("TagList"))})

        def costs() -> None:
            data["costs_by_service"] = self._cost_groups(month, [{"Type": "DIMENSION", "Key": "SERVICE"}])
            data["total_monthly_cost"] = round(sum(data["costs_by_service"].values()), 2)
            data["costs_by_region"] = self._cost_groups(month, [{"Type": "DIMENSION", "Key": "REGION"}])

        def tag_views() -> None:
            # Needs Team and Environment activated as cost allocation tags in the billing console.
            data["costs_by_team"] = self._cost_groups(month, [{"Type": "TAG", "Key": "Team"}])
            data["costs_by_environment"] = self._cost_groups(month, [{"Type": "TAG", "Key": "Environment"}])

        def history() -> None:
            response = self.ce.get_cost_and_usage(TimePeriod=months_back(self.today, 12), Granularity="MONTHLY", Metrics=["UnblendedCost"])
            data["history"] = [{"period": r["TimePeriod"]["Start"][:7], "cost": round(float(r["Total"]["UnblendedCost"]["Amount"]), 2), "platform": "AWS"} for r in response.get("ResultsByTime", [])]

        attempt("STS", identity)
        attempt("EBS", volumes)
        attempt("EC2", instances)
        attempt("Snapshots", snapshots)
        attempt("Elastic IP", addresses)
        attempt("RDS", databases)
        attempt("Cost Explorer", costs)
        attempt("Cost Explorer tags", tag_views)
        attempt("Cost Explorer history", history)
        if errors:
            return {"status": "partial", "error": "AWSCollectionPartial", "message": "; ".join(errors), "data": data}
        return {"status": "ok", "data": data}
