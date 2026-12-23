import pytest
from huggingface_hub import constants

from fingerstyle_transcriber import model_files
from fingerstyle_transcriber.model_files import BASE_MODEL, BASE_MODEL_REVISION


@pytest.fixture
def cache(monkeypatch, tmp_path):
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(tmp_path))
    return tmp_path


def test_the_download_counts_both_models(cache):
    missing = model_files.missing_files()

    assert {repository for repository, _, _ in missing} == {"m-a-p/SheetSage2", BASE_MODEL}
    assert model_files.downloaded_bytes(missing) == 0
    assert round(model_files.total_bytes() / 1e9, 1) == 2.8


def test_a_finished_file_and_a_half_file_count(cache):
    folder = cache / "models--m-a-p--MERT-v2-FullSong"
    snapshot, blobs = folder / "snapshots" / BASE_MODEL_REVISION, folder / "blobs"
    snapshot.mkdir(parents=True)
    blobs.mkdir()
    (snapshot / "config.json").write_text("{}")
    (blobs / f"{model_files.WEIGHT_HASHES[BASE_MODEL]}.incomplete").write_bytes(bytes(1000))

    missing = model_files.missing_files()

    assert (BASE_MODEL, BASE_MODEL_REVISION, "config.json") not in missing
    assert model_files.downloaded_bytes(missing) == 882 + 1000
