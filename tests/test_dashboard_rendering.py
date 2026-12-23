from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_saved_page_works_without_accounts():
    dashboard_path = ROOT / "frontend" / "dashboard.html"
    html = dashboard_path.read_text(encoding="utf-8")

    # Required render containers exist
    assert 'id="searchesList"' in html
    assert 'id="preferencesList"' in html
    assert 'id="favoritesList"' in html

    # No auth / login redirect remains
    assert "login.html" not in html
    assert "session-expired" not in html
    assert "locus_saved_zones" in html
    assert "locus_saved_presets" in html
    assert "locus_saved_searches" in html
