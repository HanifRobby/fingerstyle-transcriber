import json
import time

import torch
from transformers import AutoModel

from fingerstyle_transcriber.tools import SetupError

MODEL = "m-a-p/SheetSage2"
MODEL_REVISION = "fc5537d158e6045d5f45b3410c831fce638ca4c1"
NEEDED_VRAM_MIB = 3700


def require_gpu():
    if not torch.cuda.is_available():
        raise SetupError("no NVIDIA GPU with CUDA was found; the transcription needs one")

    free = torch.cuda.mem_get_info()[0] // 2**20
    if free < NEEDED_VRAM_MIB:
        raise SetupError(
            f"only {free} MiB of GPU memory is free and about {NEEDED_VRAM_MIB} MiB is needed; "
            "close other programs that use the GPU and try again"
        )


def load_model():
    try:
        return AutoModel.from_pretrained(
            MODEL,
            revision=MODEL_REVISION,
            trust_remote_code=True,
            token=False,
        )
    except (OSError, MemoryError) as error:
        raise SetupError(
            f"the model could not be loaded ({str(error).splitlines()[0]}); check the internet "
            "connection for the first download, and close other programs if memory is short"
        ) from error


def transcribe(audio, output):
    require_gpu()
    model = load_model()

    start = time.perf_counter()
    try:
        model.to("cuda")
        result = model.transcribe(str(audio), output_dir=output)
    except torch.cuda.OutOfMemoryError as error:
        raise SetupError(
            "the GPU ran out of memory; close other programs that use it and try again"
        ) from error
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
