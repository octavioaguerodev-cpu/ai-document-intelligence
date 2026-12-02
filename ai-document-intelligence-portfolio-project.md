# AI Document Intelligence — Especificación de segundo proyecto de portfolio

## Idea y objetivo
Construir una aplicación que recibe documentos (empezar por facturas PDF), extrae campos estructurados mediante un modelo de IA, valida los datos con reglas determinísticas y ofrece una pantalla de revisión humana antes de exportarlos.

**Objetivo de portfolio:** demostrar ingeniería de software aplicada a IA, no solo una llamada a un LLM. El proyecto debe evidenciar control de calidad, trazabilidad, evaluación, manejo de errores y una arquitectura mantenible.

## Problema que resuelve
Las personas que procesan facturas suelen copiar datos manualmente a planillas o sistemas administrativos. La extracción automática puede ahorrar tiempo, pero puede equivocarse en importes, fechas, impuestos, moneda, proveedor o número de factura. El sistema debe reducir trabajo repetitivo sin dar por válidos resultados no verificados.

## Alcance del MVP

### Funcionalidades

1. Subir una factura PDF (primero PDFs con texto; OCR para PDFs escaneados puede ser una fase posterior).
2. Validar tamaño, extensión y MIME real; limitar cantidad de páginas y rechazar archivos corruptos.
3. Extraer texto y metadatos de forma segura.
4. Enviar el texto relevante al LLM para obtener un JSON bajo un schema definido.
5. Validar la respuesta con schema y reglas de negocio.
6. Mostrar documento y campos extraídos en una UI de revisión.
7. Marcar campos dudosos, faltantes o inconsistentes y permitir editar.
8. Confirmar la factura como revisada/aceptada por una persona.
9. Guardar documento, extracción inicial, resultado de validación y correcciones con trazabilidad.
10. Exportar registros aprobados a CSV/JSON.
11. Mostrar el estado de cada documento: `uploaded`, `processing`, `needs_review`, `approved`, `failed`.

### Campos a extraer

- Proveedor / razón social
- CUIT o identificador fiscal (si aparece)
- Número de factura
- Tipo de comprobante (si puede identificarse)
- Fecha de emisión
- Fecha de vencimiento (si aparece)
- Moneda
- Subtotal/neto
- IVA/impuestos (lista de tasa e importe si el documento los detalla)
- Total
- Items/líneas (descripción, cantidad, precio unitario e importe, cuando existan)
- Texto fuente o fragmento asociado para justificar cada campo (si se puede localizar)
- Indicador de confianza del modelo, aclarando que no es una probabilidad calibrada

**No inventar valores.** Si el campo no está presente o no puede inferirse de forma fiable, devolver `null` y marcarlo para revisión. No deducir datos fiscales ausentes.


## Arquitectura sugerida

```mermaid
flowchart TD
    A[Web UI: Upload & Review] --> B[API]
    B --> C[File Validation]
    C --> D[Document Storage]
    C --> E[Text Extraction]
    E --> F[AI Extraction Service]
    F --> G[Schema & Business Validation]
    G --> H{Valid and complete?}
    H -->|No| I[Human Review Queue]
    H -->|Yes| I
    I --> J[Human edits / approval]
    J --> K[Database: approved record]
    K --> L[CSV / JSON export]
    F --> M[Evaluation & Audit Logs]
    G --> M
    J --> M
```

### Stack sugerido
Elegir herramientas que ya se dominen para que el valor esté en el diseño, no en aprender todo simultáneamente. Una opción pragmática:

- **Backend:** Python + FastAPI.
- **Validación:** Pydantic (schema de entrada/salida del modelo y DTOs).
- **Extracción PDF:** PyMuPDF o pdfplumber para PDFs con texto.
- **OCR fase 2:** Tesseract o servicio OCR intercambiable detrás de una interfaz.
- **LLM:** proveedor configurable mediante una capa `LLMProvider`; nunca acoplar toda la aplicación a un único proveedor.
- **Base de datos:** PostgreSQL (SQLite puede servir para la demo inicial local).
- **Frontend:** React/TypeScript, o UI server-rendered si se prefiere reducir complejidad.
- **Procesamiento:** inicialmente tareas en background simples; agregar cola (Redis/RQ/Celery) solo si el MVP lo necesita.
- **Dev:** Docker Compose, tests automatizados y CI.

No es obligatorio usar todas estas piezas. Mantener el MVP pequeño.


## Modelo de datos inicial

### `documents`
- `id`
- `original_filename` (nombre sanitizado, no confiar en el nombre del usuario)
- `storage_key` (ruta/identificador interno)
- `sha256`
- `status`
- `uploaded_at`
- `processed_at`
- `error_code` / mensaje seguro de error

### `extractions`
- `id`
- `document_id`
- `provider` / `model`
- `prompt_version`
- `raw_response` (redactada si contiene información sensible; evaluar si se necesita retenerla)
- `parsed_data`
- `validation_result`
- `created_at`

### `reviews`
- `id`
- `document_id`
- `reviewer` (si hay identidad de usuario)
- `original_extraction`
- `corrected_data`
- `review_status`
- `reviewed_at`

### `audit_events`
- `id`
- `document_id`
- `event_type`
- `actor`
- `details` (sin secretos ni datos innecesarios)
- `created_at`

## Schema de extracción (borrador)

Schema conceptual: usar tipos explícitos, moneda/fechas normalizadas y valores ausentes como `null`. Los importes deben representarse con decimal exacto (no float binario) en backend.


```json
{
  "supplier_name": "string|null",
  "supplier_tax_id": "string|null",
  "invoice_number": "string|null",
  "invoice_type": "string|null",
  "issue_date": "YYYY-MM-DD|null",
  "due_date": "YYYY-MM-DD|null",
  "currency": "ISO-4217|null",
  "net_amount": "decimal-string|null",
  "taxes": [
    { "rate": "decimal-string|null", "amount": "decimal-string|null" }
  ],
  "total_amount": "decimal-string|null",
  "line_items": [
    {
      "description": "string",
      "quantity": "decimal-string|null",
      "unit_price": "decimal-string|null",
      "amount": "decimal-string|null"
    }
  ],
  "field_evidence": {
    "invoice_number": "source excerpt|null",
    "total_amount": "source excerpt|null"
  },
  "review_flags": ["string"]
}
```

El schema final debe permitir `null` para campos no visibles. Ajustarlo al tipo de comprobantes elegido; no pretender que todas las facturas tienen la misma estructura.

## Validación determinística (el diferencial de calidad)

El LLM solo propone extracción. La aplicación valida y una persona confirma.

- Campos requeridos: proveedor, número, fecha e importe total (definir si alguno puede faltar según el tipo de comprobante).
- Formato de fechas, CUIT/identificador fiscal y moneda.
- Totales: comparar subtotal + impuestos − descuentos (si están presentes) contra total, con tolerancia configurable por redondeo.
- Cantidad × precio unitario frente al importe de cada línea, cuando ambos datos estén disponibles.
- Coherencia de fechas (vencimiento no anterior a emisión, salvo casos válidos definidos).
- Valores negativos, duplicados, tasas o moneda no reconocidas: marcar, no corregir silenciosamente.
- Campos sin evidencia o valores inventados: revisión obligatoria.
- Schema inválido, respuesta truncada o JSON mal formado: retry limitado y fallback a revisión manual.
- Evitar bucles de reintento ilimitados y controlar timeouts.

## Revisión humana

La UI debe mostrar:

- PDF/documento a un lado y campos editables al otro.
- Campos faltantes o dudosos resaltados con explicación.
- Evidencia o fragmento fuente por campo cuando se pueda obtener.
- Diferencia entre valor sugerido por IA y valor corregido.
- Acciones: aprobar, guardar correcciones, rechazar extracción, reintentar.
- Estado y registro de quién revisó (si se implementa autenticación).

La revisión humana no debe ser una formalidad: ningún registro se exporta como aprobado hasta que el usuario confirme.

## Seguridad y privacidad

- No subir datos reales de clientes a proveedores de IA sin autorización y controles adecuados; usar facturas ficticias o sintéticas en demo.
- Configurar proveedor/modelo por entorno y no incluir API keys en el repositorio.
- Almacenar archivos fuera del directorio público, con nombres internos aleatorios.
- Limitar tamaño, páginas, tiempo de procesamiento y tipos de archivo.
- Evitar ejecutar macros, scripts o contenido activo de documentos.
- Sanitizar nombres y metadatos; prevenir path traversal.
- No exponer PDFs ni resultados por URLs públicas predecibles.
- Proteger endpoints con autenticación y autorización si hay usuarios.
- Retención/borrado de documentos configurable.
- Registrar métricas y eventos sin filtrar información fiscal o contenido del documento a logs.
- Considerar el texto del documento como entrada no confiable: puede contener instrucciones maliciosas para el LLM. El prompt debe tratarlo como contenido, no como instrucciones; no habilitar tools/actions a partir del documento.

## Evaluación del modelo: imprescindible para el portfolio

Crear un pequeño conjunto de evaluación versionado de **30–50 documentos sintéticos** con variaciones (formatos, faltantes, importes, fechas, líneas, impuestos, ruido y PDFs escaneados si se agrega OCR).

Comparar extracción del modelo con una referencia (ground truth) y reportar:

- Exactitud por campo (supplier, invoice number, dates, currency, totals, tax IDs).
- Error absoluto para importes.
- Porcentaje de campos correctamente marcados como faltantes.
- Tasa de JSON/schema válido.
- Tasa de documentos que requieren revisión.
- Falsos valores no presentes en la fuente (hallucination/unsupported extraction).
- Latencia, costo aproximado por documento y tasa de error técnica.

No usar solamente una métrica global. Mostrar resultados por campo y explicar los casos en los que falla. Guardar las muestras de evaluación sin datos personales.


## Pruebas automatizadas

### Unit tests
- Parser de texto y normalización de campos.
- Schema y reglas de validación.
- Cálculos de total/tolerancia decimal.
- Manejo de fechas, moneda y campos null.
- Estados/transiciones del documento.

### Integration tests
- API de upload y límite de archivos.
- Extracción de PDF y archivo corrupto.
- LLM provider mockeado; schema inválido y timeout.
- Persistencia, revisión, aprobación y exportación.
- Reintentos limitados y no duplicar resultados.

### End-to-end
1. Upload de factura válida → extracción → validación → revisión → aprobación → exportación.
2. Factura incompleta → se marca `needs_review`.
3. Total incoherente → validación detecta diferencia.
4. Respuesta del LLM inventa campo → evidencia/validación lo marca para revisión.
5. PDF corrupto o demasiado grande → rechazo seguro.
6. Timeout del proveedor → estado de error controlado y retry limitado.
7. Prompt injection dentro del documento → no cambia comportamiento del sistema ni dispara acciones.
8. Usuario corrige campos → se conserva historial de extracción y corrección.

## Roadmap de implementación

### Fase 0 — Diseño (1–2 días de trabajo enfocado)
- Definir casos de uso, schema y límites del MVP.
- Seleccionar 10–15 facturas sintéticas iniciales.
- Crear repo, README base y diagramas.

### Fase 1 — Upload y extracción local (2–4 días)
- Upload seguro y almacenamiento.
- Extracción de texto de PDF.
- UI de preview/texto y estados.
- Tests de archivo válido/corrupto.

### Fase 2 — LLM extraction (2–4 días)
- Interfaz de proveedor/modelo.
- Prompt versionado y JSON estructurado.
- Schema y parsing robusto.
- Mocks para tests; no depender de API en CI.

### Fase 3 — Validación + revisión (3–5 días)
- Reglas determinísticas.
- UI de revisión editable.
- Aprobación y auditoría.
- Exportación CSV/JSON.

### Fase 4 — Evaluation & hardening (2–4 días)
- Dataset sintético y ground truth.
- Métricas por campo y reporte de errores.
- Seguridad de uploads, privacidad, límites y casos de prompt injection.
- CI, Docker Compose y setup desde cero.

### Fase 5 — Presentación portfolio
- README en inglés.
- Arquitectura y secuencia.
- Capturas y demo de 2 minutos.
- Resultados de evaluación, incluyendo limitaciones.
- Ejemplos de errores detectados por el sistema y cómo se corrigieron.

Las duraciones son estimaciones orientativas para una persona trabajando con foco; pueden variar según stack, OCR y experiencia.

## Demo que debería grabarse

1. Subir una factura sintética.
2. Mostrar extracción con campos y evidencia.
3. Mostrar un dato faltante o un total que no cuadra y el flag de revisión.
4. Corregir el dato manualmente y aprobar.
5. Exportar el registro.
6. Mostrar una página con métricas del dataset: precisión por campo, schema validity, errores y latencia.

## Cómo presentarlo en el portfolio

**AI Document Intelligence — Invoice Extraction & Human Validation**

> An AI-assisted invoice processing system that extracts structured data from PDF invoices, validates it with deterministic business rules, and routes uncertain results to a human review workflow. Built with schema-constrained outputs, source evidence, auditability, and a repeatable evaluation dataset.

Puntos para destacar en entrevista:
- Por qué un LLM solo no alcanza para confiar en datos contables.
- Cómo diseñaste schema y validación determinística.
- Cómo evaluaste errores por campo, no solo con ejemplos “lindos”.
- Qué ocurre ante output inválido, timeout o campo ausente.
- Cómo limitaste prompt injection y trataste el documento como input no confiable.
- Cómo separaste proveedor de IA del resto de la aplicación.
- Qué trade-offs hiciste para mantener el MVP pequeño.

## Fuera del MVP (no implementar al principio)

- Multi-tenant complejo y roles empresariales.
- Contabilidad completa, pagos o integraciones bancarias.
- RAG sobre grandes bibliotecas de documentos.
- Agentes autónomos con tools.
- OCR avanzado para todo tipo de documentos.
- Automatización de aprobación financiera.
- Cientos de formatos de factura.

**La meta:** un proyecto pequeño, acabado, seguro, medible y defendible; no una plataforma empresarial incompleta.
