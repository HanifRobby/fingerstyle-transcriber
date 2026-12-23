import multiprocessing
import os
import signal
import subprocess
import traceback
from threading import Thread

from fingerstyle_transcriber.tools import SetupError

CONTEXT = multiprocessing.get_context("spawn")


class Child:
    def __init__(self, work, *arguments):
        self.messages, sender = CONTEXT.Pipe(duplex=False)
        self.process = CONTEXT.Process(target=run, args=(work, sender, arguments), daemon=False)
        self.process.start()
        sender.close()

    def new_messages(self):
        found = []
        try:
            while self.messages.poll():
                found.append(self.messages.recv())
        except (EOFError, OSError):
            found.append(("ended", "The program that did the work stopped without a reason."))
        return found

    def stop(self):
        if self.process.is_alive():
            command = ["taskkill", "/T", "/F", "/PID", str(self.process.pid)]
            subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL)
            self.process.kill()
        self.process.join()
        self.messages.close()


def run(work, sender, arguments):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    Thread(target=end_with_the_server, daemon=True).start()

    def tell(*message):
        sender.send(message)

    try:
        work(tell, *arguments)
        tell("done")
    except (SetupError, ValueError) as error:
        tell("failed", str(error))
    except Exception as error:
        traceback.print_exc()
        tell("failed", f"{type(error).__name__}: {error}")


def end_with_the_server():
    multiprocessing.parent_process().join()
    for helper in multiprocessing.active_children():
        helper.kill()
    os._exit(1)
