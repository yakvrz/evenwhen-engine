"""How the packages a command loads are loaded."""
from __future__ import annotations

import os

from evenwhen.package.loader import IN_PROCESS, PackageLoading

#: The environment variable that says where each package a command loads runs its code:
#: ``in_process`` or ``child_process`` (:func:`~evenwhen.package.loader.load`).
PROCESS_VARIABLE = "EVENWHEN_PACKAGE_PROCESS"


def package_loading() -> PackageLoading:
    """How the packages a command loads are loaded: their code where :data:`PROCESS_VARIABLE`
    says, and in this process where it is not set; a child started by the default launcher,
    and the default connection policy."""
    return PackageLoading(os.environ.get(PROCESS_VARIABLE) or IN_PROCESS)
