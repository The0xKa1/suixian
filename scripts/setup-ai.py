"""Install a pinned Sheet Music Scanner into a project-local Python environment."""
from pathlib import Path
import hashlib
import shutil
import subprocess
import tarfile
import tempfile

HOME = Path(__file__).resolve().parents[1] / ".tools" / "score-ai"
REVISION = "bb89bff912c247b63d9a1a8e12d7cc21deb051a4"
MODEL = "https://huggingface.co/gregology/sheet-music-scanner/resolve/v1.0/"
ARCHIVE = "https://codeload.github.com/gregology/sheet-music-scanner-model/tar.gz/" + REVISION
HASHES = {
    "config.json": "047efb7c9686eda7e2a98b94adf5caa82bdf357449e891a457e11fe1d625da44",
    "vocabulary.json": "9fb650a41459c20307e27f1742471fb4c2d9dfbce8c78ad784ef807c610eb31c",
    "finder.safetensors": "1ef411a1ecc50af5aa4d94af1b5d544588213e6f6d790076652d58e9805a06f8",
    "reader.safetensors": "5d250111ba7c28ef39ae9c73119216192d952436da2d51bece66b5eb9bdf4f67",
    "model.tgz": "67fb6561995f04ffd45511bafe9e4d26d25663af8602ec90cbfd69cee5fd91fd",
}


def valid(path):
    return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == HASHES[path.name]


def main():
    if not shutil.which("uv"):
        raise SystemExit("请先安装 uv，再运行 npm run setup:ai。")
    HOME.mkdir(parents=True, exist_ok=True)
    marker = HOME / "ready"
    marker.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        for name in HASHES:
            dest = HOME / name
            if valid(dest):
                continue
            source = ARCHIVE if name == "model.tgz" else MODEL + name
            part = Path(tmp) / name
            subprocess.run(["curl", "--proto", "=https", "--proto-redir", "=https", "-fsSL",
                            "--max-time", "240", "-o", str(part), source], check=True)
            if not valid(part):
                raise SystemExit(f"{name} 校验失败。")
            part.replace(dest)
    with tarfile.open(HOME / "model.tgz") as archive:
        for entry in archive:
            relative = entry.name.partition("/")[2]
            if not entry.isfile() or not (relative == "LICENSE" or relative.startswith("src/sheet_model/") and relative.endswith(".py")):
                continue
            target = HOME / relative
            if not target.resolve().is_relative_to(HOME.resolve()):
                raise SystemExit("无效的归档路径。")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.extractfile(entry).read())
    venv = HOME / "venv"
    python = str(venv / "bin/python")
    if not Path(python).exists():
        subprocess.run(["uv", "venv", "--python", "3.12", str(venv)], check=True)
    subprocess.run(["uv", "pip", "install", "--python", python, "torch==2.16.0", "numpy==2.5.5",
                    "opencv-python-headless==5.1.0.95", "safetensors==0.8.0", "pillow==13.0.0",
                    "rapidfuzz==4.0.1"], check=True)
    subprocess.run([python, "-c", "import sys; sys.path.insert(0, 'src'); from sheet_model.hub import load; "
                    "from PIL import ImageFont; load('.', device='cpu')"], cwd=HOME, check=True)
    marker.write_text(REVISION + "\n")
    print("本机识谱模型已就绪。")


if __name__ == "__main__":
    main()
