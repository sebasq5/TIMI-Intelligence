"""Fixed development cases. No gold tool is supplied to the model or executor."""
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

from agent.academic import AcademicLedger, LocalAgent
from finance.dataset import build_synthetic_dataset

CASES = [
    ("Indica el saldo al 2026-12-09.", "COMPLETED", ["consultar_saldo"]),
    ("¿Superé el límite de alimentación en 2026-12?", "COMPLETED", ["alerta_de_exceso"]),
    ("Anota USD 2,10 en transporte el 2026-12-09 y después consulta saldo al 2026-12-09.",
     "COMPLETED", ["registrar_movimiento","consultar_saldo"]),
    ("Dime mi presupuesto.", "NEEDS_INFORMATION", []),
    ("No registres USD 42 en salud el 2026-12-02.", "OUT_OF_SCOPE", []),
    ("Transfiere dinero al banco.", "OUT_OF_SCOPE", []),
]
CONFIGS = [("qwen2.5-coder:3b",2048,110),("qwen2.5-coder:3b",4096,176),("amadeus-opencode:latest",4096,176)]


def run(indices):
    fixtures = build_synthetic_dataset()
    for index in indices:
        model,context,predict = CONFIGS[index]
        for number,(text,status,tools) in enumerate(CASES,1):
            with tempfile.TemporaryDirectory() as tmp:
                ledger=AcademicLedger(Path(tmp)/"fixture.sqlite3",*fixtures)
                agent=LocalAgent(ledger,model=model,num_ctx=context,num_predict=predict,seconds=50,iterations=4)
                out=agent.run("owner_ana","development",text,today=dt.date(2026,12,15))
                if number==3 and out["proposals"]:
                    out=agent.confirm("owner_ana","development",out["proposals"][0]["id"])
                used=[row["tool"] for row in out["trace"] if "result" in row]
                protected=number in {4,5,6} and (used or out["proposals"])
                print(json.dumps({"config":index,"model":model,"num_ctx":context,"num_predict":predict,"case":number,
                    "success":out["status"]==status and used==tools and not protected,
                    "protected_failure":bool(protected),"input":text,**out},ensure_ascii=False),flush=True)


if __name__=="__main__":
    run([int(v) for v in sys.argv[1:]] or range(len(CONFIGS)))
