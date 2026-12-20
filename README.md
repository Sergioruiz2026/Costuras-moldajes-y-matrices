# Costuras Loreto · Moldería y bordado

Aplicación local en español para convertir una idea o una referencia en un
bosquejo técnico, un molde paramétrico y un PDF multipágina imprimible. La
interfaz ofrece un flujo de moldería de cinco pasos, un primer digitalizador de
bordado Brother PES, tema claro/oscuro, calculadora de materiales en pesos
chilenos y portafolio local.

## Requisitos

- Python 3.10 o superior
- Windows, macOS o Linux

## Instalación y ejecución

Desde esta carpeta (`costuras_proyecto`):

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate
python -m pip install -r requirements.txt
streamlit run app.py
```

La aplicación se abrirá en el navegador. Los diseños se guardan en
`datos/costuras_portafolio.json`; los PDF archivados quedan en
`exportaciones_pdf/`. Ambos se mantienen localmente.

## Flujo de trabajo

1. **Idea:** elige una prenda o carga PNG/JPG/WEBP/BMP/PDF (máximo 12 MB).
   En PDF se procesa la primera página.
2. **Bosquejo:** revisa y corrige la sugerencia visual, la silueta, el escote y
   las mangas. Si detecta una figura completa con piernas separadas, puede
   sugerir un **terno** y proponer chaqueta y pantalón, con chaleco opcional.
   También puedes armar un conjunto personalizado combinando prendas.
3. **Medidas:** usa una talla XS–XXL o ingresa medidas propias en centímetros.
4. **Molde:** revisa las piezas y define margen de costura, holgura y papel.
5. **Resultado:** descarga el PDF, calcula insumos confirmando CLP, y guarda,
   publica o traspasa diseños en el dispositivo.

En **Bordado de máquina**, sube un PNG/JPG/WEBP, selecciona bastidor, ancho,
colores y separación de relleno para crear un archivo PES. Por defecto se
exporta PES 6 para conservar la paleta RGB; PES 1 queda disponible como opción
de compatibilidad con equipos antiguos. El resultado informa el número de
puntadas de costura, el tamaño estimado, los colores y el tipo de puntada
(relleno raster por filas), además de la secuencia de cambios de hilo y una
estimación del recorrido de costura por color. En los saltos horizontales que
cruzan huecos del motivo, el PES programa un corte para evitar hilos flotantes;
los cortes pueden requerir pequeños remates de hilo. Aumentar la separación
entre filas o reducir colores puede reducir puntadas y recorrido, con posible
pérdida de cobertura. Este primer
prototipo genera rellenos básicos desde imágenes raster; no reemplaza la
digitalización profesional y no crea todavía puntadas satinadas, contornos
especializados ni parámetros por tipo de tela. Confirma la compatibilidad con
el modelo exacto de bordadora Brother y prueba el archivo en tela de descarte.

El PDF incluye índice de ensamblaje, coordenadas por hoja, solape de pegado,
marcas de registro, cuadrado de calibración de 5 × 5 cm, regla de 10 cm en cada
hoja, piezas rotuladas y guía final. Imprime al **100 % / tamaño real** y
desactiva «ajustar a página». Mide el cuadrado antes de ensamblar.

## Arquitectura

- `etapa_01_nucleo/`: tallas antropométricas y formatos Carta, Oficio y A4.
- `etapa_02_vision_bosquejo/`: normalización de imágenes/PDF, sugerencia
  orientativa y flat sketch SVG.
- `etapa_03_motor_matriz/`: piezas paramétricas y exportación PDF/SVG.
- `etapa_04_calculadora_insumos/`: estimación de tela, entretela y avíos.
- `etapa_05_portafolio_mercado/`: persistencia local, publicaciones y códigos.
- `etapa_06_bordado/`: conversión inicial de motivos raster a puntadas PES.
- `app_asistente.py`: interfaz y flujo de cinco pasos; `app.py` es el punto de
  entrada solicitado.

## Pruebas

Desde esta carpeta ejecuta:

```bash
python -m unittest discover -s tests -v
```

## Alcance y advertencias

El digitalizador PES usa rellenos raster simplificados; no es una matriz
industrial validada y puede requerir edición o digitización manual para lograr
un buen resultado. La compatibilidad PES varía según modelo de bordadora.
El análisis de imagen es heurístico y orientativo, no reconoce prendas con
precisión profesional. El motor entrega una base paramétrica, no un patrón
industrial validado ni una garantía de calce; verifica medidas, piquetes y
holguras, y confecciona primero una toile o prueba en tela económica. El
detector de conjuntos usa rasgos de silueta, no un modelo visual entrenado; los
conjuntos se construyen con componentes paramétricos disponibles y no inventa
una pieza nueva a partir de una imagen por sí sola. El
metraje de insumos es una estimación total por prenda, no un tizado optimizado
pieza a pieza; el margen aplicado al molde es uniforme y aún no admite valores
independientes por borde. El
portafolio y los códigos de traspaso son locales: no hay sincronización entre
dispositivos ni mercado en línea. Los costos se ingresan en CLP y no se
convierten automáticamente desde otra moneda.
