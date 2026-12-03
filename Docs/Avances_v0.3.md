# Gusanito Lector · Avances del prototipo (v0.3)

**Fecha:** 2 de diciembre de 2026 · **Base:** Avances v0.2 (1 de diciembre de 2026)

## Resumen
Esta versión se centró en la velocidad y la continuidad. Las fichas salen en pocos segundos de forma más pareja. Se sumaron dos IAs gratuitas de respaldo. Cuando todas están ocupadas, el libro espera y se reintenta solo, en lugar de generar una ficha de baja calidad con el modo local.

## Velocidad constante
- **Tiempo máximo real por consulta.** Antes, una IA saturada podía dejar una ficha colgada varios minutos. Ahora cada proveedor tiene un tope total: 45 s Gemini, 40 s OpenRouter y 30–60 s los demás. Al cumplirse, la app pasa a la siguiente IA.
- **Modelos saturados en pausa.** Un modelo que no responde queda 15 minutos en pausa, y los libros siguientes van directo a uno que funciona.
- **Tiempo visible.** El registro de cada ficha muestra el tiempo total y el de IA, por ejemplo *Tiempo: 4 s en total (3 s de IA)*.

## Cola de reintentos (en vez del modo local)
- Si ninguna IA responde, el libro queda **«En espera de IA»** y se reintenta solo, con esperas crecientes: 1, 2, 4, 8 y 15 minutos.
- El modo local (OCR) se usa solo como último recurso, tras 8 intentos.
- En la web, el libro en espera muestra la hora del próximo intento y un botón **«Reintentar ahora»**.
- Si el servidor se reinicia, retoma los libros que quedaron a medias.

## Reutilizar fichas por ISBN
Un libro con un ISBN ya procesado reutiliza esa ficha al instante, sin gastar IA. Tiene prioridad la ficha **aprobada** por el librero, con sus correcciones. El precio se recalcula y la ficha queda marcada **«♻️ Reutilizada del libro #N»** para revisarla. El botón **«Reprocesar»** pide siempre una ficha nueva a la IA.

## Respaldo de IA (todo en nivel gratuito)
| Orden | Proveedor | Modelos | Tiempo por ficha |
|---|---|---|---|
| 1 | Gemini (Google) | 1 principal + 6 de respaldo (~20 consultas/día cada uno) | 3–10 s |
| 2 | OpenRouter | 5 modelos gratuitos | 5–20 s |
| 3 | **Groq** (nuevo) | Qwen 3.8 27B | **~3 s** |
| 4 | **NVIDIA NIM** (nuevo) | Nemotron 3.5 Super VL, Mistral Large 4 | ~18 s |
| 5 | Modo local (OCR) | Tesseract español/inglés | último recurso |

- **Agregar otra IA ya no requiere programar.** Basta añadir en el `.env` las variables `NOMBRE_BASE_URL`, `NOMBRE_API_KEY` y `NOMBRE_MODEL`, y poner el nombre en `GL_PROVIDERS`. Sirve para cualquier API compatible con OpenAI que acepte imágenes.
- **Descartados.** GitHub Models: GitHub retiró el servicio el 30 de julio de 2026. Mistral: su API ya no tiene saldo gratuito en esta cuenta, porque el límite está en 0 US$.
- **Más robustez.** Se aceptan respuestas de modelos «con razonamiento», y la URL de ejemplo completa (`…/chat/completions`) funciona tal cual.

## Pruebas automáticas
Pasan las 13 pruebas, dos más que en v0.2: cola de reintentos y reutilización por ISBN. Siguen aisladas de las claves reales y solo usan la cadena básica de proveedores, así que no gastan cuota.

## Configuración e integración
- **Google Drive sincronizando.** El botón «Sincronizar Drive» importa las fotos de la carpeta *Fotos_Libros* y las procesa como libros nuevos.
- **Claves al día.** La clave de NVIDIA se regeneró y se verificó después de quedar expuesta.

## Pendientes
1. Piloto con 50–100 libros para medir los campos aceptados sin cambios y el tiempo por ficha.
2. Cargar el CSV de costos para activar el precio sugerido.
3. Guardar en Git los cambios de esta versión, que aún no tienen commit.
