from content_generator.analytics import instagram_growth


def test_single_sudden_follower_drop_is_ignored_until_confirmed(monkeypatch):
    snapshots = [
        {"date": "2026-12-10T06:39:56", "count": 95},
        {"date": "2026-12-10T07:04:53", "count": 20},
    ]
    monkeypatch.setattr(
        instagram_growth,
        "_load",
        lambda path: snapshots if path == instagram_growth.SNAP_PATH else [],
    )
    result = instagram_growth.analyze_growth()
    assert result["follower_snapshot_anomaly"] is True
    assert result["follower_delta_recent"] == 0

    # A second independent read at the new count confirms the new baseline.
    snapshots.append({"date": "2026-12-10T07:30:00", "count": 20})
    result = instagram_growth.analyze_growth()
    assert result["follower_snapshot_anomaly"] is False
    assert result["follower_delta_recent"] == -75


def test_normal_follower_change_is_not_suppressed(monkeypatch):
    snapshots = [
        {"date": "2026-12-09T07:00:00", "count": 95},
        {"date": "2026-12-10T07:00:00", "count": 92},
    ]
    monkeypatch.setattr(
        instagram_growth,
        "_load",
        lambda path: snapshots if path == instagram_growth.SNAP_PATH else [],
    )
    result = instagram_growth.analyze_growth()
    assert result["follower_snapshot_anomaly"] is False
    assert result["follower_delta_recent"] == -3
