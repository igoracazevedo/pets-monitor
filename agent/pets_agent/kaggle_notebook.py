# Roda no Kaggle (GPU T4). Enviado por `python -m pets_agent treinar`.
# Treina um YOLO de classificação com os recortes do dataset "pets-monitor-fotos" e salva /kaggle/working/pets_cls.pt
import glob
import json
import os
import shutil
import subprocess
import sys
import zipfile

subprocess.run([sys.executable, "-m", "pip", "install", "-q", "ultralytics>=8.3"], check=True)
from ultralytics import YOLO  # noqa: E402

# o dataset chega em /kaggle/input/<slug>/ (às vezes ainda zipado)
raiz = None
for z in glob.glob("/kaggle/input/**/*.zip", recursive=True):
    with zipfile.ZipFile(z) as f:
        f.extractall("/kaggle/working/dados")
for c in glob.glob("/kaggle/input/**/train", recursive=True) + glob.glob("/kaggle/working/dados/**/train", recursive=True):
    raiz = os.path.dirname(c)
    break
if not raiz:
    raise SystemExit("Não achei a pasta train no dataset")
print("Dataset:", raiz, {c: len(os.listdir(os.path.join(raiz, "train", c))) for c in os.listdir(os.path.join(raiz, "train"))})

modelo = YOLO("yolov8s-cls.pt")
modelo.train(
    data=raiz, epochs=60, imgsz=224, batch=32, patience=15, device=0,
    project="/kaggle/working/run", name="pets", exist_ok=True, verbose=False,
    # aumento de dados pensado para câmera de casa: luz variando, ângulos e cortes diferentes
    hsv_h=0.01, hsv_s=0.4, hsv_v=0.4, degrees=10, fliplr=0.5, scale=0.3, erasing=0.2,
)
melhor = "/kaggle/working/run/pets/weights/best.pt"
shutil.copy(melhor, "/kaggle/working/pets_cls.pt")

m = YOLO(melhor).val(data=raiz, imgsz=224, verbose=False)
rel = {"top1_validacao": round(float(m.top1), 4), "classes": YOLO(melhor).names}
json.dump(rel, open("/kaggle/working/relatorio.json", "w"), ensure_ascii=False)
print(rel)
shutil.rmtree("/kaggle/working/dados", ignore_errors=True)
shutil.rmtree("/kaggle/working/run", ignore_errors=True)  # só o pets_cls.pt e o relatório voltam para casa
