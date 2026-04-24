import os
import platform
import subprocess
import requests
import zipfile
import chess
from stockfish import Stockfish

class ChessEngine:
    def __init__(self, stockfish_path="stockfish/stockfish.exe"):
        self.stockfish_path = stockfish_path
        self.board = chess.Board()
        self.stockfish = None
        self._ensure_stockfish()
        
    def _ensure_stockfish(self):
        # Para Windows
        if platform.system() == "Windows":
            if not os.path.exists(self.stockfish_path):
                print("Descargando Stockfish 16.1...")
                os.makedirs("stockfish", exist_ok=True)
                url = "https://github.com/official-stockfish/Stockfish/releases/download/sf_16.1/stockfish-windows-x86-64-avx2.zip"
                r = requests.get(url)
                zip_path = "stockfish/stockfish.zip"
                with open(zip_path, "wb") as f:
                    f.write(r.content)
                print("Extrayendo Stockfish...")
                with zipfile.ZipFile(zip_path, 'r') as zip_ref:
                    zip_ref.extractall("stockfish/")
                os.remove(zip_path)
                
                # Buscar el ejecutable recursivamente dentro de 'stockfish/'
                exe_found = False
                for root, dirs, files in os.walk("stockfish"):
                    for file in files:
                        if file.endswith(".exe") and "stockfish" in file.lower():
                            os.rename(os.path.join(root, file), self.stockfish_path)
                            exe_found = True
                            break
                    if exe_found:
                        break
                        
                print("Stockfish listo." if exe_found else "Error encontrando el ejecutable.")

        if not os.path.exists(self.stockfish_path):
            raise FileNotFoundError(f"No se encontró el ejecutable de Stockfish en {self.stockfish_path}")

        self.stockfish = Stockfish(path=self.stockfish_path, depth=15, parameters={"Threads": 2, "Hash": 16})

    def get_best_move(self, fen):
        self.stockfish.set_fen_position(fen)
        best_move = self.stockfish.get_best_move()
        evaluation = self.stockfish.get_evaluation()
        return best_move, evaluation

    def get_evaluation_only(self, fen):
        """Evalúa la posición sin buscar la mejor jugada (más rápido)."""
        self.stockfish.set_fen_position(fen)
        return self.stockfish.get_evaluation()

    def get_board_fen(self):
        return self.board.fen()

    def set_fen(self, fen):
        self.board.set_fen(fen)

    def is_valid_move(self, move_str):
        try:
            move = chess.Move.from_uci(move_str)
            return move in self.board.legal_moves
        except:
            return False

    def push_move(self, move_str):
        if self.is_valid_move(move_str):
            self.board.push(chess.Move.from_uci(move_str))
            return True
        return False
