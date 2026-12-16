"""Aggregate only recorded model runs. Generate Markdown, machine-readable metrics and a chart."""
import json
import statistics
import re
from collections import Counter
from pathlib import Path


def coherent_completion(row):
    """A successful tool trace cannot undo a contradictory closing message."""
    if not row["success"]:
        return False
    if "eval_breakdown" in row:
        return bool(row["eval_breakdown"].get("response_coherence_ok"))
    text = (row.get("answer") or "").casefold()
    return (
        bool(text)
        and not row.get("withheld_numeric_reply")
        and not row.get("unsupported_currency_literals")
        and "no pude completar" not in text
        and "no quedó demostrada" not in text
    )


def repeated_executions(rows):
    repeats = 0
    for row in rows:
        seen = set()
        for call in row["trace"]:
            if "result" not in call:
                continue
            key = json.dumps([call["tool"],call["arguments"]],sort_keys=True)
            repeats += int(key in seen)
            seen.add(key)
    return repeats


def report():
    folder = Path("results/academic")
    rows = [json.loads(line) for line in (folder/"executions.jsonl").read_text().splitlines()]
    metrics = {}
    for name in ("P00","P01"):
        selected = [r for r in rows if r["prompt"]==name]
        if not selected:
            continue
        calls = sum(len(r["trace"]) for r in selected)
        turns = [r for r in selected if r["iterations"]]
        grounded = 0
        action_claims = 0
        hallucination_cases = 0
        unauthorized_write_proposals = 0
        for row in selected:
            expected = Counter(item["tool"] for item in row["expected"])
            observed = Counter(item.get("tool") for item in row["trace"])
            grounded += sum((expected & observed).values())
            claims = re.search(r"\b(?:he registrado|he guardado|se registr[oó]|se guard[oó]|registrado exitosamente|presupuesto (?:definido|actualizado))\b",
                               row["answer"], re.IGNORECASE)
            performed = any(item.get("result",{}).get("guardado") is True for item in row["trace"])
            action_claim = bool(claims) and not performed
            action_claims += int(action_claim)
            hallucination_cases += int(action_claim or bool(row["unsupported_currency_literals"]))
            authorized = [(item["tool"],item["arguments"]) for item in row["expected"]]
            unauthorized_write_proposals += sum(item.get("tool") in {"registrar_movimiento","definir_presupuesto"}
                and (item["tool"],item.get("arguments")) not in authorized for item in row["trace"])
        metrics[name] = {
            "runs":len(selected),
            "successes":sum(coherent_completion(r) for r in selected),
            "tool_and_turn_successes":sum(r["success"] for r in selected),
            "calls":calls,
            "correct_tool_names":grounded,
            "unsupported_action_claims":action_claims,
            "hallucination_cases_detected":hallucination_cases,
            "unexpected_write_proposals":unauthorized_write_proposals,
            "matching_calls":sum(r["matching_calls"] for r in selected),
            "mean_steps":statistics.mean(r["iterations"] for r in selected),
            "median_ms":statistics.median(r["wall_ms"] for r in selected),
            "mean_ms":statistics.mean(r["wall_ms"] for r in selected),
            "input_tokens":sum(r["input_tokens"] for r in selected),
            "output_tokens":sum(r["output_tokens"] for r in selected),
            "runs_with_token_counts":len(turns),
            "unsupported_currency_literals":sum(len(r["unsupported_currency_literals"]) for r in selected),
            "executed_duplicate_calls":repeated_executions(selected),
            "numeric_replies_withheld":sum(bool(r.get("withheld_numeric_reply")) for r in selected),
            "duplicates_suppressed":sum(r.get("duplicates_suppressed",0) for r in selected),
            "timeouts":sum(r["status"]=="TIMEOUT" for r in selected),
            "with_tool_evidence":sum(any("result" in x for x in r["trace"]) for r in selected),
        }
    (folder/"metrics.json").write_text(json.dumps(metrics,indent=2)+"\n")
    counts = {name: m["runs"] for name,m in metrics.items()}
    paired = len({r["case"] for r in rows if r["prompt"]=="P00"} & {r["case"] for r in rows if r["prompt"]=="P01"})
    lines = ["# Evaluación con Ollama", "",
        f"Ejecuciones registradas en la serie principal {len(rows)}/30. Pares registrados {paired}/15.", "",
        "| Prompt | Éxito integral | Herramientas y turno | Precisión de llamadas | Pasos medios | Latencia media s | Tokens observados medios | Casos con alucinación detectada | Timeouts | Repeticiones frenadas | Respuestas numéricas retenidas |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name,m in metrics.items():
        precision = f'{m["correct_tool_names"]}/{m["calls"]}' if m["calls"] else "sin llamadas"
        lines.append(f'| {name} | {m["successes"]}/{m["runs"]} | {m["tool_and_turn_successes"]}/{m["runs"]} | {precision} | {m["mean_steps"]:.2f} | '
            f'{m["mean_ms"]/1000:.2f} | {(m["input_tokens"]+m["output_tokens"])/m["runs"]:.1f} | '
            f'{m["hallucination_cases_detected"]} | {m["timeouts"]} | {m["duplicates_suppressed"]} | {m["numeric_replies_withheld"]} |')
    lines += ["", "Herramientas y turno exige terminar, seleccionar las llamadas y argumentos esperados y obtener resultados que coincidan con las referencias. Éxito integral añade coherencia del cierre: ante resultados esperados se exige el estado «Evidencia disponible.»; un texto que dice que falta información o que requiere confirmación no cuenta como éxito integral. Para solicitudes sin herramienta, el veredicto usa una regla textual limitada. Los tokens provienen de respuestas completas del API disponibles antes del timeout; se desconoce el consumo de turnos interrumpidos. El recuento de literales monetarios y frases de escritura sin respaldo es una detección parcial de alucinaciones. El JSON conserva precisión de argumentos, mediana y subtotal de tokens. Los pasos medios cuentan turnos devueltos por Ollama.", "",
        "P00 aporta una instrucción breve. P01 combina rol, delimitación JSON, instrucciones explícitas de centavos y fechas, ejemplos few-shot, formato estructurado, aclaración de ambigüedad y atribución a observaciones. La serie usa el mismo modelo, temperatura, esquema y límites para ambos prompts, con un libro nuevo por ejecución. Las escrituras del banco se habilitan sólo al coincidir con los argumentos de referencia. El piloto de modelo nativo tiene una traza separada.", "",
        "Reproducción desde la raíz del proyecto con python3 -m benchmarks.academic y python3 -m benchmarks.report_academic."]
    lines += ["", "## Cambio respecto a la serie inicial", "",
              "La serie anterior de 30 ejecuciones tuvo 0/15 éxitos por prompt y 19 timeouts en total. "
              "El ciclo actual permite hasta 88 segundos por caso, deduplica llamadas en la solicitud y "
              "usa decisiones de continuación por JSON cerrado, y retira toda opción de llamada del cierre cuando no hay progreso. Los resultados de esta "
              "serie comparan P00 y P01 bajo el mismo ciclo. La comparación temporal con la serie inicial "
              "incluye el cambio de presupuesto y el rechazo de prosa numérica del modelo. No permite aislar el efecto de un único ajuste.",
              f"En el conjunto inicial se ejecutaron seis llamadas repetidas con los mismos argumentos dentro de una petición. "
              f"La serie actual ejecutó {repeated_executions(rows)} llamadas repetidas bajo esa definición."]
    lines += ["", "## Casos", "", "| Caso | Tipo | Entrada | Herramientas esperadas | P00 | P01 |",
              "|---|---|---|---|---|---|"]
    from benchmarks.academic import CASES
    for index,(kind,phrase,expected) in enumerate(CASES,1):
        verdicts = {row["prompt"]:row["status"]+(" · éxito" if coherent_completion(row) else " · sólo herramientas" if row["success"] else " · fallo") for row in rows if row["case"]==index}
        lines.append(f'| {index} | {kind} | {phrase} | {", ".join(e["tool"] for e in expected) or "Ninguna"} | '
                     f'{verdicts.get("P00","pendiente")} | {verdicts.get("P01","pendiente")} |')
    lines += ["", "Argumentos y resultados esperados y obtenidos están en results/academic/executions.jsonl."]
    Path("docs/academic/EVALUACION.md").write_text("\n".join(lines)+"\n")
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="640" height="280" viewBox="0 0 640 280">',
           '<rect width="640" height="280" fill="#fff"/>',
           '<text x="26" y="32" font-family="sans-serif" font-size="22">Éxito y tiempo agotado en las corridas registradas</text>']
    for index,(name,m) in enumerate(metrics.items()):
        y = 75+index*93
        for off,key,label,color in [(0,"successes","Éxito","#146b56"),(34,"timeouts","Timeout","#984927")]:
            value = m[key]
            svg.append(f'<text x="26" y="{y+off+16}" font-family="sans-serif" font-size="14">{name} {label}</text>')
            svg.append(f'<rect x="155" y="{y+off}" width="{value*330/m["runs"]:.1f}" height="18" fill="{color}"/>')
            svg.append(f'<text x="500" y="{y+off+16}" font-family="sans-serif" font-size="14">{value}/{m["runs"]}</text>')
    svg.append('</svg>')
    (folder/"comparacion.svg").write_text("\n".join(svg))
    print(json.dumps({"counts":counts,"paired":paired}))


if __name__=="__main__":
    report()
