# Validación de clasificación local

Las pruebas usan datos sintéticos. Se comprobaron categorías y subcategorías por reglas configuradas por propietario, exclusión de transferencias internas, importaciones futuras, reversión y conservación de importes. El resumen semanal se valida con una suma independiente dividida por los días del intervalo y multiplicada por siete. Las pistas de gastos pequeños no requieren hora.

Playwright comprobó alimentación, almuerzos, transporte, gastos hormiga, recomendaciones, promedio semanal y reversión. El planificador externo se sustituyó por un objeto que falla si se le llama. Las pruebas de regresión pasaron 101 casos y 9 subpruebas. El recorrido de Timi Lab usó inferencia simulada. El paquete no incluye reglas privadas, bases personales ni trazas de consultas personales.
