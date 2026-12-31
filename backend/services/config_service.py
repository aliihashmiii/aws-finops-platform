"""Configuration service for demo/live analysis and UI settings."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from threading import Lock
from typing import Any, Dict

import os
import re

import yaml


ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config.yaml"

DEFAULTS: Dict[str, Any] = {
    "application": {"mode": "demo", "region": "us-east-1"},
    "analysis": {"idle_cpu_threshold": 5.0, "idle_days": 7, "old_snapshot_days": 90, "schedule_hours_per_week": 60},
    "governance": {"required_tags": ["Environment", "Team", "CostCenter"]},
    "forecast": {"horizon_months": 6, "growth_rate": 0.05, "savings_adoption": 0.6, "ramp_months": 3},
    "kubernetes": {
        "cpu_efficiency_threshold": 0.40,
        "memory_efficiency_threshold": 0.50,
        "node_utilization_threshold": 0.30,
        "safety_margin": 0.20,
        "consolidation_headroom": 0.25,
    },
    "ai_finops": {"monthly_budget": 5000.0, "alert_threshold": 80.0, "high_cost_request": 0.10, "target_cache_hit_rate": 0.35, "max_input_tokens_per_request": 8000, "anomaly_threshold": 25.0},
    "optimization": {"savings_plan_discount": 0.27, "target_baseline_coverage": 0.90},
    "budgets": {"total": 70000.0},
}


def _merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    merged = deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


class ConfigService:
    def __init__(self, path: Path = CONFIG_PATH) -> None:
        self.path = path
        self._lock = Lock()
        self._dirty: set[tuple[str, str]] = set()
        self._values = self._load()

    def _load(self) -> Dict[str, Any]:
        try:
            raw = yaml.safe_load(self.path.read_text()) or {}
        except (OSError, yaml.YAMLError) as exc:
            # The API remains usable with safe defaults, but surfaces the issue in health data.
            raw = {"_load_error": str(exc)}
        values = _merge(DEFAULTS, raw)
        # Deployment providers can set non-secret runtime posture without editing the image.
        # AWS credentials themselves are consumed by boto3's standard credential chain and
        # are never copied into the configuration file or returned to the frontend.
        mode = os.getenv("FINOPS_MODE")
        region = os.getenv("FINOPS_AWS_REGION") or os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
        if mode:
            values["application"]["mode"] = mode
        if region:
            values["application"]["region"] = region
        return values

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return deepcopy(self._values)

    def get(self, section: str, key: str, default: Any = None) -> Any:
        return self.snapshot().get(section, {}).get(key, default)

    def update(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            for section, values in patch.items():
                if isinstance(values, dict):
                    self._values.setdefault(section, {}).update(values)
                    self._dirty.update((section, key) for key in values)
            return deepcopy(self._values)

    def save(self) -> None:
        """Write only the changed scalar settings back to config.yaml.

        Editing lines in place keeps the file's comments and ordering, and keeps runtime
        overrides such as FINOPS_MODE out of the file.
        """
        with self._lock:
            lines = self.path.read_text().splitlines()
            for section, key in sorted(self._dirty):
                value = self._values.get(section, {}).get(key)
                if not self._replace_line(lines, section, key, value):
                    lines = self._append_key(lines, section, key, value)
            self.path.write_text("\n".join(lines) + "\n")
            self._dirty.clear()

    @staticmethod
    def _replace_line(lines: list[str], section: str, key: str, value: Any) -> bool:
        in_section = False
        for i, line in enumerate(lines):
            if re.match(r"^[A-Za-z_][\w-]*:", line):
                in_section = line.split(":", 1)[0] == section
                continue
            match = re.match(rf"^(\s+{re.escape(key)}:\s*)([^#]*?)(\s*#.*)?$", line)
            if in_section and match:
                lines[i] = f"{match.group(1)}{yaml.safe_dump(value, default_flow_style=True).strip().removesuffix('...').strip()}{match.group(3) or ''}"
                return True
        return False

    @staticmethod
    def _append_key(lines: list[str], section: str, key: str, value: Any) -> list[str]:
        rendered = yaml.safe_dump(value, default_flow_style=True).strip().removesuffix("...").strip()
        for i, line in enumerate(lines):
            if line.split(":", 1)[0] == section and re.match(r"^[A-Za-z_][\w-]*:", line):
                return [*lines[: i + 1], f"  {key}: {rendered}", *lines[i + 1 :]]
        return [*lines, f"{section}:", f"  {key}: {rendered}"]

    @property
    def load_error(self) -> str | None:
        return self._values.get("_load_error")
