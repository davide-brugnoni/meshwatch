"""Controlli sulla pagina web (senza browser): file inclusi, sintassi degli script, id usati.
Esecuzione:  python tests/check_page.py   (serve node per il controllo di sintassi; senza, lo salta)

- ogni <script src> e <link href> locale di index.html esiste;
- gli script della pagina sono moduli ES: uno solo d'ingresso (main.js), gli altri importati da lì;
- ogni file in web/assets/js è raggiunto dagli import (un file dimenticato = funzioni mancanti)
  e ogni import punta a un file e a nomi che quel file esporta davvero;
- la sintassi di ogni modulo è valida;
- ogni $('id') usato negli script corrisponde a un elemento della pagina.
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


def main():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    check("<script>" not in html and "<style>" not in html, "niente script o stile in linea nella pagina")
    refs = re.findall(r'<script src="/([^"]+)"', html) + re.findall(r'<link rel="stylesheet" href="/([^"]+)"', html)
    missing = [r for r in refs if not (WEB / r).is_file()]
    check(not missing, "file inclusi esistenti" + (f" (mancano: {', '.join(missing)})" if missing else ""))
    check(not re.search(r'<script src="/assets/', html), "gli script dell'app sono caricati come moduli")
    entry = re.findall(r'<script type="module" src="/([^"]+)"', html)
    check(entry == ["assets/js/main.js"], "un solo modulo d'ingresso: main.js")
    # tutti i moduli raggiunti dagli import, a partire da main.js
    js = WEB / "assets/js"
    scripts, todo = [], ["assets/js/main.js"]
    imp_re = re.compile(r"^import\s+(?:\{([^}]*)\}|\*\s+as\s+\w+)\s+from\s+'\./([\w.]+)';", re.M)
    exports = {}
    for p in js.glob("*.js"):
        src = p.read_text(encoding="utf-8")
        names = set(re.findall(r"^export\s+(?:async\s+)?(?:function|const|let|class)\s+([\w$]+)", src, re.M))
        for grp in re.findall(r"^export\s+(?:const|let)\s+(.+?);?$", src, re.M):
            names |= set(re.findall(r"(?:^|,)\s*([\w$]+)\s*=", grp))
        for grp in re.findall(r"^export\s*\{([^}]*)\}", src, re.M):
            names |= {n.strip().split(" as ")[-1] for n in grp.split(",") if n.strip()}
        exports[p.name] = names
    bad = []
    while todo:
        cur = todo.pop()
        if cur in scripts:
            continue
        scripts.append(cur)
        for names, f in imp_re.findall((WEB / cur).read_text(encoding="utf-8")):
            if not (js / f).is_file():
                bad.append(f"{cur} importa {f} che non esiste")
                continue
            for n in [x.strip().split(" as ")[0] for x in names.split(",") if x.strip()]:
                if n not in exports[f]:
                    bad.append(f"{cur} importa {n} che {f} non esporta")
            todo.append("assets/js/" + f)
    check(not bad, "import validi" + "".join("\n     " + b for b in bad))
    on_disk = sorted("assets/js/" + p.name for p in js.glob("*.js"))
    forgotten = sorted(set(on_disk) - set(scripts))
    check(not forgotten, "tutti i moduli sono importati" + (f" (dimenticati: {', '.join(forgotten)})" if forgotten else ""))

    sources = {s: (WEB / s).read_text(encoding="utf-8") for s in scripts}
    ids = set(re.findall(r'\bid="([^"]+)"', html))
    created = set()
    for src in sources.values():
        created |= set(re.findall(r"\bid: '([^']+)'", src))
    used = set()
    for src in sources.values():
        used |= set(re.findall(r"\$\('([^']+)'\)", src))
    unknown = sorted(used - ids - created)
    check(not unknown, "id usati negli script presenti nella pagina" + (f" (sconosciuti: {', '.join(unknown)})" if unknown else ""))

    node = shutil.which("node")
    if not node:
        print("SKIP sintassi JavaScript: node non installato")
        return
    with tempfile.TemporaryDirectory() as tmp:
        for name, src in sources.items():
            f = Path(tmp) / (Path(name).stem + ".mjs")   # .mjs: node li controlla come moduli
            f.write_text(src, encoding="utf-8")
            r = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
            check(r.returncode == 0, f"sintassi {name}" + (f"\n{r.stderr}" if r.returncode else ""))
    print("Tutti i controlli superati.")


if __name__ == "__main__":
    main()
