import cv2
import numpy as np
import mss
import time

class ChessVision:
    """Visión por computadora para detectar y analizar un tablero de ajedrez en pantalla."""

    # Umbrales ajustables
    PIECE_STD_THRESHOLD = 18.0      # std-dev mínima de gris para considerar que hay pieza
    EDGE_DENSITY_MIN = 0.012        # densidad mínima de bordes para considerar tablero visible
    UNIFORMITY_MAX_STD = 6.0        # si toda la imagen tiene std muy baja => tablero perdido
    SQUARE_CHANGE_RATIO = 0.10      # 10% de píxeles cambiados en una casilla = casilla afectada
    BRIGHT_PIXEL = 185              # pixel brillante (probablemente pieza blanca)
    DARK_PIXEL = 75                 # pixel oscuro (probablemente pieza negra)
    COLOR_DOMINANCE = 1.15          # ratio de dominancia para resolver bright vs dark

    def __init__(self):
        self.board_bbox = None
        self.sq_w = 0
        self.sq_h = 0
        self.templates = {}
        self.is_white_bottom = True
        # Estadísticas de la última captura analizada (para mostrar en la UI)
        self.last_stats = {
            'visible': False,
            'pieces': 0,
            'edge_density': 0.0,
            'mean_brightness': 0.0,
            'std_brightness': 0.0,
            'square_count': 0,
        }

    # ------------------------------------------------------------------
    # Selección y captura
    # ------------------------------------------------------------------
    def select_board_region(self):
        """Toma una captura completa y permite al usuario seleccionar el tablero."""
        print("Selecciona el área del tablero. Arrastra el ratón y presiona ENTER o ESPACIO.")
        with mss.mss() as sct:
            monitor = sct.monitors[1]
            screenshot = sct.grab(monitor)
            img = np.array(screenshot)
            img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)

        cv2.putText(img, "DIBUJA UN RECTANGULO SOBRE EL TABLERO", (50, 100),
                    cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 255), 4)
        cv2.putText(img, "Y PRESIONA ESPACIO PARA CONFIRMAR", (50, 180),
                    cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 255), 4)

        window_name = "Selecciona el Tablero de Ajedrez"
        cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
        cv2.setWindowProperty(window_name, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
        bbox = cv2.selectROI(window_name, img, fromCenter=False, showCrosshair=True)
        cv2.destroyWindow(window_name)

        if bbox == (0, 0, 0, 0):
            print("Selección cancelada.")
            return False

        x, y, w, h = bbox
        global_x = x + monitor["left"]
        global_y = y + monitor["top"]
        self.board_bbox = {'top': global_y, 'left': global_x, 'width': w, 'height': h}
        self.sq_w = w / 8.0
        self.sq_h = h / 8.0
        print(f"Tablero seleccionado: {self.board_bbox}, casilla: {self.sq_w:.1f}x{self.sq_h:.1f}")
        return True

    def capture_board(self):
        """Captura solo la región del tablero configurada."""
        if not self.board_bbox:
            return None
        with mss.mss() as sct:
            screenshot = sct.grab(self.board_bbox)
            img = np.array(screenshot)
            return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)

    def capture_stable_baseline(self, samples=3, delay=0.08):
        """Captura varios frames seguidos y devuelve el último (cuando ya está estable).

        Útil al iniciar análisis para evitar movimientos fantasma por animaciones."""
        last = None
        for _ in range(max(1, samples)):
            last = self.capture_board()
            time.sleep(delay)
        return last

    # ------------------------------------------------------------------
    # Análisis del estado del tablero
    # ------------------------------------------------------------------
    def is_board_visible(self, frame):
        """Heurística: si no hay bordes ni variación, el tablero ha desaparecido (ventana tapada)."""
        if frame is None or frame.size == 0:
            return False
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 50, 150)
        edge_density = float(np.count_nonzero(edges)) / float(edges.size + 1e-6)
        std_total = float(gray.std())

        # Actualizar estadísticas
        self.last_stats['edge_density'] = edge_density
        self.last_stats['mean_brightness'] = float(gray.mean())
        self.last_stats['std_brightness'] = std_total

        if std_total < self.UNIFORMITY_MAX_STD:
            return False
        return edge_density > self.EDGE_DENSITY_MIN

    def analyze_squares(self, frame):
        """Analiza las 64 casillas y devuelve dict square -> {has_piece, std, mean, box}."""
        info = {}
        if frame is None or self.sq_w <= 0:
            return info
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        pieces = 0
        for row in range(8):
            for col in range(8):
                y1 = int(row * self.sq_h)
                y2 = int((row + 1) * self.sq_h)
                x1 = int(col * self.sq_w)
                x2 = int((col + 1) * self.sq_w)
                patch = gray[y1:y2, x1:x2]
                if patch.size == 0:
                    continue
                # Quitar un margen para evitar contar el borde de la casilla
                m = max(2, int(min(self.sq_w, self.sq_h) * 0.12))
                inner = patch[m:-m, m:-m] if patch.shape[0] > 2*m and patch.shape[1] > 2*m else patch
                std = float(inner.std())
                mean = float(inner.mean())
                has_piece = std > self.PIECE_STD_THRESHOLD
                if has_piece:
                    pieces += 1
                sq_name = self._coords_to_square(row, col)
                info[sq_name] = {
                    'has_piece': has_piece,
                    'std': std,
                    'mean': mean,
                    'box': (x1, y1, x2, y2),
                }
        self.last_stats['pieces'] = pieces
        self.last_stats['square_count'] = len(info)
        return info

    def analyze_occupancy_and_color(self, frame):
        """Devuelve dict square -> 'empty' | 'white' | 'black'.

        Usa heurística de pixeles brillantes vs oscuros en el centro de cada casilla.
        Funciona bien con temas estándar (cream/green chess.com, brown lichess).
        """
        result = {}
        if frame is None or self.sq_w <= 0:
            return result
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        for row in range(8):
            for col in range(8):
                y1 = int(row * self.sq_h)
                y2 = int((row + 1) * self.sq_h)
                x1 = int(col * self.sq_w)
                x2 = int((col + 1) * self.sq_w)
                patch = gray[y1:y2, x1:x2]
                if patch.size == 0:
                    continue
                m = max(2, int(min(self.sq_w, self.sq_h) * 0.18))
                if patch.shape[0] > 2*m and patch.shape[1] > 2*m:
                    inner = patch[m:-m, m:-m]
                else:
                    inner = patch
                std = float(inner.std())
                mean = float(inner.mean())

                sq_name = self._coords_to_square(row, col)
                if std < self.PIECE_STD_THRESHOLD:
                    result[sq_name] = 'empty'
                    continue

                # Hay pieza: distinguir color por dominancia de píxeles brillantes/oscuros
                bright_ratio = float(np.count_nonzero(inner > self.BRIGHT_PIXEL)) / inner.size
                dark_ratio = float(np.count_nonzero(inner < self.DARK_PIXEL)) / inner.size
                is_light_square = (row + col) % 2 == 0

                if bright_ratio > dark_ratio * self.COLOR_DOMINANCE:
                    result[sq_name] = 'white'
                elif dark_ratio > bright_ratio * self.COLOR_DOMINANCE:
                    result[sq_name] = 'black'
                else:
                    # Empate: usar brillo medio relativo al color base de casilla
                    if is_light_square:
                        result[sq_name] = 'black' if mean < 170 else 'white'
                    else:
                        result[sq_name] = 'white' if mean > 140 else 'black'
        return result

    def detect_changes(self, old_img, new_img):
        """Compara dos imágenes del tablero y devuelve las casillas que han cambiado."""
        if old_img is None or new_img is None:
            return []
        if old_img.shape != new_img.shape:
            return []

        old_gray = cv2.cvtColor(old_img, cv2.COLOR_BGR2GRAY)
        new_gray = cv2.cvtColor(new_img, cv2.COLOR_BGR2GRAY)
        diff = cv2.absdiff(old_gray, new_gray)
        _, thresh = cv2.threshold(diff, 30, 255, cv2.THRESH_BINARY)

        changed_squares = []
        threshold_pixels = self.sq_w * self.sq_h * self.SQUARE_CHANGE_RATIO
        for row in range(8):
            for col in range(8):
                y1 = int(row * self.sq_h)
                y2 = int((row + 1) * self.sq_h)
                x1 = int(col * self.sq_w)
                x2 = int((col + 1) * self.sq_w)
                square_diff = thresh[y1:y2, x1:x2]
                if cv2.countNonZero(square_diff) > threshold_pixels:
                    changed_squares.append(self._coords_to_square(row, col))
        return changed_squares

    # ------------------------------------------------------------------
    # Overlay para la cámara de la UI
    # ------------------------------------------------------------------
    def draw_overlay(self, frame, square_info=None, changed_squares=None, board_visible=True):
        """Dibuja grid 8x8 + coordenadas + marcadores de piezas + casillas cambiadas."""
        if frame is None:
            return None
        out = frame.copy()
        h, w = out.shape[:2]
        if self.sq_w <= 0:
            return out

        # Casillas con pieza: superposición tenue
        if square_info:
            overlay = out.copy()
            for sq, data in square_info.items():
                if data['has_piece']:
                    x1, y1, x2, y2 = data['box']
                    cv2.rectangle(overlay, (x1, y1), (x2, y2), (255, 180, 0), -1)
            cv2.addWeighted(overlay, 0.18, out, 0.82, 0, out)

        # Líneas de la grilla
        grid_color = (0, 255, 0) if board_visible else (60, 60, 200)
        for i in range(9):
            x = int(i * self.sq_w)
            y = int(i * self.sq_h)
            cv2.line(out, (x, 0), (x, h), grid_color, 1)
            cv2.line(out, (0, y), (w, y), grid_color, 1)

        # Etiquetas a-h y 1-8
        for col in range(8):
            x = int(col * self.sq_w + self.sq_w / 2) - 4
            file_char = chr(ord('a') + col) if self.is_white_bottom else chr(ord('h') - col)
            cv2.putText(out, file_char, (x, h - 4),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 0), 1, cv2.LINE_AA)
        for row in range(8):
            y = int(row * self.sq_h + self.sq_h / 2) + 4
            rank = (8 - row) if self.is_white_bottom else (row + 1)
            cv2.putText(out, str(rank), (3, y),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 0), 1, cv2.LINE_AA)

        # Marcadores de pieza (círculo central)
        if square_info:
            for sq, data in square_info.items():
                if data['has_piece']:
                    x1, y1, x2, y2 = data['box']
                    cx = (x1 + x2) // 2
                    cy = (y1 + y2) // 2
                    cv2.circle(out, (cx, cy), 3, (0, 200, 255), -1)

        # Casillas cambiadas (rojo)
        if changed_squares:
            for sq in changed_squares:
                box = self._square_to_box(sq)
                if box:
                    x1, y1, x2, y2 = box
                    cv2.rectangle(out, (x1, y1), (x2, y2), (0, 0, 255), 2)

        # Aviso si el tablero no está visible
        if not board_visible:
            txt = "TABLERO NO VISIBLE"
            (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, 0.7, 2)
            cv2.rectangle(out, (0, 0), (w, th + 14), (0, 0, 0), -1)
            cv2.putText(out, txt, ((w - tw) // 2, th + 6),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2, cv2.LINE_AA)
        return out

    # ------------------------------------------------------------------
    # Helpers internos
    # ------------------------------------------------------------------
    def _coords_to_square(self, row, col):
        if self.is_white_bottom:
            rank = 8 - row
            file_char = chr(ord('a') + col)
        else:
            rank = row + 1
            file_char = chr(ord('h') - col)
        return f"{file_char}{rank}"

    def _square_to_box(self, sq_name):
        if not sq_name or len(sq_name) != 2:
            return None
        file_char, rank_char = sq_name[0], sq_name[1]
        try:
            if self.is_white_bottom:
                col = ord(file_char) - ord('a')
                row = 8 - int(rank_char)
            else:
                col = ord('h') - ord(file_char)
                row = int(rank_char) - 1
        except ValueError:
            return None
        if not (0 <= col < 8 and 0 <= row < 8):
            return None
        return (int(col * self.sq_w), int(row * self.sq_h),
                int((col + 1) * self.sq_w), int((row + 1) * self.sq_h))

    def load_templates(self, template_dir):
        """Carga las plantillas de las piezas (no implementado)."""
        pass
