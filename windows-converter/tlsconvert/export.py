#!/usr/bin/env python3
"""
Streaming writers for the formats SketchUp Studio's Scan Essentials imports.

FORMAT CHOICE
-------------
Scan Essentials reads E57, LAS/LAZ and PLY. LAS is the primary target here: it
is trivially well specified, laspy writes it incrementally, and it opens far
beyond SketchUp -- CloudCompare, ReCap, QGIS, Cyclone. PLY is carried too
because it costs almost nothing: the points are already xyz plus a byte, which
is a short ASCII header away from being a valid PLY.

⭐ E57 (2026-12-02) IS THE ONE THAT KEEPS THE STATIONS APART. It was held back
until registration existed, because its real advantage over LAS is a POSE PER
SCAN: several setups in one file, each with its points in its own instrument
frame and the transform that places it. Registration exists now, so an E57
from here is a multi-station file the way the rest of the industry expects to
receive one -- see `E57Writer`.

⭐ EVERY POINT GETS AN RGB, ALWAYS. With no photo the colour is grey derived
from reflectivity. That is not padding: a viewer handed a cloud with no colour
channel picks its own flat default, and the operator cannot then tell a
colourised cloud from an uncolourised one at a glance. Grey-by-intensity always
displays as something truthful about the data.
⛔ AND NONE OF THESE OPEN IN 3ds MAX. Max reads `.rcp`/`.rcs` and nothing else
for point clouds, both of them Autodesk's own undocumented containers, made
only by ReCap Pro. So for a workshop without ReCap the whole list above is
unopenable, and adding E57 would not change that -- see `drawing.py`, which
takes the other road and writes a DXF Max reads natively.
"""

import os
import time

import numpy as np

from . import drawing

PLY_COUNT_DIGITS = 12          # fixed width so the header can be patched


def intensity_to_grey(refl):
    """Reflectivity byte -> (N,3) uint8 grey."""
    g = np.asarray(refl, dtype=np.uint8).reshape(-1, 1)
    return np.repeat(g, 3, axis=1)


#: ⛔⛔ AN EXPORT IS WRITTEN BESIDE ITS DESTINATION AND MOVED ONTO IT AT THE
#: END. Both writers used to open the operator's chosen path outright, which
#: truncates it before a single point exists -- so a decode that threw on
#: capture 9 of 15 had already destroyed the good file from the previous
#: export, and left one that READS AS COMPLETE: `PlyWriter.close` patches the
#: header with the count written so far, and `library._read_ply`'s truncation
#: check only fires when the header promises MORE than the body holds. A
#: surveyor re-exporting to the same name after a small edit is the ordinary
#: case, not a corner. Nothing is overwritten now until a whole cloud exists.
PART_EXT = ".part"


def _ascii(text):
    """
    A header comment that cannot fail to encode.

    ⛔ THE ENCODE USED TO RAISE *AFTER* THE DESTINATION WAS TRUNCATED. The
    comment carries capture filenames, so a job in a folder called `Café` --
    or any Cyrillic or CJK name -- destroyed the previous export and left a
    zero-byte file with the handle still open. A comment is a courtesy; it
    may not be the thing that loses somebody's cloud.
    """
    return (str(text or "").encode("ascii", "replace")
            .decode("ascii").replace("\r", " "))


class PlyWriter:
    """
    Binary little-endian PLY, written incrementally.

    A PLY header must state the vertex count before any vertex, which a
    streaming writer cannot know. Rather than buffer the whole cloud or write a
    temporary copy, the count is emitted zero-padded to a fixed width and
    overwritten in place at close -- so the header never changes length.
    """

    ext = ".ply"

    def __init__(self, path, comment=""):
        self.path = path
        self.count = 0
        lines = [
            "ply",
            "format binary_little_endian 1.0",
            "comment written by TLS-Pie converter",
        ]
        if comment:
            lines += ["comment " + c for c in _ascii(comment).splitlines()]
        lines += [
            "element vertex " + "0" * PLY_COUNT_DIGITS,
            "property float x",
            "property float y",
            "property float z",
            "property uchar red",
            "property uchar green",
            "property uchar blue",
            "end_header",
            "",
        ]
        # Encoded BEFORE anything is opened: see `_ascii`.
        header = "\n".join(lines).encode("ascii")
        marker = b"element vertex "
        self._count_offset = header.index(marker) + len(marker)
        self._part = path + PART_EXT
        self._handle = open(self._part, "wb")
        self._handle.write(header)

    def write(self, xyz, rgb, intensity=None):
        n = xyz.shape[0]
        if n == 0:
            return
        rec = np.empty(n, dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"),
                                 ("r", "u1"), ("g", "u1"), ("b", "u1")])
        rec["x"], rec["y"], rec["z"] = xyz[:, 0], xyz[:, 1], xyz[:, 2]
        rec["r"], rec["g"], rec["b"] = rgb[:, 0], rgb[:, 1], rgb[:, 2]
        self._handle.write(rec.tobytes())
        self.count += n

    def close(self, keep=True):
        self._handle.seek(self._count_offset)
        self._handle.write(("%0*d" % (PLY_COUNT_DIGITS, self.count))
                           .encode("ascii"))
        self._handle.close()
        _finish(self._part, self.path, keep)


class LasWriter:
    """
    LAS/LAZ via laspy, written incrementally.

    Point format 2 = xyz + intensity + RGB, which is the smallest standard
    format carrying both, so a cloud stays useful whether or not a photo was
    supplied. Coordinates are stored as millimetres: LAS keeps scaled integers,
    and 1 mm is two orders below the VLP-16's own +/-3 cm range accuracy, so the
    quantisation cannot be the limiting error.
    """

    def __init__(self, path, comment="", scale=0.001):
        import laspy
        self.path = path
        self.ext = os.path.splitext(path)[1].lower()
        self.count = 0
        header = laspy.LasHeader(version="1.4", point_format=2)
        header.scales = np.array([scale, scale, scale])
        header.offsets = np.array([0.0, 0.0, 0.0])
        if comment:
            # LAS 1.4 caps the system identifier at 32 bytes.
            header.system_identifier = _ascii(comment)[:31]
        header.generating_software = "TLS-Pie converter"[:31]
        self._laspy = laspy
        self._header = header
        # Beside the destination, moved onto it at close: see `PART_EXT`.
        self._part = path + PART_EXT
        # ⛔⛔ COMPRESSION IS NAMED, NOT INFERRED. laspy decides it from the
        # extension of the file it opens, and that file is `x.laz.part` -- so
        # from 2026-08-28 (`PART_EXT`) to 2026-09-23 every ".laz" was plain LAS
        # under the wrong name: 26 bytes a point, the restaurant's 453M-point
        # export 11.8 GB. ⭐ And on every core: lazrs's parallel backend
        # compresses the chunks side by side, 8-9M points/s on this laptop
        # against 3.5M on one core, for the same bytes.
        laz = self.ext == ".laz"
        self._writer = laspy.open(
            self._part, mode="w", header=header, do_compress=laz,
            laz_backend=(laspy.LazBackend.LazrsParallel if laz else None))

    def write(self, xyz, rgb, intensity=None):
        n = xyz.shape[0]
        if n == 0:
            return
        rec = self._laspy.ScaleAwarePointRecord.zeros(
            n, header=self._header)
        rec.x = xyz[:, 0].astype(np.float64)
        rec.y = xyz[:, 1].astype(np.float64)
        rec.z = xyz[:, 2].astype(np.float64)
        # LAS intensity is uint16; reflectivity is a byte, so scale it up
        # rather than leaving 99.6% of the range unused.
        if intensity is not None:
            rec.intensity = (np.asarray(intensity, dtype=np.uint16) * 257)
        rec.red = rgb[:, 0].astype(np.uint16) * 257
        rec.green = rgb[:, 1].astype(np.uint16) * 257
        rec.blue = rgb[:, 2].astype(np.uint16) * 257
        self._writer.write_points(rec)
        self.count += n

    def close(self, keep=True):
        self._writer.close()
        _finish(self._part, self.path, keep)


def rigid_pose(*steps):
    """
    (R, t) of the rigid motion made by applying `steps` in order -- each an
    object with `apply(xyz)` and `is_identity()`, or None.

    ⭐ READ OFF THE TRANSFORMS THEMSELVES, NOT REBUILT FROM THEIR NUMBERS. A
    Lean, a Setup and a Level each carry their own conventions (bank is
    Ry(-roll), the level turns about a pivot and then shifts, the setup turns
    about +Z before it moves); a second derivation of the matrix here would be
    a second place for every one of those to be got wrong. Pushing the origin
    and the three unit vectors through the very `apply` the export uses gives
    the same motion exactly, because every one of them is rigid.
    """
    pts = np.vstack([np.zeros(3), np.eye(3)]).astype(np.float64)
    for step in steps:
        if step is not None and not step.is_identity():
            pts = np.asarray(step.apply(pts), dtype=np.float64)
    t = pts[0].copy()
    R = (pts[1:] - t).T          # column j is where unit vector j went
    return R, t


def quaternion_wxyz(R):
    """Unit quaternion (w, x, y, z) of a rotation matrix -- E57's order."""
    R = np.asarray(R, dtype=np.float64)
    tr = R[0, 0] + R[1, 1] + R[2, 2]
    if tr > 0:
        s = 2.0 * np.sqrt(tr + 1.0)
        q = [0.25 * s, (R[2, 1] - R[1, 2]) / s,
             (R[0, 2] - R[2, 0]) / s, (R[1, 0] - R[0, 1]) / s]
    elif R[0, 0] > R[1, 1] and R[0, 0] > R[2, 2]:
        s = 2.0 * np.sqrt(1.0 + R[0, 0] - R[1, 1] - R[2, 2])
        q = [(R[2, 1] - R[1, 2]) / s, 0.25 * s,
             (R[0, 1] + R[1, 0]) / s, (R[0, 2] + R[2, 0]) / s]
    elif R[1, 1] > R[2, 2]:
        s = 2.0 * np.sqrt(1.0 + R[1, 1] - R[0, 0] - R[2, 2])
        q = [(R[0, 2] - R[2, 0]) / s, (R[0, 1] + R[1, 0]) / s,
             0.25 * s, (R[1, 2] + R[2, 1]) / s]
    else:
        s = 2.0 * np.sqrt(1.0 + R[2, 2] - R[0, 0] - R[1, 1])
        q = [(R[1, 0] - R[0, 1]) / s, (R[0, 2] + R[2, 0]) / s,
             (R[1, 2] + R[2, 1]) / s, 0.25 * s]
    q = np.array(q)
    q /= np.linalg.norm(q)
    return q if q[0] >= 0 else -q


class E57Writer:
    """
    E57, ONE SCAN PER STATION, each in its own frame with its own pose.

    Points reach every writer already in the export's frame -- `convert` has
    applied the lean, the placement and the level before it writes. Here they
    are taken BACK into the station's frame with the inverse of that same
    rigid motion (`begin_scan`), and the motion itself is written as the
    scan's pose. A reader that applies poses -- CloudCompare, ReCap, Scan
    Essentials, pye57's own `read_scan` -- gets the merged cloud exactly as
    LAS would hold it; one that shows stations gets them where the tripods
    stood. ⭐ The local frame is also the precise one: the library stores
    single-precision coordinates, and a station's own points sit within its
    range of its origin rather than wherever the job's origin happens to be.

    ⚠ NOT STREAMED. pye57 writes a scan in one call, so each station is held
    until the next one starts -- one capture's points at a time, the same
    bound the threaded merge already lives within.

    The cuts, the cleans and the thinning are exactly the LAS export's: this
    writer sees the same stream. A capture that every cut removed writes no
    scan at all rather than an empty one.
    """

    ext = ".e57"

    def __init__(self, path, comment=""):
        import pye57
        self.path = path
        self.count = 0
        self.scans = 0
        self._comment = _ascii(comment)
        self._part = path + PART_EXT
        self._e57 = pye57.E57(self._part, mode="w")
        self._scan = None

    def begin_scan(self, name, R=None, t=None):
        """Every point written from here on belongs to station `name`, whose
        own frame is carried into the export's by `p_out = R @ p + t`."""
        self._flush()
        R = np.eye(3) if R is None else np.asarray(R, dtype=np.float64)
        t = np.zeros(3) if t is None else np.asarray(t, dtype=np.float64)
        self._scan = {"name": _ascii(name) or "Scan %d" % (self.scans + 1),
                      "R": R, "t": t, "chunks": []}

    def write(self, xyz, rgb, intensity=None):
        n = xyz.shape[0]
        if n == 0:
            return
        if self._scan is None:
            self.begin_scan(None)
        s = self._scan
        # row-wise R^T (p - t): the inverse of a rigid motion
        local = (np.asarray(xyz, dtype=np.float64) - s["t"]) @ s["R"]
        refl = (np.zeros(n, dtype=np.uint8) if intensity is None
                else np.asarray(intensity, dtype=np.uint8))
        s["chunks"].append((local, np.asarray(rgb, dtype=np.uint8), refl))
        self.count += n

    def _flush(self):
        s, self._scan = self._scan, None
        if not s or not s["chunks"]:
            return
        local = np.concatenate([c[0] for c in s["chunks"]])
        rgb = np.concatenate([c[1] for c in s["chunks"]])
        refl = np.concatenate([c[2] for c in s["chunks"]])
        s["chunks"].clear()
        data = {"cartesianX": local[:, 0], "cartesianY": local[:, 1],
                "cartesianZ": local[:, 2],
                # the reflectivity byte, as the sensor reported it
                "intensity": refl.astype(np.float64),
                "colorRed": rgb[:, 0], "colorGreen": rgb[:, 1],
                "colorBlue": rgb[:, 2]}
        self._e57.write_scan_raw(data, name=s["name"],
                                 rotation=quaternion_wxyz(s["R"]),
                                 translation=s["t"])
        self.scans += 1

    def close(self, keep=True):
        try:
            if keep:
                self._flush()
        finally:
            self._scan = None
            self._e57.close()
        _finish(self._part, self.path, keep)


#: How hard to try before deciding the destination is really being held.
#: ⭐ SIZED FOR THE HOLDER THAT LETS GO, NOT THE ONE THAT DOES NOT. Windows
#: hands out brief locks nobody chose -- the Explorer preview pane on the
#: selected file, the thumbnailer, an antivirus scanning what was just
#: written -- and those clear in well under a second. CloudCompare with the
#: cloud loaded never clears, and no retry budget reaches it, so this is
#: bounded at under a second: long enough for the accidental holder, short
#: enough that the operator is not left watching a frozen export while the
#: real answer is "close it and press the button again".
REPLACE_TRIES = 4
REPLACE_WAIT_S = 0.25


def rescue_name(path, tag="new"):
    """A free sibling name, KEEPING THE EXTENSION so it still opens."""
    stem, ext = os.path.splitext(path)
    for n in range(1, 100):
        cand = "%s (%s)%s" % (stem, tag if n == 1 else "%s %d" % (tag, n), ext)
        if not os.path.exists(cand):
            return cand
    return None


def _finish(part, path, keep):
    """
    Move the finished file onto the destination, or take the scraps away.

    ⛔ `os.replace` IS ATOMIC ON WINDOWS for a same-directory rename, so the
    destination is either the previous export or the new one and never a mix
    of the two. A refused export leaves neither -- the `.part` goes, because
    a half-cloud lying beside the real one under a name nobody recognises is
    how a wrong file gets picked up a week later.

    ⛔⛔ AND THE MOVE ITSELF CAN FAIL, WHICH IS THE `.laz.part` THE OPERATOR
    FOUND BESIDE THEIR PROJECT. Re-export over a name whose previous cloud is
    open in CloudCompare, SketchUp or the Explorer preview pane and Windows
    refuses the rename with `[WinError 5]`: the destination keeps the OLD
    export, and the COMPLETE new one is left in a `.part` that nothing opens.
    The operator saw an access-denied message naming a file extension they
    have never heard of, about a file they did not ask for.
    ⭐ THE ONE THING THIS MUST NOT DO IS DELETE THE `.part`. It is not scraps
    here -- it is the whole export, and it is the only copy. So: retry briefly
    for the holder that lets go, then move it to a name that OPENS and say
    all three things -- what went wrong, why, and where the cloud is now.
    ⛔ Raising is safe from `pipeline`'s `finally` even though a raise there
    replaced a real error once (see `drawing.DrawingWriter.close`): `keep` is
    `finished`, so this branch runs only when the stream completed and there
    is no earlier error to replace. The refusal path below still cannot raise.
    """
    if keep:
        held = None
        for attempt in range(REPLACE_TRIES):
            try:
                os.replace(part, path)
                return
            except OSError as exc:                        # noqa: PERF203
                held = exc
                if attempt + 1 < REPLACE_TRIES:
                    time.sleep(REPLACE_WAIT_S)
        saved = rescue_name(path)
        if saved is not None:
            try:
                os.replace(part, saved)
            except OSError:
                saved = None
        where = ("The export itself is finished and complete: it has been "
                 "saved as %r instead." % os.path.basename(saved)
                 if saved else
                 "The finished export is in %r, which you can rename."
                 % os.path.basename(part))
        raise OSError(
            "Could not write over %r -- it is open in another program "
            "(CloudCompare, SketchUp, or the Explorer preview pane will each "
            "do it). Close it there and export again to replace it. %s "
            "[%s]" % (os.path.basename(path), where, held))
    try:
        os.remove(part)
    except OSError:
        pass


def writer_for(path, comment="", **kw):
    """Pick a writer from the output extension."""
    ext = os.path.splitext(path)[1].lower()
    if kw and ext != ".dxf":
        raise ValueError(
            "drawing options (%s) mean nothing for a %s "
            "file -- refusing rather than dropping them "
            "silently" % (", ".join(sorted(kw)), ext))
    if ext == ".ply":
        return PlyWriter(path, comment=comment)
    if ext in (".las", ".laz"):
        return LasWriter(path, comment=comment)
    if ext == ".e57":
        return E57Writer(path, comment=comment)
    if ext == ".dxf":
        # ⭐ NOT A POINT FORMAT AT ALL, and it is in this factory anyway
        # because it is fed by exactly the same stream. `convert` and `merge`
        # apply the placement, the lean, the level, the cuts, the cleans and
        # the colour pose before a single point reaches a writer; a drawing
        # built down its own path would be a second place for every one of
        # those to be applied -- or forgotten.
        return drawing.DrawingWriter(path, comment=comment, **kw)
    raise ValueError(
        "Unsupported output format %r. Use .las, .laz, .e57 or .ply for a "
        "point cloud -- these are what SketchUp's Scan Essentials imports -- or "
        ".dxf for a dimensioned drawing, which is what 3ds Max and AutoCAD "
        "open without ReCap." % ext)
