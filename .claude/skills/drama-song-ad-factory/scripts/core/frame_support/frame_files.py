#!/usr/bin/env python3
"""frame_files: find a clip's start / end picture on disk (the ONE finder).

The Agnes still door saves a picture as ``<logical key>.png`` (or ``.jpg`` when
Agnes sent a JPEG) in the clip's folder
``generation/segments/segment-N/``. The key is ``keyframe-seg-N-ROLE``. Every
reader of those pictures (``factory._agnes_frame_path``,
``approved_frames.segment_path``, ``agnes_dispatch.frame_picture_path`` and so
the storyboard senders and ``frame-urls``) goes through :func:`find_picture`, so
they cannot disagree.

A picture made under a retry name is found too. On a busy night an agent that
was told "try again" sometimes ran the same picture under a made-up key such as
``keyframe-seg-1-end-r2`` or ``segment-1-end-r2``; the picture is real and
paid for, so it is used, never made again. Order: the plain name first (``.png``
then ``.jpg``), then the highest ``-rN`` (either stem, ``.png`` before
``.jpg``), then a plain ``segment-N-ROLE`` file. A file must be non-empty.

stdlib only; read-only.
"""
from __future__ import annotations

import os
import re

EXTS = (".png", ".jpg")
ROLES = ("start", "end")


def _usable(path):
    try:
        return os.path.isfile(path) and os.path.getsize(path) > 0
    except OSError:
        return False


def segment_dir(run_dir, n):
    return os.path.join(str(run_dir), "generation", "segments",
                        "segment-%d" % int(n))


def canonical_stem(n, role):
    return "keyframe-seg-%d-%s" % (int(n), role)


def candidates(seg_dir, n, role):
    """Every existing, non-empty picture for (n, role), best first."""
    n = int(n)
    stems = (canonical_stem(n, role), "segment-%d-%s" % (n, role))
    out = []
    for ext in EXTS:                                  # 1. the plain, canonical name
        path = os.path.join(seg_dir, stems[0] + ext)
        if _usable(path):
            out.append(path)
    try:
        names = os.listdir(seg_dir)
    except OSError:
        names = []
    retries = []
    pattern = re.compile(r"^(%s)-r(\d+)(\.png|\.jpg)$"
                         % "|".join(re.escape(s) for s in stems))
    for name in names:
        m = pattern.match(name)
        if m and _usable(os.path.join(seg_dir, name)):
            retries.append((int(m.group(2)), m.group(1) == stems[0],
                            m.group(3) == ".png", name))
    for _num, _canon, _png, name in sorted(retries, reverse=True):   # 2. highest rN
        out.append(os.path.join(seg_dir, name))
    for ext in EXTS:                                  # 3. segment-N-ROLE plain
        path = os.path.join(seg_dir, stems[1] + ext)
        if _usable(path):
            out.append(path)
    return out


def find_picture(run_dir, n, role):
    """The picture file for clip ``n``'s ``role``; when none exists, the
    canonical ``.png`` path (where it is made, and what a "missing" message
    names). Always a ``str``."""
    seg_dir = segment_dir(run_dir, n)
    found = candidates(seg_dir, n, role)
    if found:
        return found[0]
    return os.path.join(seg_dir, canonical_stem(n, role) + EXTS[0])
