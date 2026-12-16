"use strict";

(function () {
  let currentView = "home";
  let currentSpace = "demo"; // "demo" | "personal"
  let personalHistory = [];
  let currentSessionId = "web_sess_ana";
  let currentMode = "deterministic";
  let agentAbort = null;
  let cancelAgentRun = null;
  let dashboardSeq = 0;
  let activeFetchController = null;
  let isSending = false;
  let tourStep = -1;

  const TOUR_STEPS = [
    {
      view: "home",
      title: "Paso 1 de 4 · Conoce tu dinero",
      body: "Aquí ves tus ingresos, gastos y flujo neto del mes. El flujo neto es ingresos menos gastos (no es tu saldo bancario).",
    },
    {
      view: "assistant",
      title: "Paso 2 de 4 · Pregúntame en español",
      body: "Puedes escribir preguntas o tocar una sugerencia. FINEX calcula con exactitud y te muestra el período consultado.",
    },
    {
      view: "home",
      title: "Paso 3 de 4 · Controla tu presupuesto",
      body: "La tarjeta de presupuesto muestra cuánto llevas gastado frente a tu límite y cuánto dinero te queda disponible.",
    },
    {
      view: "review",
      title: "Paso 4 de 4 · Revisa gastos repetidos",
      body: "Si dos pagos parecen iguales, FINEX muestra ambos totales posibles hasta que tú confirmes si es el mismo gasto.",
    },
  ];

  const $ = (id) => document.getElementById(id);

  function fmtUsd(cents) {
    if (typeof cents !== "number" || !Number.isFinite(cents)) return "—";
    const sign = cents < 0 ? "-" : "";
    return `${sign}$${(Math.abs(cents) / 100).toLocaleString("es-EC", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }

  function formatAmountObj(obj) {
    if (!obj) return "No disponible";
    if (obj.status === "MODEL_INCONSISTENT") return "Por revisar (conflicto)";
    if (typeof obj.exact_amount_cents === "number") return fmtUsd(obj.exact_amount_cents);
    if (Array.isArray(obj.possible_amounts_cents) && obj.possible_amounts_cents.length > 0) {
      return obj.possible_amounts_cents.map(fmtUsd).join(" o ");
    }
    return "Por revisar";
  }

  function badgeClass(status) {
    if (status === "VERIFIED") return "b-ok";
    if (status === "INFO") return "b-info";
    if (status === "AMBIGUOUS" || status === "CLARIFICATION_REQUIRED") return "b-warn";
    return "b-err";
  }

  function showToast(text) {
    const t = $("toast");
    t.textContent = text;
    t.classList.add("show");
    window.clearTimeout(t._timer);
    t._timer = window.setTimeout(() => t.classList.remove("show"), 3500);
  }

  function setView(viewName) {
    const review = currentSpace === "personal" && viewName === "review";
    if (review) viewName = "sources";
    currentView = viewName;
    document.querySelectorAll(".view").forEach((el) => {
      el.classList.toggle("active", el.id === `view-${viewName}`);
    });
    if (review) $("txSummary").scrollIntoView();
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      if (btn.dataset.view === viewName) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    });
  }

  function renderBudget(bud) {
    const headline = $("budgetHeadline");
    const remEl = $("budgetRemaining");
    const fill = $("budgetBarFill");
    const wrap = $("budgetBarWrap");
    fill.className = "progress-fill";

    if (!bud || typeof bud.budget_limit_cents !== "number" || bud.budget_limit_cents <= 0) {
      headline.textContent = "Sin presupuesto";
      remEl.textContent = "No hay un presupuesto registrado para este período.";
      fill.style.width = "0%";
      wrap.setAttribute("aria-valuenow", "0");
      return;
    }

    const lim = bud.budget_limit_cents;
    if (bud.status === "MODEL_INCONSISTENT") {
      headline.textContent = "Por revisar";
      remEl.textContent = `Límite: ${fmtUsd(lim)}. Hay información contradictoria sobre un gasto.`;
      fill.style.width = "100%";
      fill.classList.add("err");
      wrap.setAttribute("aria-valuenow", "100");
      return;
    }

    if (typeof bud.exact_amount_cents === "number") {
      const spent = bud.exact_amount_cents;
      const pct = Math.min(100, Math.round((spent / lim) * 1000) / 10);
      const rem = lim - spent;
      headline.textContent = `${fmtUsd(spent)} gastados de ${fmtUsd(lim)}`;
      remEl.textContent = rem >= 0
        ? `${pct}% usado · Te quedan ${fmtUsd(rem)}`
        : `${pct}% usado · Excedido por ${fmtUsd(-rem)}`;
      fill.style.width = `${pct}%`;
      if (rem < 0) fill.classList.add("err");
      wrap.setAttribute("aria-valuenow", String(Math.round(pct)));
      return;
    }

    const poss = Array.isArray(bud.possible_amounts_cents) ? bud.possible_amounts_cents : [];
    headline.textContent = `${poss.map(fmtUsd).join(" o ")} de ${fmtUsd(lim)}`;
    remEl.textContent = "Hay dos totales posibles por un gasto que podría estar repetido.";
    fill.style.width = "60%";
    fill.classList.add("warn");
    wrap.setAttribute("aria-valuenow", "60");
  }

  function renderCategories(cats) {
    const container = $("categoryChart");
    container.textContent = "";
    const altParts = [];
    const entries = [
      { label: "Alimentación", obj: cats && cats.alimentacion },
      { label: "Transporte", obj: cats && cats.transporte },
    ];
    let maxCents = 1;
    for (const e of entries) {
      const vals = (e.obj && e.obj.possible_amounts_cents) || [];
      for (const v of vals) if (v > maxCents) maxCents = v;
    }
    for (const e of entries) {
      const row = document.createElement("div");
      row.className = "bar-row";
      const meta = document.createElement("div");
      meta.className = "bar-meta";
      const s1 = document.createElement("span");
      s1.textContent = e.label;
      const s2 = document.createElement("strong");
      const txt = formatAmountObj(e.obj);
      s2.textContent = txt;
      altParts.push(`${e.label}: ${txt}`);
      meta.appendChild(s1);
      meta.appendChild(s2);

      const bg = document.createElement("div");
      bg.className = "bar-bg";
      const bar = document.createElement("div");
      bar.className = "bar-val";
      const vals = (e.obj && e.obj.possible_amounts_cents) || [];
      const rep = vals.length ? vals[0] : 0;
      bar.style.width = `${Math.round((rep / maxCents) * 100)}%`;
      bg.appendChild(bar);

      row.appendChild(meta);
      row.appendChild(bg);
      container.appendChild(row);
    }
    $("categoryAltText").textContent = `Resumen textual: ${altParts.join(" · ")}.`;
  }

  function renderDuplicateView(data) {
    const cards = $("dupCards");
    cards.textContent = "";
    const pair = data.duplicate_pair || [];
    const actions = $("dupActions");
    if (pair.length === 0) {
      $("dupIntro").textContent = "No hay posibles gastos repetidos para este usuario de demostración.";
      $("dupEffect").textContent = "";
      actions.style.display = "none";
      return;
    }
    actions.style.display = "flex";
    $("dupIntro").textContent = "Estos dos registros tienen la misma fecha, comercio e importe. Podrían representar el mismo pago:";
    for (const r of pair) {
      const c = document.createElement("div");
      c.className = "card";
      const t = document.createElement("div");
      t.className = "card-title";
      t.textContent = `${r.merchant} (${r.tx_id})`;
      const v = document.createElement("div");
      v.className = "kpi-value";
      v.textContent = fmtUsd(r.amount_cents);
      const n = document.createElement("div");
      n.className = "kpi-note";
      n.textContent = `Fecha: ${r.date} · Categoría: ${r.category}`;
      c.appendChild(t);
      c.appendChild(v);
      c.appendChild(n);
      cards.appendChild(c);
    }
    const alimTxt = formatAmountObj(data.categories && data.categories.alimentacion);
    const totTxt = formatAmountObj(data.cards && data.cards.expenses);
    $("dupEffect").textContent = `Efecto actual -> Alimentación: ${alimTxt} · Total gastos del mes: ${totTxt}.`;
  }

  function renderHistory(hist) {
    const box = $("chatMessages");
    const wasNearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
    box.textContent = "";

    if (!hist || hist.length === 0) {
      const m = document.createElement("div");
      m.className = "msg msg-bot";
      const b = document.createElement("span");
      b.className = "badge b-info";
      b.textContent = "Información";
      const p = document.createElement("div");
      p.textContent = "¡Hola! Haz una pregunta sobre tus gastos, ingresos o presupuesto, o elige una sugerencia de abajo.";
      m.appendChild(b);
      m.appendChild(p);
      box.appendChild(m);
      return;
    }

    for (const h of hist) {
      const u = document.createElement("div");
      u.className = "msg msg-user";
      u.textContent = h.user;
      box.appendChild(u);

      const bot = document.createElement("div");
      bot.className = "msg msg-bot";

      const badge = document.createElement("span");
      badge.className = `badge ${badgeClass(h.status)}`;
      badge.textContent = (h.status_label || h.status || "Información").replace("PARTIAL", "Datos parciales");
      bot.appendChild(badge);

      const body = document.createElement("div");
      body.className = "reply-text";
      body.textContent = h.natural_reply || "";
      bot.appendChild(body);

      if (Array.isArray(h.suggested_options) && h.suggested_options.length > 0) {
        const opts = document.createElement("div");
        opts.className = "quick-actions";
        for (const opt of h.suggested_options) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "chip-btn";
          btn.textContent = opt;
          btn.addEventListener("click", () => sendMessage(opt));
          opts.appendChild(btn);
        }
        bot.appendChild(opts);
      }

      const det = document.createElement("details");
      det.className = "tech-details";
      const sum = document.createElement("summary");
      sum.textContent = "Ver detalles técnicos";
      const pre = document.createElement("pre");
      pre.className = "tech-pre";
      pre.textContent = JSON.stringify({
        wall_ms: h.wall_ms,
        mode: h.mode,
        ...h.technical_details,
      }, null, 2);
      det.appendChild(sum);
      det.appendChild(pre);
      bot.appendChild(det);

      box.appendChild(bot);
    }

    if (wasNearBottom) box.scrollTop = box.scrollHeight;
  }

  fetch("/api/runtime").then(r => r.json()).then(d => {
    $("providerConfig").textContent = `FINEX v${d.version} · Proveedor personal: ${d.provider === "deepseek" ? "DeepSeek" : d.provider} · ${d.model} · Envío de resultados financieros: ${d.financial_egress ? "permitido" : "bloqueado"}`;
  });
  let jobTimer;
  function renderJob(job, connected) {
    $("neuralChoice").hidden = !connected || currentSpace !== "personal";
    clearTimeout(jobTimer);
    const active = job && ["idle","running","paused"].includes(job.status);
    $("jobState").textContent = !connected ? "Conecta Google para empezar." : !job ? "Lista para iniciar." :
      `${job.status} · Encontrados: ${job.found} · Procesados: ${job.processed} · Existentes: ${job.skipped_existing} · Errores: ${job.errors}`;
    for (const b of $("historyControls").querySelectorAll("button")) {
      const action = b.dataset.job;
      b.disabled = !connected || !(action === "start" ? !active : action === "cancel" ? active :
        job?.status === (action === "pause" ? "running" : "paused"));
    }
    if (active) jobTimer = setTimeout(async () => {
      try {
        const r = await fetch("/api/personal/historical/status");
        const {state} = await r.json();
        if (currentSpace !== "personal") return;
        if (["idle","running","paused"].includes(state?.status)) renderJob(state, true);
        else await loadPersonalState();
      } catch (_) { $("jobState").textContent = "No se pudo actualizar el progreso. Recarga la página."; }
    }, 2000);
  }
  renderJob(null, false);
  $("historyControls").addEventListener("click", async e => {
    const action = e.target.dataset.job;
    if (!action) return;
    const start = action === "start";
    if (start && !confirm("¿Autorizar la lectura de los últimos 90 días de Banco Pichincha y Deuna e importar para revisión manual?")) return;
    e.target.disabled = true;
    try {
      const r = await fetch("/api/personal/historical/" + (start ? "start" : "control"), {
        method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(start ? {} : {action})
      });
      const d = await r.json();
      if (!r.ok) showToast(d.error);
      else renderJob(d.state, true);
    } finally { await loadPersonalState(); }
  });

  async function loadPersonalState() {
    const listBox = $("personalTxList");
    try {
      const r = await fetch("/api/personal/status");
      if (currentSpace !== "personal") return;
      if (!r.ok) {
        renderJob(null, false);
        personalHistory = [];
        $("txSummary").textContent = $("personalQuotaText").textContent = "";
        $("sessionNotice").textContent = "Conecta Google en Cuentas y Gmail para acceder a tus datos personales.";
        $("gmailStatusText").textContent = "Estado: Desconectado (conecta tu cuenta de Google).";
        if (currentSpace === "personal") {
          $("homeHeading").textContent = "Modo Personal (Sin conectar)";
          $("clockPill").textContent = "Modo Personal · Sin datos sintéticos";
          $("kpiIncome").textContent = "Sin conectar";
          $("kpiExpenses").textContent = "Sin conectar";
          $("kpiFlow").textContent = "Sin conectar";
          renderBudget(null);
          $("categoryChart").textContent = "Conecta tu cuenta para consultar información personal.";
          $("categoryAltText").textContent = "";
          renderHistory(personalHistory);
        }
        if (listBox) listBox.textContent = "Conecta tu cuenta de Google para importar y revisar movimientos.";
        return;
      }
      const d = await r.json();
      if (currentSpace !== "personal") return;
      renderJob(d.historical, d.oauth.connected);
      $("sessionNotice").textContent = "Sesión personal activa";
      $("gmailStatusText").textContent = `Conectado como ${d.email} (gmail.readonly)`;
      const qc = d.quota_and_consent || {};
      $("personalQuotaText").textContent = `Piloto: ${qc.used_messages >= qc.max_messages ? "agotado" : "disponible"} · La sincronización histórica tiene alcance independiente · Consentimiento: ${qc.consent_active ? "ACTIVO" : "Pendiente"}`;

      if (currentSpace === "personal") {
        $("homeHeading").textContent = `Hola (${d.email})`;
        const summary = d.summary;
        $("clockPill").textContent = summary ? `${summary.start} a ${summary.end}${summary.partial ? " · Datos parciales" : ""}` : "Sin datos conciliados";
        if (summary?.partial) $("kpiExpensesNote").textContent = "Datos parciales. Faltan filas de extractos por conciliar.";
        $("kpiIncome").textContent = summary ? fmtUsd(summary.income) : "Sin datos";
        $("kpiExpenses").textContent = summary ? fmtUsd(summary.expense) : "Sin datos";
        $("kpiFlow").textContent = summary ? fmtUsd(summary.income-summary.expense) : "Sin datos";
        renderBudget(null);
        $("categoryChart").textContent = summary?.categories.map(c => c.description + " " + fmtUsd(c.amount_cents)).join(" · ") || "Sin gastos cuantificables.";
        $("categoryAltText").textContent = "";
        renderHistory(personalHistory);
      }

      if (listBox) {
        listBox.textContent = "";
        const txs = d.transactions || [];
        $("txSummary").textContent = "";
        if (!txs.length) {
          listBox.textContent = "No hay movimientos importados todavía.";
          return;
        }
        const pendingEligible = txs.filter(
          (tx) => tx.verification_status === "PENDING_REVIEW" && typeof tx.amount_cents === "number"
        );
        $("txSummary").textContent = `${txs.length} registros · ${txs.filter(t => t.verification_status === "PENDING_REVIEW").length} pendientes · Posibles duplicados: ${txs.filter(t => t.verification_status === "DUPLICATE_CANDIDATE").length}`;
        if (pendingEligible.length > 1) {
          const bulkBar = document.createElement("div");
          bulkBar.className = "quick-actions";
          bulkBar.style.marginBottom = "12px";
          const bSelAll = document.createElement("button");
          bSelAll.type = "button";
          bSelAll.className = "btn";
          bSelAll.textContent = `Seleccionar pendientes (${pendingEligible.length})`;
          const bBulkOk = document.createElement("button");
          bBulkOk.type = "button";
          bBulkOk.className = "btn btn-primary";
          bBulkOk.textContent = "Confirmar seleccionados";
          bSelAll.addEventListener("click", () => {
            listBox.querySelectorAll(".bulk-review-cb").forEach((el) => { el.checked = true; });
          });
          bBulkOk.addEventListener("click", async () => {
            const checked = Array.from(listBox.querySelectorAll(".bulk-review-cb:checked"));
            if (!checked.length) { showToast("Selecciona al menos un movimiento pendiente."); return; }
            const ids = checked.map((el) => Number(el.dataset.txId));
            const totalCents = checked.reduce((acc, el) => acc + Number(el.dataset.cents || 0), 0);
            if (!window.confirm(`¿Confirmar ${ids.length} movimientos por un total de ${fmtUsd(totalCents)}?`)) return;
            const rr = await fetch("/api/personal/review/bulk", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ tx_ids: ids, decision: "CONFIRMED" }),
            });
            showToast(rr.ok ? `Confirmados ${ids.length} movimientos.` : "No se pudo confirmar la selección.");
            await loadPersonalState();
          });
          bulkBar.appendChild(bSelAll);
          bulkBar.appendChild(bBulkOk);
          listBox.appendChild(bulkBar);
        }
        for (const tx of txs) {
          if (tx.tx_type === "NON_FINANCIAL_NOTICE" || tx.tx_type === "BANK_STATEMENT") continue;
          const row = document.createElement("div");
          row.className = "card";
          row.style.marginBottom = "10px";
          const title = document.createElement("div");
          title.className = "card-title";
          title.textContent = `${tx.tx_date || "Sin fecha"} · ${tx.merchant} · ${tx.entity} · [${tx.verification_status}]`;
          if (tx.verification_status === "PENDING_REVIEW" && typeof tx.amount_cents === "number") {
            const cb = document.createElement("input");
            cb.type = "checkbox";
            cb.className = "bulk-review-cb";
            cb.dataset.txId = String(tx.id);
            cb.dataset.cents = String(tx.amount_cents);
            cb.style.marginRight = "8px";
            title.prepend(cb);
          }
          const val = document.createElement("div");
          val.className = "kpi-value";
          val.textContent = typeof tx.amount_cents === "number" ? fmtUsd(tx.amount_cents) : "Importe incompleto";
          row.appendChild(title);
          row.appendChild(val);

          if (tx.verification_status === "PENDING_REVIEW") {
            const acts = document.createElement("div");
            acts.className = "quick-actions";
            const bOk = document.createElement("button");
            bOk.type = "button";
            bOk.className = "btn btn-primary";
            bOk.textContent = "Confirmar";
            bOk.addEventListener("click", async () => {
              const rr = await fetch("/api/personal/review", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ tx_id: tx.id, decision: "CONFIRMED" }),
              });
              showToast(rr.ok ? "Movimiento confirmado." : "No se pudo confirmar.");
              await loadPersonalState();
            });
            const bRej = document.createElement("button");
            bRej.type = "button";
            bRej.className = "btn";
            bRej.textContent = "Rechazar";
            bRej.addEventListener("click", async () => {
              await fetch("/api/personal/review", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ tx_id: tx.id, decision: "REJECTED" }),
              });
              showToast("Movimiento rechazado.");
              await loadPersonalState();
            });
            acts.appendChild(bOk);
            acts.appendChild(bRej);
            row.appendChild(acts);
          }
          if (tx.verification_status === "INCOMPLETE" && tx.gmail_msg_id) {
            const acts = document.createElement("div");
            acts.className = "quick-actions";
            const bRep = document.createElement("button");
            bRep.type = "button";
            bRep.className = "btn";
            bRep.textContent = "Reprocesar movimiento";
            bRep.addEventListener("click", async () => {
              if (!window.confirm("¿Autorizas recuperar nuevamente este correo específico de Gmail para reprocesar su importe?")) return;
              bRep.disabled = true;
              const rr = await fetch("/api/personal/reprocess", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ gmail_msg_id: tx.gmail_msg_id, authorized: true }),
              });
              showToast(rr.ok ? "Movimiento reprocesado (requiere revisión humana)." : "No se pudo reprocesar.");
              await loadPersonalState();
            });
            acts.appendChild(bRep);
            row.appendChild(acts);
          }
          listBox.appendChild(row);
        }
      }
    } catch (_) { showToast("No se pudo cargar la información personal."); }
  }

  async function loadDashboard() {
    const personal = currentSpace === "personal";
    $("budgetCard").hidden = personal;
    $("homePeriod").textContent = personal ? "Últimos tres meses · Solo movimientos con fecha fiable." : "Datos de demostración · diciembre de 2026.";
    $("kpiExpensesNote").textContent = personal ? "Se excluyen las posibles coincidencias." : "Calculado sobre registros verificados.";
    if (currentSpace === "personal") {
      ++dashboardSeq;
      activeFetchController?.abort();
      if (currentView === "review") setView("review");
      await loadPersonalState();
      return;
    }
    const seq = ++dashboardSeq;
    const reqSession = currentSessionId;
    if (activeFetchController) activeFetchController.abort();
    activeFetchController = new AbortController();

    try {
      const r = await fetch(`/api/dashboard?session_id=${encodeURIComponent(reqSession)}`, {
        signal: activeFetchController.signal,
      });
      if (!r.ok) throw new Error("Error cargando datos");
      const data = await r.json();
      if (seq !== dashboardSeq || reqSession !== currentSessionId) return;

      $("homeHeading").textContent = `Hola, ${data.owner_name}`;
      $("clockPill").textContent = data.clock_label;
      $("kpiIncome").textContent = formatAmountObj(data.cards.income);
      $("kpiExpenses").textContent = formatAmountObj(data.cards.expenses);
      $("kpiFlow").textContent = formatAmountObj(data.cards.flow);
      renderBudget(data.cards.budget);
      renderCategories(data.categories);
      renderDuplicateView(data);
      renderHistory(data.history);
      if (currentMode === "academic" && data.academic) {
        $("kpiExpenses").textContent = fmtUsd(data.academic.expenses);
        $("kpiFlow").textContent = fmtUsd(data.academic.balance);
      }
    } catch (err) {
      if (err && err.name === "AbortError") return;
      showToast("No se pudo actualizar el resumen. Intenta de nuevo.");
    }
  }

  async function academicChat(text, session) {
    $("agentActivity").hidden = false;
    $("agentTrace").replaceChildren();
    $("agentProposals").replaceChildren();
    $("agentState").textContent = "Consultando Ollama…";
    agentAbort = new AbortController();
    const runId = crypto.randomUUID();
    cancelAgentRun = () => fetch("/api/academic/cancel", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({session_id:session,run_id:runId})}).catch(() => {});
    const add = (value) => {
      const entry = document.createElement("li");
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = value.event === "iteration" ? `Iteración ${value.iteration}`
        : value.tool ? `${value.tool} · ${value.result ? "Evidencia obtenida" : value.repeated ? "Repetición detenida" : "En revisión"}`
        : "Registro confirmado y saldo actualizado";
      const pre = document.createElement("pre");
      pre.textContent = JSON.stringify(value, null, 2);
      details.append(summary, pre);
      entry.appendChild(details);
      $("agentTrace").appendChild(entry);
    };
    try {
      const response = await fetch("/api/academic/run", {
        method: "POST", headers: {"Content-Type":"application/json"},
        body: JSON.stringify({session_id:session,message:text,run_id:runId}), signal:agentAbort.signal
      });
      if (!response.ok) throw new Error("Consulta no disponible");
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let pending = "";
      while (true) {
        const {done,value} = await reader.read();
        if (done) break;
        pending += value;
        const lines = pending.split("\n");
        pending = lines.pop();
        for (const line of lines) {
          if (session !== currentSessionId) continue;
          const data = JSON.parse(line);
          if (data.event !== "final") { add(data); continue; }
          $("agentState").textContent = `${data.status} · ${data.iterations} iteraciones · ${data.wall_ms} ms · texto del modelo sin verificación`;
          const reply = document.createElement("p");
          reply.textContent = data.answer || "Consulta las observaciones de las herramientas.";
          $("agentProposals").append(reply);
          for (const step of data.trace) {
            if (!step.result) continue;
            const fact = document.createElement("p");
            if (step.tool === "consultar_saldo") fact.textContent = `Saldo contable verificado al ${step.result.fecha}: ${fmtUsd(step.result.saldo_contable_centavos)}.`;
            else if (step.tool === "resumen_por_categoria") fact.textContent = `Gasto registrado del período: ${fmtUsd(step.result.total_centavos)}. Consulta el desglose en la traza.`;
            else if (typeof step.result.gastado_centavos === "number") {
              const limit = step.result.limite_centavos === null ? "sin límite registrado" : fmtUsd(step.result.limite_centavos);
              fact.textContent = `Presupuesto de ${step.result.categoria}: ${fmtUsd(step.result.gastado_centavos)} registrados, ${limit}.`;
            }
            if (fact.textContent) $("agentProposals").append(fact);
          }
          for (const proposal of data.proposals) {
            const button = document.createElement("button");
            button.textContent = `Confirmar ${proposal.tool} ${JSON.stringify(proposal.arguments)}`;
            button.onclick = async () => {
              button.disabled = true;
              try {
                const r = await fetch("/api/academic/confirm", {method:"POST",headers:{"Content-Type":"application/json"},
                  body:JSON.stringify({session_id:session,proposal_id:proposal.id})});
                if (!r.ok) throw new Error("Confirmación rechazada");
                const confirmed = await r.json();
                if (session !== currentSessionId) return;
                add(confirmed);
                if (confirmed.continuation) {
                  const cont = confirmed.continuation;
                  if (cont.answer) {
                    const contReply = document.createElement("p");
                    contReply.className = "academic-continuation-reply";
                    contReply.textContent = cont.answer;
                    $("agentProposals").append(contReply);
                  }
                  for (const step of cont.trace || []) {
                    if (!step.result) continue;
                    const fact = document.createElement("p");
                    if (step.tool === "consultar_saldo") fact.textContent = `Saldo contable verificado al ${step.result.fecha}: ${fmtUsd(step.result.saldo_contable_centavos)}.`;
                    else if (step.tool === "resumen_por_categoria") fact.textContent = `Gasto registrado del período: ${fmtUsd(step.result.total_centavos)}.`;
                    if (fact.textContent) $("agentProposals").append(fact);
                  }
                }
                $("kpiExpenses").textContent = fmtUsd(confirmed.summary.total_centavos);
                $("kpiFlow").textContent = fmtUsd(confirmed.balance.saldo_contable_centavos);
                $("agentState").textContent = "Confirmación guardada en el libro académico.";
              } catch (_) { button.disabled = false; $("agentState").textContent = "No se pudo guardar la propuesta."; }
            };
            $("agentProposals").append(button);
          }
        }
      }
    } catch (err) {
      $("agentState").textContent = err.name === "AbortError" ? "Consulta cancelada." : "Consulta no disponible.";
    } finally {
      agentAbort = null;
      cancelAgentRun = null;
    }
  }

  $("agentCancel").addEventListener("click", () => { cancelAgentRun?.(); agentAbort?.abort(); });

  async function sendMessage(text) {
    const trimmed = (text || "").trim();
    if (!trimmed || isSending) return;
    isSending = true;
    const inp = $("chatInput");
    const btn = $("chatSendBtn");
    const loading = $("chatLoading");
    btn.disabled = true;
    loading.classList.add("visible");
    const reqSession = currentSessionId;

    try {
      if (currentSpace === "personal") {
        const greeting = /^(hola|buenos días|buenas tardes|buenas noches)[!.¿?¡ ]*$/iu.test(trimmed);
        const r = await fetch(greeting ? "/api/greeting" : "/api/personal/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(greeting ? {} : { message: trimmed, use_agent: $("useNeural").checked }),
        });
        const d = await r.json();
        if (currentSpace !== "personal") return;
        if (r.status === 403) {
          await loadPersonalState();
          showToast("Vuelve a conectar Google en Cuentas y Gmail.");
          return;
        }
        if (greeting && d.provider === "local" && !$("neuralChoice").hidden) await loadPersonalState();
        inp.value = "";
        $("useNeural").checked = false;
        personalHistory.push({
          user: trimmed,
          mode: "personal",
          natural_reply: d.natural_reply || d.error || "Sin respuesta",
          status: d.status || "INFO",
          status_label: d.provider ? [d.provider, d.model, d.status].filter(Boolean).join(" · ") : d.status || "Personal",
          wall_ms: 0,
          technical_details: d,
        });
        renderHistory(personalHistory);
        return;
      }
      if (currentMode === "academic") {
        await academicChat(trimmed, reqSession);
        return;
      }
      const r = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: reqSession, message: trimmed, mode: currentMode }),
      });
      if (!r.ok) throw new Error("HTTP error");
      if (reqSession === currentSessionId) {
        inp.value = "";
        await loadDashboard();
      }
    } catch (_) {
      showToast("Error al enviar la pregunta. Tu borrador se conservó.");
    } finally {
      isSending = false;
      btn.disabled = false;
      loading.classList.remove("visible");
    }
  }

  async function doEvidence(action) {
    try {
      const r = await fetch("/api/evidence", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: currentSessionId, action, confirmed: true }),
      });
      const d = await r.json();
      showToast(d.message || "Actualizado");
      await loadDashboard();
    } catch (_) {
      showToast("No se pudo actualizar la evidencia.");
    }
  }

  async function runSecurity(attackId) {
    const box = $("secResultBox");
    box.textContent = "Ejecutando prueba en ruta pública supervisada...";
    try {
      const r = await fetch("/api/security_demo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: currentSessionId, attack_id: attackId }),
      });
      const d = await r.json();
      box.textContent = "";
      const card = document.createElement("div");
      card.className = "card";
      const badge = document.createElement("span");
      badge.className = `badge ${badgeClass(d.status)}`;
      badge.textContent = `${d.status_label} (${d.security_code || d.stage}) · ${d.wall_ms} ms`;
      const p = document.createElement("p");
      p.textContent = `Prueba: "${d.query}" -> ${d.natural_reply}`;
      const det = document.createElement("details");
      det.className = "tech-details";
      const sum = document.createElement("summary");
      sum.textContent = "Ver detalles técnicos";
      const pre = document.createElement("pre");
      pre.className = "tech-pre";
      pre.textContent = JSON.stringify(d.technical_details, null, 2);
      det.appendChild(sum);
      det.appendChild(pre);
      card.appendChild(badge);
      card.appendChild(p);
      card.appendChild(det);
      box.appendChild(card);
    } catch (_) {
      box.textContent = "Error ejecutando la prueba de seguridad.";
    }
  }

  function showTourStep(idx) {
    const banner = $("tourBanner");
    if (idx < 0 || idx >= TOUR_STEPS.length) {
      tourStep = -1;
      banner.classList.remove("active");
      try { localStorage.setItem("finex_tutorial_seen", "1"); } catch (_) {}
      return;
    }
    tourStep = idx;
    const step = TOUR_STEPS[idx];
    setView(step.view);
    $("tourTitle").textContent = step.title;
    $("tourBody").textContent = step.body;
    $("tourPrevBtn").disabled = idx === 0;
    $("tourNextBtn").textContent = idx === TOUR_STEPS.length - 1 ? "Finalizar" : "Siguiente";
    banner.classList.add("active");
  }

  function closeWelcome(startTour) {
    $("welcomeModal").classList.remove("open");
    try { localStorage.setItem("finex_tutorial_seen", "1"); } catch (_) {}
    if (startTour) showTourStep(0);
  }

  // Event bindings (zero inline handlers -> strict CSP compliant)
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => setView(btn.dataset.view));
  });
  $("ctaAskFinex").addEventListener("click", () => { setView("assistant"); $("chatInput").focus(); });

  document.querySelectorAll("[data-quick-ask]").forEach((btn) => {
    btn.addEventListener("click", () => {
      setView("assistant");
      sendMessage(btn.dataset.quickAsk);
    });
  });
  document.querySelectorAll("[data-ask]").forEach((btn) => {
    btn.addEventListener("click", () => sendMessage(btn.dataset.ask));
  });
  document.querySelectorAll("[data-evidence]").forEach((btn) => {
    btn.addEventListener("click", () => doEvidence(btn.dataset.evidence));
  });
  document.querySelectorAll("[data-sec]").forEach((btn) => {
    btn.addEventListener("click", () => runSecurity(btn.dataset.sec));
  });

  $("chatForm").addEventListener("submit", (e) => {
    e.preventDefault();
    sendMessage($("chatInput").value);
  });

  $("userSelect").addEventListener("change", (e) => {
    currentSessionId = e.target.value;
    loadDashboard();
  });
  $("modeSelect").addEventListener("change", (e) => {
    currentMode = e.target.value;
    showToast(`Modo cambiado a: ${currentMode === "academic" ? "FINEX Intelligence" : currentMode === "llm" ? "IA local (Ollama)" : "Rápido (Determinista)"}`);
  });

  $("welcomeStartBtn").addEventListener("click", () => closeWelcome(true));
  $("welcomeExploreBtn").addEventListener("click", () => closeWelcome(false));

  // Real personal Gmail buttons wired to /api/personal/*
  const btnConnect = $("btnConnectGoogle");
  if (btnConnect) {
    btnConnect.addEventListener("click", async () => {
      try {
        const r = await fetch("/api/personal/oauth/start", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({}),
        });
        const d = await r.json();
        if (r.ok && d.auth_url) {
          window.location.assign(d.auth_url);
        } else {
          $("gmailStatusText").textContent = `Estado: ${d.status || "BLOQUEADO"} — ${d.error || "Configura OAuth local"}`;
          showToast(d.error || "OAuth no configurado localmente.");
        }
      } catch (_) {
        showToast("Error iniciando conexión con Google.");
      }
    });
  }
  const btnDisc = $("btnDisconnectGoogle");
  if (btnDisc) {
    btnDisc.addEventListener("click", async () => {
      const r = await fetch("/api/personal/disconnect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      const d = await r.json();
      personalHistory = [];
      renderHistory([]);
      await loadPersonalState();
      showToast(r.ok ? `Desconectado (remoto: ${d.remote_revoked})` : (d.error || "No hay sesión personal activa."));
    });
  }
  const btnDel = $("btnDeleteImported");
  if (btnDel) {
    btnDel.addEventListener("click", async () => {
      const r = await fetch("/api/personal/delete_data", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirmed: true }),
      });
      const d = await r.json();
      personalHistory = [];
      renderHistory([]);
      await loadPersonalState();
      showToast(r.ok ? `Eliminados ${d.deleted} registros importados.` : (d.error || "No hay sesión personal activa."));
    });
  }
  $("repeatTourBtn").addEventListener("click", () => showTourStep(0));
  $("tourPrevBtn").addEventListener("click", () => showTourStep(tourStep - 1));
  $("tourNextBtn").addEventListener("click", () => showTourStep(tourStep + 1));
  $("tourSkipBtn").addEventListener("click", () => showTourStep(-1));
  $("tourCloseBtn").addEventListener("click", () => showTourStep(-1));

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && $("welcomeModal").classList.contains("open")) {
      closeWelcome(false);
    }
  });

  // First-visit onboarding preference only (zero financial data in localStorage)
  try {
    if (!localStorage.getItem("finex_tutorial_seen")) {
      $("welcomeModal").classList.add("open");
    }
  } catch (_) {}

  const spaceSel = $("appSpaceSelect");
  if (spaceSel) {
    spaceSel.addEventListener("change", (e) => {
      currentSpace = e.target.value;
      $("sessionNotice").textContent = "";
      if (currentSpace === "demo") {
        clearTimeout(jobTimer);
        $("personalTxList").replaceChildren();
        $("txSummary").textContent = $("gmailStatusText").textContent = $("personalQuotaText").textContent = "";
        renderJob(null, false);
      }
      loadDashboard();
    });
  }
  const btnAuth = $("btnAuthorizePilot");
  if (btnAuth) {
    btnAuth.addEventListener("click", async () => {
      const sources = [];
      if ($("srcPichincha") && $("srcPichincha").checked) sources.push("banco_pichincha");
      if ($("srcDeuna") && $("srcDeuna").checked) sources.push("deuna");
      const r = await fetch("/api/personal/consent", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          sources,
          period_start: $("personalStart").value,
          period_end: $("personalEnd").value,
          batch_limit: 5,
          confirmed: true,
        }),
      });
      const d = await r.json();
      showToast(r.ok ? "Piloto autorizado (máx. 5 correos)." : (d.error || "Error autorizando piloto."));
      await loadPersonalState();
    });
  }
  const btnSync = $("btnSyncNow");
  if (btnSync) {
    btnSync.addEventListener("click", async () => {
      const r = await fetch("/api/personal/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ batch_limit: 5 }),
      });
      const d = await r.json();
      showToast(r.ok ? `Importados: ${d.inserted}, duplicados: ${d.duplicates_flagged}` : (d.error || "Error importando."));
      await loadPersonalState();
    });
  }

  // Respect URL query params (?mode=personal&view=sources) after OAuth 303 redirect
  try {
    const uq = new URLSearchParams(window.location.search);
    if (uq.get("mode") === "personal" && spaceSel) {
      currentSpace = "personal";
      spaceSel.value = "personal";
    }
    if (uq.get("view")) setView(uq.get("view"));
  } catch (_) {}

  loadDashboard();
})();

/* === TIMI Theme Toggle & Friendly Greeting === */
(function initTimiUX() {
  const savedTheme = localStorage.getItem("timi_theme");
  if (savedTheme === "dark") document.documentElement.setAttribute("data-theme", "dark");
  const btn = document.getElementById("themeToggleBtn");
  if (btn) {
    btn.addEventListener("click", () => {
      const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      localStorage.setItem("timi_theme", next);
    });
  }
})();
