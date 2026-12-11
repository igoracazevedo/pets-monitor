"""Quem é quem por um modelo treinado (YOLO de classificação) com as fotos já confirmadas no app.

O modelo é treinado no Kaggle (GPU grátis) por `python -m pets_agent treinar` e fica em modelos/pets_cls.pt.
Sem esse arquivo, o agente segue só com a cor do pelo (identify.py).
"""
from pathlib import Path

import cv2
import numpy as np

CAMINHO_PADRAO = Path("modelos/pets_cls.pt")
NENHUM = "nenhum"  # classe "não é pet" (brinquedo, almofada, sombra...)


def recorte(frame: np.ndarray, caixa: tuple[int, int, int, int], margem: float = 0.12) -> np.ndarray:
    """Mesmo recorte usado no treino: a caixa com uma folga em volta."""
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = caixa
    mx, my = int((x2 - x1) * margem), int((y2 - y1) * margem)
    return frame[max(0, y1 - my) : min(h, y2 + my), max(0, x1 - mx) : min(w, x2 + mx)]


class Classificador:
    def __init__(self, pets: list[dict], caminho: Path = CAMINHO_PADRAO):
        from ultralytics import YOLO

        self.modelo = YOLO(str(caminho))
        self.por_nome = {p["nome"].strip().lower(): p for p in pets}
        self.versao = caminho.stat().st_mtime

    @staticmethod
    def carregar(pets: list[dict], caminho: Path = CAMINHO_PADRAO) -> "Classificador | None":
        if not caminho.exists():
            return None
        try:
            return Classificador(pets, caminho)
        except Exception as e:  # modelo corrompido não derruba a varredura
            print(f"[classificador] não carregou {caminho}: {e}")
            return None

    def classificar(self, frame: np.ndarray, caixa) -> tuple[str, dict | None, float]:
        """Devolve (rótulo, pet ou None, probabilidade). Rótulo "nenhum" = não é pet."""
        img = recorte(frame, caixa)
        if img.size == 0 or min(img.shape[:2]) < 12:
            return "", None, 0.0
        r = self.modelo.predict(cv2.resize(img, (224, 224)), imgsz=224, verbose=False)[0]
        i = int(r.probs.top1)
        rotulo = str(r.names[i]).strip().lower()
        return rotulo, self.por_nome.get(rotulo), float(r.probs.top1conf)
