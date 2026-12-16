"""A result must identify the coefficients it actually loaded, even during edits."""
import hashlib

import cantera as ct
import pytest

from backend.naphtha_model import MECHANISM, NaphthaCrackingModel
import backend.first_order_verification as first_order


@pytest.mark.parametrize("consumer", ["pfr", "analytical_reference"])
def test_result_fingerprint_identifies_loaded_bytes_not_a_later_file_revision(tmp_path, monkeypatch, consumer):
    original_bytes = MECHANISM.read_bytes()
    path = tmp_path / "mechanism.yaml"
    path.write_bytes(original_bytes)
    real_solution = ct.Solution

    def load_then_replace(*args, **kwargs):
        gas = real_solution(*args, **kwargs)
        # Simulates an editor saving the next revision as loading finishes.
        path.write_text("a changed file, not the coefficients already loaded")
        return gas

    monkeypatch.setattr(ct, "Solution", load_then_replace)
    if consumer == "pfr":
        model = NaphthaCrackingModel(path)
        digest = model.file_sha256
        assert model.gas.n_reactions == 2163
    else:
        monkeypatch.setattr(first_order, "MECHANISM", path)
        digest = first_order.first_order_catalog()["mechanism_sha256"]
    assert digest == hashlib.sha256(original_bytes).hexdigest()
    assert digest != hashlib.sha256(path.read_bytes()).hexdigest()
