"""Choose an existing local video using the platform file dialog."""

from pathlib import Path
import subprocess
import sys


def pick_video(initial):
    if not isinstance(initial, str) or "\x00" in initial:
        raise ValueError("视频路径需要是字符串")
    hint = Path(initial)
    directory = ""
    if hint.is_absolute():
        folder = hint if hint.is_dir() else hint.parent
        if folder.is_dir():
            directory = str(folder)
    # Run Tk on its own main thread so the HTTP server can continue serving other requests.
    try:
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), directory],
            capture_output=True, text=True, encoding="utf8", timeout=300, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("选择视频文件超时，请重新打开文件选择器") from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError("无法打开系统文件选择器，可手动填写视频路径") from exc
    if not result.stdout:
        return None
    selected = Path(result.stdout)
    if not selected.is_absolute() or not selected.is_file():
        raise ValueError("选中的视频文件已不可用，请重新选择")
    return str(selected)


def main():
    from tkinter import Tk, filedialog

    root = Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        selected = filedialog.askopenfilename(
            parent=root, title="选择视频文件", initialdir=sys.argv[1] or None,
            filetypes=[
                ("常用视频", ("*.mp4", "*.mkv", "*.mov", "*.avi", "*.webm", "*.m4v", "*.ts", "*.m2ts", "*.wmv")),
                ("所有文件", "*"),
            ],
        )
        sys.stdout.write(selected)
    finally:
        root.destroy()


if __name__ == "__main__":
    main()
