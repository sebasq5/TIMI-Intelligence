# Validación de categorías y sesión

Con una base sintética temporal se comprobó la creación de una regla a partir de dos etiquetas coherentes, aplicación a un movimiento sin categoría, aplicación a una nueva compra, aislamiento entre propietarios y exclusión de transferencias. Revertir una clasificación devuelve la categoría anterior y desactiva la regla. Playwright comprobó la reversión desde Movimientos y el cierre de sesión local.

La prueba de sesión verifica una duración de 30 días, invalidación al cerrar sesión y que el cierre no llama a la desconexión de Gmail. La regresión pasó 97 pruebas y 9 subpruebas. Los recorridos de agrupaciones y Timi Lab usaron datos ficticios y planificadores simulados. No se hicieron llamadas a proveedores externos en esta validación.
