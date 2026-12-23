from pathlib import Path

from huggingface_hub import constants
from huggingface_hub.file_download import repo_folder_name

MODEL = "m-a-p/SheetSage2"
MODEL_REVISION = "fc5537d158e6045d5f45b3410c831fce638ca4c1"
BASE_MODEL = "m-a-p/MERT-v2-FullSong"
BASE_MODEL_REVISION = "ef3b0e441d17b9f6ecd3b031d8d6d2d8f25fc683"

FILE_SIZES = {
    (MODEL, MODEL_REVISION): {
        "config.json": 2060,
        "audio_sheetsage2.py": 4289,
        "chord_spelling_sheetsage2.py": 9330,
        "configuration_mert2.py": 3860,
        "configuration_sheetsage2.py": 4119,
        "durations_sheetsage2.py": 296,
        "exports_sheetsage2.py": 10405,
        "generation_sheetsage2.py": 24722,
        "io_sheetsage2.py": 1830,
        "labels_sheetsage2.py": 978,
        "midi_sheetsage2.py": 4230,
        "modeling_mert2.py": 17451,
        "modeling_sheetsage2.py": 25842,
        "notation_sheetsage2.py": 55775,
        "pipeline_sheetsage2.py": 15022,
        "processing_sheetsage2.py": 5646,
        "rendering_sheetsage2.py": 15862,
        "schema_sheetsage2.py": 3893,
        "tensors_sheetsage2.py": 4645,
        "tokenization_sheetsage2.py": 30043,
        "model.safetensors": 228738564,
    },
    (BASE_MODEL, BASE_MODEL_REVISION): {
        "config.json": 882,
        "configuration_mert2.py": 3860,
        "modeling_mert2.py": 17451,
        "model.safetensors": 2529812848,
    },
}
WEIGHT_HASHES = {
    MODEL: "b235f68091a5f5b644000f2b5acb57d1e70432aca2b34ab1b9cf27236e1f4274",
    BASE_MODEL: "e6dd2ab187d6dd62b6521cd7d8f932e237acf0c5757745a7232082e28391350d",
}


def missing_files():
    return [
        (repository, revision, name)
        for (repository, revision), sizes in FILE_SIZES.items()
        for name in sizes
        if not (cache_folder(repository) / "snapshots" / revision / name).is_file()
    ]


def cache_folder(repository):
    folder = repo_folder_name(repo_id=repository, repo_type="model")
    return Path(constants.HF_HUB_CACHE) / folder


def total_bytes():
    return sum(sum(sizes.values()) for sizes in FILE_SIZES.values())


def downloaded_bytes(missing):
    left = sum(FILE_SIZES[repository, revision][name] for repository, revision, name in missing)
    return (
        total_bytes()
        - left
        + sum(
            partial_bytes(repository)
            for repository, _, name in missing
            if name == "model.safetensors"
        )
    )


def partial_bytes(repository):
    try:
        blob = f"{WEIGHT_HASHES[repository]}.incomplete"
        return (cache_folder(repository) / "blobs" / blob).stat().st_size
    except FileNotFoundError:
        return 0
