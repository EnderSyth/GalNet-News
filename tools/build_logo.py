"""Build the orbital G, header logos and app icons with python tools/build_logo.py.

The lettering uses outlines so the headers need no fonts. The PNG and Windows
icon also require Pillow and Edge, or set GALNET_CHROMIUM to a Chromium executable.
"""
import io
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "design/logo"
CHROMIUM = os.getenv("GALNET_CHROMIUM", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
DARK = dict(ink="#edf4ff", orbit="#88ceff", star="#ffc23d")
LIGHT = dict(ink="#22344a", orbit="#1668b0", star="#d98a00")
TILE = "#0b1422"


def mark(color):
    """The orbital G in an 84-unit square."""
    return (
        f'<path fill="{color["ink"]}" d="M61.22 14.72A33 33 0 0 0 7 40Q7 44 8.5 49.8L20 46.4A21 21 0 0 1 53.50 23.91Z"/>'
        f'<path fill="{color["ink"]}" d="M57 36H73V40A33 33 0 0 1 20.8 66.84L33 59.8A21 21 0 0 0 60 46H46Z"/>'
        f'<path fill="{color["orbit"]}" d="M3 64C-1 60 2 54 5 51C4 55 5 58 10 57C20 55 46 38 65 21C55 35 42 47 30 55C16 64 6 67 3 64Z"/>'
        f'<path fill="{color["star"]}" d="M72 1L74.6 10L83.6 12.6L74.6 15.2L72 24.2L69.4 15.2L60.4 12.6L69.4 10Z"/>'
    )


# Advance width and outline on a 40-unit cap height.
LETTERS = {
    "G": (42, "M42 12H32C32 9 31 8 27 8H15Q10 8 10 13V27Q10 32 15 32H28Q33 32 33 28V24H20V17H42V28Q42 40 30 40H13Q0 40 0 27V13Q0 0 13 0H29Q42 0 42 12Z"),
    "A": (46, "M0 40L18 0H29L47 40H36L33 33H14L11 40ZM17 25H30L23.5 9Z"),
    "L": (34, "M0 0H10V31H34V40H0Z"),
    "N": (42, "M0 40V0H11L32 26V0H42V40H31L10 14V40Z"),
    "E": (36, "M0 0H36V8H10V16H33V24H10V32H36V40H0Z"),
    "T": (40, "M0 0H40V9H25V40H15V9H0Z"),
    "W": (56, "M0 0H10L17 28L24 0H32L39 28L46 0H56L45 40H34L28 16L22 40H11Z"),
    "S": (39, "M38 8H13Q10 8 10 11V13Q10 16 14 16H28Q39 16 39 26V29Q39 40 27 40H1V32H26Q29 32 29 29V27Q29 24 25 24H11Q0 24 0 14V11Q0 0 12 0H38Z"),
    "M": (52, "M0 40V0H13L26 27L39 0H52V40H42V13L30 40H22L10 13V40Z"),
    "P": (40, "M0 40V0H28Q40 0 40 12V16Q40 28 28 28H10V40ZM10 8V20H26Q30 20 30 16V12Q30 8 26 8Z"),
}


def word(text, x, y, width, height, gap, fill):
    paths, at = [], 0
    for letter in text:
        advance, path = LETTERS[letter]
        paths.append(f'<path transform="translate({at})" d="{path}"/>')
        at += advance + gap
    scale = width / (at - gap)
    return (f'<g fill="{fill}" fill-rule="evenodd" transform="translate({x} {y}) scale({scale:.5f} {height / 40})">'
            f'{"".join(paths)}</g>')


def svg(size, body, label="GalNet"):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size[0]} {size[1]}" '
            f'role="img" aria-label="{label}">{body}</svg>\n')


def lockup(color, section="News"):
    name = word("GALNET", 96, 11, 222, 33, 4, color["ink"])
    subtitle = word(section.upper(), 153.5, 52.75, 107, 15, 19 if section == "News" else 34, color["orbit"])
    rules = f'<path fill="{color["orbit"]}" d="M96 59h47v2.5H96zM271 59h47v2.5h-47z"/>'
    return svg((322, 80), mark(color) + name + rules + subtitle, f"GalNet {section}")


def tile(pixels):
    """Leave a narrower margin at small taskbar sizes."""
    margin = 4 if pixels < 48 else 10
    scale = (100 - 2 * margin) / 84
    body = f'<rect width="100" height="100" rx="{16 if pixels < 48 else 20}" fill="{TILE}"/>'
    return svg((100, 100), body + f'<g transform="translate({margin} {margin + 2}) scale({scale:.5f})">{mark(DARK)}</g>')


def render(drawing, pixels):
    from PIL import Image
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        page, shot = Path(folder, "page.html"), Path(folder, "shot.png")
        page.write_text("<!doctype html><style>*{margin:0}svg{display:block;width:%dpx;height:%dpx}</style>%s"
                        % (pixels, pixels, drawing), encoding="utf-8")
        subprocess.run([CHROMIUM, "--headless", "--disable-gpu", "--hide-scrollbars", "--default-background-color=00000000",
                        f"--user-data-dir={folder}/profile", "--window-size=600,600", f"--screenshot={shot}", page.as_uri()],
                       check=True, capture_output=True, timeout=60)
        return Image.open(io.BytesIO(shot.read_bytes())).convert("RGBA").crop((0, 0, pixels, pixels))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    adaptive = "".join(f".{k}{{fill:{v}}}" for k, v in LIGHT.items()) + "@media(prefers-color-scheme:dark){" + "".join(
        f".{k}{{fill:{v}}}" for k, v in DARK.items()) + "}"
    icon = mark({k: k for k in DARK}).replace('fill="', 'class="')
    files = {OUT / "galnet-mark.svg": svg((84, 84), mark(DARK)), OUT / "galnet-mark-light.svg": svg((84, 84), mark(LIGHT)),
             OUT / "galnet-news.svg": lockup(DARK), OUT / "galnet-news-light.svg": lockup(LIGHT),
             OUT / "galnet-app.svg": tile(256),
             ROOT / "galnet/galnet-news.svg": lockup(DARK),
             ROOT / "galnet/galnet-map.svg": lockup(DARK, "Map"),
             ROOT / "galnet/favicon.svg": svg((84, 84), f"<style>{adaptive}</style>{icon}")}
    for path, text in files.items():
        path.write_text(text, encoding="utf-8", newline="\n")
    sizes = (16, 20, 24, 32, 48, 64, 128, 256)
    images = [render(tile(p), p) for p in sizes]
    images[-1].save(OUT / "galnet.ico", sizes=[(p, p) for p in sizes], append_images=images[:-1])
    render(tile(512), 512).save(OUT / "galnet-app.png", optimize=True)
    print(*[p.relative_to(ROOT).as_posix() for p in files], "design/logo/galnet.ico", "design/logo/galnet-app.png", sep="\n")


if __name__ == "__main__":
    main()
