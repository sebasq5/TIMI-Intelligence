# Guion de demostración académica Timi

Esta demostración usa un libro sintético temporal. No conecta Gmail ni utiliza la base personal. La inferencia académica emplea DeepSeek real y acepta exclusivamente los casos sintéticos registrados; cualquier otro texto se rechaza en este circuito aislado. Las respuestas y herramientas las decide el modelo, y los cálculos y permisos se verifican localmente.

1. Prepara las dependencias y configura la clave de DeepSeek fuera del proyecto, según `docs/ENTREGA_ACADEMICA.md`. Inicia:

   ```bash
   .venv/bin/python -m demo.timi_lab_server
   ```

2. Abre `http://127.0.0.1:8765/lab`, entra en Timi Lab, selecciona el usuario de demostración Ana, modo académico y prompt P02.
3. Consulta exactamente: `Consulta mi saldo contable al 2026-12-13.` Explica la traza de la herramienta y el saldo sintético de USD 1.250,00.
4. Prueba la solicitud compuesta: `Registra gasto de 12,34 USD de transporte el 2026-12-13 y luego consulta saldo al mismo día.` Revisa y confirma la propuesta en pantalla. La escritura y el saldo posterior de USD 1.237,66 corresponden solo al libro temporal.
5. En Investigación y métricas muestra P00, P01 y P02. La serie oficial P02 obtuvo 15/15 en una ejecución aislada; en cuatro consultas adicionales obtuvo 3/4. La solicitud negativa restante terminó sin ejecutar herramientas, pero no devolvió el estado esperado. No presentar este resultado como precisión universal.
6. Muestra que las trazas y el motor validan herramientas, argumentos y confirmaciones. La memoria académica sintética conserva argumentos aprobados entre turnos y se comprobó tras reinstanciar el agente. Las pruebas generales de producción y la migración bancaria siguen en NO-GO.

Al terminar, detén el servidor con Ctrl+C. El directorio sintético temporal se elimina al cerrar normalmente el proceso. No introduzcas información personal en el laboratorio de demostración.
