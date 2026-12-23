from threading import Lock

from fingerstyle_transcriber import model_files
from fingerstyle_transcriber.web.child import Child


class Download:
    def __init__(self):
        self.lock = Lock()
        self.child = None
        self.problem = None

    def start(self):
        with self.lock:
            missing = model_files.missing_files()
            if self.child is None and missing:
                self.problem = None
                self.child = Child(fetch_model, missing)

    def pause(self):
        with self.lock:
            self.end()

    def end(self):
        if self.child:
            self.child.stop()
            self.child = None

    def state(self):
        with self.lock:
            for kind, *details in self.child.new_messages() if self.child else ():
                if kind in ("failed", "ended"):
                    self.problem = details[0]
                self.end()
                break
            missing = model_files.missing_files()
            return {
                "ready": not missing,
                "bytes": model_files.downloaded_bytes(missing),
                "total": model_files.total_bytes(),
                "running": self.child is not None,
                "problem": self.problem,
            }


def fetch_model(tell, missing):
    from huggingface_hub import constants, hf_hub_download
    from huggingface_hub.utils import disable_progress_bars

    from fingerstyle_transcriber.tools import SetupError

    constants.HF_HUB_DISABLE_XET = True
    disable_progress_bars()
    try:
        for repository, revision, name in missing:
            hf_hub_download(repository, name, revision=revision, token=False)
    except OSError as error:
        raise SetupError(
            "The download stopped. Check the internet connection and the free disk space, "
            "then continue."
        ) from error
