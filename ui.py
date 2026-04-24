import customtkinter as ctk
import tkinter as tk
from PIL import Image
import cv2
import chess

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


# ----------------------------------------------------------------------
# Widget de tablero interno: dibujado en Canvas para que NUNCA se rompa
# por scroll, saltos de línea ni redimensionado.
# ----------------------------------------------------------------------
class InternalBoardWidget(ctk.CTkFrame):
    LIGHT = "#EBEBD0"
    DARK = "#779556"
    COORD = "#A8A8A8"
    BG = "#1f1f1f"
    HIGHLIGHT = "#F6F66980"

    PIECE_GLYPHS = {
        'K': '♔', 'Q': '♕', 'R': '♖', 'B': '♗', 'N': '♘', 'P': '♙',
        'k': '♚', 'q': '♛', 'r': '♜', 'b': '♝', 'n': '♞', 'p': '♟',
    }

    def __init__(self, master, size=320, **kwargs):
        super().__init__(master, fg_color=self.BG, corner_radius=8, **kwargs)
        self._size = size
        self._board = chess.Board()
        self._flipped = False

        self.canvas = tk.Canvas(self, width=size, height=size,
                                bg=self.BG, highlightthickness=0, bd=0)
        self.canvas.pack(padx=8, pady=8)

        # Re-dibujar al cambiar tamaño del frame
        self.bind("<Configure>", self._on_configure)
        # Render inicial (posición standard) para que el usuario vea piezas desde el arranque
        self.after(50, self._redraw)

    # --------------------------------------------------------------
    def _on_configure(self, event):
        # Tamaño objetivo: cuadrado más pequeño que el frame disponible
        # para que NUNCA se corte ni necesite scroll.
        side = max(160, min(event.width, event.height) - 20)
        if side != self._size:
            self._size = side
            self.canvas.configure(width=side, height=side)
            self._redraw()

    def set_flipped(self, flipped):
        if self._flipped != flipped:
            self._flipped = flipped
            self._redraw()

    def render_board(self, board):
        """Recibe un objeto chess.Board (o un FEN string)."""
        if isinstance(board, str):
            self._board = chess.Board(board)
        else:
            self._board = board.copy() if board is not None else chess.Board()
        self._redraw()

    # --------------------------------------------------------------
    def _redraw(self):
        c = self.canvas
        c.delete("all")
        margin = max(14, int(self._size * 0.06))
        usable = self._size - 2 * margin
        cell = usable / 8.0

        # Dibujar casillas
        for row in range(8):
            for col in range(8):
                x1 = margin + col * cell
                y1 = margin + row * cell
                x2 = x1 + cell
                y2 = y1 + cell
                color = self.LIGHT if (row + col) % 2 == 0 else self.DARK
                c.create_rectangle(x1, y1, x2, y2, fill=color, outline="")

        # Coordenadas alrededor (a-h, 1-8)
        font_coord = ("Helvetica", max(9, int(cell * 0.18)), "bold")
        for col in range(8):
            label = chr(ord('a') + (col if not self._flipped else 7 - col))
            x = margin + col * cell + cell / 2
            c.create_text(x, self._size - margin / 2,
                          text=label, fill=self.COORD, font=font_coord)
            c.create_text(x, margin / 2,
                          text=label, fill=self.COORD, font=font_coord)
        for row in range(8):
            rank = (8 - row) if not self._flipped else (row + 1)
            y = margin + row * cell + cell / 2
            c.create_text(margin / 2, y,
                          text=str(rank), fill=self.COORD, font=font_coord)
            c.create_text(self._size - margin / 2, y,
                          text=str(rank), fill=self.COORD, font=font_coord)

        # Dibujar piezas
        font_size = max(14, int(cell * 0.72))
        font_piece = ("Segoe UI Symbol", font_size)
        for sq in range(64):
            piece = self._board.piece_at(sq)
            if not piece:
                continue
            file = chess.square_file(sq)
            rank = chess.square_rank(sq)
            display_col = file if not self._flipped else 7 - file
            display_row = (7 - rank) if not self._flipped else rank
            cx = margin + display_col * cell + cell / 2
            cy = margin + display_row * cell + cell / 2
            glyph = self.PIECE_GLYPHS.get(piece.symbol(), '?')

            # Pieza blanca: relleno blanco con halo negro (outline simulado).
            # Pieza negra: relleno negro con halo blanco.
            if piece.color == chess.WHITE:
                fill = "#FFFFFF"
                halo = "#101010"
            else:
                fill = "#101010"
                halo = "#FFFFFF"
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1),
                           (-1, -1), (1, -1), (-1, 1), (1, 1)):
                c.create_text(cx + dx, cy + dy, text=glyph,
                              font=font_piece, fill=halo)
            c.create_text(cx, cy, text=glyph, font=font_piece, fill=fill)


# ----------------------------------------------------------------------
class ChessUI(ctk.CTk):
    def __init__(self, main_app):
        super().__init__()
        self.main_app = main_app

        self.title("Asistente de Ajedrez AI")
        self.geometry("1100x760")
        self.minsize(980, 680)

        # ---------- PANEL IZQUIERDO ----------
        self.left_frame = ctk.CTkFrame(self, width=320)
        self.left_frame.pack(side="left", fill="y", padx=(16, 8), pady=16)
        self.left_frame.pack_propagate(False)

        self.label_title = ctk.CTkLabel(
            self.left_frame, text="Chess AI Assistant",
            font=ctk.CTkFont(size=20, weight="bold")
        )
        self.label_title.pack(pady=(12, 6))

        self.btn_select = ctk.CTkButton(self.left_frame, text="1. Seleccionar Tablero",
                                        command=self.on_select_board)
        self.btn_select.pack(pady=6, padx=12, fill="x")

        self.btn_start = ctk.CTkButton(self.left_frame, text="2. Iniciar Análisis",
                                       command=self.on_start_analysis, state="disabled")
        self.btn_start.pack(pady=6, padx=12, fill="x")

        # Cámara
        self.feed_label = ctk.CTkLabel(self.left_frame, text="Cámara: Sin señal",
                                       width=260, height=260, fg_color="#0d0d0d",
                                       corner_radius=6)
        self.feed_label.pack(pady=10, padx=12)

        # Switch lado
        self.switch_side = ctk.CTkSwitch(self.left_frame,
                                         text="Juego con Blancas (Abajo)",
                                         command=self.on_switch_side)
        self.switch_side.select()
        self.switch_side.pack(pady=(4, 8))

        self.btn_stop = ctk.CTkButton(self.left_frame, text="3. Detener",
                                      command=self.on_stop_analysis,
                                      state="disabled", fg_color="#a83232",
                                      hover_color="#7a2424")
        self.btn_stop.pack(pady=4, padx=12, fill="x")

        self.btn_restart = ctk.CTkButton(self.left_frame, text="4. Nueva Partida",
                                         command=self.on_restart, fg_color="#cc7a00",
                                         hover_color="#995c00")
        self.btn_restart.pack(pady=4, padx=12, fill="x")

        self.btn_recover = ctk.CTkButton(self.left_frame, text="↻ Re-leer Posición",
                                         command=self.on_manual_recovery,
                                         fg_color="#1f6feb",
                                         hover_color="#1858b8")
        self.btn_recover.pack(pady=4, padx=12, fill="x")

        self.label_status = ctk.CTkLabel(self.left_frame,
                                         text="Estado: Esperando selección...",
                                         text_color="gray", wraplength=280)
        self.label_status.pack(pady=(10, 4))

        self.label_best_move = ctk.CTkLabel(self.left_frame, text="Mejor Jugada: --",
                                            font=ctk.CTkFont(size=22, weight="bold"),
                                            text_color="#3eea7c")
        self.label_best_move.pack(pady=(8, 2))

        self.label_best_desc = ctk.CTkLabel(self.left_frame, text="",
                                            font=ctk.CTkFont(size=15, weight="bold"),
                                            text_color="#9be8b6", wraplength=280)
        self.label_best_desc.pack(pady=(0, 4))

        self.label_eval = ctk.CTkLabel(self.left_frame, text="Evaluación: 0.00",
                                       font=ctk.CTkFont(size=14))
        self.label_eval.pack(pady=2)

        # ---------- PANEL CENTRAL: TABLERO INTERNO ----------
        self.center_frame = ctk.CTkFrame(self)
        self.center_frame.pack(side="left", fill="both", expand=True, padx=8, pady=16)

        self.label_board = ctk.CTkLabel(
            self.center_frame, text="Memoria del Bot (Tablero Interno)",
            font=ctk.CTkFont(size=14, weight="bold"))
        self.label_board.pack(pady=(8, 4))

        # Tablero en Canvas: NO scroll, NO line breaks, se redimensiona limpio
        self.board_widget = InternalBoardWidget(self.center_frame, size=380)
        self.board_widget.pack(pady=8, padx=8, fill="both", expand=True)

        # ---------- PANEL DERECHO: HISTORIAL + STATS ----------
        self.right_frame = ctk.CTkFrame(self, width=300)
        self.right_frame.pack(side="right", fill="y", padx=(8, 16), pady=16)
        self.right_frame.pack_propagate(False)

        ctk.CTkLabel(self.right_frame, text="Historial de Movimientos",
                     font=ctk.CTkFont(size=14, weight="bold")).pack(pady=(10, 4))
        self.text_history = ctk.CTkTextbox(self.right_frame,
                                           font=ctk.CTkFont(family="Consolas", size=13),
                                           width=270, height=240)
        self.text_history.pack(pady=4, padx=10, fill="x")
        self.move_count = 1

        ctk.CTkLabel(self.right_frame, text="Análisis de Visión",
                     font=ctk.CTkFont(size=14, weight="bold")).pack(pady=(14, 4))
        self.stats_box = ctk.CTkTextbox(
            self.right_frame, font=ctk.CTkFont(family="Consolas", size=11),
            width=270, height=240, fg_color="#161616",
            text_color="#c8e7c8", wrap="none")
        self.stats_box.pack(pady=4, padx=10, fill="both", expand=True)
        self._render_stats({
            'visible': False, 'pieces': 0, 'edge_density': 0.0,
            'mean_brightness': 0.0, 'std_brightness': 0.0,
            'square_count': 0, 'changed': [], 'lost_for': 0.0, 'extra': '',
        })

    # ==================================================================
    # Callbacks UI
    # ==================================================================
    def on_select_board(self):
        self.set_status_text("Seleccionando tablero...", "yellow")
        self.update()
        success = self.main_app.setup_vision()
        if success:
            self.set_status_text("Tablero seleccionado. Listo para jugar.", "green")
            self.btn_start.configure(state="normal")
            frame = self.main_app.vision.capture_board()
            if frame is not None:
                # Pintar primer overlay para previsualizar grilla
                square_info = self.main_app.vision.analyze_squares(frame)
                visible = self.main_app.vision.is_board_visible(frame)
                overlay = self.main_app.vision.draw_overlay(frame, square_info, [], visible)
                self.update_camera_feed(overlay)
        else:
            self.set_status_text("Error: Tablero no seleccionado.", "red")

    def on_switch_side(self):
        is_white = self.switch_side.get() == 1
        self.switch_side.configure(
            text="Juego con Blancas (Abajo)" if is_white else "Juego con Negras (Abajo)")
        # Aplicar al motor de visión + forzar resync si está corriendo
        self.main_app.set_white_bottom(is_white)
        # Voltear tablero interno
        self.board_widget.set_flipped(not is_white)

    def on_restart(self):
        self.main_app.restart_game()
        self.set_status_text("Partida reiniciada.", "green")

    def on_manual_recovery(self):
        self.main_app.manual_recovery()

    def on_start_analysis(self):
        self.btn_start.configure(state="disabled")
        self.btn_select.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.set_status_text("Calibrando tablero y piezas...", "#00FF7F")
        self.main_app.start_loop()

    def on_stop_analysis(self):
        self.btn_stop.configure(state="disabled")
        self.btn_start.configure(state="normal")
        self.btn_select.configure(state="normal")
        self.set_status_text("Análisis detenido.", "gray")
        self.main_app.stop_loop()

    # ==================================================================
    # Updates desde el hilo de análisis (vía .after)
    # ==================================================================
    def set_status_text(self, text, color="white"):
        self.label_status.configure(text=f"Estado: {text}", text_color=color)

    def update_best_move(self, move_str, evaluation, description=""):
        # Restaurar colores de "tu turno"
        self.label_best_move.configure(text=f"Mejor Jugada: {move_str or '--'}",
                                       text_color="#3eea7c")
        self.label_best_desc.configure(text=description or "",
                                       text_color="#9be8b6")
        if evaluation is None:
            self.label_eval.configure(text="Evaluación: --")
            return
        if evaluation.get("type") == "mate":
            eval_text = f"MATE en {evaluation.get('value', '?')}"
        else:
            eval_score = evaluation.get("value", 0) / 100.0
            eval_text = f"Evaluación: {eval_score:+.2f}"
        self.label_eval.configure(text=eval_text)

    def update_waiting_opponent(self, evaluation):
        """Cuando es turno del rival: ocultar la jugada y mostrar mensaje de espera."""
        self.label_best_move.configure(text="Esperando rival...",
                                       text_color="#FFA500")
        self.label_best_desc.configure(
            text="Turno del contrincante. Calcularé tu mejor jugada cuando responda.",
            text_color="#cccccc")
        if evaluation is None:
            return
        if evaluation.get("type") == "mate":
            eval_text = f"MATE en {evaluation.get('value', '?')}"
        else:
            eval_score = evaluation.get("value", 0) / 100.0
            eval_text = f"Evaluación: {eval_score:+.2f}"
        self.label_eval.configure(text=eval_text)

    def update_camera_feed(self, cv_img):
        if cv_img is None:
            return
        rgb = cv2.cvtColor(cv_img, cv2.COLOR_BGR2RGB)
        pil_image = Image.fromarray(rgb)
        ctk_image = ctk.CTkImage(light_image=pil_image, dark_image=pil_image, size=(260, 260))
        self.feed_label.configure(image=ctk_image, text="")
        self.feed_label._image = ctk_image  # evitar GC

    def update_internal_board(self, board_or_fen):
        """Recibe un chess.Board o un FEN string."""
        try:
            self.board_widget.render_board(board_or_fen)
        except Exception as e:
            print(f"Error render tablero: {e}")

    def update_vision_stats(self, stats):
        self._render_stats(stats)

    def _render_stats(self, s):
        visible = s.get('visible', False)
        lost_for = s.get('lost_for', 0.0)
        changed = s.get('changed', []) or []
        extra = s.get('extra', '') or ''

        lines = []
        lines.append(f"Tablero visible : {'SI' if visible else 'NO'}")
        if not visible and lost_for > 0:
            lines.append(f"Perdido hace    : {lost_for:.1f} s")
        lines.append(f"Casillas grilla : {s.get('square_count', 0)} / 64")
        lines.append(f"Piezas detectad.: {s.get('pieces', 0)}")
        lines.append(f"Densidad bordes : {s.get('edge_density', 0.0)*100:.2f} %")
        lines.append(f"Brillo medio    : {s.get('mean_brightness', 0.0):.1f}")
        lines.append(f"Std brillo      : {s.get('std_brightness', 0.0):.1f}")
        lines.append(f"Cambios ({len(changed)}):")
        if changed:
            # En grupos de 6 por línea, ordenados
            chunks = [", ".join(changed[i:i+6]) for i in range(0, len(changed), 6)]
            for ch in chunks:
                lines.append(f"  {ch}")
        else:
            lines.append("  (ninguno)")
        if extra:
            lines.append("")
            lines.append(extra)

        self.stats_box.configure(state="normal")
        self.stats_box.delete("0.0", "end")
        self.stats_box.insert("0.0", "\n".join(lines))
        self.stats_box.configure(state="disabled")

    # ==================================================================
    def add_move_to_history(self, san_move):
        if self.move_count % 2 != 0:
            turn_num = (self.move_count // 2) + 1
            self.text_history.insert("end", f"{turn_num:>3}. {san_move:<8}")
        else:
            self.text_history.insert("end", f"{san_move}\n")
        self.move_count += 1
        self.text_history.see("end")
