from fastapi.testclient import TestClient

from main import app


client = TestClient(app)


def test_ui_home_page_is_served():
    response = client.get("/ui/")
    assert response.status_code == 200

    html = response.text
    assert '<html lang="ar" dir="rtl">' in html
    assert "مساعد الموارد البشرية" in html
    assert 'href="ask.html"' in html
    assert 'href="search.html"' in html
    assert 'href="index-info.html"' in html
    assert 'href="upload.html"' in html
    assert 'href="process.html"' in html
    assert 'href="process-push.html"' in html
    assert 'href="push.html"' in html
    assert 'href="css/style.css"' in html
    assert 'renderChrome("home")' in html