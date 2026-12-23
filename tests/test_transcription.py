import pytest

from fingerstyle_transcriber import transcription
from fingerstyle_transcriber.tools import SetupError


def test_a_missing_gpu_is_explained(monkeypatch):
    monkeypatch.setattr(transcription.torch.cuda, "is_available", lambda: False)

    with pytest.raises(SetupError, match="NVIDIA GPU"):
        transcription.require_gpu()


def test_short_gpu_memory_is_explained(monkeypatch):
    monkeypatch.setattr(transcription.torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(transcription.torch.cuda, "mem_get_info", lambda: (2**30, 2**33))

    with pytest.raises(transcription.GpuBusyError, match="only 1024 MiB"):
        transcription.require_gpu()


def test_a_model_that_cannot_be_loaded_is_explained(monkeypatch):
    def fail(*_, **__):
        raise OSError("The paging file is too small")

    monkeypatch.setattr(transcription, "require_gpu", lambda: None)
    monkeypatch.setattr(transcription.AutoModel, "from_pretrained", fail)

    with pytest.raises(SetupError, match="paging file is too small"):
        transcription.load_model()
