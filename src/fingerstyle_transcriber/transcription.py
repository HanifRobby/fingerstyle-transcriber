import json
import time

import torch
from transformers import AutoModel

MODEL = "m-a-p/SheetSage2"
MODEL_REVISION = "fc5537d158e6045d5f45b3410c831fce638ca4c1"


def transcribe(audio, output):
    model = AutoModel.from_pretrained(
        MODEL,
        revision=MODEL_REVISION,
        trust_remote_code=True,
        token=False,
    )
    model.to("cuda")

    start = time.perf_counter()
    result = model.transcribe(str(audio), output_dir=output)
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
