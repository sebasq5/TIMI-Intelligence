"""Export an allowlisted, verifiable snapshot without databases or OAuth artifacts."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import zipfile


def main():
    root = Path(__file__).resolve().parents[1]
    target = Path.home()/"Downloads"/"FINEX_INTELLIGENCE_FINAL_Audit.zip"
    groups = ["agent","benchmarks","contracts","demo","finance","gmail_integration","knowledge","reference",
              "resources","security","storage","tests","verification","web","docs/academic"]
    candidates = {root/"README.md",root/"start_finex_web.sh"}
    for directory in groups:
        candidates.update(path for path in (root/directory).rglob("*")
                          if path.suffix in {".py",".md",".txt",".cjs",".js",".css",".html",".pdf",".json"} and path.is_file()
                          and not any(part.startswith(".") or part=="__pycache__" for part in path.relative_to(root).parts))
    for name in (
        "executions.jsonl","initial_executions.jsonl","initial_metrics.json",
        "pre_orchestrator_executions.jsonl","pre_orchestrator_metrics.json",
        "generalization_5.jsonl","native_timeout_probe.jsonl","retest_probe.jsonl",
        "continuation_probe.jsonl","schema_probe.jsonl","metrics.json","comparacion.svg",
        "panel.png","confirmacion.png","compuesto.png","acceso_panel.png","academic_compound_confirm.png","tool_probe.json",
    ):
        path = root/"results/academic"/name
        if path.is_file():
            candidates.add(path)
    screenshots_dir = root/"results/screenshots"
    if screenshots_dir.is_dir():
        candidates.update(p for p in screenshots_dir.glob("*.png") if p.is_file())
    entries = {}
    for path in sorted(candidates):
        if path.is_symlink():
            raise ValueError("Ruta enlazada en el paquete")
        entries[path.relative_to(root).as_posix()] = path.read_bytes()
    traces = entries.get("results/academic/executions.jsonl",b"")
    pairs = [(row["case"],row["prompt"]) for row in map(json.loads,traces.splitlines())]
    if sorted(pairs) != [(case,prompt) for case in range(1,16) for prompt in ("P00","P01")]:
        raise ValueError("El ZIP exige una ejecución por cada par caso/prompt.")
    manifest = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name,data in entries.items())
    target.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp = tempfile.mkstemp(prefix=".finex-academic.",suffix=".zip",dir=target.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp,"w",compression=zipfile.ZIP_DEFLATED) as archive:
            for name,data in entries.items():
                archive.writestr(name,data)
            archive.writestr("MANIFEST.sha256",manifest)
        with zipfile.ZipFile(tmp) as archive:
            if archive.testzip() is not None or any(archive.read(name)!=data for name,data in entries.items()):
                raise RuntimeError("Falló la verificación de archivo")
        os.replace(tmp,target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print(f"ZIP verificado: {target}, {len(entries)} archivos cubiertos por SHA-256.")


if __name__=="__main__":
    main()
