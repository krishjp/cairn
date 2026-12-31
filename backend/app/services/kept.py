"""Answers that many people ask for, kept in memory for a while."""

import time
from collections import OrderedDict
from threading import Lock
from typing import Generic, Hashable, Optional, TypeVar

Answer = TypeVar("Answer")


class Kept(Generic[Answer]):
    """The latest used `most` answers, each for `seconds`."""

    def __init__(self, seconds: float, most: int):
        self.seconds = seconds
        self.most = most
        self._answers: OrderedDict[Hashable, tuple[float, Answer]] = OrderedDict()
        self._lock = Lock()

    def get(self, key: Hashable) -> Optional[Answer]:
        with self._lock:
            made = self._answers.get(key)
            if not made or time.monotonic() - made[0] >= self.seconds:
                return None
            self._answers.move_to_end(key)
            return made[1]

    def keep(self, key: Hashable, answer: Answer) -> None:
        with self._lock:
            self._answers[key] = (time.monotonic(), answer)
            self._answers.move_to_end(key)
            while len(self._answers) > self.most:
                self._answers.popitem(last=False)

    def forget(self) -> None:
        with self._lock:
            self._answers.clear()
