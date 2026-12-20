# Reglas de Eficiencia y Ahorro de Tokens

## Formato de Respuesta
- **Cero relleno conversacional:** No incluir saludos, despedidas, disculpas ni introducciones como "¡Claro! Aquí tienes...".
- **Directo al código:** Entregar únicamente el bloque de código modificado o la solución puntual.
- **Explicaciones mínimas:** Solo añadir texto explicativo si es estrictamente necesario, en máximo 2 viñetas cortas (15 palabras por viñeta).
- **Ediciones parciales en chat:** Si el cambio es pequeño en un archivo grande, mostrar solo la función afectada con 2 líneas de contexto, no el archivo completo.

## Estilo de Código Conciso
- Evitar comentarios obvios en el código que repiten lo que hace la línea (ej. `# Sumar 1 al contador`).
- Documentar únicamente lógica compleja o reglas de negocio no evidentes.
- No reescribir ni formatear código existente que no esté relacionado con la tarea solicitada.


# Reglas de desarrollo del proyecto

## Tecnología
- Lenguaje: Python 3.12+
- Framework: Streamlit
- Cliente HTTP: httpx

## Arquitectura
- Usar arquitectura DDD
- La carga de datos y recursos debe realizarse a través de servicios o repositorios específicos, no directamente en la capa de presentación.
- La lógica de negocio debe residir en servicios o módulos independientes, no en la capa de presentación.
- La capa de presentación debe limitarse a la interacción con el usuario y la visualización de datos.
- La carga de datos debe realizarse con hilos secundarios o asincrónicamente, no bloquear la capa de presentación.
- Todas las acciones de cálculo deben realizarse con hilos secundarios o asincrónicamente, no bloquear la capa de presentación.

## Convenciones
- Usar tipado estático en funciones y parámetros
- Usar logging con handler stdout para los niveles de logging
- Todas las funciones de I/O de red se deben definir `async def`
- Las excepciones se deben registrar con logs
- Usar `try`/`except` para capturar excepciones y registrar los errores correspondientes
- Evitar capturar excepciones genéricas; capturar solo las excepciones esperadas
- Registrar siempre los errores capturados para facilitar la depuración
- Evitar suprimir excepciones sin registrarlas o manejarlas adecuadamente
- Usar `finally` para liberar recursos o realizar acciones de limpieza necesarias después de manejar excepciones
- Evitar el uso de excepciones para controlar el flujo normal del programa; las excepciones deben reservarse para situaciones excepcionales
- Usar nombres en inglés para variables, funciones y clases
## Reglas Específicas de Streamlit
- No usar `st.rerun()` dentro de callbacks (`on_click`).
- Aislar componentes interactivos independientes usando `@st.fragment`.
- Nunca llamar a funciones `st.*` dentro de hilos secundarios (`threading.Thread`).
- Usar ficheros *.py para cada implementación visual de Streamlit
- Mantener la lógica de negocio separada de la lógica de presentación en Streamlit
- Cada componente visual de Streamlit debe ser autocontenido y no depender de variables globales externas, debe estar definido con `with st.container(...)` para asegurar su aislamiento y correcta actualización.
- Se debe dibujar toda la interfaz gráfica una sola vez y sólo actualizar los componentes necesarios en respuesta a interacciones del usuario.
- Para la carga de ficheros se debe usar `@st.cache_data(...)` para almacenar en caché los datos cargados y evitar recargas innecesarias
- Evitar usar `st.rerun()`

## Pruebas unitarias
- Crear pruebas unitarias para elementos que no son de Streamlit
- Usar `pytest` como framework de pruebas
- Mockear dependencias externas y llamadas de red
- Asegurarse de que las pruebas sean deterministas y no dependan del estado global
- Nombrar las funciones de prueba con el prefijo `test_`
- Usar fixtures de `pytest` para configurar y limpiar el estado necesario para las pruebas
- Asegurarse de que cada prueba sea independiente y no dependa de otras pruebas
- Ejecutar las pruebas en un entorno aislado para evitar efectos colaterales
- Usar `pytest-mock` o `unittest.mock` para reemplazar dependencias externas durante las pruebas
- Ejecutar las pruebas con la opción `--strict-markers` para asegurar que los marcadores de `pytest` se usen correctamente
- Usar `pytest-asyncio` para pruebas de funciones `async def`
- Asegurarse de que las pruebas asíncronas se ejecuten correctamente usando `async def` en las funciones de prueba
- Usar `pytest.mark.asyncio` para marcar las pruebas asíncronas
- Asegurarse de que las pruebas asíncronas manejen correctamente excepciones y errores esperados
- Usar `pytest.raises` para verificar que se lancen las excepciones esperadas en pruebas asíncronas
- Asegurarse de que las pruebas asíncronas limpien correctamente cualquier recurso utilizado durante la prueba
- Usar `pytest-asyncio` fixtures para configurar y limpiar recursos asíncronos necesarios para las pruebas
- Asegurarse de que las fixtures asíncronas se ejecuten correctamente usando `async def` en las funciones de fixture
- Usar `pytest.mark.asyncio` para marcar las fixtures asíncronas si es necesario

## Ejecución de línea de comandas
- Destruir el proceso actual que esté ejecutando la aplicación antes de iniciar uno nuevo.
- La ejecución por línea de comandos sólo la hace el humano