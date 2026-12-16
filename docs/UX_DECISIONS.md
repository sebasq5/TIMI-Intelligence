# Decisiones de Producto y UX — FINEX

## 1. Usuario Objetivo
Persona sin conocimientos de programación, bases de datos ni inteligencia artificial que necesita responder preguntas cotidianas: cuánto recibe, cuánto gasta, cuánto le queda de su presupuesto y cómo interpretar un posible gasto repetido.

## 2. Tareas Principales
1. **Conocer el estado mensual**: identificar en menos de 5 segundos ingresos, gastos, flujo neto (aclarando que no es saldo bancario) y presupuesto disponible.
2. **Preguntar al asistente**: hacer preguntas en español natural (o tocar sugerencias) y recibir respuestas claras con fechas inclusivas y botones de aclaración cuando falte un dato.
3. **Revisar un posible gasto repetido**: comparar dos registros similares, ver su impacto en el total y confirmar o dejar sin confirmar con una acción explícita.
- **Tarea separada del evaluador**: comprobar bloqueos de seguridad en el *Laboratorio de seguridad* (fuera de la pantalla principal del usuario).

## 3. Recorrido del Usuario y Mapa de Navegación
`Llegada (Modal de bienvenida)` -> `Inicio / Mis finanzas` -> `Recorrido guiado (4 pasos)` -> `Asistente` / `Revisar movimientos` -> `Entiende respuesta y siguiente paso`.

- **Navegación Principal (Sidebar 244 px en desktop, barra compacta en móvil)**:
  1. `Inicio / Mis finanzas`
  2. `Asistente`
  3. `Revisar movimientos`
- **Navegación Secundaria**:
  4. `Ayuda y tutorial`
  5. `Configuración demo` (selector Ana/Luis + modo rápido/IA)
  6. `Laboratorio de seguridad` (pruebas académicas separadas)

## 4. Principios Aplicados
- **Heurísticas de Nielsen**: visibilidad del estado, lenguaje cotidiano sin jerga técnica en la vista principal, reconocimiento antes que memorización (chips y botones de presupuesto disponibles), prevención de errores y control del usuario.
- **Accesibilidad objetivo (WCAG 2.2 AA como guía, sin declarar conformidad certificada)**: tema claro de alto contraste (azul petróleo `#0f766e` sobre blanco `#ffffff`, texto `#0f172a`), tipografía base 16 px con números tabulares, foco visible (`:focus-visible`), áreas táctiles >= 44 px, landmarks ARIA y soporte para `prefers-reduced-motion: reduce`.
