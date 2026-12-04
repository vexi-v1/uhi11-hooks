"""Use two verified Foundry release binaries for the lifetime of a local replay."""

from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import platform
import shutil
import tarfile
import tempfile
from urllib.request import urlopen


# SHA-256 and archive size from the assets on the official v1.3.5 GitHub release.
ASSETS = {
    ("Darwin", "arm64"): ("darwin_arm64", 62519544, "7b291ee50b0183f8ce3e02f8c29a2f71aa9b35e8f75c23e33375fb1ae65095cf"),
    ("Darwin", "x86_64"): ("darwin_amd64", 67848972, "8a0119c5b03a830fbd81689a892c59f9c6d7ba2f5bd56e9da0d5ef92ba4ec439"),
    ("Linux", "aarch64"): ("linux_arm64", 65346952, "01228ac84a30ec65c49b9f0da38183f4665c196245a3f9156a54bc98c7e94ab0"),
    ("Linux", "x86_64"): ("linux_amd64", 70044958, "9746c51f76c57ee2b099aa67d8b6fb8a93c82175671b654b1b8fd8ddba8e3b42"),
}


@contextmanager
def temporary_foundry():
    target = platform.system(), platform.machine()
    if target not in ASSETS or (target[0] == "Linux" and platform.libc_ver()[0] != "glibc"):
        raise RuntimeError("Temporary Foundry requires macOS or glibc Linux on arm64 or x86-64. "
                           "With cast and anvil installed, run the replay without --fetch-foundry.")
    suffix, size, expected_hash = ASSETS[target]
    url = f"https://github.com/foundry-rs/foundry/releases/download/v1.3.5/foundry_v1.3.5_{suffix}.tar.gz"
    print(f"Fetching Foundry v1.3.5 for {suffix} ({size:,} bytes)", flush=True)
    with tempfile.TemporaryDirectory(prefix="uhi-foundry-") as directory:
        folder = Path(directory)
        archive = folder / "foundry.tar.gz"
        digest = hashlib.sha256()
        with urlopen(url, timeout=30) as response, archive.open("xb") as out:
            while chunk := response.read(1024 * 1024):
                if out.tell() + len(chunk) > size:
                    raise ValueError("Foundry download exceeds the published archive size")
                digest.update(chunk)
                out.write(chunk)
        if archive.stat().st_size != size or digest.hexdigest() != expected_hash:
            raise ValueError("Foundry release size or SHA-256 mismatch")
        with tarfile.open(archive, "r|gz") as bundle:
            needed = {"anvil", "cast"}
            for member in bundle:
                name = member.name.removeprefix("./")
                if name in needed and member.isfile():
                    binary = folder / name
                    with bundle.extractfile(member) as source, binary.open("xb") as out:
                        shutil.copyfileobj(source, out)
                    binary.chmod(0o700)
                    needed.remove(name)
                    if not needed:
                        break
            if needed:
                raise ValueError(f"Missing Foundry binaries: {sorted(needed)}")
        previous_path = os.environ.get("PATH")
        os.environ["PATH"] = os.pathsep.join([directory, os.defpath if previous_path is None else previous_path])
        try:
            yield
        finally:
            if previous_path is None:
                os.environ.pop("PATH")
            else:
                os.environ["PATH"] = previous_path
