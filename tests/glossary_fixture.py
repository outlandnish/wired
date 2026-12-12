"""Hand-labelled symbol positions on the BRZ manual's glossary (section E, pp. 18-19).

The glossary's text uses a font with no readable character map, so titles can't be matched automatically;
these points (PDF points, symbol centres) were read off the rendered pages. Each recogniser must find its
symbols here, and nothing else.
"""
G = 0.96  # 75-dpi render pixels -> PDF points
GLOSSARY = {
    18: {
        "battery": (90, 100), "capacitor": (90, 160), "cigarette lighter": (90, 240),
        "circuit breaker": (90, 310), "diode": (90, 383), "zener diode": (90, 465), "photodiode": (90, 535),
        "distributor": (90, 610), "fuse": (90, 675), "fusible link (medium)": (90, 715),
        "fusible link (high)": (90, 752), "ground": (355, 95), "headlight single": (345, 170),
        "headlight double": (345, 235), "horn": (355, 310), "ignition coil": (355, 385), "light": (355, 460),
        "led": (355, 535), "meter analog": (355, 610), "meter digital": (355, 685), "motor": (355, 755),
    },
    19: {
        "relay normally closed": (60, 100), "relay normally open": (60, 165), "relay double throw": (60, 230),
        "resistor": (80, 302), "resistor tapped": (85, 377), "resistor variable": (80, 452),
        "thermistor": (85, 520), "speed sensor": (75, 595), "short pin": (80, 690), "solenoid": (80, 765),
        "speaker": (355, 90), "switch normally open": (340, 180), "switch normally closed": (340, 225),
        "switch double throw": (340, 300), "ignition switch": (350, 400), "wiper park switch": (330, 480),
        "transistor": (340, 570), "wires not connected": (350, 660), "wires spliced": (350, 740),
    },
}
GLOSSARY = {p: {k: (x * G, y * G) for k, (x, y) in v.items()} for p, v in GLOSSARY.items()}


def label_at(page, pt, within=40.0):
    best = min(GLOSSARY[page].items(), key=lambda kv: (kv[1][0] - pt[0]) ** 2 + (kv[1][1] - pt[1]) ** 2)
    d = ((best[1][0] - pt[0]) ** 2 + (best[1][1] - pt[1]) ** 2) ** 0.5
    return best[0] if d <= within else None
