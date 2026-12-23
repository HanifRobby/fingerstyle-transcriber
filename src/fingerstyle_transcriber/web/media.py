import json
import subprocess

ENTRIES = (
    "format=format_name,duration:format_tags"
    ":stream=codec_type:stream_disposition=attached_pic:stream_tags"
)


def read_media(path):
    command = ["ffprobe", "-v", "error", "-of", "json", "-show_entries", ENTRIES, str(path)]
    try:
        result = subprocess.run(
            command, capture_output=True, timeout=60, stdin=subprocess.DEVNULL, check=True
        )
        found = json.loads(result.stdout)
    except (subprocess.SubprocessError, ValueError):
        return None

    streams = found.get("streams", [])
    sound = next((s for s in streams if s.get("codec_type") == "audio"), None)
    has_picture = any(
        s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
        for s in streams
    )
    if sound is None and not has_picture:
        return None

    about = found.get("format", {})
    tags = about.get("tags", {})
    if sound and about.get("format_name") == "ogg":
        tags = {**sound.get("tags", {}), **tags}
    tags = {name.lower(): value for name, value in tags.items()}
    return {
        "has_sound": sound is not None,
        "kind": "Video" if has_picture else "Audio",
        "seconds": float(about["duration"]) if "duration" in about else None,
        "title": tags.get("title", ""),
        "artist": tags.get("artist", ""),
    }
