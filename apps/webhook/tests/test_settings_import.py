import importlib


def test_settings_can_be_imported_without_env(monkeypatch):
    monkeypatch.delenv("DATABASE_HOST", raising=False)

    import src.settings as settings_module

    importlib.reload(settings_module)

    assert callable(settings_module.get_settings)
