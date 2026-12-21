#!/usr/bin/env python3
"""Generates the TikZ diagram of the relational schema of the Denethor provenance database.

Usage:
    python3 generate_schema_tikz.py SCHEMA_SQL [-o OUTPUT.tex]
    python3 generate_schema_tikz.py SCHEMA_SQL --check FILE.tex

The tables, the columns (in the order of the database), the types, the primary keys and the foreign keys
come from schema.sql (pg_dump --schema-only); none of them is typed by hand. The layout is fixed in this
script: the position of each table and the route of each link. Its coordinates are in layout pixels; S
converts them to cm.

No dependencies outside the standard library (Python 3.10).
"""
import argparse
import re
import sys
from pathlib import Path

# --------------------------------------------------------------------------------------------------
# 1. Reading schema.sql
# --------------------------------------------------------------------------------------------------


def split_top(text, sep=","):
    """Split `text` at `sep`, outside parentheses and outside CASE ... END."""
    parts, depth, case, cur = [], 0, 0, []
    for tok in re.split(r"(\(|\)|\bCASE\b|\bEND\b|" + re.escape(sep) + ")", text):
        if tok == "(":
            depth += 1
        elif tok == ")":
            depth -= 1
        elif tok == "CASE":
            case += 1
        elif tok == "END":
            case -= 1
        if tok == sep and depth == 0 and case == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(tok)
    parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]


def abbreviate_type(sql_type):
    t = sql_type.strip()
    m = re.fullmatch(r"character varying(\(\d+\))?", t)
    if m:
        return "varchar" + (m.group(1) or "")
    if t == "double precision":
        return "float8"
    if t == "timestamp with time zone":
        return "timestamptz"
    if t == "timestamp without time zone":
        return "timestamp"
    if t == "integer":
        return "int"
    return t  # text, bigint, numeric(5,3), ...


def parse_schema(sql):
    tables = {}  # name -> {"cols": [(name, abbreviated type)], "pk": [...], "uq": [...]}
    for m in re.finditer(r"CREATE TABLE public\.(\w+) \((.*?)\n\);", sql, re.S):
        name, body = m.group(1), m.group(2)
        cols = []
        for line in body.split("\n"):
            line = line.strip().rstrip(",")
            if not line or line.startswith("CONSTRAINT"):
                continue
            line = re.sub(r"\s+DEFAULT\s+.*$", "", line)
            line = re.sub(r"\s+NOT NULL$", "", line)
            cm = re.fullmatch(r"(\w+) (.+)", line)
            if not cm:
                raise ValueError(f"column not recognized in {name}: {line!r}")
            cols.append((cm.group(1), abbreviate_type(cm.group(2))))
        tables[name] = {"cols": cols, "pk": [], "uq": []}
    fks = []  # (child, child column, parent, parent column)
    for m in re.finditer(r"ALTER TABLE ONLY public\.(\w+)\s+ADD CONSTRAINT (\w+) (.*?);", sql, re.S):
        tbl, _cname, rest = m.groups()
        rest = " ".join(rest.split())
        pk = re.fullmatch(r"PRIMARY KEY \((.*)\)", rest)
        uq = re.fullmatch(r"UNIQUE \((.*)\)", rest)
        fk = re.fullmatch(r"FOREIGN KEY \((\w+)\) REFERENCES public\.(\w+)\((\w+)\)", rest)
        if pk:
            tables[tbl]["pk"] = [c.strip() for c in pk.group(1).split(",")]
        elif uq:
            tables[tbl]["uq"].append([c.strip() for c in uq.group(1).split(",")])
        elif fk:
            fks.append((tbl, fk.group(1), fk.group(2), fk.group(3)))
        else:
            raise ValueError(f"constraint not recognized in {tbl}: {rest!r}")
    views = {}
    for m in re.finditer(r"CREATE VIEW public\.(\w+) AS\n(.*?);\n", sql, re.S):
        views[m.group(1)] = m.group(2)
    return tables, fks, views


# View columns whose expression is neither a plain column reference nor a trivial aggregate. The type of
# each one was read in the expression of the CREATE VIEW (CASE with varchar/text branches, text concatenation).
VIEW_EXPR_TYPES = {
    ("vw_file", "file_display_name"): "varchar",  # CASE ... ::character varying / file_name varchar
    ("vw_function_catalog", "function_name"): "varchar",  # CASE ... ::character varying / activity_name varchar
    ("vw_function_catalog", "handler"): "text",  # (activity_name)::text || '.handler'::text
    ("vw_function_catalog", "log_group"): "text",  # CASE ... text / NULL::text
    ("vw_function_catalog", "invocation"): "text",  # CASE ... literals ::text
}

SQL_KEYWORDS = {"ON", "JOIN", "LEFT", "RIGHT", "INNER", "WHERE", "GROUP", "ORDER", "UNION", "USING", "AS"}


def view_columns(vname, views, tables, cache):
    """Columns (name, type) of a view, in the order of the SELECT (the first SELECT, if there is a UNION)."""
    if vname in cache:
        return cache[vname]
    body = views[vname]
    first = re.split(r"\nUNION\n", body)[0]
    sel = re.match(r"\s*SELECT\s+(DISTINCT\s+)?(.*?)\n\s*FROM\b", first, re.S)
    if not sel:
        raise ValueError(f"SELECT not recognized in {vname}")
    items = split_top(sel.group(2))
    # aliases of tables and views in FROM/JOIN: "public.table alias"
    aliases = {}
    for am in re.finditer(r"public\.(\w+)\s+(\w+)", first):
        if am.group(2) not in SQL_KEYWORDS:
            aliases[am.group(2)] = am.group(1)
    cols = []
    for it in items:
        it = " ".join(it.split())
        am = re.search(r"\bAS (\w+)$", it)
        expr = it[: am.start()].strip() if am else it
        name = am.group(1) if am else expr.split(".")[-1]
        cols.append((name, resolve_type(vname, name, expr, aliases, views, tables, cache)))
    cache[vname] = cols
    return cols


def source_type(ref, default_alias_tables, aliases, views, tables, cache):
    """Type of 'alias.column' or 'column' (with a single table in the FROM)."""
    if "." in ref:
        al, col = ref.split(".")
        src = aliases[al]
    else:
        col = ref
        (src,) = set(aliases.values())
    if src in tables:
        for c, t in tables[src]["cols"]:
            if c == col:
                return t
    elif src in views:
        for c, t in view_columns(src, views, tables, cache):
            if c == col:
                return t
    raise ValueError(f"column {ref} not found in {src}")


def resolve_type(vname, name, expr, aliases, views, tables, cache):
    if (vname, name) in VIEW_EXPR_TYPES:
        return VIEW_EXPR_TYPES[(vname, name)]
    if re.fullmatch(r"\w+(\.\w+)?", expr) and not expr.isdigit():
        return source_type(expr, None, aliases, views, tables, cache)
    if re.match(r"count\(", expr):
        return "bigint"
    m = re.fullmatch(r"(?:min|max)\((\w+\.\w+)\)", expr)
    if m:
        return source_type(m.group(1), None, aliases, views, tables, cache)
    m = re.fullmatch(r"COALESCE\(min\((\w+\.\w+)\), 0\)", expr)
    if m:
        return source_type(m.group(1), None, aliases, views, tables, cache)
    if re.match(r"COALESCE\(string_agg\(", expr):
        return "text"
    if expr.isdigit():
        return "int"
    if re.fullmatch(r"'[^']*'::text", expr):
        return "text"
    raise ValueError(f"type of the column {vname}.{name} not resolved: {expr!r} (add it to VIEW_EXPR_TYPES)")


# --------------------------------------------------------------------------------------------------
# 2. Layout (fixed in this script; units in layout pixels)
# --------------------------------------------------------------------------------------------------

S = 0.0165  # cm per layout pixel
HEADER_H, ROW_H = 40, 26  # heights of the header and of a row
FONT_PT = 6.4  # body (columns, types)
HEAD_PT = 7.4  # table names
PX_PER_PT = 0.03528 / S  # 1 pt = 0.03528 cm

# Tables of the main part of the drawing: name in the database -> (name in the model, layout column, x offset
# within the column, y).
MAIN_TABLES = {
    "provider": ("Provider", "c1", 0, 916),
    "workflow": ("Workflow", "c2", 0, 337),
    "workflow_activity": ("Activity", "c2", 25, 148),
    "workflow_execution": ("WorkflowExecution", "c2", 0, 500),
    "provider_configuration": ("ProviderConfiguration", "c2", 25, 845),
    "service_execution": ("ServiceExecution", "c3", 0, 320),
    "execution_file": ("ExecutionFile", "c4", 50, 687),
    "execution_statistics": ("ExecutionStatistics", "c4", 50, 400),
    "file": ("File", "c5", 0, 687),
    "statistics": ("Statistics", "c5", 0, 490),
}
# Views drawn with their columns, with an asterisk after the name in the model: same layout as MAIN_TABLES.
MAIN_VIEWS = {
    "vw_function_catalog": ("FunctionCatalog*", "c1", 0, 360),
    "vw_task": ("Task*", "c5", 0, 148),
    "vw_service_execution_task": ("ExecutionTask*", "c4", 0, 240),
    "vw_file_type": ("FileType*", "c4", 0, 916),
}
# Tables of the final database drawn in a separate group, below the main part.
OUTSIDE_Y = 1115
OUTSIDE_TABLES = {  # table -> (layout column, x offset)
    "vm_configurations": ("c1", 0),
    "bucket_ranges": ("c2", 0),
    "file_metrics": ("c3", 0),
    "file_original_values": ("c5", 0),
}
GAP_12, GAP_23, GAP_34, GAP_45 = 110, 80, 95, 105  # gaps between the layout columns
COL4_SHIFT = 50  # ExecutionStatistics and ExecutionFile sit 50 px to the right of ExecutionTask and FileType
COL2_SHIFT = 25  # Activity and ProviderConfiguration, 25 px to the right of Workflow and WorkflowExecution

# Routes of the foreign keys: (child, column) -> (parent, parent column, parent side, child side, channels)
# side: L/R = leaves the row on the left/right; T/B = through the top/bottom.  channel: (anchor, offset) in
# px; the anchor is an edge of a layout column (L1..L5, R1..R5). An H-V-H route has one channel; a straight one,
# none.
FK_ROUTES = {
    ("execution_file", "se_id"): ("service_execution", "se_id", "R", "L", [("R3", 40)]),
    ("execution_file", "file_id"): ("file", "file_id", "L", "R", [("L5", -55)]),
    ("execution_statistics", "se_id"): ("service_execution", "se_id", "R", "L", [("R3", 55)]),
    ("execution_statistics", "statistics_id"): ("statistics", "statistics_id", "L", "R", [("L5", -55)]),
    ("service_execution", "activity_id"): ("workflow_activity", "activity_id", "R", "L", [("R2", 25)]),
    ("service_execution", "we_id"): ("workflow_execution", "we_id", "R", "L", [("R2", 38)]),
    ("service_execution", "provider_conf_id"): ("provider_configuration", "conf_id", "R", "L", [("R2", 52)]),
    ("workflow_activity", "workflow_id"): ("workflow", "workflow_id", "L", "L", [("L2", -30)]),
    ("workflow_execution", "workflow_id"): ("workflow", "workflow_id", "L", "L", [("L2", -30)]),
    ("provider_configuration", "provider_id"): ("provider", "provider_id", "R", "L", [("R1", 70)]),
    ("file_original_values", "file_id"): ("file", "file_id", "B", "T", [("X5", 40)]),
}
# Links drawn for the views (logical derivation, not constraints of the database):
# (view, column) <- (table or view, column, ...)
VIEW_LINKS = [
    (("vw_task", "activity_id"), ("workflow_activity", "activity_id", "R", "L", [("L5", -90)])),
    (("vw_service_execution_task", "task_id"), ("vw_task", "task_id", "L", "R", [("L5", -60)])),
    (("vw_service_execution_task", "se_id"), ("service_execution", "se_id", "R", "L", [("R3", 70)])),
    (("vw_function_catalog", "activity_id"), ("workflow_activity", "activity_id", "L", "R", [("R1", 55)])),
    (("vw_function_catalog", "provider_id"), ("provider", "provider_id", "L", "L", [("L1", -30)])),
    (("vw_function_catalog", "conf_id"), ("provider_configuration", "conf_id", "L", "R", [("R1", 35)])),
    (("vw_file_type", "se_id"), ("service_execution", "se_id", "R", "L", [("R3", 25)])),
    (("vw_file_type", "file_id"), ("file", "file_id", "L", "R", [("L5", -55)])),
]
# Views of the database listed by name only, in a box.
VIEWS_NAMES_ONLY = ["vw_service_execution_files_agg", "vw_file", "vw_execution_file_detail"]

# --------------------------------------------------------------------------------------------------
# 3. Text width (Helvetica, width of each character in 1/1000 em)
# --------------------------------------------------------------------------------------------------
_W = {c: 556 for c in "0123456789"}
_W.update(dict(zip("abcdefghijklmnopqrstuvwxyz", [
    556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556,
    500, 722, 500, 500, 500])))
_W.update({"_": 556, " ": 278, "(": 333, ")": 333, ",": 278, ".": 278, "*": 389, "-": 333})
_WB = 1.07  # the bold of the header is about 7% wider


# Header of the box of the views listed by name only (the check skips it)
VIEWS_BOX_HEAD = "Other views"


def text_px(text, pt, bold=False):
    em = sum(_W.get(c, 667) for c in text) / 1000.0
    return em * pt * PX_PER_PT * (_WB if bold else 1.0)


# --------------------------------------------------------------------------------------------------
# 4. TikZ generation
# --------------------------------------------------------------------------------------------------


def esc(s):
    return s.replace("_", r"\_")


def mark_of(tbl, col, tables, fks):
    m = []
    if tbl in tables and col in tables[tbl]["pk"]:
        m.append("PK")
    if any(f[0] == tbl and f[1] == col for f in fks):
        m.append("FK")
    return " ".join(m)


class Box:
    def __init__(self, name, kind, cols, x, y, w, marks):
        self.name, self.kind, self.cols, self.x, self.y, self.w, self.marks = name, kind, cols, x, y, w, marks
        self.h = HEADER_H + ROW_H * len(cols)

    def row_y(self, col):
        i = [c for c, _ in self.cols].index(col)
        return self.y + HEADER_H + ROW_H * (i + 0.5)


def key_width(marks):
    """Width (px) of the column of the PK/FK marks; without marks, only a margin."""
    if not any(marks.values()):
        return 6
    return 36 if any(" " in m for m in marks.values()) else 23


def need_width(name, cols, marks, kind):
    key_w = key_width(marks)
    body = max(text_px(c, FONT_PT) + 0 for c, _ in cols)
    # width of the name column + space + widest type
    name_w = max(text_px(c, FONT_PT) for c, _ in cols)
    type_w = max(text_px(t, FONT_PT) for _, t in cols)
    w = 8 + key_w + name_w + 14 + type_w + 8
    return max(w, text_px(name, HEAD_PT, bold=True) + 24), body


def tblbox(b, pt, header=HEADER_H):
    """TikZ of a table: header background, alternating stripes, outline and header line."""
    x0, y0, x1, y1 = b.x, b.y, b.x + b.w, b.y + (header + ROW_H * len(b.cols))
    hfill = "hdrview" if b.kind == "view" else "hdrtbl"
    lines = ["\\begin{scope}", f"  \\clip[rounded corners=2pt] {pt(x0, y0)} rectangle {pt(x1, y1)};",
             f"  \\fill[{hfill}] {pt(x0, y0)} rectangle {pt(x1, y0 + header)};"]
    for i in range(len(b.cols)):
        if i % 2 == 0:
            ya = y0 + header + ROW_H * i
            lines.append(f"  \\fill[gray!14] {pt(x0, ya)} rectangle {pt(x1, ya + ROW_H)};")
    lines.append("\\end{scope}")
    lines.append(f"\\draw[tbord] {pt(x0, y0)} rectangle {pt(x1, y1)};")
    lines.append(f"\\draw[line width=0.5pt] {pt(x0, y0 + header)} -- {pt(x1, y0 + header)};")
    return "\n".join(lines)


def decoration(p, out, kind, style, pt):
    """Crow's foot (many) or bar (one) at the end p, pointing in the direction `out` (px, y downwards)."""
    ox, oy = out
    qx, qy = oy, ox  # perpendicular
    if kind == "many":
        a = (p[0] + ox * 10.3, p[1] + oy * 10.3)
        return (f"\\draw[{style}] {pt(*a)} -- {pt(p[0] + qx * 5.2, p[1] + qy * 5.2)};\n"
                f"\\draw[{style}] {pt(*a)} -- {pt(p[0] - qx * 5.2, p[1] - qy * 5.2)};")
    c = (p[0] + ox * 7.3, p[1] + oy * 7.3)
    return f"\\draw[{style}] {pt(c[0] + qx * 4.5, c[1] + qy * 4.5)} -- {pt(c[0] - qx * 4.5, c[1] - qy * 4.5)};"


def build(tables, fks, views):
    cache = {}
    vcols = {v: view_columns(v, views, tables, cache) for v in views}
    marks = {t: {c: mark_of(t, c, tables, fks) for c, _ in tables[t]["cols"]} for t in tables}
    marks.update({v: {c: "" for c, _ in vcols[v]} for v in views})

    # ---- widths: one per layout column (the largest among its tables)
    col_members = {"c1": [], "c2": [], "c3": [], "c4": [], "c5": []}
    for t, (_f, c, _dx, _y) in {**MAIN_TABLES, **MAIN_VIEWS}.items():
        col_members[c].append(t)

    def cols_of(t):
        return tables[t]["cols"] if t in tables else vcols[t]

    cw = {c: max(need_width(t, cols_of(t), marks[t], "")[0] for t in ms) for c, ms in col_members.items()}
    # widths of the tables of the group below, by layout column
    for t, (c, _dx) in OUTSIDE_TABLES.items():
        cw[c] = max(cw[c], need_width(t, cols_of(t), marks[t], "")[0])
    L1 = 120
    R1 = L1 + cw["c1"]
    L2 = R1 + GAP_12
    R2 = L2 + COL2_SHIFT + cw["c2"]
    L3 = R2 + GAP_23
    R3 = L3 + cw["c3"]
    L4 = R3 + GAP_34
    R4 = L4 + COL4_SHIFT + cw["c4"]
    L5 = R4 + GAP_45
    R5 = L5 + cw["c5"]
    colx = {"c1": L1, "c2": L2, "c3": L3, "c4": L4, "c5": L5}
    anchors = {"L1": L1, "R1": R1, "L2": L2, "R2": R2, "L3": L3, "R3": R3, "L4": L4, "R4": R4, "L5": L5,
               "R5": R5, "X5": L5}

    boxes = {}
    for t, (_f, c, dx, y) in MAIN_TABLES.items():
        boxes[t] = Box(t, "table", cols_of(t), colx[c] + dx, y, cw[c], marks[t])
    for t, (_f, c, dx, y) in MAIN_VIEWS.items():
        boxes[t] = Box(t, "view", cols_of(t), colx[c] + dx, y, cw[c], marks[t])
    for t, (c, dx) in OUTSIDE_TABLES.items():
        boxes[t] = Box(t, "outside", cols_of(t), colx[c] + dx, OUTSIDE_Y, cw[c], marks[t])

    out = []
    P = out.append

    def X(px):
        return f"{px * S:.3f}"

    def Y(py):
        return f"{-py * S:.3f}"

    def pt(px, py):
        return f"({X(px)},{Y(py)})"

    # ---- tables
    for name, b in boxes.items():
        head = {"table": "thead", "view": "vhead", "outside": "thead"}[b.kind]
        P(f"% --- {name} ({b.kind}, {len(b.cols)} columns)")
        P(tblbox(b, pt))
        P(f"\\node[{head}] at {pt(b.x + b.w / 2, b.y + HEADER_H / 2)} {{{esc(name)}}};")
        keyx = b.x + 8
        key_w = key_width(b.marks)
        namex = keyx + key_w
        for i, (c, ty) in enumerate(b.cols):
            yy = b.y + HEADER_H + ROW_H * (i + 0.5)
            P(f"\\node[cname] at {pt(namex, yy)} {{{esc(c)}}};")
            P(f"\\node[ctype] at {pt(b.x + b.w - 8, yy)} {{{esc(ty)}}};")
            if b.marks[c]:
                P(f"\\node[ckey] at {pt(keyx, yy)} {{{b.marks[c]}}};")
    # ---- links
    def anchor_xy(tbl, col, side, shift=0.0):
        b = boxes[tbl]
        if side in "LR":
            return (b.x if side == "L" else b.x + b.w), b.row_y(col)
        # T / B: x at the anchor (x = L5 + offset), y at the edge
        return None, (b.y if side == "T" else b.y + b.h)

    def route(parent, pcol, pside, cside, child, ccol, chans, dashed, one_to_one=False):
        px_, py_ = anchor_xy(parent, pcol, pside)
        cx_, cy_ = anchor_xy(child, ccol, cside)
        if pside in "TB":
            xv = anchors[chans[0][0]] + chans[0][1]
            pts = [(xv, py_), (xv, cy_)]
        elif not chans:
            assert abs(py_ - cy_) < 1e-6, (parent, child)
            pts = [(px_, py_), (cx_, cy_)]
        else:
            xc = anchors[chans[0][0]] + chans[0][1]
            pts = [(px_, py_), (xc, py_), (xc, cy_), (cx_, cy_)]
            if abs(py_ - cy_) < 1e-6:
                pts = [(px_, py_), (cx_, cy_)]
        style = "vlink" if dashed else "fk"
        P(f"% link {parent}.{pcol} -> {child}.{ccol}{' (view derivation)' if dashed else ''}")
        P(f"\\draw[{style}] " + " -- ".join(pt(*p) for p in pts) + ";")
        outv = {"R": (1, 0), "L": (-1, 0), "T": (0, -1), "B": (0, 1)}  # in px (y downwards), out of the box
        deco_style = "vdeco" if dashed else "fk"
        for end_pt, side, kind in ((pts[0], pside, "one"), (pts[-1], cside, "many")):
            P(decoration(end_pt, outv[side], "one" if one_to_one else kind, deco_style, pt))

    for (child, ccol), (parent, pcol, ps, cs, ch) in FK_ROUTES.items():
        one = tables[child]["pk"] == [ccol]  # the FK is the PK itself: a one-to-one relation
        route(parent, pcol, ps, cs, child, ccol, ch, False, one_to_one=one)
    for (child, ccol), (parent, pcol, ps, cs, ch) in VIEW_LINKS:
        route(parent, pcol, ps, cs, child, ccol, ch, True)

    # ---- the group below the main part
    ob = [boxes[t] for t in OUTSIDE_TABLES]
    gx0, gx1 = L1 - 25, R5 + 25
    gy0 = OUTSIDE_Y - 48
    gy1 = max(b.y + b.h for b in ob) + 25
    P("% --- group of the tables below the main part")
    P(f"\\draw[outside] {pt(gx0, gy0)} rectangle {pt(gx1, gy1)};")
    label = "Other tables"
    P(f"\\node[glabel, anchor=north west] at {pt(gx0 + 12, gy0 + 8)} {{{label}}}; ")
    P(f"\\node[gnote, anchor=north west] at {pt(gx0 + 12 + text_px(label, 8.2, True) + 58, gy0 + 9.5)} "
      f"{{tables of the final database outside the main model; the views are listed by name only}};")
    # box of the views (names only), in layout column 4
    vb_x, vb_w = L4 + COL4_SHIFT - 40, cw["c4"] + 40
    vb_h = HEADER_H + ROW_H * len(VIEWS_NAMES_ONLY) + 8
    vb_y = OUTSIDE_Y
    vw_w = max(text_px(v, FONT_PT) for v in VIEWS_NAMES_ONLY) + 24
    vb_w = max(vb_w, vw_w, text_px(VIEWS_BOX_HEAD, HEAD_PT, True) + 20)
    vb_x = (L5 - 30) - vb_w  # just to the left of file_original_values
    P("% --- views listed by name only")
    P(f"\\draw[vbox] {pt(vb_x, vb_y)} rectangle {pt(vb_x + vb_w, vb_y + vb_h)};")
    P(f"\\node[vhead] at {pt(vb_x + vb_w / 2, vb_y + 20)} {{{VIEWS_BOX_HEAD}}};")
    for i, v in enumerate(VIEWS_NAMES_ONLY):
        P(f"\\node[vname] at {pt(vb_x + 12, vb_y + HEADER_H + ROW_H * (i + 0.5))} {{{esc(v)}}};")

    # ---- title and legend (above FunctionCatalog, in the free corner of the drawing)
    lx, ly = L1, 150
    P("% --- title and legend")
    P(f"\\node[title, anchor=south west] at {pt(L1, 118)} {{Denethor provenance database \\textemdash{{}} "
      f"final state of release V1.1}};")
    P(f"\\node[gnote, anchor=north west] at {pt(L1, 122)} {{14 tables, 7 views}};")
    lw = cw["c1"]
    P(f"\\draw[legend] {pt(lx, ly)} rectangle {pt(lx + lw, ly + 190)};")
    rows = [("PK", "primary key"), ("FK", "foreign key")]
    yy = ly + 18
    for k, txt in rows:
        P(f"\\node[ckey, anchor=west] at {pt(lx + 8, yy)} {{{k}}};")
        P(f"\\node[cname, anchor=west] at {pt(lx + 34, yy)} {{{txt}}};")
        yy += 22
    # example of a one-to-many link
    P(f"\\draw[fk] {pt(lx + 8, yy)} -- {pt(lx + 52, yy)};")
    P(decoration((lx + 8, yy), (1, 0), "one", "fk", pt))
    P(decoration((lx + 52, yy), (-1, 0), "many", "fk", pt))
    P(f"\\node[cname, anchor=west] at {pt(lx + 66, yy)} {{one-to-many (FK constraint)}};")
    yy += 22
    P(f"\\draw[fk] {pt(lx + 8, yy)} -- {pt(lx + 52, yy)};")
    P(decoration((lx + 8, yy), (1, 0), "one", "fk", pt))
    P(decoration((lx + 52, yy), (-1, 0), "one", "fk", pt))
    P(f"\\node[cname, anchor=west] at {pt(lx + 66, yy)} {{one-to-one (PK is also FK)}};")
    yy += 22
    P(f"\\draw[vlink] {pt(lx + 8, yy)} -- {pt(lx + 52, yy)};")
    P(decoration((lx + 8, yy), (1, 0), "one", "vdeco", pt))
    P(decoration((lx + 52, yy), (-1, 0), "many", "vdeco", pt))
    P(f"\\node[cname, anchor=west] at {pt(lx + 66, yy)} {{derived by a view}};")
    yy += 22
    P(tblbox(Box("legend", "view", [], lx + 8, yy - 8, 44, {}), pt, header=16))
    P(f"\\node[cname, anchor=west] at {pt(lx + 66, yy)} {{view (shaded header)}};")
    yy += 22
    P(f"\\draw[outside] {pt(lx + 8, yy - 8)} rectangle {pt(lx + 52, yy + 8)};")
    P(f"\\node[cname, anchor=west] at {pt(lx + 66, yy)} {{outside the main model}};")
    return "\n".join(out) + "\n", boxes, vcols, (L1, R5, OUTSIDE_Y, gy1)


PREAMBLE = r"""% Relational schema of the Denethor provenance database, final state of release V1.1.
% GENERATED by generate_schema_tikz.py from database/schema.sql: do not edit by hand.
% Compiles with pdflatex (standalone + TikZ; no other file is needed).
\documentclass[tikz,border=8pt]{standalone}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage[scaled=0.95]{helvet}
\renewcommand{\familydefault}{\sfdefault}
\usetikzlibrary{arrows.meta}

\tikzset{
  fk/.style={line width=0.5pt, black},
  vdeco/.style={line width=0.5pt, gray!70!black},
  tbord/.style={line width=0.7pt, rounded corners=2pt},
  vlink/.style={line width=0.5pt, gray!70!black, dash pattern=on 2.2pt off 1.6pt},
  outside/.style={line width=0.6pt, gray!70!black, dash pattern=on 4pt off 2.5pt, rounded corners=3pt},
  vbox/.style={line width=0.7pt, rounded corners=2pt, fill=blue!6},
  legend/.style={line width=0.4pt, gray!60!black, rounded corners=2pt},
  hdrtbl/.style={white}, hdrview/.style={blue!9},
  thead/.style={font=\fontsize{7.4}{8.4}\selectfont\bfseries, inner sep=0pt},
  vhead/.style={font=\fontsize{7.4}{8.4}\selectfont\bfseries, inner sep=0pt},
  cname/.style={font=\fontsize{6.4}{7.2}\selectfont, anchor=west, inner sep=0pt},
  ctype/.style={font=\fontsize{6.4}{7.2}\selectfont, anchor=east, inner sep=0pt, text=gray!55!black},
  ckey/.style={font=\fontsize{5.2}{6}\selectfont\bfseries, anchor=west, inner sep=0pt, text=black!70},
  vname/.style={font=\fontsize{6.4}{7.2}\selectfont, anchor=west, inner sep=0pt},
  glabel/.style={font=\fontsize{8.2}{9}\selectfont\bfseries, gray!50!black},
  gnote/.style={font=\fontsize{6.2}{7}\selectfont\itshape, gray!50!black},
  title/.style={font=\fontsize{9.5}{11}\selectfont\bfseries},
}

\begin{document}
\begin{tikzpicture}
"""

POSTAMBLE = r"""\end{tikzpicture}
\end{document}
"""


# --------------------------------------------------------------------------------------------------
# 5. Check: the generated .tex against schema.sql
# --------------------------------------------------------------------------------------------------


def unesc(s):
    return s.replace(r"\_", "_")


def parse_tex(tex):
    """Read the .tex back: the tables and views with their columns, types and marks."""
    found, cur = {}, None
    for m in re.finditer(r"\\node\[(thead|vhead|cname|ctype|ckey|vname)\] at \([^)]*\) \{(.*?)\};", tex):
        kind, txt = m.groups()
        if kind in ("thead", "vhead"):
            cur = unesc(txt)
            if cur == VIEWS_BOX_HEAD:  # the box of the views listed by name only, not a table
                cur = None
                continue
            found[cur] = {"cols": [], "kind": kind}
        elif cur is None:
            continue
        elif kind == "cname":
            found[cur]["cols"].append([unesc(txt), None, ""])
        elif kind == "ctype":
            found[cur]["cols"][-1][1] = unesc(txt)
        elif kind == "ckey":
            found[cur]["cols"][-1][2] = txt
    names_only = [unesc(m.group(1)) for m in re.finditer(r"\\node\[vname\] at \([^)]*\) \{(.*?)\};", tex)]
    return found, names_only


def check(tex, tables, fks, views):
    cache = {}
    vcols = {v: view_columns(v, views, tables, cache) for v in views}
    found, names_only = parse_tex(tex)
    errors = []
    expected = set(tables) | {v for v in views if v not in VIEWS_NAMES_ONLY}
    for t in sorted(expected - set(found)):
        errors.append(f"missing in the .tex: {t}")
    for t in sorted(set(found) - expected):
        errors.append(f"extra in the .tex: {t}")
    n_cols = n_cols_view = 0
    for t in sorted(expected & set(found)):
        exp = tables[t]["cols"] if t in tables else vcols[t]
        got = [(c[0], c[1]) for c in found[t]["cols"]]
        if got != exp:
            errors.append(f"{t}: columns, types or order differ\n   schema: {exp}\n   .tex  : {got}")
        if t in tables:
            n_cols += len(exp)
            for c in found[t]["cols"]:
                want = mark_of(t, c[0], tables, fks)
                if c[2] != want:
                    errors.append(f"{t}.{c[0]}: mark {c[2]!r} in the .tex, {want!r} in the schema")
        else:
            n_cols_view += len(exp)
    if sorted(names_only) != sorted(VIEWS_NAMES_ONLY):
        errors.append(f"box of views: {names_only} != {VIEWS_NAMES_ONLY}")
    if set(VIEWS_NAMES_ONLY) | {v for v in MAIN_VIEWS} != set(views):
        errors.append("the views of the script do not cover the views of schema.sql")
    fk_schema = {(f[0], f[1], f[2], f[3]) for f in fks}
    fk_routes = {(c, cc, p, pc) for (c, cc), (p, pc, *_r) in FK_ROUTES.items()}
    if fk_schema != fk_routes:
        errors.append(f"FKs: only in the schema {sorted(fk_schema - fk_routes)}; "
                      f"only in the layout {sorted(fk_routes - fk_schema)}")
    n_links = len(re.findall(r"^% link ", tex, re.M))
    return errors, dict(tables=len([t for t in found if t in tables]), views_with_cols=len(
        [t for t in found if t in views]), views_names_only=len(names_only), columns_tables=n_cols,
        columns_views=n_cols_view, fks_schema=len(fk_schema), links_tex=n_links)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("schema", help="path of schema.sql")
    ap.add_argument("-o", "--output", default=str(Path(__file__).with_name("denethor_schema_v1.1.tex")))
    ap.add_argument("--check", metavar="TEX", help="only check a .tex already generated against schema.sql")
    args = ap.parse_args()
    sql = Path(args.schema).read_text(encoding="utf-8")
    tables, fks, views = parse_schema(sql)
    if args.check:
        tex = Path(args.check).read_text(encoding="utf-8")
    else:
        body, *_ = build(tables, fks, views)
        tex = PREAMBLE + body + POSTAMBLE
        Path(args.output).write_text(tex, encoding="utf-8")
        print(f"written: {args.output}")
    errors, counts = check(tex, tables, fks, views)
    print("counts:", counts)
    print(f"schema.sql: {len(tables)} tables, {len(views)} views, {len(fks)} foreign keys, "
          f"{sum(len(t['cols']) for t in tables.values())} table columns")
    if errors:
        print("DIFFERENCES:")
        for e in errors:
            print(" -", e)
        sys.exit(1)
    print("check: OK (every table, column, type, PK/FK mark and FK of schema.sql is in the .tex, and vice versa)")


if __name__ == "__main__":
    main()
