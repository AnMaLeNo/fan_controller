#!/usr/bin/env python3
"""Génère le PCB KiCad du contrôleur de ventilateur (carte porteuse).

Carte 80 × 30 mm accueillant trois modules du commerce :
  - U1 : trigger USB-C PD (30 × 20 mm, sortie VCC/GND, réglé sur 12 V)
  - U2 : buck DC-DC 5-30 V -> 3,3 V (17,7 × 12,5 mm, Mini-560)
  - U3 : support 2x4 (2,54 mm) pour ESP-01S
  - J1 : 4 pastilles Ø3 mm pour le ventilateur 4 fils (V+, GND, TACH, PWM)

Toutes les cotes viennent des relevés du propriétaire (croquis) et de la
fiche ESP-01S. Exécuter avec le python système (module pcbnew de KiCad 6) :
    python3 hardware/generate_pcb.py

Produit : fan_controller.kicad_pcb, drc_report.txt, gerbers/, gerbers.zip,
docs/pcb_top.svg (rendu), docs/pcb_copper.svg (cuivre).
"""

import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------
# Géométrie (mm, origine = coin haut-gauche de la carte, y vers le bas)
# ---------------------------------------------------------------------------
BOARD_W, BOARD_H = 80.0, 30.0
OX, OY = 30.0, 30.0  # décalage sur la feuille KiCad

ESP_COLS = [56.19, 58.73, 61.27, 63.81]   # pas 2,54 mm
ESP_ROW_IN, ESP_ROW_OUT = 8.0, 10.54      # rangée intérieure (côté antenne) / extérieure

# (référence, nom_empreinte, [(pad, x, y, net, Øpastille, Øperçage)])
FOOTPRINTS = [
    ("U1", "PD_Trigger_USB-C_30x20", [
        ("GND", 28.0, 12.5, "GND",  2.8, 1.5),
        ("VCC", 28.0, 17.5, "VBUS", 2.8, 1.5),
    ]),
    ("U2", "Buck_Mini560_17.7x12.5", [
        ("IN-",  35.5, 10.75, "GND",  2.8, 1.5),
        ("IN+",  35.5, 19.25, "VBUS", 2.8, 1.5),
        ("OUT-", 50.2, 10.75, "GND",  2.8, 1.5),
        ("OUT+", 50.2, 19.25, "+3V3", 2.8, 1.5),
    ]),
    # ESP-01S vu de dessus, antenne vers le haut de la carte :
    #   rangée intérieure : GND GPIO2 GPIO0 RX ; rangée bord : TX CH_PD RST VCC
    ("U3", "ESP-01S_Socket_2x04_P2.54", [
        ("GND",   ESP_COLS[0], ESP_ROW_IN,  "GND",      1.7, 1.0),
        ("GPIO2", ESP_COLS[1], ESP_ROW_IN,  "FAN_PWM",  1.7, 1.0),
        ("GPIO0", ESP_COLS[2], ESP_ROW_IN,  None,       1.7, 1.0),
        ("RX",    ESP_COLS[3], ESP_ROW_IN,  "FAN_TACH", 1.7, 1.0),
        ("TX",    ESP_COLS[0], ESP_ROW_OUT, None,       1.7, 1.0),
        ("CH_PD", ESP_COLS[1], ESP_ROW_OUT, "+3V3",     1.7, 1.0),
        ("RST",   ESP_COLS[2], ESP_ROW_OUT, None,       1.7, 1.0),
        ("VCC",   ESP_COLS[3], ESP_ROW_OUT, "+3V3",     1.7, 1.0),
    ]),
    # Pastilles ventilateur : Ø3 mm demandé, perçage 1,3 mm (fil AWG 22-24)
    ("J1", "Fan_SolderPads_4x_D3.0", [
        ("PWM",  72.0,  6.0, "FAN_PWM",  3.0, 1.3),
        ("TACH", 72.0, 12.0, "FAN_TACH", 3.0, 1.3),
        ("GND",  72.0, 18.0, "GND",      3.0, 1.3),
        ("V+",   72.0, 24.0, "VBUS",     3.0, 1.3),
    ]),
]

MOUNT_HOLES = [(76.5, 3.5), (76.5, 26.5)]  # NPTH Ø3,2 (vis M3)

# (net, largeur, [points de la polyligne])
TRACKS = [
    ("GND",      1.0, [(28.0, 12.5), (35.5, 10.75)]),
    ("VBUS",     1.0, [(28.0, 17.5), (35.5, 19.25)]),
    ("VBUS",     1.0, [(35.5, 19.25), (35.5, 26.0), (70.0, 26.0), (72.0, 24.0)]),
    ("+3V3",     0.8, [(50.2, 19.25), (63.81, 19.25), (63.81, 10.54)]),
    ("+3V3",     0.5, [(58.73, 10.54), (58.73, 13.5), (63.81, 13.5)]),
    ("FAN_PWM",  0.5, [(58.73, 8.0), (58.73, 4.0), (70.0, 4.0), (72.0, 6.0)]),
    ("FAN_TACH", 0.5, [(63.81, 8.0), (67.0, 8.0), (72.0, 12.0)]),
]

# Rectangles de sérigraphie : (x1, y1, x2, y2, épaisseur)
SILK_RECTS = [
    (0.15, 5.0, 30.0, 25.0, 0.15),    # contour module PD
    (0.15, 5.0, 9.0, 25.0, 0.12),     # zone USB-C (connecteur au-dessus)
    (34.0, 8.75, 51.7, 21.25, 0.15),  # contour module buck
    (54.9, 6.7, 65.1, 11.84, 0.15),   # corps du support 2x4
    (52.9, 0.3, 67.1, 12.94, 0.12),   # gabarit ESP-01S enfiché (antenne hors carte)
]

# Textes : (texte, x, y, taille, rotation, justification h)
SILK_TEXTS = [
    ("PD TRIGGER 12V", 16.5, 2.6, 1.0, 0, "L"),
    ("USB-C", 4.5, 15.0, 1.2, 90, "C"),
    ("GND", 25.9, 12.5, 0.9, 0, "R"),
    ("VCC", 25.9, 17.5, 0.9, 0, "R"),
    ("BUCK 3V3", 40.0, 7.5, 0.9, 0, "L"),
    ("IN-", 37.7, 10.75, 0.8, 0, "L"),
    ("IN+", 37.7, 19.25, 0.8, 0, "L"),
    ("OUT-", 48.0, 10.75, 0.8, 0, "R"),
    ("OUT+", 48.0, 19.25, 0.8, 0, "R"),
    ("ESP-01S", 60.9, 16.9, 0.9, 0, "L"),
    ("ANT", 60.0, 2.0, 0.8, 0, "C"),
    ("GND", ESP_COLS[0], 4.7, 0.7, 90, "C"),
    ("IO2", ESP_COLS[1], 4.7, 0.7, 90, "C"),
    ("IO0", ESP_COLS[2], 4.7, 0.7, 90, "C"),
    ("RX",  ESP_COLS[3], 4.7, 0.7, 90, "C"),
    ("TX",  ESP_COLS[0], 14.3, 0.7, 90, "C"),
    ("EN",  ESP_COLS[1], 14.3, 0.7, 90, "C"),
    ("RST", ESP_COLS[2], 14.3, 0.7, 90, "C"),
    ("VCC", ESP_COLS[3], 14.3, 0.7, 90, "C"),
    ("PWM", 74.0, 6.0, 0.9, 0, "L"),
    ("TACH", 74.0, 12.0, 0.9, 0, "L"),
    ("GND", 74.0, 18.0, 0.9, 0, "L"),
    ("V+", 74.0, 24.0, 0.9, 0, "L"),
    ("FAN", 77.8, 15.0, 1.0, 90, "C"),
    ("FAN CONTROLLER v1.0", 44.0, 28.5, 1.1, 0, "C"),
]

REF_POS = {  # position des références (x, y, rotation)
    "U1": (2.2, 2.6, 0), "U2": (35.2, 7.5, 0),
    "U3": (54.5, 16.9, 0), "J1": (77.8, 8.5, 90),
}

NETS = ["GND", "VBUS", "+3V3", "FAN_PWM", "FAN_TACH"]


def build_board():
    import pcbnew

    mm = pcbnew.FromMM

    def P(x, y):
        return pcbnew.wxPointMM(float(x + OX), float(y + OY))

    out = os.path.join(HERE, "fan_controller.kicad_pcb")
    board = pcbnew.NewBoard(out)  # BOARD() nu (sans projet) segfaulte en KiCad 6
    board.SetCopperLayerCount(2)

    tb = board.GetTitleBlock()
    tb.SetTitle("Fan Controller - carte porteuse ESP-01S / USB-C PD")
    tb.SetDate("2026-07-15")
    tb.SetRevision("v1.0")

    bds = board.GetDesignSettings()
    bds.m_CopperEdgeClearance = mm(0.3)
    try:
        bds.GetNetClasses().GetDefault().SetClearance(mm(0.2))
    except Exception:
        pass

    # --- Nets ---
    nets = {}
    for name in NETS:
        ni = pcbnew.NETINFO_ITEM(board, name)
        board.Add(ni)
        nets[name] = ni

    # --- Contour de carte ---
    corners = [(0, 0), (BOARD_W, 0), (BOARD_W, BOARD_H), (0, BOARD_H)]
    for i in range(4):
        seg = pcbnew.PCB_SHAPE(board)
        seg.SetStart(P(*corners[i]))
        seg.SetEnd(P(*corners[(i + 1) % 4]))
        seg.SetLayer(pcbnew.Edge_Cuts)
        seg.SetWidth(mm(0.1))
        board.Add(seg)

    # --- Empreintes ---
    for ref, fpname, pads in FOOTPRINTS:
        fp = pcbnew.FOOTPRINT(board)
        fp.SetFPID(pcbnew.LIB_ID("fan_controller", fpname))
        board.Add(fp)
        cx = sum(p[1] for p in pads) / len(pads)
        cy = sum(p[2] for p in pads) / len(pads)
        fp.SetPosition(P(cx, cy))
        fp.SetReference(ref)
        fp.SetValue(fpname)
        fp.Value().SetVisible(False)
        rx, ry, rrot = REF_POS[ref]
        fp.Reference().SetPosition(P(rx, ry))
        fp.Reference().SetTextSize(pcbnew.wxSizeMM(0.9, 0.9))
        fp.Reference().SetTextThickness(mm(0.15))
        if rrot:
            fp.Reference().SetTextAngle(rrot * 10)

        for pname, x, y, net, dia, drill in pads:
            pad = pcbnew.PAD(fp)
            pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
            pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
            pad.SetLayerSet(pcbnew.PAD.PTHMask())
            pad.SetSize(pcbnew.wxSizeMM(dia, dia))
            pad.SetDrillSize(pcbnew.wxSizeMM(drill, drill))
            pad.SetName(pname)
            fp.Add(pad)
            pad.SetPosition(P(x, y))
            pad.SetLocalCoord()
            if net:
                pad.SetNetCode(nets[net].GetNetCode())

    # --- Trous de fixation (NPTH M3) ---
    for i, (x, y) in enumerate(MOUNT_HOLES, 1):
        fp = pcbnew.FOOTPRINT(board)
        fp.SetFPID(pcbnew.LIB_ID("fan_controller", "MountingHole_3.2mm_M3"))
        board.Add(fp)
        fp.SetPosition(P(x, y))
        fp.SetReference("H%d" % i)
        fp.Reference().SetVisible(False)
        fp.SetValue("M3")
        fp.Value().SetVisible(False)
        pad = pcbnew.PAD(fp)
        pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
        pad.SetAttribute(pcbnew.PAD_ATTRIB_NPTH)
        pad.SetLayerSet(pcbnew.PAD.UnplatedHoleMask())
        pad.SetSize(pcbnew.wxSizeMM(3.2, 3.2))
        pad.SetDrillSize(pcbnew.wxSizeMM(3.2, 3.2))
        pad.SetName("")
        fp.Add(pad)
        pad.SetPosition(P(x, y))
        pad.SetLocalCoord()

    # --- Pistes (F.Cu) ---
    for net, width, points in TRACKS:
        for a, b in zip(points, points[1:]):
            t = pcbnew.PCB_TRACK(board)
            t.SetStart(P(*a))
            t.SetEnd(P(*b))
            t.SetWidth(mm(width))
            t.SetLayer(pcbnew.F_Cu)
            t.SetNetCode(nets[net].GetNetCode())
            board.Add(t)

    # --- Plan de masse (B.Cu) ---
    zone = pcbnew.ZONE(board)
    zone.SetLayer(pcbnew.B_Cu)
    zone.SetNetCode(nets["GND"].GetNetCode())
    outline = zone.Outline()
    outline.NewOutline()
    m = 0.4
    for x, y in [(m, m), (BOARD_W - m, m), (BOARD_W - m, BOARD_H - m), (m, BOARD_H - m)]:
        outline.Append(mm(x + OX), mm(y + OY))
    zone.SetLocalClearance(mm(0.3))
    zone.SetMinThickness(mm(0.25))
    zone.SetThermalReliefGap(mm(0.5))
    try:
        zone.SetThermalReliefCopperBridge(mm(0.5))
    except AttributeError:
        zone.SetThermalReliefSpokeWidth(mm(0.5))
    board.Add(zone)

    # --- Sérigraphie ---
    for x1, y1, x2, y2, w in SILK_RECTS:
        for a, b in [((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)),
                     ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))]:
            seg = pcbnew.PCB_SHAPE(board)
            seg.SetStart(P(*a))
            seg.SetEnd(P(*b))
            seg.SetLayer(pcbnew.F_SilkS)
            seg.SetWidth(mm(w))
            board.Add(seg)

    just = {"L": pcbnew.GR_TEXT_HJUSTIFY_LEFT, "R": pcbnew.GR_TEXT_HJUSTIFY_RIGHT,
            "C": pcbnew.GR_TEXT_HJUSTIFY_CENTER}
    for text, x, y, size, rot, hj in SILK_TEXTS:
        t = pcbnew.PCB_TEXT(board)
        t.SetText(text)
        t.SetPosition(P(x, y))
        t.SetLayer(pcbnew.F_SilkS)
        t.SetTextSize(pcbnew.wxSizeMM(size, size))
        t.SetTextThickness(mm(max(0.12, size * 0.16)))
        if rot:
            t.SetTextAngle(rot * 10)
        t.SetHorizJustify(just[hj])
        board.Add(t)

    # Flèche antenne (au-dessus du support ESP)
    for a, b in [((60.0, 0.6), (59.5, 1.0)), ((60.0, 0.6), (60.5, 1.0))]:
        seg = pcbnew.PCB_SHAPE(board)
        seg.SetStart(P(*a))
        seg.SetEnd(P(*b))
        seg.SetLayer(pcbnew.F_SilkS)
        seg.SetWidth(mm(0.15))
        board.Add(seg)

    # --- Sauvegarde puis rechargement : le ZONE_FILLER de KiCad 6 ne
    # produit un remplissage persistant que sur une carte chargée du disque.
    pcbnew.SaveBoard(out, board)
    board = pcbnew.LoadBoard(out)
    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())
    pcbnew.SaveBoard(out, board)
    print("PCB écrit :", out)

    # --- DRC ---
    drc_path = os.path.join(HERE, "drc_report.txt")
    pcbnew.WriteDRCReport(board, drc_path, pcbnew.EDA_UNITS_MILLIMETRES, True)
    print("Rapport DRC :", drc_path)

    # --- Gerbers ---
    gerber_dir = os.path.join(HERE, "gerbers")
    shutil.rmtree(gerber_dir, ignore_errors=True)
    os.makedirs(gerber_dir, exist_ok=True)
    pctl = pcbnew.PLOT_CONTROLLER(board)
    popt = pctl.GetPlotOptions()
    popt.SetOutputDirectory(gerber_dir)
    popt.SetPlotFrameRef(False)
    popt.SetAutoScale(False)
    popt.SetScale(1)
    popt.SetMirror(False)
    popt.SetUseGerberAttributes(True)
    popt.SetUseGerberProtelExtensions(False)
    popt.SetCreateGerberJobFile(False)
    popt.SetSubtractMaskFromSilk(True)
    popt.SetPlotReference(True)
    popt.SetPlotValue(False)
    for layer, name in [
        (pcbnew.F_Cu, "F_Cu"), (pcbnew.B_Cu, "B_Cu"),
        (pcbnew.F_SilkS, "F_Silkscreen"), (pcbnew.B_SilkS, "B_Silkscreen"),
        (pcbnew.F_Mask, "F_Mask"), (pcbnew.B_Mask, "B_Mask"),
        (pcbnew.Edge_Cuts, "Edge_Cuts"),
    ]:
        pctl.SetLayer(layer)
        pctl.OpenPlotfile(name, pcbnew.PLOT_FORMAT_GERBER, name)
        pctl.PlotLayer()
    pctl.ClosePlot()

    ew = pcbnew.EXCELLON_WRITER(board)
    ew.SetOptions(False, False, pcbnew.wxPoint(0, 0), True)
    ew.SetFormat(True)
    ew.CreateDrillandMapFilesSet(gerber_dir, True, False)

    zip_base = os.path.join(HERE, "gerbers_fan_controller")
    shutil.make_archive(zip_base, "zip", gerber_dir)
    print("Gerbers :", gerber_dir, "+", zip_base + ".zip")

    # --- Rattache le schéma racine au projet (SaveBoard réécrit le .kicad_pro) ---
    import json
    pro = os.path.join(HERE, "fan_controller.kicad_pro")
    if os.path.exists(pro):
        with open(pro) as f:
            d = json.load(f)
        d["sheets"] = [["a1b2c3d4-0001-4a5b-8c6d-1234567890ab", ""]]
        with open(pro, "w") as f:
            json.dump(d, f, indent=2)
        print("Projet mis à jour :", pro)


# ---------------------------------------------------------------------------
# Rendu SVG (documentation d'assemblage, indépendant de KiCad)
# ---------------------------------------------------------------------------
S = 12  # px / mm


def _sx(x):
    return (x + 4) * S


def _sy(y):
    return (y + 16) * S  # marge haute large : l'ESP-01S déborde au-dessus de la carte


def svg_header(w, h):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" '
            'font-family="Helvetica,Arial,sans-serif">'
            % (int((w + 8) * S), int((h + 20) * S)))


def render_svgs():
    docs = os.path.join(HERE, "docs")
    os.makedirs(docs, exist_ok=True)

    def pads_svg(gold="#e6c34a", hole="#241a2e"):
        parts = []
        for _ref, _name, pads in FOOTPRINTS:
            for pname, x, y, _net, dia, drill in pads:
                parts.append('<circle cx="%g" cy="%g" r="%g" fill="%s"/>'
                             % (_sx(x), _sy(y), dia / 2 * S, gold))
                parts.append('<circle cx="%g" cy="%g" r="%g" fill="%s"/>'
                             % (_sx(x), _sy(y), drill / 2 * S, hole))
        for x, y in MOUNT_HOLES:
            parts.append('<circle cx="%g" cy="%g" r="%g" fill="%s" stroke="#9a8fb0" '
                         'stroke-width="2"/>' % (_sx(x), _sy(y), 1.6 * S, hole))
        return "".join(parts)

    def tracks_svg(color, extra_opacity=1.0):
        parts = []
        for _net, w, pts in TRACKS:
            d = "M " + " L ".join("%g %g" % (_sx(x), _sy(y)) for x, y in pts)
            parts.append('<path d="%s" stroke="%s" stroke-width="%g" fill="none" '
                         'stroke-linecap="round" stroke-linejoin="round" opacity="%g"/>'
                         % (d, color, w * S, extra_opacity))
        return "".join(parts)

    def texts_svg(color="#f2ecff"):
        parts = []
        anchor = {"L": "start", "R": "end", "C": "middle"}
        for text, x, y, size, rot, hj in SILK_TEXTS:
            tr = (' transform="rotate(-90 %g %g)"' % (_sx(x), _sy(y))) if rot else ""
            parts.append('<text x="%g" y="%g" font-size="%g" fill="%s" '
                         'text-anchor="%s" dominant-baseline="middle"%s>%s</text>'
                         % (_sx(x), _sy(y), size * S * 1.1, color, anchor[hj], tr,
                            text.replace("&", "&amp;").replace("<", "&lt;")))
        for x1, y1, x2, y2, w in SILK_RECTS:
            parts.append('<rect x="%g" y="%g" width="%g" height="%g" fill="none" '
                         'stroke="%s" stroke-width="%g"/>'
                         % (_sx(x1), _sy(y1), (x2 - x1) * S, (y2 - y1) * S, color, w * S))
        return "".join(parts)

    board_rect = ('<rect x="%g" y="%g" width="%g" height="%g" rx="8" fill="%%s" '
                  'stroke="#1c1428" stroke-width="3"/>'
                  % (_sx(0), _sy(0), BOARD_W * S, BOARD_H * S))

    # --- Vue "assemblage" : carte + modules fantômes ---
    ghosts = [
        (0, 5, 30, 25, "Module trigger USB-C PD", "above"),
        (34, 8.75, 51.7, 21.25, "Module buck 3V3", "below"),
        (52.9, -11.8, 67.1, 12.94, "ESP-01S (antenne hors carte)", "above"),
    ]
    g_parts = []
    for x1, y1, x2, y2, label, side in ghosts:
        g_parts.append('<rect x="%g" y="%g" width="%g" height="%g" fill="#ffffff" '
                       'fill-opacity="0.13" stroke="#ffffff" stroke-opacity="0.75" '
                       'stroke-width="2" stroke-dasharray="10 6" rx="4"/>'
                       % (_sx(x1), _sy(y1), (x2 - x1) * S, (y2 - y1) * S))
        ly = _sy(y1) - 6 if side == "above" else _sy(y2) + 1.2 * S
        g_parts.append('<text x="%g" y="%g" font-size="%g" fill="#ffffff" '
                       'fill-opacity="0.9" text-anchor="middle" font-weight="bold">%s</text>'
                       % (_sx((x1 + x2) / 2), ly, 1.15 * S, label))

    top = [svg_header(BOARD_W, BOARD_H + 4),
           '<rect width="100%" height="100%" fill="#14101c"/>',
           board_rect % "#4a2d6b",
           tracks_svg("#7e57c2", 0.9),
           pads_svg(),
           texts_svg(),
           "".join(g_parts),
           '</svg>']
    with open(os.path.join(docs, "pcb_top.svg"), "w") as f:
        f.write("".join(top))

    # --- Vue cuivre (F.Cu rouge / B.Cu bleu) ---
    zone_rect = ('<rect x="%g" y="%g" width="%g" height="%g" fill="#3949ab" '
                 'opacity="0.55" rx="4"/>'
                 % (_sx(0.4), _sy(0.4), (BOARD_W - 0.8) * S, (BOARD_H - 0.8) * S))
    copper = [svg_header(BOARD_W, BOARD_H + 4),
              '<rect width="100%" height="100%" fill="#101014"/>',
              board_rect % "#1b1b22",
              zone_rect,
              tracks_svg("#e53935"),
              pads_svg("#f5d76e"),
              texts_svg("#cfd8dc"),
              '</svg>']
    with open(os.path.join(docs, "pcb_copper.svg"), "w") as f:
        f.write("".join(copper))
    print("Rendus SVG :", docs)


if __name__ == "__main__":
    render_svgs()
    try:
        build_board()
    except ImportError:
        print("pcbnew introuvable - rendus SVG seulement", file=sys.stderr)
        sys.exit(1)
