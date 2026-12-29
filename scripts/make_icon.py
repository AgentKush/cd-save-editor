"""Makes the app's icons out of the emblem: ``assets/icon/app.ico`` for
Windows and ``app.icns`` for a Mac. Needs Pillow; run it after the emblem
changed. ``emblem.png`` is ``emblem.svg``, 1024 pixels wide."""
from pathlib import Path

from PIL import Image

ASSETS = Path(__file__).resolve().parents[1] / "assets"


def main() -> None:
    emblem = Image.open(ASSETS / "look" / "emblem.png").convert("RGBA")
    emblem = emblem.crop(emblem.getbbox())
    side = 1024
    emblem.thumbnail((side, side), Image.Resampling.LANCZOS)
    icon = Image.new("RGBA", (side, side))
    icon.alpha_composite(emblem, ((side - emblem.width) // 2,
                                  (side - emblem.height) // 2))
    to = ASSETS / "icon"
    to.mkdir(exist_ok=True)
    icon.save(to / "app.ico",
              sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
    # the Dock leaves some air around an icon
    small = icon.resize((824, 824), Image.Resampling.LANCZOS)
    dock = Image.new("RGBA", (side, side))
    dock.alpha_composite(small, (100, 100))
    dock.save(to / "app.icns")


if __name__ == "__main__":
    main()
