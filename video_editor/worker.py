"""One bounded worker per local app; tasks never run on the ASGI event loop."""
import logging
from concurrent.futures import Future
from queue import Queue, Empty, Full
from threading import Thread, Lock


class BusyError(ValueError):
    pass


class Worker:
    def __init__(self, capacity=8):
        self.queue = Queue(maxsize=capacity)
        self.thread = None
        self._start_lock = Lock()
        self._closing = False

    def start(self):
        with self._start_lock:
            if self.thread is None:
                self.thread = Thread(target=self._run, name='video-editor-worker', daemon=True)
                self.thread.start()

    def submit(self, function, *args):
        if self._closing:
            raise BusyError('Worker encerrando; inicie outra sessão.')
        future = Future()
        try:
            self.queue.put_nowait((future, function, args))
        except Full:
            raise BusyError("Fila local cheia. Aguarde uma tarefa terminar.") from None
        self.start()
        return future

    def _run(self):
        while True:
            item = self.queue.get()
            try:
                if item is None:
                    return
                future, function, args = item
                if future.set_running_or_notify_cancel():
                    try:
                        future.set_result(function(*args))
                    except BaseException as error:
                        future.set_exception(error)
                        logging.getLogger(__name__).exception('Tarefa local falhou')
            finally:
                self.queue.task_done()

    def close(self):
        # Finish accepted tasks before shutdown; no partial operation is silently abandoned.
        if self.thread is not None:
            self._closing = True
            self.queue.put(None)
            self.thread.join()
            self.thread = None
