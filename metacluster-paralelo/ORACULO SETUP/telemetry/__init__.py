"""Telemetry: coleta dados do oraculo + envia ao server."""
from .reporter import TelemetryReporter
from .collector import collect_snapshot

__all__ = ['TelemetryReporter', 'collect_snapshot']
