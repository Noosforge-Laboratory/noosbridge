import pytest


@pytest.fixture(autouse=True)
def no_real_list(tmp_path_factory, monkeypatch):
    """The commands remember companies for the control panel. Tests must not add to the list of whoever runs them."""
    from noosbridge.company import panel
    folder = tmp_path_factory.mktemp("state")
    monkeypatch.setattr(panel, "_store", lambda: folder / "noosbridge/companies.json")
