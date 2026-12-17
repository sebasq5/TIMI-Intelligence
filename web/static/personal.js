"use strict";
const $ = (s) => document.querySelector(s),
  page = $("#page"),
  tour = $("#tour");
function el(tag, cls, ...children) {
  const x = document.createElement(tag);
  if (cls) x.className = cls;
  x.append(...children.flat().filter((c) => c != null));
  return x;
}
const box = (cls, ...c) => el("div", cls, ...c),
  p = (t) => el("p", "", t),
  h = (t) => el("h2", "", t),
  card = (...c) => el("article", "panel", ...c),
  row = (...c) => box("row", ...c),
  bold = (t) => el("strong", "", t);
function btn(t, fn, cls = "") {
  const b = el("button", cls, t);
  b.type = "button";
  b.onclick = async () => {
    try {
      await fn();
    } catch {
      notice("No se pudo completar. Revisa tu conexión e inténtalo de nuevo.");
    }
  };
  return b;
}
function field(label, value = "", type = "text") {
  const i = el("input");
  i.type = type;
  i.value = value;
  i.placeholder = label;
  i.setAttribute("aria-label", label);
  return i;
}
function select(label, options, value, onchange) {
  const s = el("select");
  s.setAttribute("aria-label", label);
  for (const [v, t] of options) s.add(new Option(t, v, false, v === value));
  s.onchange = () => onchange(s.value);
  return s;
}
function mascot() {
  const portrait = box("portrait");
  portrait.setAttribute("role", "img");
  portrait.setAttribute("aria-label", "Timi te da la bienvenida");
  return portrait;
}
function fox(big = false) {
  const i = el("img", big ? "fox" : "avatar");
  i.src = "/assets/timi-" + (big ? "logo-fox" : "avatar") + ".png";
  i.alt = "Timi";
  return i;
}
let timer;
function notice(t) {
  const n = $("#toast");
  n.textContent = t;
  clearTimeout(timer);
  timer = setTimeout(() => (n.textContent = ""), 5000);
}
const labels = {
  home: "Inicio",
  review: "Movimientos",
  analysis: "Análisis",
  budgets: "Presupuestos",
  goals: "Ahorros y metas",
  subscriptions: "Suscripciones",
  sources: "Mis cuentas",
  assistant: "Asistente Timi",
  settings: "Configuración",
  help: "Ayuda",
};
const paths = [
  "M3 10L12 3 21 10V21H15V14H9V21H3Z",
  "M3 7H20L16 3M21 17H4L8 21",
  "M4 20V12M12 20V4M20 20V8",
  "M20 8V21H3V5L17 3V8M3 8H20M20 13H14V17H20",
  "M21 12A9 9 0 1 1 12 3M17 12A5 5 0 1 1 12 7M12 12L21 3M17 3V7H21",
  "M3 11A9 9 0 0 1 19 6L21 9M21 4V9H16M21 13A9 9 0 0 1 5 18L3 15M3 20V15H8",
  "M2 9L12 3 22 9ZM5 12V18M12 12V18M19 12V18M3 21H21",
  "M4 4H20V17H10L4 21ZM8 10H9M12 10H13M16 10H17",
  "M4 6H8M12 6H20M4 18H13M17 18H20M12 6A2 2 0 1 1 8 6A2 2 0 1 1 12 6M17 18A2 2 0 1 1 13 18A2 2 0 1 1 17 18",
  "M21 12A9 9 0 1 1 3 12A9 9 0 1 1 21 12M9 9C9 5 16 6 15 10L12 13V14M12 17H12.1",
];
Object.entries(labels).forEach(([v, t], i) => {
  const b = btn(el("span", "", t), () => go(v));
  b.title = t;
  b.setAttribute("aria-label", t);
  b.dataset.view = v;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"),
    path = document.createElementNS(svg.namespaceURI, "path");
  svg.setAttribute("viewBox", "0 0 24 24");
  path.setAttribute("d", paths[i]);
  svg.append(path);
  b.prepend(svg);
  $("nav").append(b);
});
const mobile = matchMedia("(max-width: 800px)"),
  body = document.body;
function closeMenu() {
  body.classList.remove("opened");
}
$("#closeMenu").onclick = $("#shade").onclick = closeMenu;
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeMenu();
});
body.classList.toggle("mini", localStorage.timi_menu === "small");
$("#menu").onclick = () => {
  if (mobile.matches) body.classList.toggle("opened");
  else
    localStorage.timi_menu = body.classList.toggle("mini") ? "small" : "full";
};
function theme() {
  body.classList.toggle("dark", localStorage.timi_theme === "dark");
  $("#theme").textContent = body.classList.contains("dark") ? "☀" : "☾";
}
$("#theme").onclick = () => {
  localStorage.timi_theme = body.classList.contains("dark") ? "light" : "dark";
  theme();
};
theme();
let data = null,
  profile = {},
  historyData = {},
  view = location.search.includes("view=sources") ? "sources" : "home",
  source = "",
  period = "all",
  jobTimer,
  request,
  query = "",
  status = "",
  category = "",
  draft = "";
async function api(path, body, signal) {
  const r = await fetch("/api/personal/" + path, {
    method: body ? "POST" : "GET",
    headers: {
      "Content-Type": "application/json",
      ...(data ? { "X-Timi-Owner": data.email } : {}),
    },
    body: JSON.stringify(body),
    signal,
  });
  if (!r.ok) {
    if (r.status === 403 && data && path !== "sync" && path !== "reprocess") {
      data = null;
      location.reload();
    }
    throw Object.assign(Error(path), { status: r.status });
  }
  return r.json();
}
let writes = Promise.resolve();
async function save(key, value) {
  if (data) {
    const snapshot = structuredClone(value);
    writes = writes
      .catch(() => {})
      .then(() => api("ui", { key, value: snapshot }));
    await writes;
  } else if (key === "profile") localStorage.timi_intro = JSON.stringify(value);
}
async function load(first = false) {
  let incoming;
  try {
    incoming = await api("status");
  } catch (error) {
    if (error.status !== 403) {
      page.replaceChildren(
        card(
          h("No pudimos consultar tus datos"),
          p("Comprueba la conexión con Timi y vuelve a intentarlo."),
          btn("Reintentar", () => location.reload(), "primary"),
        ),
      );
      return;
    }
    incoming = null;
  }
  if (data && data.email !== incoming?.email) return location.reload();
  data = incoming;
  if (first) {
    profile = data?.ui.profile || JSON.parse(localStorage.timi_intro || "{}");
    if (data && localStorage.timi_intro) {
      if (!data.ui.profile) await save("profile", profile);
      localStorage.removeItem("timi_intro");
    }
    historyData = data?.ui.history || {};
  }
  render();
  if (first && !profile.done && view !== "sources") welcome(profile.step || 0);
}
const goals = [
  "Controlar gastos",
  "Ahorrar dinero",
  "Organizar cuentas",
  "Crear presupuestos",
  "Mejorar hábitos financieros",
];
function welcome(n) {
  const steps = [
    ["¡Hola! Soy Timi", "Tu dinero es astuto. Timi también."],
    ["¿Qué quieres conseguir?", "Elige todas las opciones que te interesen."],
    [
      "Conecta tu correo",
      "En Mis cuentas eliges qué avisos de pago leer. Puedes desconectarte cuando quieras.",
    ],
    [
      "Tú decides qué cuenta",
      "En Movimientos revisas cada importe antes de incluirlo. En Inicio verás cuánto entra y cuánto sale.",
    ],
    [
      "Pregúntame con tus palabras",
      "Prueba con «¿Cuánto gasté este mes?» en Asistente Timi. Te mostraré solo lo que pueda verificar.",
    ],
  ];
  const [title, detail] = steps[n],
    head = el("h1", "", title);
  head.id = "step";
  tour.replaceChildren(
    n === 0 ? mascot() : fox(true),
    p("Paso " + (n + 1) + " de 5"),
    head,
    p(detail),
  );
  const update = () => {
    profile.done = false;
    profile.step = n;
    save("profile", profile).catch(() => notice("No se guardó el progreso."));
  };
  if (n === 0) {
    const name = field("¿Cómo quieres que te llame?", profile.name);
    name.maxLength = 36;
    name.oninput = () => {
      profile.name = name.value;
      update();
    };
    tour.append(el("label", "", "¿Cómo quieres que te llame?", name));
  }
  if (n === 1)
    for (const goal of goals) {
      const c = field(goal, goal, "checkbox");
      c.checked = profile.goals?.includes(goal) || false;
      c.onchange = () => {
        profile.goals = [...tour.querySelectorAll(":checked")].map(
          (i) => i.value,
        );
        update();
      };
      tour.append(el("label", "choice", c, goal));
    }
  async function move(step) {
    profile.step = step;
    profile.done = step === 5;
    await save("profile", profile);
    if (profile.done) {
      tour.close();
      render();
    } else welcome(step);
  }
  tour.append(
    row(
      btn("Omitir", () => move(5), "link"),
      n ? btn("Atrás", () => move(n - 1)) : null,
      btn(n === 4 ? "Empezar" : "Continuar", () => move(n + 1), "primary"),
    ),
  );
  tour.oncancel = (e) => {
    e.preventDefault();
    move(5);
  };
  if (!tour.open) tour.showModal();
}
const money = (n) =>
  Number.isSafeInteger(n)
    ? (n < 0 ? "−" : "") + "$" + new Intl.NumberFormat("es-EC", {
        minimumFractionDigits: 2, maximumFractionDigits: 2,
      }).format(Math.abs(n) / 100)
    : "Sin datos";
const clean = (t) =>
  String(t || "")
    .replace(/finex/gi, "Timi")
    .replaceAll("_", " ")
    .trim();
const entity = (t) =>
  (clean(t.entity)
    .replace(/banco pichincha/i, "Banco Pichincha")
    .replace(/deuna/i, "Deuna") || "Entidad sin identificar") +
  (t.account ? " · " + clean(t.account) : "");
const cat = (t) => clean(t.category) || "Sin clasificar";
const desc = (t) =>
  clean(t.merchant) ||
  { EXPENSE: "Gasto", INCOME: "Ingreso", TRANSFER_INTERNAL: "Transferencia" }[
    t.tx_type
  ] ||
  "Aviso sin descripción";
const date = (d) => (d ? d.split("-").reverse().join("/") : "Sin fecha");
const txs = () => data?.transactions || [],
  records = () => data?.records || [],
  transferReviews = () => data?.transfer_review || [],
  pending = () => [
    ...txs().filter((t) => !["CONFIRMED", "REJECTED"].includes(t.verification_status)),
    ...transferReviews(),
  ];
const jump = (t, v, cls = "") => btn(t, () => go(v), cls);
const hello = () => "Hola" + (profile.name ? ", " + profile.name : "");
function empty(title, detail, v = "sources", action = "Ir a Mis cuentas") {
  return box("empty", fox(), h(title), p(detail), jump(action, v, "primary"));
}
function filters() {
  const sources = [...new Set([...records(), ...txs()].map(entity))];
  const options = [
    ["all", "Últimos 3 meses"],
    ...Array.from(new Set(records().map((t) => t.tx_date.slice(0, 7))))
      .sort()
      .reverse()
      .map((m) => [
        m,
        new Date(m + "-01T12:00").toLocaleDateString("es-EC", {
          month: "long",
          year: "numeric",
        }),
      ]),
  ];
  return row(
    select("Período", options, period, (v) => {
      period = v;
      render();
    }),
    sourceSelect(sources),
  );
}
function sourceSelect(sources) {
  return select(
    "Cuenta o entidad",
    [["", "Todas las fuentes"], ...sources.map((s) => [s, s])],
    source,
    (v) => {
      source = v;
      render();
    },
  );
}
function scoped() {
  return records()
    .filter(
      (t) =>
        (!source || entity(t) === source) &&
        (period === "all" || t.tx_date.startsWith(period)),
    )
    .sort((a, b) => b.tx_date.localeCompare(a.tx_date));
}
function selectedWindow() {
  if (period === "all") return data.window;
  const [year, month] = period.split("-").map(Number);
  const last = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const start = period + "-01", end = period + "-" + String(last).padStart(2, "0");
  return [start > data.window[0] ? start : data.window[0], end < data.window[1] ? end : data.window[1]];
}
function bars(values) {
  const max = Math.max(1, ...values.map((v) => v[1]));
  return values.map(([t, n]) => {
    const bar = el("progress");
    bar.max = max;
    bar.value = n;
    bar.setAttribute("aria-label", t);
    return box("bar", row(t, bold(money(n))), bar);
  });
}
function insightCards(insights, full = false) {
  if (!insights) return [];
  const visible = insights.habits.filter(h => full || h.status !== "rejected" || h.resurface);
  const result = [];
  if (full) {
    result.push(card(h("Comercios y destinatarios"), p("Usamos movimientos confirmados y excluimos extractos con diferencias en sus totales. Solo se agrupan nombres exactamente iguales de la misma entidad. El nombre procede del aviso o extracto."), insights.groups.merchant.length ? bars(insights.groups.merchant.slice(0, 8).map(x => [clean(x.label), x.amount_cents])) : p("Aún no hay comercios identificados.")));
    result.push(card(h("Gastos por día y semana"), p("Importes observados en el período elegido."), insights.groups.day.length ? bars(insights.groups.day.slice(0, 7).map(x => [date(x.label), x.amount_cents])) : p("Todavía no hay gastos con fecha."), h("Semanas"), insights.groups.week.length ? bars(insights.groups.week.map(x => [x.label, x.amount_cents])) : p("Sin datos.")));
    result.push(card(h("Horarios de gasto"), insights.time_count ? p("Las horas proceden de avisos que indican fecha y zona horaria para la operación. Se muestran en hora de Ecuador. La franja nocturna usada aquí es de 21:00 a 06:00.") : p("Aún no tengo horas de operación identificadas con fecha y zona horaria. La hora de llegada de un correo no indica cuándo pagaste."), insights.time_count ? bars(insights.groups.hour.map(x => [x.label, x.amount_cents])) : null, insights.time_count ? p("Noche · " + insights.night_count + " movimientos por " + money(insights.night_cents) + ". " + insights.time_unavailable + " movimientos sin hora quedan fuera.") : null));
    if (profile.university_break) {
      const match = insights.university_break;
      result.push(card(h("Tu horario de descanso"), match ? p(match.count + " pagos por " + money(match.total_cents) + " coinciden con el horario que compartiste, en " + match.days + " días. Coincidir no explica qué compraste ni por qué.") : p(insights.time_count ? "Todavía no hay suficientes coincidencias para mostrar una pista." : "Necesito horas de operación con fecha y zona horaria para comparar tus pagos con este horario.")));
    }
    if (insights.applied_count) result.push(card(h("Etiquetas que me enseñaste"), p("Apliqué tus categorías confirmadas a " + insights.applied_count + " movimientos sin clasificar. Las categorías que ya elegiste para un movimiento se conservan."), bars(insights.groups.category.map(x => [x.label, x.amount_cents])), insights.groups.subcategory.length ? bars(insights.groups.subcategory.map(x => [x.label, x.amount_cents])) : null));
  }
  if (!visible.length && full) result.push(card(h("Pistas sobre tus hábitos"), p("Necesito al menos tres días con pagos al mismo comercio o destinatario para mostrar una pista.")));
  for (const item of (full ? visible : visible.filter(x => x.status !== "confirmed").slice(0, 2))) {
    const state = item.status === "confirmed" ? "Confirmado" : item.status === "rejected" ? "Descartado" : "Por confirmar";
    let explanation = item.count + " pagos en " + item.days + " días · " + money(item.total_cents) + " en el período.";
    if (item.possible_subscription) explanation += " La frecuencia y el importe sugieren una posible suscripción. Compruébala antes de decidir.";
    else if (item.small) explanation += " Cada pago es pequeño frente a tus gastos habituales, pero juntos suman. Un pago pequeño puede ser necesario.";
    if (item.cluster_start !== null) {
      explanation += " " + item.cluster_count + " pagos con hora conocida se concentran desde las " + String(item.cluster_start).padStart(2, "0") + ":00 durante tres horas.";
      if (item.cluster_start >= 10 && item.cluster_start <= 14) explanation += " ¿Podría coincidir con tus almuerzos?";
    }
    if (item.resurface && item.status === "rejected") explanation += " Hay nuevos movimientos desde tu última revisión.";
    const save = async decision => {
      let category = "", subcategory = "";
      if (decision !== "reject") {
        category = prompt("¿Qué categoría quieres sugerir para pagos sin clasificar de este comercio?", item.category || "");
        if (category === null) return;
        category = category.trim();
        if (!category || category.length > 48) return notice("Escribe una categoría de hasta 48 caracteres.");
        subcategory = prompt("Subcategoría opcional", item.subcategory || "");
        if (subcategory === null) return;
        subcategory = subcategory.trim();
        if (subcategory.length > 48) return notice("La subcategoría puede tener hasta 48 caracteres.");
      }
      if (!confirm(decision === "reject" ? "¿Descartar esta pista?" : "¿Guardar esta categoría para el mismo comercio y entidad? Los movimientos que ya tienen categoría no se cambiarán.")) return;
      await api("habits", {id:item.id, decision, category, subcategory, confirmed:true});
      await load(); notice("Tu decisión quedó guardada.");
    };
    result.push(card(h(item.merchant), p(clean(item.entity) + " · " + state), p(explanation), item.category ? p("Tu etiqueta · " + item.category + (item.subcategory ? " / " + item.subcategory : "")) : p("La repetición es una pista. No conozco todavía la finalidad de estos pagos."), row(btn(item.status === "confirmed" ? "Corregir etiqueta" : "Confirmar etiqueta", () => save(item.status === "confirmed" ? "correct" : "confirm")), item.status !== "rejected" ? btn("Descartar pista", () => save("reject")) : null)));
  }
  return result;
}

function dashboard() {
  const rows = scoped(),
    sum = (k) =>
      rows.reduce((a, t) => a + (t.tx_type === k ? t.amount_cents : 0), 0),
    inc = sum("INCOME"),
    out = sum("EXPENSE");
  const groups = new Map();
  for (const t of rows)
    if (t.tx_type === "EXPENSE")
      groups.set(cat(t), (groups.get(cat(t)) || 0) + t.amount_cents);
  const sorted = [...groups].sort((a, b) => b[1] - a[1]);
  page.append(
    box(
      "heading",
      el("h1", "", view === "home" ? hello() : labels.analysis),
      data ? filters() : jump("Conectar Gmail", "sources", "primary"),
    ),
  );
  if (!data) {
    const target = profile.goals?.[0];
    page.append(
      box(
        "panel first",
        mascot(),
        h(
          target
            ? "Tu objetivo · " + target
            : "Tu dinero es astuto. Timi también.",
        ),
        p(
          "Empieza con avisos de pagos de Gmail. Elige los que quieres revisar y confirma qué movimientos incluir.",
        ),
        jump("Cómo funciona", "help", "link"),
      ),
      box(
        "metrics",
        metricGuest("Flujo neto", "Ingresos menos gastos", "net"),
        metricGuest("Ingresos", "Dinero que recibes", "kpiIncome"),
        metricGuest("Gastos", "Pagos y compras", "kpiExpenses"),
      ),
      card(
        h("Actividad reciente"),
        p(
          "Todavía no hay una cuenta conectada. Aquí verás tus movimientos después de revisarlos.",
        ),
      ),
    );
    return;
  }
  function metricGuest(title, note, id) {
    const value = el("strong", "value", "—");
    value.id = id;
    return card(title, value, p(note));
  }
  if (data)
    page.append(
      p(
        "Período consultado del " +
          selectedWindow().map(date).join(" al ") +
          ". Solo se suman movimientos verificados. El primer y el último mes pueden estar incompletos.",
      ),
    );
  if (data?.blocked)
    page.append(
      p("Hay datos contradictorios. No podemos mostrar totales fiables."),
    );
  if (data?.summary?.partial || pending().length || data?.uncertain)
    page.append(
      p("Información parcial. Pueden faltar días o movimientos por revisar."),
    );
  const metric = (label, n, note, id) => {
    const value = el("strong", "value", rows.length ? money(n) : "—");
    value.id = id;
    if (id === "net" && rows.length && n < 0) value.classList.add("negative");
    return card(label, value, p(note));
  };
  page.append(
    box(
      "metrics",
      metric("Flujo neto", inc - out, "Ingresos menos gastos", "net"),
      metric("Ingresos", inc, "Entradas verificadas", "kpiIncome"),
      metric("Gastos", out, "Salidas verificadas", "kpiExpenses"),
    ),
  );
  page.append(
    p(
      "El flujo no equivale al saldo bancario ni al ahorro. Gmail no permite conocerlos.",
    ),
  );
  const balances = (data?.balances || []).filter(
    (b) => !source || entity(b) === source,
  );
  if (balances.length && period === "all")
    page.append(
      card(
        h("Saldos al cierre de los extractos"),
        p(
          "Son saldos históricos. Consulta a tu banco para conocer el saldo actual.",
        ),
        balances.map((b) =>
          row(
            entity(b),
            clean(b.cutoff_date),
            bold(money(b.closing_balance_cents)),
          ),
        ),
      ),
    );
  const tip = pending().length
    ? [
        "Tienes " + pending().length + " por revisar en todas las fuentes",
        "Comprueba los importes y descarta avisos repetidos antes de contar estos gastos.",
        "review",
        "Revisar ahora",
      ]
    : sorted.length && sorted[0][0].toLowerCase() === "sin clasificar"
      ? ["Hay gastos sin categoría", "Clasificarlos puede ayudarte a entender mejor tus gastos.", "review", "Ver movimientos"]
    : sorted.length
      ? [
          "La categoría con más gastos es " + sorted[0][0],
          money(sorted[0][1]) +
            " en el período elegido. Revisa qué compras lo explican.",
          "review",
          "Ver movimientos",
        ]
      : [
          "Empecemos por tus cuentas",
          "Elige los avisos que quieres importar. Tú decides cuáles incluir.",
          "sources",
          "Mis cuentas",
        ];
  page.append(
    box(
      "columns",
      card(
        h(view === "home" ? "Gastos por categoría" : "Entradas y salidas"),
        rows.length
          ? view === "home"
            ? sorted.length
              ? bars(sorted)
              : p("No hay gastos verificados.")
            : bars([
                ["Ingresos", inc],
                ["Gastos", out],
              ])
          : empty(
              "Sin movimientos verificables",
              data
                ? "Comprueba tus fuentes o cambia los filtros."
                : "Conecta Gmail para ver tus gastos.",
            ),
      ),
      box(
        "panel tip",
        mascot(),
        h(tip[0]),
        p(tip[1]),
        btn(
          tip[3],
          () => {
            if (tip[2] === "review") {
              source = query = category = "";
              status = pending().length ? "open" : "";
            }
            go(tip[2]);
          },
          "link",
        ),
      ),
    ),
  );
  if (view === "analysis" && rows.length) {
    const months = [...new Set(rows.map((t) => t.tx_date.slice(0, 7)))];
    page.append(
      card(
        h("Gastos por mes"),
        bars(
          months.map((m) => [
            m,
            rows.reduce(
              (n, t) =>
                n +
                (t.tx_date.startsWith(m) && t.tx_type === "EXPENSE"
                  ? t.amount_cents
                  : 0),
              0,
            ),
          ]),
        ),
        h("Distribución de gastos"),
        bars(sorted),
      ),
    );
  }
  if (data?.insights && period === "all" && !source) {
    const cards = insightCards(data.insights, view === "analysis");
    if (cards.length) page.append(h(view === "analysis" ? "Tus patrones" : "Pistas de Timi"), ...cards);
  } else if (view === "analysis" && data?.insights) page.append(p("Para consultar todas las pistas, selecciona los últimos tres meses y todas las fuentes."));
  if (view === "home")
    page.append(
      card(
        box(
          "heading",
          h("Actividad reciente"),
          jump("Ver movimientos →", "review", "link"),
        ),
        rows.length
          ? rows.slice(0, 5).map((t) => line(t))
          : p("Aquí aparecerán tus últimos movimientos verificados."),
      ),
      row(
        jump("Preguntar a Timi", "assistant"),
        jump("Actualizar información", "sources"),
      ),
    );
}
const states = {
  PENDING_REVIEW: "Por revisar",
  CONFIRMED: "Confirmado",
  REJECTED: "Descartado",
  INCOMPLETE: "Faltan datos",
  DUPLICATE_CANDIDATE: "Posible duplicado",
  QUARANTINE: "Bloqueado por seguridad",
  TRANSFER_REVIEW: "Transferencia por revisar",
};
const cats = [
  "Alimentación",
  "Transporte",
  "Hogar",
  "Salud",
  "Compras",
  "Educación",
  "Ocio",
  "Servicios",
  "Otros",
  "Sin clasificar",
];
function line(t, edit = false) {
  const st = t.verification_status,
    kind = t.tx_type,
    sign = kind === "INCOME" ? "+ " : kind === "EXPENSE" ? "− " : "",
    amount =
      t.currency && t.currency !== "USD"
        ? t.currency + " · sin convertir"
        : sign + money(t.amount_cents);
  const item = box(
    "entry",
    box(
      "item",
      box(
        "",
        bold(desc(t)),
        p(
          date(t.tx_date) +
            " · " +
            entity(t) +
            " · " +
            (String(t.id).startsWith("pdf:") ? "Extracto" : "Gmail"),
        ),
      ),
      box("", bold(cat(t)), t.subcategory ? p(clean(t.subcategory)) : null, p(states[st] || "Verificado")),
      el("strong", kind === "INCOME" ? "green" : "", amount),
    ),
  );
  if (st === "TRANSFER_REVIEW") {
    item.append(p("Todavía no está claro si esta operación fue entre cuentas propias. Se mantiene fuera de los totales. La confirmación desde esta pantalla aún no está disponible."));
    return item;
  }
  if (edit && t.classification_provenance) {
    item.append(p("Clasificación automática · " + clean(t.classification_provenance)), btn("Revertir clasificación", async () => {
      if (!confirm("¿Quitar esta clasificación automática?")) return;
      await api("classification/revert", {record_id:String(t.id).startsWith('pdf:') ? t.id : 'gmail:'+t.id, confirmed:true});
      await load();
    }));
  }
  if (!edit || !st) return item;
  const actions = row();
  if (t.category_auto) {
    item.append(p("Categoría automática basada en movimientos similares."));
    actions.append(btn("Revertir categoría automática", async () => {
      if (!confirm("¿Quitar esta categoría automática y desactivar la regla para este comercio?")) return;
      await api("category/revert", {tx_id:t.id, confirmed:true});
      await load();
    }));
  }
  if (["CONFIRMED", "PENDING_REVIEW"].includes(st)) {
    const s = select(
      "Categoría de " + desc(t),
      [["", "Cambiar categoría"], ...cats.map((c) => [c, c])],
      "",
      async (v) => {
        s.value = "";
        if (
          !v ||
          !confirm("¿Cambiar la categoría de " + desc(t) + " a " + v + "?")
        )
          return;
        try {
          await api("category", { tx_id: t.id, category: v, confirmed: true });
          category = "";
          await load();
        } catch {
          notice("No se pudo guardar la categoría.");
        }
      },
    );
    actions.append(s);
  }
  function decision(label, d) {
    return btn(label, async () => {
      if (
        !confirm(
          "¿" +
            label +
            " " +
            desc(t) +
            " por " +
            amount +
            " del " +
            date(t.tx_date) +
            "? " +
            (d === "CONFIRMED"
              ? "Se incluirá si no coincide con otro registro."
              : "Quedará fuera de los totales."),
        )
      )
        return;
      const r = await api("review", { tx_id: t.id, decision: d });
      if (!r.updated) notice("No se pudo actualizar.");
      await load();
    });
  }
  if (st === "PENDING_REVIEW") {
    const check = field("Seleccionar " + desc(t), t.id, "checkbox");
    check.className = "bulk-review-cb";
    actions.append(check, decision("Confirmar", "CONFIRMED"));
  }
  if (st === "DUPLICATE_CANDIDATE") {
    const matches = txs().filter(
      (x) =>
        x.id !== t.id &&
        x.tx_date === t.tx_date &&
        x.amount_cents === t.amount_cents &&
        x.merchant === t.merchant &&
        x.tx_type === kind &&
        x.verification_status !== "REJECTED",
    );
    item.append(
      p("No se suma. Compara este aviso con los demás antes de descartarlo."),
      ...matches.map((x) =>
        p(
          "Coincidencia · " +
            entity(x) +
            " · " +
            desc(x) +
            " · " +
            money(x.amount_cents) +
            " · " +
            states[x.verification_status],
        ),
      ),
    );
  }
  if (st === "INCOMPLETE")
    actions.append(
      btn("Volver a leer", async () => {
        if (
          confirm(
            "¿Volver a leer este correo para buscar los datos que faltan?",
          )
        ) {
          await api("reprocess", {
            gmail_msg_id: t.gmail_msg_id,
            authorized: true,
          });
          await load();
        }
      }),
    );
  if (st !== "CONFIRMED" && st !== "REJECTED")
    actions.append(decision("Descartar", "REJECTED"));
  if (actions.childElementCount) item.append(actions);
  return item;
}
function movements() {
  const all = [
    ...txs(),
    ...records().filter((t) => t.id.startsWith("pdf:")),
    ...transferReviews(),
  ].sort((a, b) => (b.tx_date || "").localeCompare(a.tx_date || ""));
  const search = field("Buscar comercio o descripción", query, "search"),
    list = box("list"),
    summary = p("");
  list.id = "personalTxList";
  summary.id = "txSummary";
  const apply = () => {
    const open = new Set(pending());
    const rows = all.filter(
      (t) =>
        (!source || entity(t) === source) &&
        (!status ||
          (status === "open"
            ? open.has(t)
            : status === (t.verification_status || "pdf"))) &&
        (!category || cat(t) === category) &&
        desc(t).toLowerCase().includes(query.toLowerCase()),
    );
    summary.textContent =
      rows.length +
      " resultados · " +
      pending().length +
      " pendientes en todas las fuentes (incluye transferencias del período consultado)";
    list.replaceChildren(
      ...(rows.length
        ? rows.map((t) => line(t, true))
        : [
            empty(
              "No hay movimientos",
              all.length
                ? "Prueba con otros filtros."
                : "Importa tus primeros avisos de pago.",
            ),
          ]),
    );
  };
  search.oninput = () => {
    query = search.value;
    apply();
  };
  page.append(
    el("h1", "", "Movimientos"),
    p(
      "Avisos de Gmail de todas las fechas y extractos verificados de los últimos tres meses. Un aviso confirmado puede estar incluido en un extracto y se cuenta una sola vez.",
    ),
    card(
      row(
        search,
        sourceSelect([...new Set(all.map(entity))]),
        select(
          "Estado",
          [
            ["", "Todos los estados"],
            ["open", "Pendientes"],
            ...Object.entries(states),
            ["pdf", "Extractos"],
          ],
          status,
          (v) => {
            status = v;
            apply();
          },
        ),
        select(
          "Categoría",
          [
            ["", "Todas las categorías"],
            ...[...new Set(all.map(cat))].map((c) => [c, c]),
          ],
          category,
          (v) => {
            category = v;
            apply();
          },
        ),
      ),
      summary,
      list,
    ),
  );
  if (all.some((t) => t.verification_status === "PENDING_REVIEW"))
    page.append(
      btn("Confirmar seleccionados", async () => {
        const ids = [...list.querySelectorAll(":checked")]
          .filter((i) => i.type === "checkbox")
          .map((i) => Number(i.value));
        if (!ids.length) return notice("Selecciona movimientos por revisar.");
        if (
          confirm(
            "¿Confirmar los " +
              ids.length +
              " movimientos seleccionados para incluirlos si son válidos?",
          )
        ) {
          await api("review/bulk", { tx_ids: ids, decision: "CONFIRMED" });
          await load();
        }
      }),
    );
  apply();
}
function sources() {
  const info = h(
    data
      ? "Gmail · " +
          data.email +
          (data.oauth.connected ? "" : " · Sin conexión")
      : "Gmail · Desconectado",
  );
  info.id = "gmailStatusText";
  const connect = btn(
    "Conectar Gmail",
    async () => {
      try {
        location.assign((await api("oauth/start", {})).auth_url);
      } catch {
        notice(
          "La conexión con Google no está disponible. Pide ayuda a quien instaló Timi.",
        );
      }
    },
    "primary",
  );
  connect.id = "btnConnectGoogle";
  page.append(
    el("h1", "", "Mis cuentas"),
    card(
      info,
      p(
        "Google permite leer tu correo. Timi busca avisos de Banco Pichincha y Deuna. No puede enviar ni borrar mensajes, mover dinero ni consultar directamente tu banco.",
      ),
      data?.oauth.connected
        ? btn("Desconectar Gmail", async () => {
            if (
              confirm(
                "¿Desconectar Gmail y cerrar la sesión? Los movimientos guardados se conservarán.",
              )
            ) {
              const r = await api("disconnect", {});
              if (!r.remote_revoked)
                alert(
                  "Se cerró la sesión local. Revisa el acceso de Timi en tu cuenta de Google.",
                );
              location.replace("/");
            }
          })
        : connect,
    ),
  );
  if (!data) return;
  const q = data.quota_and_consent,
    c = q.consent,
    left = q.max_messages - q.used_messages,
    j = data.historical,
    active = ["idle", "running", "paused"].includes(j?.status);
  const entities = [...new Set([...txs(), ...records()].map(entity))];
  page.append(
    card(
      h("Origen de tus movimientos"),
      p(entities.join(" / ") || "Todavía no hay entidades identificadas."),
      p(
        "Los avisos sin número de cuenta se agrupan por entidad. Los extractos muestran la cuenta protegida cuando está disponible.",
      ),
      p(
        "Última actualización registrada · " +
          (data.ui.updated
            ? new Date(data.ui.updated * 1000).toLocaleString("es-EC")
            : "Sin fecha disponible"),
      ),
      jump(
        "Ver movimientos · " + pending().length + " pendientes",
        "review",
        "link",
      ),
    ),
  );
  if (!data.oauth.connected) {
    page.append(p("Vuelve a conectar Gmail para actualizar tus movimientos."));
    return;
  }
  const job = card(
    h("Importar los últimos 90 días"),
    p(
      "Busca avisos de ambas entidades sin el límite de la importación corta. Revisa los resultados antes de sumarlos.",
    ),
  );
  const stage = p("");
  stage.id = "jobState";
  job.append(stage);
  function progress(state) {
    stage.textContent = state
      ? ({
          idle: "Preparando",
          running: "Buscando",
          paused: "En pausa",
          completed: "Finalizada",
          cancelled: "Cancelada",
          error: "No se pudo completar",
          stopped_on_errors: "Detenida por errores",
        }[state.status] || "En revisión") +
        " · " +
        state.processed +
        " procesados · " +
        state.errors +
        " errores"
      : "Sin importación en curso";
  }
  progress(j);
  const controls = row();
  for (const [a, label] of active
    ? [
        [
          j.status === "paused" ? "resume" : "pause",
          j.status === "paused" ? "Reanudar" : "Pausar",
        ],
        ["cancel", "Cancelar"],
      ]
    : [["start", "Importar 90 días"]]) {
    const b = btn(label, async () => {
      if (
        a === "start" &&
        !confirm(
          "¿Leer los avisos de Banco Pichincha y Deuna de los últimos 90 días para revisarlos?",
        )
      )
        return;
      b.disabled = true;
      try {
        await api(
          "historical/" + (a === "start" ? "start" : "control"),
          a === "start" ? {} : { action: a },
        );
        await load();
      } finally {
        b.disabled = false;
      }
    });
    b.dataset.job = a;
    controls.append(b);
  }
  job.append(controls);
  page.append(job);
  if (active)
    jobTimer = setTimeout(async function poll() {
      try {
        const { state } = await api("historical/status");
        if (!stage.isConnected) return;
        if (state?.status !== j.status) return load();
        progress(state);
        jobTimer = setTimeout(poll, 2000);
      } catch {
        notice("Vuelve a abrir Mis cuentas para actualizar el progreso.");
      }
    }, 2000);
  const from = field("Desde", c?.period_start || data.window[0], "date"),
    until = field(
      "Antes de",
      c?.period_end ||
        new Date(Date.parse(data.window[1]) + 86400000)
          .toISOString()
          .slice(0, 10),
      "date",
    );
  const chosen = [],
    checks = ["banco_pichincha", "deuna"].map((s, i) => {
      const check = field(s, s, "checkbox");
      check.checked = c ? c.sources_csv.includes(s) : true;
      chosen.push(check);
      return el("label", "choice", check, i ? "Deuna" : "Banco Pichincha");
    });
  const authorize = btn("Autorizar lectura", async () => {
    const sources = chosen.filter((b) => b.checked).map((b) => b.value);
    if (!sources.length || !from.value || from.value >= until.value)
      return notice("Elige una entidad y un intervalo válido.");
    if (
      confirm(
        "¿Autorizar la lectura de hasta 5 correos por actualización para las fechas y entidades elegidas?",
      )
    ) {
      await api("consent", {
        sources,
        period_start: from.value,
        period_end: until.value,
        batch_limit: 5,
        confirmed: true,
      });
      await load();
    }
  });
  authorize.id = "btnAuthorizePilot";
  const sync = btn(
    "Actualizar ahora",
    async () => {
      sync.disabled = true;
      try {
        const r = await api("sync", {
          batch_limit: Math.min(5, left, c.batch_limit),
        });
        await load();
        notice(r.fetched + " correos leídos. Revisa los movimientos.");
      } finally {
        sync.disabled = false;
      }
    },
    "primary",
  );
  sync.id = "btnSyncNow";
  const quota = p(
    left +
      " de " +
      q.max_messages +
      " correos disponibles · Hasta 5 por actualización.",
  );
  quota.id = "personalQuotaText";
  page.append(
    card(
      h("Importación corta"),
      quota,
      row(checks),
      row(el("label", "", "Desde", from), el("label", "", "Antes de", until)),
      authorize,
      q.consent_active
        ? p(
            "Permiso vigente para " +
              clean(c.sources_csv) +
              " del " +
              date(c.period_start) +
              " hasta antes del " +
              date(c.period_end) +
              ". Guarda los cambios antes de actualizar.",
          )
        : null,
      q.consent_active && left ? sync : null,
    ),
    btn(
      "Eliminar todos los datos importados",
      async () => {
        if (
          confirm(
            "¿Borrar los movimientos de Gmail, los extractos, sus coincidencias y las conversaciones guardadas? Esta acción no se puede deshacer.",
          )
        ) {
          if (request || active)
            return notice(
              "Espera a que termine la consulta o la importación antes de eliminar datos.",
            );
          await writes.catch(() => {});
          await api("delete_data", { confirmed: true });
          historyData = {};
          await load();
        }
      },
      "link",
    ),
  );
}
// A deliberately small Markdown grammar. Untrusted text never becomes HTML or a URL.
function markdown(text) {
  const result = box("markdown"),
    lines = text.split("\n");
  const parts = (t) =>
    t
      .split(/(\*\*[^*]+\*\*)/g)
      .map((v, i) => (i % 2 ? bold(v.slice(2, -2)) : v));
  const cells = (t) =>
    t
      .trim()
      .replace(/^\||\|$/g, "")
      .split("|")
      .map((x) => x.trim());
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (
      l.includes("|") &&
      lines[i + 1]?.includes("|") &&
      cells(lines[i + 1]).every((c) => /^:?-{3,}:?$/.test(c))
    ) {
      const table = el("table"),
        tr = (t, k) =>
          el(
            "tr",
            "",
            cells(t).map((c) => el(k, "", parts(c))),
          );
      table.append(tr(l, "th"));
      i++;
      while (lines[i + 1]?.includes("|")) table.append(tr(lines[++i], "td"));
      result.append(box("scroll", table));
      continue;
    }
    const list = l.match(/^([-*]|\d+\.)\s+(.+)/);
    if (list) {
      const k = list[1].endsWith(".") ? "ol" : "ul";
      if (result.lastElementChild?.localName !== k) result.append(el(k));
      result.lastElementChild.append(el("li", "", parts(list[2])));
    } else
      result.append(
        el(
          /^#{1,6} /.test(l) ? "h3" : "p",
          "",
          parts(l.replace(/^#{1,6} /, "")),
        ),
      );
  }
  return result;
}
function answerText(d) {
  if (
    ["INCONSISTENT", "MODEL_INCONSISTENT"].includes(d.status) ||
    d.audit?.errors?.length
  )
    return "Hay datos contradictorios. Revisa tus movimientos antes de usar estos totales.";
  if (d.intent === "GREETING")
    return hello() + ". ¿Qué quieres saber de tus gastos?";
  if ((d.status === "ERROR" || d.status === "BUDGET_EXCEEDED") && d.options?.includes("Continuar"))
    return d.natural_reply;
  if (d.status === "ERROR")
    return "No pude responder ahora. Prueba con una pregunta sobre gastos de este mes.";
  if (d.status === "BUDGET_EXCEEDED")
    return "Has alcanzado el límite de consultas avanzadas. Puedes seguir consultando importes simples.";
  if (
    !d.natural_reply ||
    /api key|deepseek|ollama|llm|oauth|detalles técnicos|herramienta no disponible/i.test(
      d.natural_reply,
    )
  )
    return "No pude verificar la respuesta. Prueba con otra pregunta o revisa tus movimientos.";
  return clean(d.natural_reply)
    .replace(/conciliación documental/gi, "comparación con extractos")
    .replace(/cabeceras/g, "totales del extracto");
}
function activeChat() {
  return historyData.threads?.find((c) => c.id === historyData.active);
}
function newChat() {
  const thread = { id: crypto.randomUUID(), turns: [] };
  historyData.threads ??= [];
  historyData.threads.unshift(thread);
  historyData.active = thread.id;
  return thread;
}
async function saveChats() {
  // Bound the serialized payload to the existing 64 KiB request limit.
  const threads = historyData.threads;
  while (new TextEncoder().encode(JSON.stringify(historyData)).length > 61000) {
    if (threads.length > 1)
      threads.splice(
        threads.findLastIndex((t) => t.id !== historyData.active),
        1,
      );
    else if (threads[0].turns.length > 1) threads[0].turns.shift();
    else return notice("Esta respuesta es demasiado larga para guardarla.");
    notice("Se conservaron los mensajes más recientes por límite de espacio.");
  }
  await save("history", historyData);
}
async function ask(question) {
  if (!question.trim() || request) return;
  const chat = activeChat() || newChat(),
    controller = new AbortController();
  if (/^\s*(?:mu[eé]strame|ver|abre|mostrar)\s+(?:los\s+)?(?:c[aá]lculos|detalles(?: del c[aá]lculo)?)\s*[.!?¿]*$/i.test(question)) {
    const previous = [...chat.turns].reverse().find(t => t.details);
    const turn = previous ? {question, text: "Aquí están los detalles de la respuesta anterior.", details: previous.details, detailsOpen: true} : {question, text: "Todavía no tengo un cálculo anterior para mostrarte."};
    chat.turns.push(turn); draft = ""; await saveChats(); render(); return;
  }
  request = { controller, question };
  draft = "";
  render();
  try {
    const d = await api(
      "chat",
      { message: question, conversation: chat.id },
      controller.signal,
    );
    if (controller.signal.aborted) return;
    const turn = { question, text: answerText(d) };
    if (Array.isArray(d.options)) turn.options = d.options.filter(x => typeof x === "string").slice(0, 6);
    if (typeof d.calculation_details === "string") turn.details = d.calculation_details;
    if (Number.isSafeInteger(d.exact_amount_cents))
      turn.amount = d.exact_amount_cents;
    if (d.grouped_result && Array.isArray(d.grouped_result.groups)) {
      turn.chart = d.grouped_result.groups.map(x => [clean(x.name), x.amount_cents]);
      turn.chartTitle = "Gastos agrupados de la consulta";
    } else if (
      d.provenance &&
      !d.audit?.errors?.length &&
      ["COMPLETED", "PARTIAL"].includes(d.status)
    ) {
      const sums = ["INCOME", "EXPENSE"].map(
        (k) => d.provenance.pdf[k] + d.provenance.gmail[k],
      );
      if (sums.some(Boolean))
        turn.chart = [
          ["Ingresos", sums[0]],
          ["Gastos", sums[1]],
        ];
    }
    chat.turns.push(turn);
    await saveChats();
  } catch (e) {
    if (e.name !== "AbortError") {
      draft = question;
      notice("No se pudo completar o guardar la consulta.");
    }
  } finally {
    if (request?.controller === controller) {
      request = null;
      if (view === "assistant") render();
    }
  }
}
function assistant() {
  const chat = activeChat(),
    log = box("log");
  log.id = "chatMessages";
  log.setAttribute("aria-live", "polite");
  const actions = row();
  if (data && !request) {
    actions.append(
      btn("＋ Nueva conversación", async () => {
        if (chat?.turns.length) {
          newChat();
          draft = "";
          await saveChats();
          render();
        } else notice("Ya puedes iniciar una conversación.");
      }),
    );
    if (historyData.threads?.length)
      actions.append(
        select(
          "Historial",
          historyData.threads.map((c) => [
            c.id,
            c.turns[0]?.question.slice(0, 35) || "Nueva conversación",
          ]),
          chat?.id,
          async (id) => {
            historyData.active = id;
            draft = "";
            await saveChats();
            render();
          },
        ),
      );
  }
  if (!chat?.turns.length && !request) {
    log.append(
      box(
        "empty",
        fox(),
        el("h1", "", hello() + ". Soy Timi"),
        p("¿Qué te gustaría entender de tu dinero?"),
        data
          ? row(
              ...[
                "¿Cuánto gasté este mes?",
                "¿Cuánto ingresé este mes?",
                "¿Dónde gasté más?",
              ].map((t) => btn(t, () => ask(t))),
            )
          : jump("Conectar Gmail para consultar", "sources", "primary"),
      ),
    );
  }
  for (const t of chat?.turns || []) {
    const reply = box("reply", fox(), markdown(t.text));
    if (Array.isArray(t.options) && t.options.length && !request && t === chat.turns[chat.turns.length - 1]) reply.append(row(...t.options.map(option => btn(option, () => ask(option)))));
    if (t.amount != null)
      reply.append(box("subtotal", "Subtotal · ", bold(money(t.amount))));
    if (t.chart)
      reply.append(
        card(h(t.chartTitle || "Movimientos del período consultado"), bars(t.chart)),
      );
    if (t.details) {
      const details = el("details", "", el("summary", "", "Ver detalles del cálculo"), markdown(t.details));
      details.open = Boolean(t.detailsOpen);
      reply.append(details);
    }
    reply.append(
      row(
        btn(
          "Copiar",
          async () => {
            await navigator.clipboard.writeText(t.text);
            notice("Respuesta copiada");
          },
          "link",
        ),
        request ? null : btn("Regenerar", () => ask(t.question), "link"),
      ),
    );
    log.append(box("mine", t.question), reply);
  }
  if (request)
    log.append(
      box("mine", request.question),
      row(fox(), p("Revisando tu consulta…")),
    );
  const input = field("Escribe tu pregunta", draft);
  input.id = "chatInput";
  input.maxLength = 1500;
  input.disabled = !data || !!request;
  input.oninput = () => (draft = input.value);
  input.onkeydown = (e) => {
    if (e.key === "Enter" && !e.isComposing) ask(input.value);
  };
  const send = request
    ? btn("Cancelar", () => {
        request.controller.abort();
        notice(
          "Se detuvo la espera. Una consulta ya enviada podría terminar en segundo plano.",
        );
        draft = request.question;
        request = null;
        render();
      })
    : btn("Enviar", () => ask(input.value), "primary");
  send.id = "chatSendBtn";
  send.disabled = !data;
  page.append(
    actions,
    log,
    box(
      "composer",
      row(input, send),
      p(
        data
          ? "Las preguntas abiertas pueden enviarse a un servicio externo. Evita incluir datos sensibles."
          : "Conecta tu cuenta para empezar.",
      ),
    ),
  );
  requestAnimationFrame(() => {
    log.scrollTop = log.scrollHeight;
    if (!mobile.matches) input.focus();
  });
}
function go(v) {
  if (view === "review" && v !== "review") {
    query = category = status = "";
  }
  closeMenu();
  view = v;
  window.history.replaceState(null, "", "/#" + v);
  render();
  scrollTo(0, 0);
}
function render() {
  clearTimeout(jobTimer);
  page.replaceChildren();
  page.className = view === "assistant" ? "chat" : "";
  $("#title").textContent = labels[view];
  let banner = $("#demoNotice");
  if (profile.academic_demo && !banner) {
    banner = el("span", "demo-notice", "Demostración · datos ficticios");
    banner.id = "demoNotice";
    $("#title").after(banner);
  } else if (!profile.academic_demo && banner) banner.remove();
  document
    .querySelectorAll("nav button")
    .forEach((b) =>
      b.setAttribute(
        "aria-current",
        b.dataset.view === view ? "page" : "false",
      ),
    );
  if (view === "home" || view === "analysis") return dashboard();
  if (view === "review") return movements();
  if (view === "sources") return sources();
  if (view === "assistant") return assistant();
  page.append(el("h1", "", labels[view]));
  if (view === "subscriptions") {
    page.append(
      p(
        "Cobros repetidos en los últimos tres meses. Un patrón mensual sugiere una suscripción, pero solo tú puedes confirmarlo con el comercio.",
      ),
    );
    const recurring = data?.insights?.habits || [];
    if (!recurring.length)
      page.append(card(empty("Sin patrones verificables", "Necesito pagos al mismo comercio en al menos tres días distintos.", "review", "Ver movimientos")));
    else
      for (const r of recurring)
        page.append(card(h(clean(r.merchant)), p(clean(r.entity) + " · " + (r.possible_subscription ? "Posible suscripción mensual" : "Pagos repetidos") + " · " + r.count + " cargos · " + money(r.total_cents) + " en total"), p("La repetición no confirma una suscripción."), btn("Ver cargos", () => { query = r.merchant; source = category = status = ""; go("review"); })));

  } else if (["budgets", "goals"].includes(view))
    page.append(
      card(
        empty(
          "Aún no disponible",
          view === "goals"
            ? "Todavía no puedes registrar metas ni consultar cuánto has apartado. Tu flujo neto no indica cuánto has ahorrado."
            : "Todavía no puedes fijar límites personales. Consulta tus gastos para decidir cuánto reservar.",
          "analysis",
          "Consultar análisis",
        ),
      ),
    );
  else if (view === "settings") {
    const routine = profile.university_break || {};
    const start = field("Inicio del descanso", routine.start || "", "time");
    const end = field("Fin del descanso", routine.end || "", "time");
    const dayNames = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];
    const checks = dayNames.map((name, index) => {
      const input = field(name, String(index), "checkbox");
      input.checked = routine.weekdays?.includes(index) || false;
      return { input, label: el("label", "choice", input, name) };
    });
    const lab = el("a", "button", "Abrir Timi Lab ↗");
    lab.href = "/lab";
    page.append(
      card(
        h("Tus preferencias"),
        p(profile.name || "Sin nombre preferido"),
        p(profile.goals?.join(" · ") || "Sin objetivos elegidos"),
        btn("Editar y repetir bienvenida", () => welcome(0)),
        btn("Cambiar tema", () => $("#theme").click()),
      ),
      card(
        h("Descanso universitario opcional"),
        p("Si me compartes tu horario, puedo buscar coincidencias cuando tenga horas de operación con fecha y zona horaria. Esto no conecta tu calendario ni demuestra qué compraste."),
        row(el("label", "", "Desde", start), el("label", "", "Hasta", end)),
        row(checks.map(c => c.label)),
        row(btn("Guardar horario", async () => {
          const weekdays = checks.filter(c => c.input.checked).map(c => Number(c.input.value));
          if (!start.value || !end.value || start.value >= end.value || !weekdays.length) return notice("Elige días y un horario que termine el mismo día.");
          profile.university_break = {start:start.value, end:end.value, weekdays};
          await save("profile", profile); await load(); notice("Horario guardado.");
        }), routine.start ? btn("Eliminar horario", async () => {
          delete profile.university_break; await save("profile", profile); await load(); notice("Horario eliminado.");
        }, "link") : null),
      ),
      card(
        h("Privacidad"),
        p(
          "Las conversaciones se guardan en este equipo por cuenta. Si se llena el espacio, se conservan las más recientes.",
        ),
        data
          ? btn("Borrar conversaciones", async () => {
              if (request)
                return notice(
                  "Cancela la consulta antes de borrar el historial.",
                );
              if (confirm("¿Borrar todas las conversaciones guardadas?")) {
                await writes.catch(() => {});
                await api("clear_conversations", { confirmed: true });
                historyData = {};
                notice("Conversaciones eliminadas.");
              }
            })
          : null,
        data ? btn("Cerrar sesión", async () => {
          await api("logout", {});
          location.replace("/");
        }) : null,
      ),
      data ? card(el("details", "", el("summary", "", "Revisar clasificaciones automáticas"),
        p("Puedes quitar una clasificación. El movimiento y su importe no cambian."),
        ...(data.classifications || []).map(c => box("item", p(date(c.date) + " · " + clean(c.description) + " · " + clean(c.category) + (c.subcategory ? " / " + clean(c.subcategory) : "")),
          btn("Revertir clasificación", async () => {
            if (!confirm("¿Quitar esta clasificación automática?")) return;
            await api("classification/revert", {record_id:c.record_id, confirmed:true});
            await load();
          })))),
      ) : null,
      card(
        el(
          "details",
          "",
          el("summary", "", "Configuración avanzada"),
          p(
            "Timi Lab usa datos simulados y herramientas académicas independientes.",
          ),
          lab,
        ),
      ),
    );
  } else
    page.append(
      card(
        fox(),
        h("Primeros pasos"),
        p(
          "Conecta Gmail en Mis cuentas. Elige las fechas y revisa cada aviso en Movimientos. Puedes descartar los repetidos sin borrar los correos.",
        ),
        btn("Repetir tutorial", () => welcome(0), "primary"),
      ),
      card(
        h("¿Por qué cambia mi total?"),
        p(
          "Se suman extractos verificados y avisos confirmados sin coincidencias. Los importes pendientes quedan fuera. Comprueba siempre el saldo actual con tu banco.",
        ),
        jump("Revisar movimientos", "review"),
      ),
      p("Timi · Aivra Digital"),
    );
}
const linkedView = new URLSearchParams(location.search).get("view");
if (Object.hasOwn(labels, linkedView)) view = linkedView;
if (Object.hasOwn(labels, location.hash.slice(1)))
  view = location.hash.slice(1);
// Recheck the owner after another tab may have signed in or disconnected.
document.addEventListener("visibilitychange", async () => {
  if (document.hidden || !data) return;
  try {
    const current = await api("status");
    if (current.email !== data.email) location.reload();
  } catch {
    location.reload();
  }
});
window.addEventListener("pageshow", (e) => {
  if (e.persisted) location.reload();
});
load(true).catch(() => notice("No se pudo abrir Timi. Recarga la página."));
