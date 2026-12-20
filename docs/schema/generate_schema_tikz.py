#!/usr/bin/env python3
"""Gera o diagrama TikZ do esquema relacional do banco de proveniencia do Denethor.

Uso:
    python3 generate_schema_tikz.py SCHEMA_SQL [-o SAIDA.tex]
    python3 generate_schema_tikz.py SCHEMA_SQL --check ARQUIVO.tex

As tabelas, as colunas (na ordem do banco), os tipos, as chaves primarias e as chaves estrangeiras
vem do schema.sql (pg_dump --schema-only); nada disso e digitado a mao. O que fica neste script e o
layout: a posicao de cada tabela e a rota de cada ligacao, tiradas de denethor_model_v4.xml (a figura
fig:schema da tese, em draw.io). Os eixos do desenho estao em "pixels do draw.io"; S converte para cm.

Sem dependencias fora da biblioteca padrao (Python 3.10).
"""
import argparse
import re
import sys
from pathlib import Path

# --------------------------------------------------------------------------------------------------
# 1. Leitura do schema.sql
# --------------------------------------------------------------------------------------------------


def split_top(text, sep=","):
    """Divide `text` por `sep` fora de parenteses e fora de CASE ... END."""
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
    tables = {}  # nome -> {"cols": [(nome, tipo_abreviado)], "pk": [...], "uq": [...]}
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
                raise ValueError(f"coluna nao reconhecida em {name}: {line!r}")
            cols.append((cm.group(1), abbreviate_type(cm.group(2))))
        tables[name] = {"cols": cols, "pk": [], "uq": []}
    fks = []  # (filha, col_filha, pai, col_pai)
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
            raise ValueError(f"restricao nao reconhecida em {tbl}: {rest!r}")
    views = {}
    for m in re.finditer(r"CREATE VIEW public\.(\w+) AS\n(.*?);\n", sql, re.S):
        views[m.group(1)] = m.group(2)
    return tables, fks, views


# Colunas de visao cuja expressao nao e uma referencia simples a coluna nem um agregado trivial. O tipo
# de cada uma foi lido na expressao do CREATE VIEW (CASE com ramos varchar/text, concatenacoes em text).
VIEW_EXPR_TYPES = {
    ("vw_file", "file_display_name"): "varchar",  # CASE ... ::character varying / file_name varchar
    ("vw_function_catalog", "function_name"): "varchar",  # CASE ... ::character varying / activity_name varchar
    ("vw_function_catalog", "handler"): "text",  # (activity_name)::text || '.handler'::text
    ("vw_function_catalog", "log_group"): "text",  # CASE ... text / NULL::text
    ("vw_function_catalog", "invocation"): "text",  # CASE ... literais ::text
}

SQL_KEYWORDS = {"ON", "JOIN", "LEFT", "RIGHT", "INNER", "WHERE", "GROUP", "ORDER", "UNION", "USING", "AS"}


def view_columns(vname, views, tables, cache):
    """Colunas (nome, tipo) de uma visao, na ordem do SELECT (o primeiro SELECT, se houver UNION)."""
    if vname in cache:
        return cache[vname]
    body = views[vname]
    first = re.split(r"\nUNION\n", body)[0]
    sel = re.match(r"\s*SELECT\s+(DISTINCT\s+)?(.*?)\n\s*FROM\b", first, re.S)
    if not sel:
        raise ValueError(f"SELECT nao reconhecido em {vname}")
    items = split_top(sel.group(2))
    # apelidos de tabela/visao no FROM/JOIN: "public.tabela apelido"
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
    """Tipo de 'alias.coluna' ou 'coluna' (com uma unica tabela no FROM)."""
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
    raise ValueError(f"coluna {ref} nao encontrada em {src}")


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
    raise ValueError(f"tipo da coluna {vname}.{name} nao resolvido: {expr!r} (inclua em VIEW_EXPR_TYPES)")


# --------------------------------------------------------------------------------------------------
# 2. Layout (tirado de denethor_model_v4.xml; unidades em pixels do draw.io)
# --------------------------------------------------------------------------------------------------

S = 0.0165  # cm por pixel do draw.io
HEADER_H, ROW_H = 40, 26  # alturas do cabecalho e da linha, como na figura da tese
FONT_PT = 6.4  # corpo (colunas, tipos)
HEAD_PT = 7.4  # nomes das tabelas
PX_PER_PT = 0.03528 / S  # 1 pt = 0.03528 cm

# Tabelas na figura da tese (nome na figura -> nome no banco) e posicao nela.
# (coluna do layout, deslocamento x dentro da coluna, y)  -- x, y do XML.
THESIS_TABLES = {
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
# Visoes com asterisco na figura (nome na figura -> visao do banco).
THESIS_VIEWS = {
    "vw_function_catalog": ("FunctionCatalog*", "c1", 0, 360),
    "vw_task": ("Task*", "c5", 0, 148),
    "vw_service_execution_task": ("ExecutionTask*", "c4", 0, 240),
    "vw_file_type": ("FileType*", "c4", 0, 916),
}
# Fora da figura da tese: tabelas do banco final, em grupo a parte, embaixo.
OUTSIDE_Y = 1115
OUTSIDE_TABLES = {  # tabela -> (coluna do layout, deslocamento x)
    "vm_configurations": ("c1", 0),
    "bucket_ranges": ("c2", 0),
    "file_metrics": ("c3", 0),
    "file_original_values": ("c5", 0),
}
GAP_12, GAP_23, GAP_34, GAP_45 = 110, 80, 95, 105  # espacos entre colunas (a figura: 120, 65, 70, 110)
COL4_SHIFT = 50  # ExecutionStatistics e ExecutionFile ficam 50 px a direita de ExecutionTask e FileType
COL2_SHIFT = 25  # Activity e ProviderConfiguration, 25 px a direita de Workflow e WorkflowExecution

# Rotas das chaves estrangeiras: (filha, coluna) -> (pai, coluna_pai, lado_pai, lado_filha, canais)
# lado: L/R = sai pela esquerda/direita da linha; T/B = pelo topo/base.  canal: (ancora, deslocamento)
# em px; a ancora e uma borda de coluna (L1..L5, R1..R5). Rota H-V-H: um canal; reta: nenhum.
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
# Ligacoes que a figura da tese desenha para as visoes (derivacao logica, nao sao restricoes do banco):
# (visao, coluna) <- (tabela_ou_visao, coluna)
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
# Visoes do banco que nao estao na figura da tese: so os nomes, numa caixa.
VIEWS_NAMES_ONLY = ["vw_service_execution_files_agg", "vw_file", "vw_execution_file_detail"]

# --------------------------------------------------------------------------------------------------
# 3. Medida do texto (Helvetica, largura por caractere em 1/1000 de em)
# --------------------------------------------------------------------------------------------------
_W = {c: 556 for c in "0123456789"}
_W.update(dict(zip("abcdefghijklmnopqrstuvwxyz", [
    556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556,
    500, 722, 500, 500, 500])))
_W.update({"_": 556, " ": 278, "(": 333, ")": 333, ",": 278, ".": 278, "*": 389, "-": 333})
_WB = 1.07  # o negrito do cabecalho e ~7% mais largo


def text_px(text, pt, bold=False):
    em = sum(_W.get(c, 667) for c in text) / 1000.0
    return em * pt * PX_PER_PT * (_WB if bold else 1.0)


# --------------------------------------------------------------------------------------------------
# 4. Geracao do TikZ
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
    """Largura (px) da coluna das marcas PK/FK; sem marcas, so uma margem."""
    if not any(marks.values()):
        return 6
    return 36 if any(" " in m for m in marks.values()) else 23


def need_width(name, cols, marks, kind):
    key_w = key_width(marks)
    body = max(text_px(c, FONT_PT) + 0 for c, _ in cols)
    # largura da coluna de nome + espaco + tipo mais largo
    name_w = max(text_px(c, FONT_PT) for c, _ in cols)
    type_w = max(text_px(t, FONT_PT) for _, t in cols)
    w = 8 + key_w + name_w + 14 + type_w + 8
    return max(w, text_px(name, HEAD_PT, bold=True) + 24), body


def tblbox(b, pt, header=HEADER_H):
    """TikZ de uma tabela: fundo do cabecalho, faixas alternadas, contorno e linha do cabecalho."""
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
    """Pe de galinha (muitos) ou barra (um) na ponta p, saindo na direcao `out` (px, y para baixo)."""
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

    # ---- larguras: uma por coluna do layout (a maior entre as tabelas da coluna)
    col_members = {"c1": [], "c2": [], "c3": [], "c4": [], "c5": []}
    for t, (_f, c, _dx, _y) in {**THESIS_TABLES, **THESIS_VIEWS}.items():
        col_members[c].append(t)

    def cols_of(t):
        return tables[t]["cols"] if t in tables else vcols[t]

    cw = {c: max(need_width(t, cols_of(t), marks[t], "")[0] for t in ms) for c, ms in col_members.items()}
    # larguras das tabelas de fora, por coluna do layout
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
    for t, (_f, c, dx, y) in THESIS_TABLES.items():
        boxes[t] = Box(t, "table", cols_of(t), colx[c] + dx, y, cw[c], marks[t])
    for t, (_f, c, dx, y) in THESIS_VIEWS.items():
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

    # ---- tabelas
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
    # ---- ligacoes
    def anchor_xy(tbl, col, side, shift=0.0):
        b = boxes[tbl]
        if side in "LR":
            return (b.x if side == "L" else b.x + b.w), b.row_y(col)
        # T / B: x no meio-ancora (x = L5 + deslocamento), y na borda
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
        outv = {"R": (1, 0), "L": (-1, 0), "T": (0, -1), "B": (0, 1)}  # em px (y para baixo), para fora da caixa
        deco_style = "vdeco" if dashed else "fk"
        for end_pt, side, kind in ((pts[0], pside, "one"), (pts[-1], cside, "many")):
            P(decoration(end_pt, outv[side], "one" if one_to_one else kind, deco_style, pt))

    for (child, ccol), (parent, pcol, ps, cs, ch) in FK_ROUTES.items():
        one = tables[child]["pk"] == [ccol]  # a FK e a propria PK: relacao 1:1
        route(parent, pcol, ps, cs, child, ccol, ch, False, one_to_one=one)
    for (child, ccol), (parent, pcol, ps, cs, ch) in VIEW_LINKS:
        route(parent, pcol, ps, cs, child, ccol, ch, True)

    # ---- grupo de fora da figura
    ob = [boxes[t] for t in OUTSIDE_TABLES]
    gx0, gx1 = L1 - 25, R5 + 25
    gy0 = OUTSIDE_Y - 48
    gy1 = max(b.y + b.h for b in ob) + 25
    P("% --- group of tables that are not in the thesis figure")
    P(f"\\draw[outside] {pt(gx0, gy0)} rectangle {pt(gx1, gy1)};")
    P(f"\\node[glabel, anchor=north west] at {pt(gx0 + 12, gy0 + 8)} {{Outside the thesis model}}; ")
    P(f"\\node[gnote, anchor=north west] at {pt(gx0 + 12 + 262, gy0 + 9.5)} "
      f"{{tables of the final database that are not in the thesis figure; the views are listed by name only}};")
    # caixa das visoes (so os nomes), na coluna 4 do layout
    vb_x, vb_w = L4 + COL4_SHIFT - 40, cw["c4"] + 40
    vb_h = HEADER_H + ROW_H * len(VIEWS_NAMES_ONLY) + 8
    vb_y = OUTSIDE_Y
    vw_w = max(text_px(v, FONT_PT) for v in VIEWS_NAMES_ONLY) + 24
    vb_w = max(vb_w, vw_w, text_px("Views outside the thesis figure", HEAD_PT, True) + 20)
    vb_x = (L5 - 30) - vb_w  # encosta a esquerda de file_original_values
    P("% --- views outside the thesis figure (names only)")
    P(f"\\draw[vbox] {pt(vb_x, vb_y)} rectangle {pt(vb_x + vb_w, vb_y + vb_h)};")
    P(f"\\node[vhead] at {pt(vb_x + vb_w / 2, vb_y + 20)} {{Views outside the thesis figure}};")
    for i, v in enumerate(VIEWS_NAMES_ONLY):
        P(f"\\node[vname] at {pt(vb_x + 12, vb_y + HEADER_H + ROW_H * (i + 0.5))} {{{esc(v)}}};")

    # ---- titulo e legenda (acima de FunctionCatalog, no canto livre da figura)
    lx, ly = L1, 150
    P("% --- title and legend")
    P(f"\\node[title, anchor=south west] at {pt(L1, 118)} {{Denethor provenance database \\textemdash{{}} "
      f"final state of release V1.1}};")
    P(f"\\node[gnote, anchor=north west] at {pt(L1, 122)} {{14 tables, 7 views; layout of the thesis figure "
      f"(denethor\\_model\\_v4)}};")
    lw = cw["c1"]
    P(f"\\draw[legend] {pt(lx, ly)} rectangle {pt(lx + lw, ly + 190)};")
    rows = [("PK", "primary key"), ("FK", "foreign key")]
    yy = ly + 18
    for k, txt in rows:
        P(f"\\node[ckey, anchor=west] at {pt(lx + 8, yy)} {{{k}}};")
        P(f"\\node[cname, anchor=west] at {pt(lx + 34, yy)} {{{txt}}};")
        yy += 22
    # exemplo de ligacao um-para-muitos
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
    P(f"\\node[cname, anchor=west] at {pt(lx + 66, yy)} {{not in the thesis figure}};")
    return "\n".join(out) + "\n", boxes, vcols, (L1, R5, OUTSIDE_Y, gy1)


PREAMBLE = r"""% Esquema relacional do banco de proveniencia do Denethor, estado final da release V1.1.
% GERADO por generate_schema_tikz.py a partir de database/schema.sql: nao editar a mao.
% Compila com pdflatex (standalone + TikZ; nada depende de arquivos da tese).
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
# 5. Conferencia: .tex gerado x schema.sql
# --------------------------------------------------------------------------------------------------


def unesc(s):
    return s.replace(r"\_", "_")


def parse_tex(tex):
    """Le de volta o .tex: tabelas/visoes com suas colunas, tipos e marcas."""
    found, cur = {}, None
    for m in re.finditer(r"\\node\[(thead|vhead|cname|ctype|ckey|vname)\] at \([^)]*\) \{(.*?)\};", tex):
        kind, txt = m.groups()
        if kind in ("thead", "vhead"):
            cur = unesc(txt)
            if cur.startswith("Views outside") or cur.startswith("Outside"):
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
        errors.append(f"no .tex falta: {t}")
    for t in sorted(set(found) - expected):
        errors.append(f"no .tex sobra: {t}")
    n_cols = n_cols_view = 0
    for t in sorted(expected & set(found)):
        exp = tables[t]["cols"] if t in tables else vcols[t]
        got = [(c[0], c[1]) for c in found[t]["cols"]]
        if got != exp:
            errors.append(f"{t}: colunas/tipos/ordem diferem\n   banco: {exp}\n   .tex : {got}")
        if t in tables:
            n_cols += len(exp)
            for c in found[t]["cols"]:
                want = mark_of(t, c[0], tables, fks)
                if c[2] != want:
                    errors.append(f"{t}.{c[0]}: marca {c[2]!r} no .tex, {want!r} no banco")
        else:
            n_cols_view += len(exp)
    if sorted(names_only) != sorted(VIEWS_NAMES_ONLY):
        errors.append(f"caixa de visoes: {names_only} != {VIEWS_NAMES_ONLY}")
    if set(VIEWS_NAMES_ONLY) | {v for v in THESIS_VIEWS} != set(views):
        errors.append("as visoes do script nao cobrem as visoes do schema.sql")
    fk_banco = {(f[0], f[1], f[2], f[3]) for f in fks}
    fk_rotas = {(c, cc, p, pc) for (c, cc), (p, pc, *_r) in FK_ROUTES.items()}
    if fk_banco != fk_rotas:
        errors.append(f"FKs: so no banco {sorted(fk_banco - fk_rotas)}; so no layout {sorted(fk_rotas - fk_banco)}")
    n_links = len(re.findall(r"^% link ", tex, re.M))
    return errors, dict(tables=len([t for t in found if t in tables]), views_with_cols=len(
        [t for t in found if t in views]), views_names_only=len(names_only), columns_tables=n_cols,
        columns_views=n_cols_view, fks_schema=len(fk_banco), links_tex=n_links)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("schema", help="caminho do schema.sql")
    ap.add_argument("-o", "--output", default=str(Path(__file__).with_name("denethor_schema_v1.1.tex")))
    ap.add_argument("--check", metavar="TEX", help="so confere um .tex ja gerado contra o schema.sql")
    args = ap.parse_args()
    sql = Path(args.schema).read_text(encoding="utf-8")
    tables, fks, views = parse_schema(sql)
    if args.check:
        tex = Path(args.check).read_text(encoding="utf-8")
    else:
        body, *_ = build(tables, fks, views)
        tex = PREAMBLE + body + POSTAMBLE
        Path(args.output).write_text(tex, encoding="utf-8")
        print(f"escrito: {args.output}")
    errors, counts = check(tex, tables, fks, views)
    print("contagens:", counts)
    print(f"schema.sql: {len(tables)} tabelas, {len(views)} visoes, {len(fks)} chaves estrangeiras, "
          f"{sum(len(t['cols']) for t in tables.values())} colunas de tabela")
    if errors:
        print("DIVERGENCIAS:")
        for e in errors:
            print(" -", e)
        sys.exit(1)
    print("conferencia: OK (todas as tabelas, colunas, tipos, marcas PK/FK e FKs do schema.sql estao no .tex, e vice-versa)")


if __name__ == "__main__":
    main()
