"""An attribute whose value is different in each thread."""
from __future__ import annotations

import threading

_STORAGE_ATTRIBUTE = "_values_per_thread"


class PerThread:
    """Declared in a class (`_workspace = PerThread()`), it makes `obj._workspace` hold one
    value per thread (None until the thread sets it).

    Clients use it for what only lasts one call (e.g. the temporary folder of that call):
    the same client can be called from several threads at the same time
    (`parallel_for_each`), and each call must only see its own value."""

    def __set_name__(self, owner_class, attribute_name):
        self.attribute_name = attribute_name

    def __get__(self, instance, owner_class=None):
        if instance is None:
            return self
        values_of_this_thread = instance.__dict__.get(_STORAGE_ATTRIBUTE)
        return getattr(values_of_this_thread, self.attribute_name, None)

    def __set__(self, instance, value):
        values_of_this_thread = instance.__dict__.setdefault(
            _STORAGE_ATTRIBUTE, threading.local())
        setattr(values_of_this_thread, self.attribute_name, value)
