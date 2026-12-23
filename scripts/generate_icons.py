from pathlib import Path
from PIL import Image

src_path = Path("assets/icon.jpeg")
if not src_path.exists():
    raise SystemExit("assets/icon.jpeg not found")

src = Image.open(src_path).convert("RGBA")
sizes = {
    "mipmap-mdpi": 48,
    "mipmap-hdpi": 72,
    "mipmap-xhdpi": 96,
    "mipmap-xxhdpi": 144,
    "mipmap-xxxhdpi": 192,
}

for folder, px in sizes.items():
    out_dir = Path("android/app/src/main/res") / folder
    out_dir.mkdir(parents=True, exist_ok=True)
    resized = src.resize((px, px), Image.Resampling.LANCZOS)
    for name in ("ic_launcher.png", "ic_launcher_round.png", "ic_launcher_foreground.png"):
        resized.save(out_dir / name)
