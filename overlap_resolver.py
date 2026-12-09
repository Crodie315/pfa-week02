"""
overlap_resolver.py  --  paste into Maya's Script Editor (Python tab) and run with Ctrl+Enter.

A tool for cleaning up an EXISTING scene: it finds objects that intersect each other and
pushes them apart until nothing overlaps.

  * Find overlaps     draw a red box around every object that intersects another one, and select them
  * Resolve overlaps  move the overlapping objects apart (smallest move possible), in one undo step
  * Clear markers     delete the red boxes (only the boxes this tool made, never your objects)
  * Undo              same as Ctrl+Z: one press reverses one whole Find / Resolve / Clear

Works on the selected objects, or on every top-level object in the scene.
Groups are moved as one piece by default, so a chair made of many parts stays in one piece.
Untick 'Move groups as one piece' to check the objects inside groups instead. If you select
just ONE group, the objects inside it are checked automatically.
Objects with a locked translate are treated as fixed: other objects move away from them.
"""

import maya.cmds as cmds

# ----------------- fixed settings (edit here if you like) -----------------
# Every name starts with OR_ because Maya's Script Editor runs all scripts in ONE shared space:
# my spawner also has a TAG_ATTR, and loading it after this tool silently replaced this one.
OR_OVERLAP_TOL = 0.001          # boxes must interpenetrate by more than this to count as overlapping
OR_MAX_OBJECTS_WARN = 400       # above this, warn that checking every pair can be slow
OR_MARKER_GROUP = "overlapResolver_markers"
OR_TAG_ATTR = "overlapResolverTag"   # only nodes carrying this attribute are ever deleted by the tool
OR_WINDOW = "overlapResolverWin"
OR_AXES = "XYZ"
# --------------------------------------------------------------------------


# ======================================================================
# PURE LOGIC - no Maya calls, so it can be tested outside Maya
# ======================================================================

def boxes_overlap(a, b, tol=OR_OVERLAP_TOL):
    """a, b = (xmin, ymin, zmin, xmax, ymax, zmax). True if they interpenetrate on all 3 axes."""
    return all(a[k] < b[k + 3] - tol and b[k] < a[k + 3] - tol for k in range(3))


def find_overlap_clusters(boxes, tol=OR_OVERLAP_TOL):
    """
    Group boxes that overlap. Overlaps chain: if A touches B and B touches C, A, B and C are
    one group. Returns a list of groups (lists of indices); boxes overlapping nothing are left out.
    """
    n = len(boxes)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        for j in range(i + 1, n):
            if boxes_overlap(boxes[i], boxes[j], tol):
                parent[find(i)] = find(j)

    clusters = {}
    for i in range(n):
        clusters.setdefault(find(i), []).append(i)
    return [c for c in clusters.values() if len(c) > 1]


def resolve_boxes(boxes, movable, axes=(0, 1, 2), padding=0.0, max_passes=50, tol=OR_OVERLAP_TOL):
    """
    Push overlapping boxes apart.

    For every overlapping pair, find the axis where they overlap LEAST (the cheapest way out)
    and push them apart along it. If both can move, each moves half; if only one can move,
    it moves the whole way; if neither can move, the pair is left alone.
    Repeat until nothing overlaps or max_passes is reached (pushing A out of B can push it into C).

    boxes      list of (xmin, ymin, zmin, xmax, ymax, zmax)
    movable    list of bools, same length
    axes       which axes we are allowed to push along (0=X, 1=Y, 2=Z)
    padding    extra gap to leave between objects after separating them

    Returns (offsets, passes_used, still_overlapping_pairs)
    """
    n = len(boxes)
    cur = [list(b) for b in boxes]
    offsets = [[0.0, 0.0, 0.0] for _ in range(n)]

    def shift(i, k, d):
        cur[i][k] += d
        cur[i][k + 3] += d
        offsets[i][k] += d

    passes = 0
    for passes in range(1, max_passes + 1):
        moved = False
        for i in range(n):
            for j in range(i + 1, n):
                a, b = cur[i], cur[j]
                if not boxes_overlap(a, b, tol):
                    continue
                if not (movable[i] or movable[j]):
                    continue
                # how far each axis would need to move to separate them
                best_k, best_depth = None, None
                for k in axes:
                    depth = min(a[k + 3], b[k + 3]) - max(a[k], b[k])
                    if best_depth is None or depth < best_depth:
                        best_k, best_depth = k, depth
                push = best_depth + padding
                ca = (a[best_k] + a[best_k + 3]) / 2.0
                cb = (b[best_k] + b[best_k + 3]) / 2.0
                sign = 1.0 if cb >= ca else -1.0          # push j away from i (ties: j goes +)
                if movable[i] and movable[j]:
                    shift(i, best_k, -sign * push / 2.0)
                    shift(j, best_k, sign * push / 2.0)
                elif movable[j]:
                    shift(j, best_k, sign * push)
                else:
                    shift(i, best_k, -sign * push)
                moved = True
        if not moved:
            break

    remaining = [(i, j) for i in range(n) for j in range(i + 1, n)
                 if boxes_overlap(cur[i], cur[j], tol)]
    return offsets, passes, remaining


def drop_nested(paths):
    """Remove any path that sits inside another selected path, so a group and its child
    are not both moved (which would move the child twice)."""
    keep = []
    for p in paths:
        if not any(p != q and p.startswith(q + "|") for q in paths):
            keep.append(p)
    return keep


# ======================================================================
# MAYA SIDE
# ======================================================================

def is_tool_node(node):
    """True for nodes this tool created (the marker group and anything inside it)."""
    top = "|" + node.lstrip("|").split("|")[0]          # full path, so names can't be ambiguous
    return bool(cmds.objExists(top)) and cmds.attributeQuery(OR_TAG_ATTR, node=top, exists=True)


def has_mesh(node):
    return bool(cmds.listRelatives(node, allDescendents=True, type="mesh", fullPath=True))


def own_mesh(node):
    """True if this transform has its own mesh shape (it is an object, not just a group)."""
    return bool(cmds.listRelatives(node, shapes=True, type="mesh", fullPath=True,
                                   noIntermediate=True))


def mesh_objects_under(node):
    """Every transform under `node` (including itself) that has its own mesh shape."""
    shapes = cmds.listRelatives(node, allDescendents=True, type="mesh", fullPath=True,
                                noIntermediate=True) or []
    found = []
    for s in shapes:
        parent = (cmds.listRelatives(s, parent=True, fullPath=True) or [None])[0]
        if parent and parent not in found:
            found.append(parent)
    return found


def gather_targets(use_selection, groups_as_one=True):
    """
    Return (transforms, message). Transforms are long names of objects that contain meshes.

    groups_as_one=True   a group counts as one piece (a chair made of parts moves together)
    groups_as_one=False  every mesh object inside a group is checked on its own
    If exactly ONE group is selected, the objects inside it are checked, because a single
    piece cannot overlap itself.
    """
    if not use_selection:
        # every mesh object in the scene, found from the mesh shapes themselves
        objs = []
        for s in cmds.ls(type="mesh", long=True, noIntermediate=True) or []:
            parent = (cmds.listRelatives(s, parent=True, fullPath=True) or [None])[0]
            if parent and parent not in objs and not is_tool_node(parent):
                objs.append(parent)
        if groups_as_one:                       # climb to the top-level group of each object
            tops = []
            for o in objs:
                top = "|" + o.lstrip("|").split("|")[0]
                if top not in tops:
                    tops.append(top)
            objs = tops
        targets = drop_nested(objs)
        if not targets:
            return [], "No mesh objects in the scene."
        if len(targets) > OR_MAX_OBJECTS_WARN:
            print("[overlap] warning: %d objects - checking every pair may take a while" % len(targets))
        return targets, ""

    picked = cmds.ls(selection=True, long=True, type="transform") or []
    if not picked:
        return [], "Nothing selected. Select some objects, or switch to 'All objects in scene'."
    picked = [p for p in picked if not is_tool_node(p)]
    picked = [p for p in drop_nested(picked) if has_mesh(p)]

    if len(picked) == 1 and not own_mesh(picked[0]):
        picked = [c for c in (cmds.listRelatives(picked[0], children=True, type="transform",
                                                 fullPath=True) or []) if has_mesh(c)]
    if not groups_as_one:
        expanded = []
        for p in picked:
            for m in mesh_objects_under(p):
                if m not in expanded:
                    expanded.append(m)
        picked = expanded
    targets = drop_nested(picked)
    if not targets:
        return [], "No mesh objects to check (lights, cameras and empty groups are ignored)."
    if len(targets) > OR_MAX_OBJECTS_WARN:
        print("[overlap] warning: %d objects - checking every pair may take a while" % len(targets))
    return targets, ""


def is_fixed(node):
    """Objects with any locked translate channel are treated as fixed in place."""
    return any(cmds.getAttr("%s.translate%s" % (node, ax), lock=True) for ax in OR_AXES)


def short(node):
    return node.split("|")[-1]


# ------------------------------------------------------------------ markers (the tool's own nodes)
def _marker_group():
    if cmds.objExists(OR_MARKER_GROUP) and cmds.attributeQuery(OR_TAG_ATTR, node=OR_MARKER_GROUP, exists=True):
        return OR_MARKER_GROUP
    grp = cmds.group(empty=True, name=OR_MARKER_GROUP)
    cmds.addAttr(grp, longName=OR_TAG_ATTR, dataType="string")
    cmds.setAttr(grp + "." + OR_TAG_ATTR, "made by overlap_resolver.py", type="string")
    return grp


def _box_curve(box, name):
    x0, y0, z0, x1, y1, z1 = box
    pts = [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), (x0, y0, z0),
           (x0, y1, z0), (x1, y1, z0), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1),
           (x1, y0, z1), (x1, y1, z1), (x0, y1, z1), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)]
    crv = cmds.curve(degree=1, point=pts, name=name)
    shape = cmds.listRelatives(crv, shapes=True, fullPath=True)[0]
    cmds.setAttr(shape + ".overrideEnabled", 1)
    cmds.setAttr(shape + ".overrideColor", 13)          # red
    return crv


def _clear_markers_raw():
    if cmds.objExists(OR_MARKER_GROUP) and cmds.attributeQuery(OR_TAG_ATTR, node=OR_MARKER_GROUP, exists=True):
        cmds.delete(OR_MARKER_GROUP)
        return True
    return False


# ------------------------------------------------------------------ actions
def find_overlaps(use_selection=True, groups_as_one=True):
    """Mark and select every object that overlaps another. Returns a status message."""
    targets, msg = gather_targets(use_selection, groups_as_one)
    if not targets:
        return msg
    boxes = [cmds.exactWorldBoundingBox(t) for t in targets]
    clusters = find_overlap_clusters(boxes)

    cmds.undoInfo(openChunk=True, chunkName="overlapResolverFind")
    try:
        _clear_markers_raw()
        if not clusters:
            cmds.select(clear=True)
            return "Checked %d objects: no overlaps." % len(targets)
        grp = _marker_group()
        hits = []
        for c_index, cluster in enumerate(clusters, 1):
            names = [short(targets[i]) for i in cluster]
            print("[overlap] group %d: %s" % (c_index, ", ".join(names)))
            for i in cluster:
                crv = _box_curve(boxes[i], "overlapMarker_%d_#" % c_index)
                cmds.parent(crv, grp)
                hits.append(targets[i])
        cmds.select(hits, replace=True)
    finally:
        cmds.undoInfo(closeChunk=True)
    return "Checked %d objects: %d overlapping in %d group(s). Red boxes mark them." % (
        len(targets), len(hits), len(clusters))


def resolve_overlaps(use_selection=True, ground_only=True, padding=0.0, max_passes=50,
                     groups_as_one=True):
    """Push overlapping objects apart. Returns a status message."""
    targets, msg = gather_targets(use_selection, groups_as_one)
    if not targets:
        return msg
    boxes = [cmds.exactWorldBoundingBox(t) for t in targets]
    if not find_overlap_clusters(boxes):
        return "Checked %d objects: nothing overlaps, nothing moved." % len(targets)

    movable = [not is_fixed(t) for t in targets]
    axes = (0, 2) if ground_only else (0, 1, 2)
    offsets, passes, remaining = resolve_boxes(boxes, movable, axes, padding, max_passes)

    cmds.undoInfo(openChunk=True, chunkName="overlapResolverResolve")
    try:
        _clear_markers_raw()                                 # old markers are now out of date
        moved = 0
        for t, (dx, dy, dz) in zip(targets, offsets):
            if abs(dx) + abs(dy) + abs(dz) > 1e-9:
                cmds.move(dx, dy, dz, t, relative=True, worldSpace=True)
                moved += 1
                print("[overlap] moved %-24s by (%.3f, %.3f, %.3f)" % (short(t), dx, dy, dz))
    finally:
        cmds.undoInfo(closeChunk=True)

    result = "Moved %d object(s) in %d pass(es)." % (moved, passes)
    fixed = movable.count(False)
    if fixed:
        result += " %d locked object(s) stayed put." % fixed
    if remaining:
        result += " %d pair(s) still overlap - press Find to see them." % len(remaining)
        print("[overlap] still overlapping: %s" % ", ".join(
            "%s/%s" % (short(targets[i]), short(targets[j])) for i, j in remaining))
    else:
        result += " Nothing overlaps now."
    return result


def clear_markers():
    cmds.undoInfo(openChunk=True, chunkName="overlapResolverClear")
    try:
        gone = _clear_markers_raw()
    finally:
        cmds.undoInfo(closeChunk=True)
    return "Markers cleared." if gone else "No markers to clear."


# ------------------------------------------------------------------ the window
def show_resolver_window():
    if cmds.window(OR_WINDOW, exists=True):
        cmds.deleteUI(OR_WINDOW)
    if cmds.windowPref(OR_WINDOW, exists=True):
        cmds.windowPref(OR_WINDOW, remove=True)

    cmds.window(OR_WINDOW, title="Overlap Resolver", widthHeight=(420, 360), sizeable=True)
    cmds.columnLayout(adjustableColumn=True, rowSpacing=6, columnOffset=("both", 8))
    cmds.separator(height=6, style="none")

    scope = cmds.radioButtonGrp(label="Check", numberOfRadioButtons=2,
                                labelArray2=("Selected objects", "All objects in scene"),
                                select=1, columnWidth3=(50, 120, 150))
    as_one = cmds.checkBox(label="Move groups as one piece (untick to check the objects inside groups)",
                           value=True)
    ground = cmds.checkBox(label="Keep on ground (push sideways only, never up or down)", value=True)
    pad = cmds.floatSliderGrp(label="Gap", field=True, value=0.0, precision=2,
                              minValue=0.0, maxValue=2.0, fieldMinValue=0.0, fieldMaxValue=100.0,
                              columnWidth3=(50, 60, 200))
    passes = cmds.intSliderGrp(label="Passes", field=True, value=50,
                               minValue=1, maxValue=200, columnWidth3=(50, 60, 200))
    status = cmds.text(label="Select objects, then press Find overlaps.", align="left",
                       height=40, wordWrap=True)

    def use_sel():
        return cmds.radioButtonGrp(scope, query=True, select=True) == 1

    def report(msg):
        cmds.text(status, edit=True, label=msg)
        print("[overlap] " + msg)

    def safe(action):
        """Run a button action; if anything goes wrong, say so in the window instead of silently."""
        def run(*_):
            try:
                action()
            except Exception as err:
                import traceback
                traceback.print_exc()
                report("Error: %s (details in the Script Editor)" % err)
        return run

    def on_find(*_):
        report(find_overlaps(use_sel(), cmds.checkBox(as_one, query=True, value=True)))

    def on_resolve(*_):
        report(resolve_overlaps(use_sel(),
                                cmds.checkBox(ground, query=True, value=True),
                                cmds.floatSliderGrp(pad, query=True, value=True),
                                cmds.intSliderGrp(passes, query=True, value=True),
                                cmds.checkBox(as_one, query=True, value=True)))

    def on_clear(*_):
        report(clear_markers())

    def on_undo(*_):
        try:
            cmds.undo()
            report("Undid the last action.")
        except RuntimeError:
            report("Nothing to undo.")

    cmds.rowLayout(numberOfColumns=2, adjustableColumn=1,
                   columnAttach=[(1, "both", 2), (2, "both", 2)])
    cmds.button(label="Find overlaps", height=34, command=safe(on_find))
    cmds.button(label="Resolve overlaps", height=34, command=safe(on_resolve))
    cmds.setParent("..")
    cmds.rowLayout(numberOfColumns=2, adjustableColumn=1,
                   columnAttach=[(1, "both", 2), (2, "both", 2)])
    cmds.button(label="Clear markers", height=28, command=safe(on_clear))
    cmds.button(label="Undo (same as Ctrl+Z)", height=28, command=on_undo)
    cmds.setParent("..")
    cmds.showWindow(OR_WINDOW)


show_resolver_window()      # runs when the file is executed, so pasting + Ctrl+Enter opens the window
