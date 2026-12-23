import gc
import json
import time

import torch
from transformers import AutoModel

from fingerstyle_transcriber.model_files import MODEL, MODEL_REVISION
from fingerstyle_transcriber.tools import SetupError

NEEDED_VRAM_MIB = 3700
OUT_OF_MEMORY = "the GPU ran out of memory; close other programs that use it and try again"


class GpuBusyError(SetupError):
    pass


def require_gpu():
    if not torch.cuda.is_available():
        raise SetupError("no NVIDIA GPU with CUDA was found; the transcription needs one")

    free = torch.cuda.mem_get_info()[0] // 2**20
    if free < NEEDED_VRAM_MIB:
        raise GpuBusyError(
            f"only {free} MiB of GPU memory is free and about {NEEDED_VRAM_MIB} MiB is needed; "
            "close other programs that use the GPU and try again"
        )


def load_model():
    require_gpu()
    try:
        model = AutoModel.from_pretrained(
            MODEL,
            revision=MODEL_REVISION,
            trust_remote_code=True,
            token=False,
        )
        return model.to("cuda")
    except torch.cuda.OutOfMemoryError as error:
        raise SetupError(OUT_OF_MEMORY) from error
    except (OSError, MemoryError) as error:
        raise SetupError(
            f"the model could not be loaded ({str(error).splitlines()[0]}); check the internet "
            "connection for the first download, and close other programs if memory is short"
        ) from error


def release_gpu():
    gc.collect()
    torch.cuda.empty_cache()


def transcribe(model, audio, output):
    start = time.perf_counter()
    try:
        result = model.transcribe(str(audio), output_dir=output)
    except torch.cuda.OutOfMemoryError as error:
        raise SetupError(OUT_OF_MEMORY) from error
    seconds = time.perf_counter() - start

    stats = {
        "precision": result["dtype"],
        "transcribe_seconds": round(seconds, 1),
        "peak_vram_allocated_mib": round(result["peak_gpu_mib"]),
        "peak_vram_reserved_mib": round(torch.cuda.max_memory_reserved() / 2**20),
        "warnings": result["warnings"],
        "abc_error": result["abc_error"],
    }
    (output / "run.json").write_text(json.dumps(stats, indent=2))

    return stats
