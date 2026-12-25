from config import settings as settings_module
from config.settings import Settings


def _settings_without_dotenv(monkeypatch):
    monkeypatch.setattr(settings_module, "load_dotenv", lambda *_args, **_kwargs: None)


def test_redirect_uri_prefers_explicit_configuration(monkeypatch):
    _settings_without_dotenv(monkeypatch)
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://configured.example.com")
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://automatic.example.com")

    assert Settings.from_env().google_redirect_uri == "https://configured.example.com"


def test_redirect_uri_uses_render_url_when_not_explicitly_configured(monkeypatch):
    _settings_without_dotenv(monkeypatch)
    monkeypatch.delenv("GOOGLE_REDIRECT_URI", raising=False)
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://mailpilot-fr96.onrender.com")

    assert Settings.from_env().google_redirect_uri == "https://mailpilot-fr96.onrender.com"


def test_redirect_uri_keeps_localhost_fallback(monkeypatch):
    _settings_without_dotenv(monkeypatch)
    monkeypatch.delenv("GOOGLE_REDIRECT_URI", raising=False)
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)

    assert Settings.from_env().google_redirect_uri == "http://localhost:8501"