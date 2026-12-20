from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_dashboard_contains_render_targets_and_null_safe_mappings():
    dashboard_path = ROOT / "frontend" / "dashboard.html"
    html = dashboard_path.read_text(encoding="utf-8")

    # Integration baseline: required render containers exist
    assert 'id="searchesList"' in html
    assert 'id="preferencesList"' in html
    assert 'id="favoritesList"' in html

    # Contract: dashboard normalizes backend schema fields
    assert "function normalizeSearchRecord" in html
    assert "search_radius" in html
    assert "latitude" in html
    assert "longitude" in html

    # Contract: favorites rendering is null-safe and uses safe data attributes
    assert "function formatCoord" in html
    assert "formatCoord(f.latitude)" in html
    assert "formatCoord(f.longitude)" in html
    assert "data-fav-id=" in html
    assert "onclick=\"promptRemoveFavorite" not in html

    # Contract: match_score is not unconditionally multiplied by 100
    assert "matchVal <= 1 ? matchVal * 100 : matchVal" in html
