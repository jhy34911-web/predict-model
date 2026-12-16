"""Never let HTTP/unit checks append fixture values to a real user's library."""
import pytest


@pytest.fixture(autouse=True)
def isolated_application_library(tmp_path, monkeypatch):
    monkeypatch.setenv("NAPHTHA_DATA_DIR", str(tmp_path / "application-library"))
    yield
    import backend.main as main
    with main._service_lock:
        for service in list(main._learning_services.values()):
            service.shutdown(wait=True)
        main._learning_services.clear()
