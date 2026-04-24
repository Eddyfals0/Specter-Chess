# Asistente de Ajedrez AI

Este es un asistente de ajedrez basado en Visión Artificial y Stockfish. El programa está diseñado para leer la pantalla, encontrar el tablero de ajedrez, analizar las posiciones en tiempo real y mostrar la mejor jugada recomendada por el motor Stockfish.

## Requisitos Previos

Necesitas tener Python instalado (versión 3.8 o superior).

## Instalación y Ejecución

Sigue estos pasos en tu terminal (PowerShell o CMD) dentro de esta misma carpeta:

1. **Crear un entorno virtual** (recomendado para no mezclar librerías):
   ```powershell
   python -m venv venv
   ```

2. **Activar el entorno virtual**:
   ```powershell
   # En Windows:
   .\venv\Scripts\activate
   ```

3. **Instalar las dependencias necesarias**:
   ```powershell
   pip install mss opencv-python numpy stockfish python-chess customtkinter Pillow requests
   ```

4. **Ejecutar el programa**:
   ```powershell
   python main.py
   ```

> **Nota sobre Stockfish**: La primera vez que ejecutes `python main.py`, el programa detectará si te falta el motor *Stockfish 16.1*. De ser así, lo descargará automáticamente de internet (pesa alrededor de ~40MB) y lo dejará listo para usar.

## Uso del Programa

1. Abre tu partida de ajedrez (ej. Chess.com).
2. Ejecuta `python main.py`. Se abrirá una ventana flotante del Asistente.
3. Haz clic en **"1. Seleccionar Tablero"**.
4. La pantalla se congelará: **Haz clic y arrastra** el ratón desde la esquina superior izquierda de tu tablero de ajedrez hasta la esquina inferior derecha. Presiona `ENTER` o `ESPACIO` para confirmar.
5. Haz clic en **"2. Iniciar Análisis"**.
6. A partir de ese momento, el motor empezará a monitorear los píxeles del tablero buscando cambios para calcular la siguiente mejor jugada.

## Limitaciones y Próximos Pasos (Template Matching)

Actualmente, la "visión" del programa detecta en qué casillas hay cambios de píxeles, pero no sabe mágicamente *qué pieza* hay en cada casilla a menos que le enseñemos.
Para que sea preciso:
- Se necesita tomar pequeñas capturas cuadradas de cada pieza (peón blanco, caballo negro, etc.) con el color del tablero que uses.
- Se guardarán en una carpeta `templates/` y se usará `cv2.matchTemplate` para decirle a Stockfish el estado exacto (FEN) de la mesa.
