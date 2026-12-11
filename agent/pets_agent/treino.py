"""Treino do reconhecedor dos pets no Kaggle (GPU grátis), sem mexer no agente que roda em casa.

    python -m pets_agent treinar            # exporta, envia, treina no Kaggle e baixa o modelo
    python -m pets_agent treinar --so-exportar

Etapas:
1. Monta o conjunto de fotos com o que já foi confirmado no app: avistamentos marcados à mão ou pela cor,
   e as correções ("é a Mavi", "não é pet"). Recorta só o animal de cada foto.
2. Envia como dataset privado no Kaggle e roda o notebook kaggle_notebook.py com GPU T4.
3. Baixa o modelo treinado para modelos/pets_cls.pt. O agente passa a usá-lo na próxima volta da varredura.

Precisa do token do Kaggle em %USERPROFILE%\\.kaggle\\kaggle.json (Kaggle > Settings > API > Create New Token)
e do telefone verificado no Kaggle (sem isso a GPU fica desligada).
"""
import json
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np

from .classificador import NENHUM, recorte
from .store import Supabase

PASTA = Path("treino")
DATASET = PASTA / "dataset"
SLUG_DATASET = "pets-monitor-fotos"
SLUG_KERNEL = "pets-monitor-treino"
MODELO_FINAL = Path("modelos/pets_cls.pt")


def _nome_pasta(nome: str) -> str:
    return "".join(c for c in nome.strip().lower() if c.isalnum() or c in "-_") or "pet"


def exportar(db: Supabase, val: float = 0.2) -> dict:
    """Baixa as fotos confirmadas e salva os recortes em treino/dataset/{train,val}/<classe>/."""
    pets = {p["id"]: p["nome"] for p in db._rest("GET", "pm_pets", {"select": "id,nome"})}
    linhas = []
    # avistamentos confiáveis: marcados à mão no app ou reconhecidos pela cor com folga
    for a in db._rest("GET", "pm_avistamentos", {
        "select": "id,pet_id,identificacao,x,y,w,h,snapshot_path",
        "snapshot_path": "not.is.null", "pet_id": "not.is.null",
        "identificacao": "in.(manual,cor,tamanho)", "limit": "5000",
    }):
        linhas.append((a["snapshot_path"], a, pets.get(a["pet_id"])))
    # correções: com pet = "é este pet"; sem pet e sem pessoa = "não é pet"
    for c in db._rest("GET", "pm_correcoes", {"select": "id,pet_id,pessoa_id,x,y,w,h,snapshot_path", "snapshot_path": "not.is.null", "limit": "5000"}):
        if c.get("pet_id"):
            linhas.append((c["snapshot_path"], c, pets.get(c["pet_id"])))
        elif not c.get("pessoa_id"):
            linhas.append((c["snapshot_path"], c, NENHUM))

    if DATASET.exists():
        shutil.rmtree(DATASET)
    random.seed(42)
    cache: dict[str, np.ndarray | None] = {}
    contagem: dict[str, int] = {}
    vistos = set()
    for i, (caminho, reg, classe) in enumerate(linhas, 1):
        if not classe or reg.get("x") is None or reg.get("w") in (None, 0):
            continue
        chave = (caminho, round(float(reg["x"]), 3), round(float(reg["y"]), 3))
        if chave in vistos:
            continue
        vistos.add(chave)
        if caminho not in cache:
            try:
                buf = np.frombuffer(db.baixar_snapshot(caminho), np.uint8)
                cache[caminho] = cv2.imdecode(buf, cv2.IMREAD_COLOR)
            except Exception as e:
                print(f"  sem foto {caminho}: {e}")
                cache[caminho] = None
        img = cache[caminho]
        if img is None:
            continue
        h, w = img.shape[:2]
        x1, y1 = int(float(reg["x"]) * w), int(float(reg["y"]) * h)
        x2, y2 = x1 + int(float(reg["w"]) * w), y1 + int(float(reg["h"]) * h)
        rec = recorte(img, (x1, y1, x2, y2))
        if rec.size == 0 or min(rec.shape[:2]) < 16:
            continue
        nome = NENHUM if classe == NENHUM else _nome_pasta(classe)
        parte = "val" if random.random() < val else "train"
        destino = DATASET / parte / nome
        destino.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(destino / f"{reg['id']}.jpg"), rec, [cv2.IMWRITE_JPEG_QUALITY, 92])
        contagem[nome] = contagem.get(nome, 0) + 1
        if i % 50 == 0:
            print(f"  {i}/{len(linhas)} fotos lidas...")
    # toda classe precisa aparecer no treino e na validação (com poucas fotos, copia uma para o lado que faltou)
    for nome in contagem:
        tr, va = DATASET / "train" / nome, DATASET / "val" / nome
        if not tr.exists() or not any(tr.glob("*.jpg")):
            tr.mkdir(parents=True, exist_ok=True)
            for f in sorted(va.glob("*.jpg"))[:1]:
                shutil.copy(f, tr / f.name)
        if not va.exists() or not any(va.glob("*.jpg")):
            va.mkdir(parents=True, exist_ok=True)
            fotos = sorted(tr.glob("*.jpg"))
            for f in fotos[: max(1, len(fotos) // 5)]:
                (shutil.move if len(fotos) > 1 else shutil.copy)(str(f), va / f.name)
    print("Recortes por classe:", contagem)
    return contagem


def _kaggle(*args: str) -> str:
    r = subprocess.run([sys.executable, "-m", "kaggle", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"kaggle {' '.join(args)}: {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout


def _usuario_kaggle() -> str:
    """Usuário do Kaggle: KAGGLE_USERNAME no .env, ou o kaggle.json antigo, ou o que a CLI informar com o token novo."""
    import os

    if os.environ.get("KAGGLE_USERNAME"):
        return os.environ["KAGGLE_USERNAME"].strip()
    cfg = Path.home() / ".kaggle" / "kaggle.json"
    if cfg.exists():
        return json.loads(cfg.read_text())["username"]
    if os.environ.get("KAGGLE_API_TOKEN"):
        try:
            for linha in _kaggle("config", "view").splitlines():
                if "username" in linha.lower() and ":" in linha:
                    nome = linha.split(":", 1)[1].strip()
                    if nome and nome.lower() != "none":
                        return nome
        except RuntimeError:
            pass
        raise SystemExit("Coloque também KAGGLE_USERNAME=<seu usuário do Kaggle> no arquivo agent\\.env")
    raise SystemExit(
        "Falta o token do Kaggle. Em kaggle.com > Settings > API Tokens > Generate New Token, "
        "e coloque KAGGLE_API_TOKEN=<token> e KAGGLE_USERNAME=<usuário> no arquivo agent\\.env"
    )


ESTADO = PASTA / "ultimo_treino.json"


def _acompanhar(user: str, slug: str, espera_min: int) -> Path:
    """Espera o notebook terminar no Kaggle e baixa o modelo. Logo após o envio o Kaggle pode responder 404 por alguns minutos."""
    fim = time.time() + espera_min * 60
    falhas = 0
    while time.time() < fim:
        time.sleep(30)
        try:
            st = _kaggle("kernels", "status", f"{user}/{slug}").lower()
            falhas = 0
        except RuntimeError as e:
            falhas += 1
            if falhas > 20:
                raise
            print("   aguardando o Kaggle registrar o notebook...", str(e)[:80])
            continue
        print("  ", st.strip())
        if "complete" in st:
            ESTADO.unlink(missing_ok=True)
            return baixar(user, slug)
        if "error" in st or "cancel" in st:
            ESTADO.unlink(missing_ok=True)
            raise RuntimeError(f"O treino falhou no Kaggle: veja o log em https://www.kaggle.com/code/{user}/{slug}")
    raise RuntimeError("O treino passou do tempo de espera; rode o treinar.bat de novo que ele só acompanha e baixa.")


def enviar_e_treinar(espera_min: int = 90) -> Path:
    user = _usuario_kaggle()
    # já tem um treino em andamento (ex.: a janela foi fechada): só acompanha
    if ESTADO.exists():
        try:
            est = json.loads(ESTADO.read_text())
            if time.time() - est["ts"] < 3 * 3600:
                print(f"Acompanhando o treino já enviado: https://www.kaggle.com/code/{user}/{est['slug']}")
                return _acompanhar(user, est["slug"], espera_min)
        except (ValueError, KeyError):
            pass
    # 1) dataset privado (cria na primeira vez, nova versão nas seguintes)
    meta = {"title": "Pets Monitor - fotos", "id": f"{user}/{SLUG_DATASET}", "licenses": [{"name": "other"}]}
    (DATASET / "dataset-metadata.json").write_text(json.dumps(meta))
    try:
        _kaggle("datasets", "status", f"{user}/{SLUG_DATASET}")
        print("Enviando nova versão das fotos...")
        _kaggle("datasets", "version", "-p", str(DATASET), "-m", time.strftime("fotos %Y-%m-%d %H:%M"), "--dir-mode", "zip", "-q")
    except RuntimeError:
        print("Criando o dataset privado no Kaggle...")
        _kaggle("datasets", "create", "-p", str(DATASET), "--dir-mode", "zip", "-q")
    time.sleep(20)  # o Kaggle processa o upload antes de o notebook enxergar

    # 2) notebook com GPU
    pasta_k = PASTA / "kernel"
    pasta_k.mkdir(parents=True, exist_ok=True)
    shutil.copy(Path(__file__).with_name("kaggle_notebook.py"), pasta_k / "treino.py")
    (pasta_k / "kernel-metadata.json").write_text(json.dumps({
        "id": f"{user}/{SLUG_KERNEL}", "title": SLUG_KERNEL, "code_file": "treino.py",
        "language": "python", "kernel_type": "script", "is_private": True,
        "enable_gpu": True, "enable_internet": True,
        "dataset_sources": [f"{user}/{SLUG_DATASET}"], "competition_sources": [], "kernel_sources": [],
    }))
    print("Iniciando o treino no Kaggle (GPU T4)...")
    saida = _kaggle("kernels", "push", "-p", str(pasta_k))
    print(saida.strip())
    if "error" in saida.lower():
        if "too new" in saida.lower():
            raise SystemExit(
                "O Kaggle ainda não libera notebooks para contas recém-criadas. As fotos já estão lá; "
                "tente de novo em alguns dias (o treinar.bat reaproveita tudo)."
            )
        raise SystemExit("O Kaggle recusou o notebook: " + saida.strip())
    # o Kaggle pode trocar o endereço do notebook: usa o que ele devolveu
    import re

    m = re.search(r"kaggle\.com/code/[^/\s]+/([A-Za-z0-9_-]+)", saida)
    slug = m.group(1) if m else SLUG_KERNEL
    ESTADO.write_text(json.dumps({"slug": slug, "ts": time.time()}))

    # 3) espera terminar e baixa o modelo
    return _acompanhar(user, slug, espera_min)


def baixar(user: str | None = None, slug: str = SLUG_KERNEL) -> Path:
    user = user or _usuario_kaggle()
    saida = PASTA / "saida"
    if saida.exists():
        shutil.rmtree(saida)
    saida.mkdir(parents=True)
    _kaggle("kernels", "output", f"{user}/{slug}", "-p", str(saida))
    modelo = saida / "pets_cls.pt"
    if not modelo.exists():
        raise RuntimeError("O notebook terminou sem gerar pets_cls.pt; veja o log no Kaggle.")
    MODELO_FINAL.parent.mkdir(parents=True, exist_ok=True)
    if MODELO_FINAL.exists():
        shutil.copy(MODELO_FINAL, MODELO_FINAL.with_suffix(".anterior.pt"))
    shutil.copy(modelo, MODELO_FINAL)
    rel = saida / "relatorio.json"
    if rel.exists():
        print("Resultado:", rel.read_text())
    print(f"Modelo novo salvo em {MODELO_FINAL}. A varredura passa a usá-lo na próxima volta.")
    return MODELO_FINAL


def cmd_treinar(args):
    from dotenv import load_dotenv

    from .config import RAIZ

    load_dotenv(RAIZ / ".env")
    if args.baixar:
        baixar()
        return
    # fotos exportadas há pouco (ex.: o envio falhou e você rodou de novo): reaproveita sem baixar tudo outra vez
    marca = DATASET / "train"
    if marca.exists() and time.time() - marca.stat().st_mtime < 6 * 3600 and not args.so_exportar:
        contagem = {d.name: len(list(d.glob("*.jpg"))) + len(list((DATASET / "val" / d.name).glob("*.jpg"))) for d in marca.iterdir() if d.is_dir()}
        print("Reaproveitando as fotos exportadas há pouco:", contagem)
    else:
        contagem = exportar(Supabase())
    pets = [c for c in contagem if c != NENHUM]
    if len(pets) < 2 or min(contagem[c] for c in pets) < 15:
        raise SystemExit("Poucas fotos confirmadas ainda (mínimo 15 por pet). Confirme mais avistamentos no app e tente de novo.")
    if args.so_exportar:
        print(f"Fotos prontas em {DATASET.resolve()}")
        return
    enviar_e_treinar()
