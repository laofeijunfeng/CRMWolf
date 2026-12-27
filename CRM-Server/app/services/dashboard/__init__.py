"""Unified Data Dashboards backend services (CRM-313)."""

from app.services.dashboard.query_engine import dashboard_query_engine
from app.services.dashboard.service import dashboard_service

__all__ = ["dashboard_query_engine", "dashboard_service"]
