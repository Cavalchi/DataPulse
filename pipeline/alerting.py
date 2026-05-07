"""
DataPulse — Alerting System
Generates real alerts based on pipeline events and data quality conditions.
"""

from datetime import datetime
from database import get_session, Alert


class AlertEngine:
    """Generate and manage real system alerts."""

    THRESHOLDS = {
        "quality_warning": 85.0,   # overall quality score below this
        "quality_error": 70.0,     # critical quality threshold
        "completeness_warning": 90.0,
        "accuracy_warning": 90.0,
        "freshness_max_minutes": 120,
        "volume_deviation_pct": 50,  # alert if row count deviates > 50% from previous
    }

    @classmethod
    def check_quality(cls, table_name, scores, run_id=None):
        """Generate alerts based on quality scores."""
        session = get_session()
        alerts = []
        try:
            overall = scores.get("overall", 100)
            if overall < cls.THRESHOLDS["quality_error"]:
                a = Alert(
                    severity="error",
                    category="quality",
                    message=f"Critical quality score for {table_name}: {overall}/100",
                    table_name=table_name,
                    run_id=run_id,
                    details=scores,
                )
                session.add(a)
                alerts.append(a)
            elif overall < cls.THRESHOLDS["quality_warning"]:
                a = Alert(
                    severity="warning",
                    category="quality",
                    message=f"Low quality score for {table_name}: {overall}/100",
                    table_name=table_name,
                    run_id=run_id,
                    details=scores,
                )
                session.add(a)
                alerts.append(a)

            # Check individual dimensions
            for dim in ["completeness", "accuracy"]:
                val = scores.get(dim, 100)
                threshold = cls.THRESHOLDS.get(f"{dim}_warning", 90)
                if val < threshold:
                    a = Alert(
                        severity="warning",
                        category="quality",
                        message=f"Low {dim} for {table_name}: {val}%",
                        table_name=table_name,
                        run_id=run_id,
                        details={dim: val},
                    )
                    session.add(a)
                    alerts.append(a)

            session.commit()
            return alerts
        finally:
            session.close()

    @classmethod
    def check_pipeline_failure(cls, pipeline_name, error_message, run_id=None):
        """Generate alert for pipeline failure."""
        session = get_session()
        try:
            a = Alert(
                severity="error",
                category="pipeline_failure",
                message=f"Pipeline failed: {pipeline_name} — {error_message}",
                table_name=pipeline_name,
                run_id=run_id,
                details={"error": error_message},
            )
            session.add(a)
            session.commit()
            return a
        finally:
            session.close()

    @classmethod
    def check_volume_anomaly(cls, table_name, current_count, previous_count, run_id=None):
        """Generate alert if row count deviates significantly."""
        if previous_count == 0:
            return None

        deviation = abs(current_count - previous_count) / previous_count * 100
        if deviation > cls.THRESHOLDS["volume_deviation_pct"]:
            session = get_session()
            try:
                direction = "increase" if current_count > previous_count else "decrease"
                a = Alert(
                    severity="warning",
                    category="volume",
                    message=f"Volume anomaly in {table_name}: {deviation:.0f}% {direction} ({previous_count:,} → {current_count:,})",
                    table_name=table_name,
                    run_id=run_id,
                    details={
                        "previous": previous_count,
                        "current": current_count,
                        "deviation_pct": round(deviation, 2),
                    },
                )
                session.add(a)
                session.commit()
                return a
            finally:
                session.close()
        return None

    @staticmethod
    def info(message, table_name=None, category="info", run_id=None):
        """Log an informational alert."""
        session = get_session()
        try:
            a = Alert(
                severity="info",
                category=category,
                message=message,
                table_name=table_name,
                run_id=run_id,
            )
            session.add(a)
            session.commit()
            return a
        finally:
            session.close()

    @staticmethod
    def get_active(limit=20):
        """Get recent unresolved alerts."""
        session = get_session()
        try:
            alerts = session.query(Alert) \
                .filter_by(resolved=False) \
                .order_by(Alert.created_at.desc()) \
                .limit(limit) \
                .all()
            return [{
                "id": a.id,
                "severity": a.severity,
                "category": a.category,
                "message": a.message,
                "table_name": a.table_name,
                "time": a.created_at.isoformat() if a.created_at else None,
                "details": a.details,
            } for a in alerts]
        finally:
            session.close()

    @staticmethod
    def resolve(alert_id):
        """Mark an alert as resolved."""
        session = get_session()
        try:
            alert = session.query(Alert).get(alert_id)
            if alert:
                alert.resolved = True
                alert.resolved_at = datetime.utcnow()
                session.commit()
                return True
            return False
        finally:
            session.close()

    @staticmethod
    def get_summary():
        """Count alerts by severity."""
        session = get_session()
        try:
            from sqlalchemy import func
            result = session.query(Alert.severity, func.count(Alert.id)) \
                .filter_by(resolved=False) \
                .group_by(Alert.severity) \
                .all()
            return {sev: count for sev, count in result}
        finally:
            session.close()
