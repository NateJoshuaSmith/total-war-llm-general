import subprocess
from pathlib import Path

# Windows' own screen copy, through PowerShell, so no imaging library is needed.
_SCRIPT = (
    "Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
    "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds;"
    "$i=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
    "$g=[System.Drawing.Graphics]::FromImage($i);"
    "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size);"
    "$i.Save('{path}',[System.Drawing.Imaging.ImageFormat]::Png)"
)


class ScreenshotClient:
    def __init__(self, folder: Path) -> None:
        self._folder = Path(folder)

    def take(self, label: str) -> Path | None:
        self._folder.mkdir(parents=True, exist_ok=True)
        path = self._folder / f"{label}.png"  # label is letters, digits, _ and - only
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", _SCRIPT.replace("{path}", str(path))],
                capture_output=True,
                timeout=20,
                check=True,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return path if path.is_file() else None
