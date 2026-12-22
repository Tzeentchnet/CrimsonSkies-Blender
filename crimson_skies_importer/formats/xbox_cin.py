"""Crimson Skies: High Road to Revenge (Xbox) .cin cinematics (package entry type 5).

    u8 storage, u32 frame count, u32 slot count, slots {u32-length index string, a whole .anm}
    storage 0: the keys are in the tracks. Storage 1: the tracks are empty and a frame block follows:
        u32 frame count, u32 slot count, u32 base address, u32 largest frame size,
        u32 address[frames + 1] (minus the base address: offsets in the block), u32 track count[slots],
        frames: per track u8 mask, then position (1), scale (2), shear (4), quaternion x,y,z,w (8)
A field that a frame leaves out keeps its value. Each .anm is named after the unit it moves; a camera is
an .anm with a track camera1, camera2... 15 frames a second. See docs/formats/xbox-cin.md.
"""

from __future__ import annotations

import re
import struct

import numpy as np

from . import xbox_anim
from .binreader import FormatError, Reader

BEFORE_START = 0xFFFFFFFF  # the frame number of commands given before the first frame
RELATIVE = "relative"
_CAMERA = re.compile(r"^camera(\d+)$", re.I)
_FIELDS = ((1, 0, 3), (2, 3, 6), (4, 6, 9), (8, 9, 13))  # mask bit, first and last column
_LAYOUTS = []  # per mask: (columns it fills, their unpacker)
for _mask in range(16):
    _cols = [c for bit, a, b in _FIELDS if _mask & bit for c in range(a, b)]
    _LAYOUTS.append((_cols, struct.Struct(f"<{len(_cols)}f")))


class Cinematic:
    __slots__ = ("frame_count", "slots")  # slots: xbox_anim.Animation, one per unit or camera

    @property
    def is_relative(self):
        """Its positions are in the space of a unit that the game picks."""
        return any(a.name.lower() == RELATIVE for a in self.slots)

    def cameras(self):
        """{number: track}"""
        return {int(m[1]): t for a in self.slots for t in a.tracks if (m := _CAMERA.match(t.target))}

    def units(self):
        """The animations that move something else than a camera."""
        return [a for a in self.slots if a.tracks and a.name.lower() != RELATIVE
                and not any(_CAMERA.match(t.target) for t in a.tracks)]

    def commands(self):
        """[(frame, command)] in order, -1 being before the start; ';' chains are taken apart."""
        out = [(-1 if f == BEFORE_START else f, part.strip()) for a in self.slots for f, c in a.commands
               for part in c.split(";") if part.strip()]
        return sorted(out, key=lambda c: c[0])


def read(data: bytes) -> Cinematic:
    r = Reader(data)
    storage = r.u8()
    if storage not in (0, 1):
        raise FormatError(f"unknown cinematic storage {storage}")
    c = Cinematic()
    c.frame_count = r.u32()
    c.slots = []
    for _ in range(r.u32()):
        r.lstr()  # the slot's index
        c.slots.append(xbox_anim.read_from(r, (0, 1)))
    if storage and c.slots:
        _read_frames(r, c)
    return c


def _read_frames(r: Reader, c: Cinematic):
    data, start = r.data, r.pos
    frames, slots, base, _largest = (r.u32() for _ in range(4))
    if frames != c.frame_count or slots != len(c.slots):
        raise FormatError(f"frame block of {frames} frames and {slots} slots, not {c.frame_count} and {len(c.slots)}")
    address = [r.u32() - base + start for _ in range(frames + 1)]
    if [r.u32() for _ in range(slots)] != [len(a.tracks) for a in c.slots]:
        raise FormatError("frame block with other tracks")
    if address[0] != r.pos or address[-1] != len(data):
        raise FormatError("frame block does not end with the file")
    tracks = [t for a in c.slots for t in a.tracks]
    keys = np.empty((frames, len(tracks), 13), dtype=np.float32)
    now = np.zeros((len(tracks), 13), dtype=np.float32)
    at = r.pos
    for f in range(frames):
        for i in range(len(tracks)):
            if at >= len(data) or data[at] > 15:
                raise FormatError(f"bad track record in frame {f}")
            cols, values = _LAYOUTS[data[at]]
            at += 1
            if cols:
                r.need(at - r.pos + values.size, "frame")
                now[i, cols] = values.unpack_from(data, at)
                at += values.size
        if at != address[f + 1]:
            raise FormatError(f"frame {f} ends at {at}, not {address[f + 1]}")
        keys[f] = now
    for i, t in enumerate(tracks):
        t.frames = np.arange(frames, dtype=np.float32)
        k = keys[:, i]
        t.pos, t.scale, t.shear, t.quat = k[:, 0:3], k[:, 3:6], k[:, 6:9], k[:, 9:13]
