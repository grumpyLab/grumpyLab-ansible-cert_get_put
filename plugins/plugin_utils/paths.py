# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Where the timer's directory may be. The container sees all of it, and the role closes it to everyone but its owner."""

from __future__ import annotations

import pathlib


def _inside(path, folder):
    return path == folder or folder in path.parents


def timer_directory_problem(timer, state, stores, resolved):
    """Why this is no directory for the timer, or an empty text.

    `resolved` holds the same paths in the same order, timer, state and stores, with
    every link followed on the get host. So a link leads nowhere that its target may not.
    """
    if ".." in pathlib.PurePosixPath(timer).parts or not timer.startswith("/"):
        return "it is not an absolute path without .."
    if len(resolved) != 2 + len(stores):
        raise ValueError("the get host did not resolve every path")
    for found in ([timer, state, *stores], resolved):
        directory, top, *places = (pathlib.PurePosixPath(path) for path in found)
        if _inside(top, directory):
            return "it is the state directory, or above it"
        if any(_inside(place, directory) for place in places):
            return "it is a store, or above one"
        if any(_inside(directory, place) for place in places):
            return "it is in a store"
    return ""
