"""Метаданные системной активности: только foreground ID и интервалы."""
from __future__ import annotations

import datetime as dt


def test_desktop_activity_monitor_aggregates_foreground_sessions_and_idle(tmp_path):
    from noah.os_activity import DesktopActivityMonitor
    from noah.selfdev_worker import UsagePatternStore

    store = UsagePatternStore(tmp_path / "activity.sqlite3", retention_days=30)
    local_tz = dt.datetime.now().astimezone().tzinfo
    wall_start = dt.datetime.combine(dt.date.today(), dt.time(9, 0), tzinfo=local_tz)

    def record_segment(app_id, active_seconds, new_session, when):
        store.record(
            "os_app",
            app_id,
            active_seconds,
            event_count=1 if new_session else 0,
            now=when,
        )

    monitor = DesktopActivityMonitor(
        record_segment,
        idle_after_seconds=60,
        poll_interval_s=5,
        flush_interval_s=10,
    )
    try:
        monitor.step("browser.exe", 0, monotonic_now=100, wall_now=wall_start)
        monitor.step(
            "browser.exe", 0, monotonic_now=105,
            wall_now=wall_start + dt.timedelta(seconds=5),
        )
        monitor.step(
            "browser.exe", 0, monotonic_now=110,
            wall_now=wall_start + dt.timedelta(seconds=10),
        )
        # Простой закрывает интервал; в базе остаются только app ID и агрегаты.
        monitor.step(
            "browser.exe", 300, monotonic_now=115,
            wall_now=wall_start + dt.timedelta(seconds=15),
        )
        monitor.step(
            "browser.exe", 0, monotonic_now=120,
            wall_now=wall_start + dt.timedelta(seconds=20),
        )
        monitor.step(
            "browser.exe", 0, monotonic_now=125,
            wall_now=wall_start + dt.timedelta(seconds=25),
        )
        monitor.step(
            "browser.exe", 0, monotonic_now=130,
            wall_now=wall_start + dt.timedelta(seconds=30),
        )
        monitor.stop()

        assert store.summary() == [{
            "source": "os_app",
            "subject_id": "browser.exe",
            "time_bucket": "morning",
            "uses": 2,
            "active_seconds": 25,
            "days": 1,
        }]
        columns = {row[1] for row in store._conn.execute("PRAGMA table_info(usage_daily)")}
        assert columns == {
            "day", "time_bucket", "source", "subject_id", "event_count", "active_seconds",
        }
    finally:
        monitor.stop()
        store.close()


def test_desktop_activity_monitor_skips_excluded_application_ids():
    from noah.os_activity import DesktopActivityMonitor

    recorded = []
    wall = dt.datetime.now().astimezone()
    monitor = DesktopActivityMonitor(
        lambda *args: recorded.append(args),
        excluded_apps=["Browser.EXE", "../not-a-process"],
    )
    monitor.step("browser.exe", 0, monotonic_now=10, wall_now=wall)
    monitor.step(
        "browser.exe", 0, monotonic_now=15,
        wall_now=wall + dt.timedelta(seconds=5),
    )
    monitor.stop()

    assert monitor.excluded_apps == frozenset({"browser.exe"})
    assert recorded == []
