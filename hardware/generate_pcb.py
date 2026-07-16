#!/usr/bin/env python3
"""Génère le PCB KiCad du contrôleur de ventilateur (carte porteuse).

Carte 98,5 × 20 mm (largeur limitée à 20 mm) accueillant, de gauche à droite :
  - U1 : trigger USB-C PD (30 × 20 mm, pleine largeur, réglé sur 12 V)
  - U2 : buck DC-DC 5-30 V -> 3,3 V (17,7 × 12,5 mm, Mini-560)
  - U3 : support 2x4 pour ESP-01S monté À PLAT, antenne vers la droite
         (aucun débord) au-dessus d'une zone interdite de cuivre
  - J1 : embase ventilateur PC 4 broches À L'EXTRÉMITÉ droite de la carte,
         à l'opposé de l'USB-C (Molex 47053, empreinte officielle KiCad) —
         broche 1 GND, 2 +12 V, 3 tachymètre, 4 PWM (spéc. Intel) ; les
         signaux contournent la zone antenne par les bandes nord et sud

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
BOARD_W, BOARD_H = 98.5, 20.0
OX, OY = 30.0, 30.0  # décalage sur la feuille KiCad

# Zone interdite de cuivre (les deux faces) sous l'antenne PCB de l'ESP-01S
ANT_KEEPOUT = (78.5, 2.6, 89.0, 17.0)

# Support ESP-01S : module à plat, antenne vers +x (droite).
# Vu de dessus : colonne ouest (x0) = TX, CH_PD, RST, VCC (nord -> sud) ;
# colonne est (x0+2,54) = GND, GPIO2, GPIO0, RX. Corps : x [62.6, 87.35].
ESP_X0 = 65.0
ESP_ROWS = [6.19, 8.73, 11.27, 13.81]   # pas 2,54 mm, centré sur y=10

# Embase ventilateur : tout au bout de la carte, broches alignées le long
# de y, broche 1 au sud, mur de détrompage côté est (le levier du clip
# donne sur l'extrémité de la carte, rien ne le gêne).
FAN_X, FAN_Y1 = 94.2, 13.81  # position de la broche 1

# (référence, nom_empreinte, [(pad, x, y, net, Øpastille, Øperçage)])
FOOTPRINTS = [
    ("U1", "PD_Trigger_USB-C_30x20", [
        ("GND", 28.0, 7.5,  "GND",  2.8, 1.5),
        ("VCC", 28.0, 12.5, "VBUS", 2.8, 1.5),
    ]),
    ("U2", "Buck_Mini560_17.7x12.5", [
        ("IN-",  35.5, 5.75,  "GND",  2.8, 1.5),
        ("IN+",  35.5, 14.25, "VBUS", 2.8, 1.5),
        ("OUT-", 50.2, 5.75,  "GND",  2.8, 1.5),
        ("OUT+", 50.2, 14.25, "+3V3", 2.8, 1.5),
    ]),
    # Emplacement optionnel : pull-up tachy externe 10k (axiale, pas 7,62 mm)
    # si le pull-up interne de l'ESP ne suffit pas (câble long, RPM instables).
    ("R1", "R_Axial_P7.62mm_Option", [
        ("1", 53.6,  16.6, "+3V3",     1.8, 0.9),
        ("2", 61.22, 16.6, "FAN_TACH", 1.8, 0.9),
    ]),
    ("U3", "ESP-01S_Socket_2x04_P2.54", [
        ("TX",    ESP_X0, ESP_ROWS[0], None,       1.7, 1.0),
        ("CH_PD", ESP_X0, ESP_ROWS[1], "+3V3",     1.7, 1.0),
        ("RST",   ESP_X0, ESP_ROWS[2], None,       1.7, 1.0),
        ("VCC",   ESP_X0, ESP_ROWS[3], "+3V3",     1.7, 1.0),
        ("GND",   ESP_X0 + 2.54, ESP_ROWS[0], "GND",      1.7, 1.0),
        ("GPIO2", ESP_X0 + 2.54, ESP_ROWS[1], "FAN_PWM",  1.7, 1.0),
        ("GPIO0", ESP_X0 + 2.54, ESP_ROWS[2], None,       1.7, 1.0),
        ("RX",    ESP_X0 + 2.54, ESP_ROWS[3], "FAN_TACH", 1.7, 1.0),
    ]),
]

# Embase ventilateur (empreinte système KiCad, brochage spéc. Intel 4 fils)
FAN_LIB = "/usr/share/kicad/footprints/Connector.pretty"
FAN_FP = "FanPinHeader_1x04_P2.54mm_Vertical"
FAN_NETS = {"1": "GND", "2": "VBUS", "3": "FAN_TACH", "4": "FAN_PWM"}

MOUNT_HOLES = [(57.0, 10.0)]  # NPTH Ø3,2 (vis M3), entre le buck et l'ESP

# (net, largeur, couche, [points de la polyligne])
# Les liaisons vers J1 contournent la zone antenne : +12 V et tachymètre
# par la bande sud, PWM par la bande nord. Aucun croisement : tout en F.Cu.
TRACKS = [
    ("GND",      1.0, "F", [(28.0, 7.5), (35.5, 5.75)]),
    ("VBUS",     1.0, "F", [(28.0, 12.5), (35.5, 14.25)]),
    ("VBUS",     0.8, "F", [(35.5, 14.25), (35.5, 18.6), (97.5, 18.6),
                            (97.5, 11.27), (94.2, 11.27)]),
    ("+3V3",     0.8, "F", [(50.2, 14.25), (52.4, 14.25), (52.4, 2.5),
                            (62.0, 2.5), (62.0, 13.81), (65.0, 13.81)]),
    ("+3V3",     0.5, "F", [(62.0, 8.73), (65.0, 8.73)]),
    ("FAN_TACH", 0.5, "F", [(67.54, 13.81), (70.8, 13.81), (70.8, 17.6),
                            (89.3, 17.6), (89.3, 7.5), (93.0, 7.5),
                            (94.2, 8.73)]),
    ("FAN_PWM",  0.5, "F", [(67.54, 8.73), (70.3, 8.73), (70.3, 1.4),
                            (94.2, 1.4), (94.2, 6.19)]),
    # Raccordement de l'emplacement R1 (pull-up tachy optionnel)
    ("+3V3",     0.5, "F", [(52.4, 14.25), (52.4, 16.6), (53.6, 16.6)]),
    ("FAN_TACH", 0.5, "F", [(61.22, 16.6), (70.8, 16.6)]),
]

# Rectangles de sérigraphie : (x1, y1, x2, y2, épaisseur)
SILK_RECTS = [
    (0.3, 0.3, 30.0, 19.7, 0.15),      # contour module PD (pleine largeur)
    (0.3, 0.3, 9.0, 19.7, 0.12),       # zone USB-C (connecteur au-dessus)
    (34.0, 3.75, 51.7, 16.25, 0.15),   # contour module buck
    (63.2, 4.4, 69.34, 15.6, 0.15),    # corps du support 2x4
    (62.6, 2.85, 87.35, 17.15, 0.12),  # gabarit ESP-01S à plat (antenne à droite)
    (54.6, 15.8, 60.2, 17.4, 0.12),    # corps de R1 (pull-up optionnel)
]

# Textes : (texte, x, y, taille, rotation, justification h)
SILK_TEXTS = [
    ("PD TRIGGER 12V", 15.0, 2.5, 0.9, 0, "C"),
    ("USB-C", 4.6, 10.0, 1.1, 90, "C"),
    ("GND", 25.9, 7.5, 0.9, 0, "R"),
    ("VCC", 25.9, 12.5, 0.9, 0, "R"),
    ("BUCK 3V3", 40.0, 2.2, 0.9, 0, "L"),
    ("IN-", 37.7, 5.75, 0.8, 0, "L"),
    ("IN+", 37.7, 14.25, 0.8, 0, "L"),
    ("OUT-", 48.0, 5.75, 0.8, 0, "R"),
    ("OUT+", 48.0, 14.25, 0.8, 0, "R"),
    # Embase ventilateur : connecteur détrompé, on ne marque que les broches
    # 1 et 4 (brochage Intel : 1=GND, 2=+12V, 3=TACH, 4=PWM)
    ("1", 90.2, 13.81, 0.7, 0, "C"),
    ("4", 90.2, 6.19, 0.7, 0, "C"),
    # Support ESP : "colonne ouest / colonne est" pour chaque rangée
    ("TX/GND", 69.7, 6.19, 0.7, 0, "L"),
    ("EN/IO2", 69.7, 8.73, 0.7, 0, "L"),
    ("RST/IO0", 69.7, 11.27, 0.7, 0, "L"),
    ("VCC/RX", 69.7, 13.81, 0.7, 0, "L"),
    ("ANT", 84.0, 10.0, 1.0, 0, "C"),
    ("ESP-01S", 66.2, 18.7, 0.9, 0, "L"),
    ("M3", 57.0, 13.4, 0.7, 0, "C"),
    ("10k", 57.6, 15.1, 0.7, 0, "L"),
    ("FAN CONTROLLER v1.3", 42.8, 18.8, 1.0, 0, "C"),
]

REF_POS = {  # position des références (x, y, rotation)
    "U1": (1.8, 2.5, 0), "U2": (35.8, 2.2, 0),
    "U3": (64.2, 18.7, 0), "J1": (94.2, 17.3, 0),
    "R1": (55.6, 15.1, 0),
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
    tb.SetDate("2026-07-16")
    tb.SetRevision("v1.3")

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

    # --- Empreintes sur mesure ---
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

    # --- Embase ventilateur (empreinte officielle KiCad) ---
    fan = pcbnew.FootprintLoad(FAN_LIB, FAN_FP)
    if fan is None:
        raise RuntimeError("Empreinte %s introuvable dans %s" % (FAN_FP, FAN_LIB))
    board.Add(fan)
    fan.SetReference("J1")
    fan.SetValue("Embase ventilateur 4 broches")
    fan.Value().SetVisible(False)
    fan.SetPosition(P(FAN_X, FAN_Y1))  # l'origine de l'empreinte est la broche 1
    # Broche 1 au sud, rangée vers le nord, mur de détrompage à l'est :
    # le levier du clip du ventilateur donne sur l'extrémité de la carte.
    fan.SetOrientationDegrees(90)
    p1 = fan.FindPadByNumber("1")
    p4 = fan.FindPadByNumber("4")
    if p4.GetPosition().y > p1.GetPosition().y:
        fan.SetOrientationDegrees(270)
    for pad in fan.Pads():
        name = str(pad.GetName())
        if name in FAN_NETS:
            pad.SetNetCode(nets[FAN_NETS[name]].GetNetCode())
    rx, ry, _ = REF_POS["J1"]
    fan.Reference().SetPosition(P(rx, ry))
    fan.Reference().SetTextSize(pcbnew.wxSizeMM(0.9, 0.9))
    fan.Reference().SetTextThickness(mm(0.15))
    fan.Reference().SetTextAngle(0)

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

    # --- Pistes ---
    layers = {"F": pcbnew.F_Cu, "B": pcbnew.B_Cu}
    for net, width, layer, points in TRACKS:
        for a, b in zip(points, points[1:]):
            t = pcbnew.PCB_TRACK(board)
            t.SetStart(P(*a))
            t.SetEnd(P(*b))
            t.SetWidth(mm(width))
            t.SetLayer(layers[layer])
            t.SetNetCode(nets[net].GetNetCode())
            board.Add(t)

    # --- Zone interdite de cuivre sous l'antenne (les deux faces) ---
    ka = pcbnew.ZONE(board)
    ka.SetIsRuleArea(True)
    ka.SetDoNotAllowCopperPour(True)
    ka.SetDoNotAllowTracks(False)
    ka.SetDoNotAllowVias(False)
    ls = pcbnew.LSET()
    ls.AddLayer(pcbnew.F_Cu)
    ls.AddLayer(pcbnew.B_Cu)
    ka.SetLayerSet(ls)
    ko = ka.Outline()
    ko.NewOutline()
    kx1, ky1, kx2, ky2 = ANT_KEEPOUT
    for x, y in [(kx1, ky1), (kx2, ky1), (kx2, ky2), (kx1, ky2)]:
        ko.Append(mm(x + OX), mm(y + OY))
    board.Add(ka)

    # --- Plan de masse (B.Cu) pleine carte, troué par la zone interdite ---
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

# Broches de l'embase ventilateur pour le rendu (broche 1 en premier)
FAN_PADS_RENDER = [(FAN_X, FAN_Y1 - i * 2.54) for i in range(4)]
FAN_BODY = (91.0, 4.46, 98.0, 15.56)   # x1, y1, x2, y2 (mur côté x2)
FAN_PEG = (92.04, 8.73)                # ergot de centrage (NPTH 1,1 mm)


def _sx(x):
    return (x + 4) * S


def _sy(y):
    return (y + 8) * S


def svg_header(w, h):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" '
            'font-family="Helvetica,Arial,sans-serif">'
            % (int((w + 8) * S), int((h + 14) * S)))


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
        # Embase ventilateur : corps, mur de détrompage, 4 broches, ergot
        x1, y1, x2, y2 = FAN_BODY
        parts.append('<rect x="%g" y="%g" width="%g" height="%g" rx="3" '
                     'fill="#2d2438" stroke="#9a8fb0" stroke-width="1.5"/>'
                     % (_sx(x1), _sy(y1), (x2 - x1) * S, (y2 - y1) * S))
        parts.append('<line x1="%g" y1="%g" x2="%g" y2="%g" stroke="#9a8fb0" '
                     'stroke-width="4"/>'
                     % (_sx(x2) - 3, _sy(y1) + 3, _sx(x2) - 3, _sy(y2) - 3))
        for i, (x, y) in enumerate(FAN_PADS_RENDER):
            parts.append('<circle cx="%g" cy="%g" r="%g" fill="%s"/>'
                         % (_sx(x), _sy(y), 1.0 * S, gold))
            parts.append('<circle cx="%g" cy="%g" r="%g" fill="%s"/>'
                         % (_sx(x), _sy(y), 0.5 * S, hole))
            if i == 0:
                parts.append('<text x="%g" y="%g" font-size="%g" fill="#f2ecff" '
                             'text-anchor="middle">1</text>'
                             % (_sx(x) - 1.9 * S, _sy(y) + 4, 0.9 * S))
        parts.append('<circle cx="%g" cy="%g" r="%g" fill="%s"/>'
                     % (_sx(FAN_PEG[0]), _sy(FAN_PEG[1]), 0.55 * S, hole))
        for x, y in MOUNT_HOLES:
            parts.append('<circle cx="%g" cy="%g" r="%g" fill="%s" stroke="#9a8fb0" '
                         'stroke-width="2"/>' % (_sx(x), _sy(y), 1.6 * S, hole))
        return "".join(parts)

    def tracks_svg(color_f, color_b, extra_opacity=1.0):
        parts = []
        for _net, w, layer, pts in TRACKS:
            d = "M " + " L ".join("%g %g" % (_sx(x), _sy(y)) for x, y in pts)
            color = color_f if layer == "F" else color_b
            dash = "" if layer == "F" else ' stroke-dasharray="8 5"'
            parts.append('<path d="%s" stroke="%s" stroke-width="%g" fill="none" '
                         'stroke-linecap="round" stroke-linejoin="round" '
                         'opacity="%g"%s/>'
                         % (d, color, w * S, extra_opacity, dash))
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

    board_rect = ('<rect x="%g" y="%g" width="%g" height="%g" rx="6" fill="%%s" '
                  'stroke="#1c1428" stroke-width="3"/>'
                  % (_sx(0), _sy(0), BOARD_W * S, BOARD_H * S))

    # --- Vue "assemblage" : carte + modules fantômes ---
    ghosts = [
        (0, 0, 30, 20, "Module trigger USB-C PD", "above"),
        (34, 3.75, 51.7, 16.25, "Module buck 3V3", "below"),
        (62.6, 2.85, 87.35, 17.15, "ESP-01S à plat (antenne à droite)", "above"),
        (91.0, 4.46, 98.0, 15.56, "Embase ventilo", "below"),
    ]
    g_parts = []
    for x1, y1, x2, y2, label, side in ghosts:
        g_parts.append('<rect x="%g" y="%g" width="%g" height="%g" fill="#ffffff" '
                       'fill-opacity="0.13" stroke="#ffffff" stroke-opacity="0.75" '
                       'stroke-width="2" stroke-dasharray="10 6" rx="4"/>'
                       % (_sx(x1), _sy(y1), (x2 - x1) * S, (y2 - y1) * S))
        ly = _sy(y1) - 8 if side == "above" else _sy(y2) + 1.4 * S
        g_parts.append('<text x="%g" y="%g" font-size="%g" fill="#ffffff" '
                       'fill-opacity="0.9" text-anchor="middle" font-weight="bold">%s</text>'
                       % (_sx((x1 + x2) / 2), ly, 1.15 * S, label))

    kx1, ky1, kx2, ky2 = ANT_KEEPOUT
    ant_shade = ('<rect x="%g" y="%g" width="%g" height="%g" rx="4" fill="#3d2559" '
                 'stroke="none"/>'
                 % (_sx(kx1), _sy(ky1), (kx2 - kx1) * S, (ky2 - ky1) * S))

    top = [svg_header(BOARD_W, BOARD_H + 4),
           '<rect width="100%" height="100%" fill="#14101c"/>',
           board_rect % "#4a2d6b",
           ant_shade,
           tracks_svg("#7e57c2", "#584a7a", 0.9),
           pads_svg(),
           texts_svg(),
           "".join(g_parts),
           '</svg>']
    with open(os.path.join(docs, "pcb_top.svg"), "w") as f:
        f.write("".join(top))

    # --- Vue cuivre (F.Cu rouge / B.Cu bleu, zone trouée sous l'antenne) ---
    zone_rect = ('<rect x="%g" y="%g" width="%g" height="%g" fill="#3949ab" '
                 'opacity="0.55" rx="4"/>'
                 % (_sx(0.4), _sy(0.4), (BOARD_W - 0.8) * S, (BOARD_H - 0.8) * S))
    zone_hole = ('<rect x="%g" y="%g" width="%g" height="%g" rx="4" fill="#1b1b22"/>'
                 % (_sx(kx1), _sy(ky1), (kx2 - kx1) * S, (ky2 - ky1) * S))
    copper = [svg_header(BOARD_W, BOARD_H + 4),
              '<rect width="100%" height="100%" fill="#101014"/>',
              board_rect % "#1b1b22",
              zone_rect,
              zone_hole,
              tracks_svg("#e53935", "#42a5f5"),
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
