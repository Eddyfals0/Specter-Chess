import threading
import time
import chess
from vision import ChessVision
from engine import ChessEngine
from ui import ChessUI


PIECE_NAMES_ES = {
    chess.PAWN: "Peón",
    chess.KNIGHT: "Caballo",
    chess.BISHOP: "Alfil",
    chess.ROOK: "Torre",
    chess.QUEEN: "Dama",
    chess.KING: "Rey",
}


def describe_move_es(board, move_str):
    """Devuelve una descripción legible: 'Peón e2 → e4', 'Caballo b1 x c3', etc."""
    if not move_str or len(move_str) < 4:
        return ""
    try:
        move = chess.Move.from_uci(move_str)
    except ValueError:
        return ""
    piece = board.piece_at(move.from_square)
    if piece is None:
        return move_str
    name = PIECE_NAMES_ES.get(piece.piece_type, "?")
    src = chess.square_name(move.from_square)
    dst = chess.square_name(move.to_square)
    is_capture = board.is_capture(move) or board.is_en_passant(move)
    sep = " x " if is_capture else " → "
    extra = ""
    if board.is_castling(move):
        extra = "  (Enroque corto)" if chess.square_file(move.to_square) == 6 \
            else "  (Enroque largo)"
    if move.promotion:
        promo = PIECE_NAMES_ES.get(move.promotion, "?")
        extra += f"  (Promoción: {promo})"
    return f"{name} {src}{sep}{dst}{extra}"


class ChessAssistantApp:
    # Tiempo de "calentamiento" tras iniciar el análisis o re-sincronizar:
    # ignoramos cambios para evitar movimientos fantasma por animaciones.
    WARMUP_SECONDS = 1.2
    # Tiempo entre ciclos del bucle de análisis
    LOOP_PERIOD = 0.4
    # Si vemos N ciclos seguidos con >10 cambios, el baseline está desincronizado
    NOISE_RESYNC_THRESHOLD = 4

    def __init__(self):
        t0 = time.time()
        print("[1] Iniciando módulo de visión...")
        self.vision = ChessVision()
        print(f"  -> Visión lista en {time.time()-t0:.2f}s")

        t0 = time.time()
        print("[2] Iniciando motor de ajedrez (Stockfish)...")
        self.engine = ChessEngine()
        print(f"  -> Motor listo en {time.time()-t0:.2f}s")

        t0 = time.time()
        print("[3] Iniciando interfaz gráfica (CustomTkinter)...")
        self.ui = ChessUI(self)
        print(f"  -> UI lista en {time.time()-t0:.2f}s")

        self.running = False
        self.loop_thread = None
        self.force_resync = False
        self._board_was_visible = True
        self._noise_streak = 0
        self._unmatched_streak = 0

    # ------------------------------------------------------------------
    def setup_vision(self):
        return self.vision.select_board_region()

    def restart_game(self):
        self.engine.board.reset()
        self.force_resync = True

        self.ui.text_history.delete("0.0", "end")
        self.ui.move_count = 1
        self.ui.update_internal_board(self.engine.board)
        self.ui.label_best_move.configure(text="Mejor Jugada: --")
        self.ui.label_best_desc.configure(text="")
        self.ui.label_eval.configure(text="Evaluación: 0.00")
        print("Juego y memoria reiniciados.")

    def request_resync(self, reason=""):
        """Solicita re-capturar el frame base (p.ej. tras cambiar lado o tras tablero perdido)."""
        self.force_resync = True
        if reason:
            print(f"Re-sincronización solicitada: {reason}")

    def manual_recovery(self):
        """Re-análisis solicitado manualmente desde la UI.

        Re-baseliza la cámara y vuelve a leer la posición de la pantalla.
        NO resetea engine.board (mantiene historial). Sólo busca jugadas que
        falten para alinear el motor con lo que se ve. Si crees que el motor
        está totalmente fuera de sync, usa 'Nueva Partida' para reset total."""
        if not self.vision.board_bbox:
            print("No hay tablero seleccionado.")
            self.ui.set_status_text("Primero seleccioná el tablero.", "orange")
            return
        if not self.running:
            print("El análisis no está corriendo.")
            self.ui.set_status_text("Iniciá el análisis primero.", "orange")
            return
        print("[Manual] Re-análisis solicitado.")
        self.force_resync = True
        self._needs_recovery = 'manual'  # diferenciado para usar depth mayor
        self.ui.set_status_text("Re-analizando posición...", "#00BFFF")

    def set_white_bottom(self, is_white_bottom):
        """Cambia la orientación del tablero. Si está corriendo, fuerza resync."""
        prev = self.vision.is_white_bottom
        self.vision.is_white_bottom = is_white_bottom
        if prev != is_white_bottom:
            self.request_resync("cambio de lado del jugador")
            # Refrescar tablero interno (la orientación cambia su pintado)
            self.ui.after(0, self.ui.update_internal_board, self.engine.board)

    # ------------------------------------------------------------------
    def start_loop(self):
        self.running = True
        self.vision.is_white_bottom = self.ui.switch_side.get() == 1
        self.loop_thread = threading.Thread(target=self._analysis_loop, daemon=True)
        self.loop_thread.start()

    def stop_loop(self):
        self.running = False
        if self.loop_thread:
            self.loop_thread.join(timeout=1.0)

    # ------------------------------------------------------------------
    def _analysis_loop(self):
        print("Bucle de análisis iniciado...")
        # Captura inicial estabilizada (varios frames) para evitar fantasmas iniciales
        last_frame = self.vision.capture_stable_baseline(samples=4, delay=0.1)
        warmup_until = time.time() + self.WARMUP_SECONDS

        # Mostrar tablero inicial en la UI
        self.ui.after(0, self.ui.update_internal_board, self.engine.board)

        # Estado para deteccion de tablero perdido
        lost_since = None
        # Marca para hacer recovery de posición (lee la pantalla y alinea engine.board)
        # 'initial' tras arranque y tras force_resync; 'periodic' cada N ciclos
        self._needs_recovery = 'initial'
        cycle_counter = 0

        while self.running:
            if self.force_resync:
                last_frame = self.vision.capture_stable_baseline(samples=3, delay=0.08)
                warmup_until = time.time() + self.WARMUP_SECONDS
                self.force_resync = False
                self._needs_recovery = 'initial'
                self.ui.after(0, self.ui.set_status_text,
                              "Re-sincronizando tablero...", "yellow")
                continue

            current_frame = self.vision.capture_board()

            # 1. Comprobar si el tablero está visible
            board_visible = self.vision.is_board_visible(current_frame)

            # 2. Análisis de casillas (para overlay y stats)
            square_info = self.vision.analyze_squares(current_frame) if board_visible else {}

            # 3. Detección de cambios (sólo si tablero visible)
            changed_squares = []
            if board_visible:
                changed_squares = self.vision.detect_changes(last_frame, current_frame)

            # 4. Manejar pérdida de tablero
            if not board_visible:
                if lost_since is None:
                    lost_since = time.time()
                    print("Tablero desaparecido. Esperando a que vuelva a aparecer...")
                self.ui.after(0, self.ui.set_status_text,
                              "Tablero desaparecido. Esperando...", "#FF8C00")
                self._send_overlay_to_ui(current_frame, square_info, changed_squares,
                                         board_visible)
                self._send_stats_to_ui(changed_squares, board_visible, lost_since)
                time.sleep(0.5)
                continue
            else:
                if lost_since is not None:
                    # Volvió: re-sync y warmup
                    print(f"Tablero recuperado tras {time.time()-lost_since:.1f}s.")
                    lost_since = None
                    self.force_resync = True
                    self.ui.after(0, self.ui.set_status_text,
                                  "Tablero recuperado. Re-sincronizando...", "#00FF7F")
                    continue

            # 5. Warmup: durante el warmup, sólo refrescamos baseline + UI
            if time.time() < warmup_until:
                self._send_overlay_to_ui(current_frame, square_info, [], board_visible)
                self._send_stats_to_ui([], board_visible, None,
                                       extra=f"Calibrando... ({warmup_until - time.time():.1f}s)")
                # Mantenemos baseline fresco mientras calentamos
                last_frame = current_frame
                time.sleep(0.1)
                continue

            # 5b. Recovery de posición: si acabamos de calentar (o tras un resync),
            # leemos la pantalla y tratamos de alinear el engine.board con lo que se ve.
            if self._needs_recovery == 'initial':
                self.ui.after(0, self.ui.set_status_text,
                              "Leyendo posición real del tablero...", "#00BFFF")
                san_moves, ok = self.attempt_position_recovery(last_frame, max_depth=4)
                if ok and san_moves:
                    self._apply_recovered_moves(san_moves)
                    self.ui.after(0, self.ui.set_status_text,
                                  f"Posición sincronizada (+{len(san_moves)} jugadas).",
                                  "#00FF7F")
                elif ok:
                    self.ui.after(0, self.ui.set_status_text,
                                  "Posición ya sincronizada.", "#00FF7F")
                else:
                    self.ui.after(0, self.ui.set_status_text,
                                  "No pude leer la posición. Asumo posición inicial.",
                                  "#FF8C00")
                self._needs_recovery = None
                cycle_counter = 0

            # 6. Lógica de movimiento
            move_played = False
            if len(changed_squares) > 10:
                self._noise_streak += 1
                if self._noise_streak >= self.NOISE_RESYNC_THRESHOLD:
                    print(f"Desincronización detectada ({self._noise_streak} ciclos). "
                          "Re-sincronizando baseline automáticamente.")
                    self.force_resync = True
                    self._noise_streak = 0
                    self.ui.after(0, self.ui.set_status_text,
                                  "Posibles jugadas perdidas. Re-sincronizando...",
                                  "#FF8C00")
                else:
                    self._send_stats_to_ui(changed_squares, board_visible, None,
                                           extra=f"Ruido alto ({len(changed_squares)} "
                                                 f"casillas). Streak {self._noise_streak}/"
                                                 f"{self.NOISE_RESYNC_THRESHOLD}")
                self._send_overlay_to_ui(current_frame, square_info, changed_squares,
                                         board_visible)
                time.sleep(0.4)
                continue
            else:
                # Decae el streak si volvemos a ver una imagen razonable
                self._noise_streak = max(0, self._noise_streak - 1)

            if len(changed_squares) >= 2:
                # Confirmar tras espera: más larga si parece enroque (4+ casillas)
                confirm_delay = 0.45 if len(changed_squares) >= 4 else 0.25
                time.sleep(confirm_delay)
                confirm_frame = self.vision.capture_board()
                if not self.vision.is_board_visible(confirm_frame):
                    continue
                changed_squares = self.vision.detect_changes(last_frame, confirm_frame)
                if len(changed_squares) < 2:
                    self._send_overlay_to_ui(confirm_frame, square_info, changed_squares,
                                             board_visible)
                    continue

                print(f"Cambios confirmados en: {changed_squares}")
                best_match_move, best_move_obj = self._match_legal_move(changed_squares)

                # Retry: si hay ≥3 cambios pero no hay match, la animación puede
                # estar a medio terminar (típico del enroque). Esperar y re-intentar.
                if best_match_move is None and len(changed_squares) >= 3:
                    print("[Retry] No match con ≥3 cambios. Esperando animación...")
                    time.sleep(0.40)
                    retry_frame = self.vision.capture_board()
                    if self.vision.is_board_visible(retry_frame):
                        changed_squares = self.vision.detect_changes(last_frame, retry_frame)
                        if len(changed_squares) >= 2:
                            print(f"[Retry] Cambios tras espera: {changed_squares}")
                            best_match_move, best_move_obj = self._match_legal_move(
                                changed_squares)
                            if best_match_move:
                                confirm_frame = retry_frame

                if best_match_move:
                    san_move = self.engine.board.san(best_move_obj)
                    is_castle = self.engine.board.is_castling(best_move_obj)
                    self.engine.push_move(best_match_move)
                    last_frame = confirm_frame
                    move_played = True
                    self._unmatched_streak = 0
                    castle_tag = " [ENROQUE]" if is_castle else ""
                    print(f"Jugada deducida: {best_match_move} ({san_move}){castle_tag}")

                    self.ui.after(0, self.ui.add_move_to_history, san_move)
                    self.ui.after(0, self.ui.update_internal_board, self.engine.board)
                else:
                    self._unmatched_streak += 1
                    print(f"No se pudo deducir la jugada (streak {self._unmatched_streak}). "
                          "Esperando que termine la animación.")
                    if self._unmatched_streak >= 5:
                        print("Demasiadas jugadas no reconocidas. "
                              "Re-sincronizando baseline (la posición real puede haber divergido).")
                        self.force_resync = True
                        self._unmatched_streak = 0
                        self.ui.after(0, self.ui.set_status_text,
                                      "Posición desincronizada. Re-sincronizando...",
                                      "#FF8C00")
            else:
                # Nada significativo cambió: limpiamos streak
                self._unmatched_streak = max(0, self._unmatched_streak - 1)

            # 7. Enviar overlay + stats a la UI
            current_frame = current_frame if not move_played else confirm_frame
            self._send_overlay_to_ui(current_frame, square_info, changed_squares, board_visible)
            self._send_stats_to_ui(changed_squares, board_visible, None)

            # 8. Calcular mejor jugada (sólo si es turno del usuario)
            user_is_white = self.vision.is_white_bottom
            is_user_turn = (self.engine.board.turn == chess.WHITE) == user_is_white
            try:
                current_fen = self.engine.get_board_fen()
                if is_user_turn:
                    best_move, evaluation = self.engine.get_best_move(current_fen)
                    description = (describe_move_es(self.engine.board, best_move)
                                   if best_move else "")
                    self.ui.after(0, self.ui.update_best_move,
                                  best_move, evaluation, description)
                else:
                    # Sólo evaluamos la posición — no buscamos mejor jugada del rival
                    evaluation = self.engine.get_evaluation_only(current_fen)
                    self.ui.after(0, self.ui.update_waiting_opponent, evaluation)
            except Exception as e:
                print(f"Error consultando Stockfish: {e}")

            # 9. Sincronización liviana periódica (cada ~6s) para recuperar
            # jugadas perdidas SIN tener que pulsar Nueva Partida.
            cycle_counter += 1
            if cycle_counter >= 12 and not move_played and len(changed_squares) == 0:
                cycle_counter = 0
                san_moves, ok = self.attempt_position_recovery(last_frame, max_depth=2)
                if ok and san_moves:
                    print(f"[Sync periódico] Recuperadas {len(san_moves)} jugadas perdidas.")
                    self._apply_recovered_moves(san_moves)
                    self.ui.after(0, self.ui.set_status_text,
                                  f"Recuperadas {len(san_moves)} jugadas perdidas.",
                                  "#00FF7F")

            time.sleep(self.LOOP_PERIOD)

    # ------------------------------------------------------------------
    # Sincronización por análisis de la posición observada (ocupación + color)
    # ------------------------------------------------------------------
    def _board_matches_observed(self, board, observed, mode='strict'):
        """True si la posición de `board` coincide con `observed`.

        mode='strict'    → exige el mismo color (white/black/empty).
        mode='occupancy' → sólo exige ocupado vs vacío (más robusto si la
                           clasificación de color es ruidosa).
        """
        for sq in range(64):
            name = chess.square_name(sq)
            piece = board.piece_at(sq)
            obs = observed.get(name, '?')
            if mode == 'occupancy':
                expected = 'empty' if piece is None else 'occupied'
                actual = 'empty' if obs == 'empty' else 'occupied'
                if expected != actual:
                    return False
            else:
                expected = ('empty' if piece is None
                            else ('white' if piece.color == chess.WHITE else 'black'))
                if obs != expected:
                    return False
        return True

    def _board_observed_distance(self, board, observed, mode='strict'):
        """Cantidad de casillas que NO coinciden — para informar y limitar búsqueda."""
        diff = 0
        for sq in range(64):
            name = chess.square_name(sq)
            piece = board.piece_at(sq)
            obs = observed.get(name, '?')
            if mode == 'occupancy':
                expected = 'empty' if piece is None else 'occupied'
                actual = 'empty' if obs == 'empty' else 'occupied'
                if expected != actual:
                    diff += 1
            else:
                expected = ('empty' if piece is None
                            else ('white' if piece.color == chess.WHITE else 'black'))
                if obs != expected:
                    diff += 1
        return diff

    def _iddfs_match(self, root_board, observed, max_depth, mode='strict'):
        if self._board_matches_observed(root_board, observed, mode):
            return []
        for depth in range(1, max_depth + 1):
            board = root_board.copy()
            result = self._dfs_match(board, observed, depth, [], mode)
            if result is not None:
                return result
        return None

    def _dfs_match(self, board, observed, depth_left, path, mode):
        if depth_left == 0:
            return path if self._board_matches_observed(board, observed, mode) else None
        for mv in list(board.legal_moves):
            board.push(mv)
            result = self._dfs_match(board, observed, depth_left - 1,
                                     path + [mv], mode)
            board.pop()
            if result is not None:
                return result
        return None

    def _dfs_collect_matches(self, board, observed, depth_left, path, mode,
                             candidates, max_count):
        """Recoge hasta `max_count` rutas que matcheen `observed` a profundidad exacta."""
        if len(candidates) >= max_count:
            return
        if depth_left == 0:
            if self._board_matches_observed(board, observed, mode):
                candidates.append(list(path))
            return
        for mv in list(board.legal_moves):
            if len(candidates) >= max_count:
                return
            board.push(mv)
            self._dfs_collect_matches(board, observed, depth_left - 1,
                                      path + [mv], mode, candidates, max_count)
            board.pop()

    def _final_color_distance(self, root_board, moves, observed):
        """Distancia STRICT (color) de la posición resultante de aplicar `moves`."""
        board = root_board.copy()
        for mv in moves:
            board.push(mv)
        return self._board_observed_distance(board, observed, 'strict')

    def _print_observed_map(self, observed):
        """Imprime el mapa observado como un mini-tablero ASCII para depuración."""
        print("[Sync] Mapa observado (W=blanca, B=negra, .=vacío, ?=desconocido):")
        for rank in range(8, 0, -1):
            line = []
            for file_idx in range(8):
                file_ch = chr(ord('a') + file_idx)
                sq = f"{file_ch}{rank}"
                v = observed.get(sq, '?')
                ch = {'white': 'W', 'black': 'B', 'empty': '.'}.get(v, '?')
                line.append(ch)
            print(f"  {rank}  " + " ".join(line))
        print("     a b c d e f g h")

    def attempt_position_recovery(self, frame, max_depth=4):
        """Alinea engine.board con la posición observada.
        Devuelve (san_moves, True) si encontró match; ([], True) si ya estaba
        sincronizado; (None, False) si no encontró nada."""
        observed = self.vision.analyze_occupancy_and_color(frame)
        if not observed or len(observed) < 64:
            return None, False

        # Diagnóstico
        self._print_observed_map(observed)
        dist_strict = self._board_observed_distance(self.engine.board, observed, 'strict')
        dist_occ = self._board_observed_distance(self.engine.board, observed, 'occupancy')
        print(f"[Sync] Diferencia vs engine.board → estricto: {dist_strict}, "
              f"ocupación: {dist_occ}")

        if self._board_matches_observed(self.engine.board, observed, 'strict'):
            return [], True

        # 1) Match ESTRICTO (color exacto) — devuelve la primera ruta más corta
        t0 = time.time()
        print(f"[Sync] Buscando match ESTRICTO (depth {max_depth})...")
        seq = self._iddfs_match(self.engine.board, observed, max_depth, 'strict')
        elapsed = time.time() - t0

        # 2) Fallback por OCUPACIÓN: recoge candidatos y elige el de MEJOR color
        if seq is None:
            t0 = time.time()
            print(f"[Sync] Estricto sin match. Probando OCUPACIÓN con selección por color...")
            seq = None
            for depth in range(1, max_depth + 1):
                candidates = []
                self._dfs_collect_matches(self.engine.board.copy(), observed,
                                          depth, [], 'occupancy',
                                          candidates, max_count=80)
                if candidates:
                    best = min(candidates,
                               key=lambda c: self._final_color_distance(
                                   self.engine.board, c, observed))
                    best_dist = self._final_color_distance(
                        self.engine.board, best, observed)
                    print(f"[Sync] OCUPACIÓN depth {depth}: {len(candidates)} "
                          f"candidato(s). Mejor por color: {best_dist} difs.")
                    seq = best
                    break
            elapsed = time.time() - t0

        if seq is None:
            print(f"[Sync] No se encontró secuencia legal en {elapsed:.2f}s.")
            return None, False

        san_moves = []
        for mv in seq:
            san = self.engine.board.san(mv)
            self.engine.push_move(mv.uci())
            san_moves.append(san)
        print(f"[Sync] Posición alineada en {elapsed:.2f}s con {len(san_moves)} "
              f"jugada(s): {san_moves}")
        return san_moves, True

    def _apply_recovered_moves(self, san_moves):
        """Manda las jugadas recuperadas al historial y refresca el tablero interno."""
        for s in san_moves:
            self.ui.after(0, self.ui.add_move_to_history, s)
        self.ui.after(0, self.ui.update_internal_board, self.engine.board)

    # ------------------------------------------------------------------
    def _get_expected_squares(self, move):
        """Devuelve el conjunto de casillas que deberían cambiar para este movimiento."""
        move_str = move.uci()
        source_sq = move_str[:2]
        target_sq = move_str[2:4]
        expected = {source_sq, target_sq}

        if self.engine.board.is_castling(move):
            # Enroque: el rey y la torre se mueven → 4 casillas cambian
            king_file = chess.square_file(move.from_square)
            king_rank = chess.square_rank(move.from_square)
            to_file = chess.square_file(move.to_square)
            rank_ch = str(king_rank + 1)  # 1-indexed

            if to_file > king_file:  # Enroque corto (kingside)
                rook_from = f"h{rank_ch}"
                rook_to = f"f{rank_ch}"
            else:  # Enroque largo (queenside)
                rook_from = f"a{rank_ch}"
                rook_to = f"d{rank_ch}"
            expected |= {rook_from, rook_to}

        if self.engine.board.is_en_passant(move):
            # En passant: la casilla del peón capturado también cambia
            ep_sq = self.engine.board.ep_square
            if ep_sq is not None:
                # El peón capturado está en la fila del peón que captura,
                # columna del peón capturado (columna destino)
                cap_rank = chess.square_rank(move.from_square)
                cap_file = chess.square_file(move.to_square)
                cap_sq = chess.square(cap_file, cap_rank)
                expected.add(chess.square_name(cap_sq))

        return expected

    def _match_legal_move(self, changed_squares):
        """Encuentra la jugada legal que mejor explica las casillas cambiadas.

        Usa un sistema de puntuación:
        - score = casillas_esperadas_cubiertas / total_casillas_esperadas
        - Bonus si TODAS las esperadas están cubiertas
        - En caso de empate, prefiere enroques si hay 4+ cambios
        """
        legal_moves = list(self.engine.board.legal_moves)
        changed_set = set(changed_squares)
        num_changes = len(changed_set)

        candidates = []
        for move in legal_moves:
            move_str = move.uci()
            source_sq = move_str[:2]
            target_sq = move_str[2:4]

            # Filtro rápido: source y target deben estar entre los cambios
            if source_sq not in changed_set or target_sq not in changed_set:
                continue

            expected = self._get_expected_squares(move)
            covered = expected & changed_set
            coverage = len(covered) / len(expected)  # 0.0 a 1.0
            is_castle = self.engine.board.is_castling(move)
            is_full = expected.issubset(changed_set)

            # Puntuación: cobertura base + bonus por match completo
            score = coverage
            if is_full:
                score += 1.0  # Bonus fuerte por cobertura completa
            # Bonus para enroque si hay muchas casillas cambiadas
            if is_castle and num_changes >= 3:
                score += 0.5

            if is_castle:
                print(f"  [Enroque candidato] {move_str} esperadas={expected} "
                      f"cubiertas={covered} score={score:.2f}")

            candidates.append((score, len(expected), move_str, move))

        if not candidates:
            return None, None

        # Ordenar: mayor score primero; en empate, más casillas esperadas primero
        candidates.sort(key=lambda c: (-c[0], -c[1]))
        best_score, _, best_move_str, best_move = candidates[0]

        # Requiere al menos cobertura de source+target (score ≥ 0.5 para mov normal)
        if best_score >= 0.5:
            return best_move_str, best_move

        return None, None

    def _send_overlay_to_ui(self, frame, square_info, changed_squares, board_visible):
        if frame is None:
            return
        overlay = self.vision.draw_overlay(frame, square_info, changed_squares, board_visible)
        if overlay is not None:
            self.ui.after(0, self.ui.update_camera_feed, overlay)

    def _send_stats_to_ui(self, changed_squares, board_visible, lost_since, extra=None):
        stats = dict(self.vision.last_stats)
        stats['visible'] = board_visible
        stats['changed'] = changed_squares
        stats['lost_for'] = (time.time() - lost_since) if lost_since else 0.0
        stats['extra'] = extra or ""
        self.ui.after(0, self.ui.update_vision_stats, stats)

    # ------------------------------------------------------------------
    def run(self):
        self.ui.mainloop()


if __name__ == "__main__":
    app = ChessAssistantApp()
    app.run()
