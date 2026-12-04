# -*- coding: utf-8 -*-
"""
Rastreador de vagas juridicas - COLETOR
---------------------------------------
Busca vagas nas fontes que permitem coleta automatica e grava o resultado
em docs/vagas.json (o painel do celular le esse arquivo).

Roda sozinho no GitHub 2x por dia. Usa so a biblioteca padrao do Python.

Para mudar as palavras-chave, edite a lista PALAVRAS abaixo.
"""
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta

# ---------------------------------------------------------------------------
# CONFIGURACAO
# ---------------------------------------------------------------------------
# nome mostrado no painel -> (termos de busca, regra que o TITULO precisa cumprir)
# A regra evita vagas que nao tem nada a ver (ex.: "Analista de RH" numa busca por "compliance").
PALAVRAS = {
    "assistente jurídico": (["assistente jurídico"], [r"assistente", r"jurid"]),
    "advogado": (["advogado"], [r"advogad"]),
    "compliance": (["compliance"], [r"compliance"]),
    # busca extra para achar estagio/trainee na area (as 3 palavras acima quase nunca aparecem em vaga de estagio)
    "estágio/trainee em Direito": (
        ["estágio direito", "estágio jurídico", "trainee direito", "trainee jurídico"],
        [r"estagi|trainee", r"direito|jurid|compliance|advoca"],
    ),
}

ARQUIVO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "vagas.json")
AGENTE = "rastreador-vagas-pessoal/1.0 (uso pessoal; consulta 2x por dia)"
PAUSA = 1.5  # segundos entre pedidos, para nao sobrecarregar os sites
FUSO_BR = timezone(timedelta(hours=-3))

UF = {
    "acre": "AC", "alagoas": "AL", "amapa": "AP", "amazonas": "AM", "bahia": "BA", "ceara": "CE",
    "distrito federal": "DF", "espirito santo": "ES", "goias": "GO", "maranhao": "MA",
    "mato grosso": "MT", "mato grosso do sul": "MS", "minas gerais": "MG", "para": "PA",
    "paraiba": "PB", "parana": "PR", "pernambuco": "PE", "piaui": "PI", "rio de janeiro": "RJ",
    "rio grande do norte": "RN", "rio grande do sul": "RS", "rondonia": "RO", "roraima": "RR",
    "santa catarina": "SC", "sao paulo": "SP", "sergipe": "SE", "tocantins": "TO",
}

TIPOS_GUPY = {
    "vacancy_type_internship": ("estagio", "Estágio"),
    "vacancy_type_trainee": ("trainee", "Trainee"),
    "vacancy_type_effective": ("emprego", "Efetivo"),
    "vacancy_type_associate": ("emprego", "Associado"),
    "vacancy_type_parter": ("emprego", "Sócio/parceiro"),
    "vacancy_type_autonomous": ("emprego", "Autônomo"),
    "vacancy_legal_entity": ("emprego", "PJ"),
    "vacancy_type_temporary": ("emprego", "Temporário"),
    "vacancy_type_apprentice": ("emprego", "Aprendiz"),
    "vacancy_type_talent_pool": ("emprego", "Banco de talentos"),
    "vacancy_type_lecturer": ("emprego", "Professor"),
    "vacancy_type_freelancer": ("emprego", "Freelancer"),
    "vacancy_type_volunteer": ("emprego", "Voluntário"),
    "vacancy_type_summer": ("estagio", "Estágio de férias"),
}
MODALIDADE_GUPY = {"remote": "Remoto", "hybrid": "Híbrido", "on-site": "Presencial"}


# ---------------------------------------------------------------------------
# utilidades
# ---------------------------------------------------------------------------
def sem_acento(t):
    t = unicodedata.normalize("NFKD", t or "")
    return "".join(c for c in t if not unicodedata.combining(c)).lower().strip()


def chave_texto(t):
    return re.sub(r"[^a-z0-9]+", " ", sem_acento(t)).strip()


def baixar(url):
    req = urllib.request.Request(url, headers={"User-Agent": AGENTE, "Accept-Language": "pt-BR,pt;q=0.9"})
    with urllib.request.urlopen(req, timeout=40) as r:
        dados = r.read()
    time.sleep(PAUSA)
    return dados.decode("utf-8", errors="replace")


def titulo_combina(titulo, regras):
    t = sem_acento(titulo)
    return all(re.search(r, t) for r in regras)


def tipo_pelo_titulo(titulo, tipo, subtipo):
    t = sem_acento(titulo)
    if "trainee" in t:
        return "trainee", subtipo if tipo == "trainee" else "Trainee"
    if re.search(r"\bestagi", t):
        return "estagio", subtipo if tipo == "estagio" else "Estágio"
    return tipo, subtipo


# ---------------------------------------------------------------------------
# FONTE 1: Gupy (portal.gupy.io - robots.txt libera tudo; JSON usado pelo proprio portal)
# ---------------------------------------------------------------------------
def coletar_gupy():
    vagas = []
    for nome, (termos, regras) in PALAVRAS.items():
        for termo in termos:
            for pagina in range(10):  # no maximo 1000 vagas por termo
                url = "https://portal.gupy.io/api/job-search/jobs?" + urllib.parse.urlencode(
                    {"jobName": termo, "limit": 100, "offset": pagina * 100})
                lote = json.loads(baixar(url)).get("data", [])
                for j in lote:
                    titulo = (j.get("name") or "").strip()
                    if not titulo_combina(titulo, regras):
                        continue
                    tipo, subtipo = TIPOS_GUPY.get(j.get("type"), ("emprego", "Outro"))
                    tipo, subtipo = tipo_pelo_titulo(titulo, tipo, subtipo)
                    cidade = (j.get("city") or "").strip()
                    uf = UF.get(sem_acento(j.get("state")), (j.get("state") or "").strip())
                    vagas.append({
                        "id": "gupy-%s" % j.get("id"),
                        "titulo": titulo,
                        "empresa": (j.get("careerPageName") or "").strip() or "Não informada",
                        "cidade": cidade,
                        "uf": uf,
                        "modalidade": MODALIDADE_GUPY.get(j.get("workplaceType"), "Não informada"),
                        "tipo": tipo,
                        "subtipo": subtipo,
                        "publicada": (j.get("publishedDate") or "")[:10],
                        "prazo": (j.get("applicationDeadline") or "")[:10],
                        "link": j.get("jobUrl") or "",
                        "fonte": "Gupy",
                        "palavras": [nome],
                    })
                if len(lote) < 100:
                    break
    return vagas


# ---------------------------------------------------------------------------
# FONTE 2: Vagas.com.br (robots.txt libera as paginas /vagas-de-...; termos nao proibem consulta)
# ---------------------------------------------------------------------------
RE_VAGA_VAGAS = re.compile(r'<li class="vaga[ "].*?</li>', re.S)


def _limpo(t):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t or ""))).strip()


def coletar_vagascom():
    vagas = []
    for nome, (termos, regras) in PALAVRAS.items():
        for termo in termos:
            slug = re.sub(r"[^a-z0-9]+", "-", sem_acento(termo)).strip("-")
            pagina_html = baixar("https://www.vagas.com.br/vagas-de-%s?ordenar_por=mais_recentes" % slug)
            if "link-detalhes-vaga" not in pagina_html:
                if "challenge" in pagina_html.lower() or "captcha" in pagina_html.lower():
                    raise RuntimeError("o site pediu verificação anti-robô; fonte ignorada")
                continue
            for bloco in RE_VAGA_VAGAS.findall(pagina_html):
                m = re.search(r'data-id-vaga="(\d+)"\s+title="([^"]*)".*?href="([^"]+)"', bloco, re.S)
                if not m:
                    continue
                titulo = html.unescape(m.group(2)).strip()
                if not titulo_combina(titulo, regras):
                    continue
                empresa = _limpo((re.search(r'class="emprVaga">(.*?)</span>', bloco, re.S) or [None, ""])[1])
                nivel = _limpo((re.search(r'class="nivelVaga">(.*?)</span>', bloco, re.S) or [None, ""])[1])
                local = _limpo((re.search(r'class="vaga-local">(.*?)(<div class="tooltip|</div>)', bloco, re.S)
                                or [None, ""])[1])
                data = _limpo((re.search(r'class="data-publicacao">(.*?)</span>', bloco, re.S) or [None, ""])[1])
                cidade, uf = local, ""
                if "/" in local:
                    cidade, uf = [p.strip() for p in local.rsplit("/", 1)]
                n = sem_acento(nivel)
                tipo, subtipo = "emprego", nivel or "Não informado"
                if "estagi" in n:
                    tipo = "estagio"
                elif n == "trainee":  # "Junior/Trainee" no Vagas.com e nivel de carreira, nao programa de trainee
                    tipo = "trainee"
                tipo, subtipo = tipo_pelo_titulo(titulo, tipo, subtipo)
                modalidade = "Remoto" if re.search(r"home ?office|remot", sem_acento(local + " " + titulo)) \
                    else "Não informada"
                publicada = ""
                md = re.match(r"(\d{2})/(\d{2})/(\d{4})", data)
                if md:
                    publicada = "%s-%s-%s" % (md.group(3), md.group(2), md.group(1))
                elif "hoje" in sem_acento(data):
                    publicada = datetime.now(FUSO_BR).strftime("%Y-%m-%d")
                elif "ontem" in sem_acento(data):
                    publicada = (datetime.now(FUSO_BR) - timedelta(days=1)).strftime("%Y-%m-%d")
                vagas.append({
                    "id": "vagascom-%s" % m.group(1),
                    "titulo": titulo,
                    "empresa": empresa or "Não informada",
                    "cidade": cidade,
                    "uf": uf,
                    "modalidade": modalidade,
                    "tipo": tipo,
                    "subtipo": subtipo,
                    "publicada": publicada,
                    "prazo": "",
                    "link": "https://www.vagas.com.br" + m.group(3),
                    "fonte": "Vagas.com.br",
                    "palavras": [nome],
                })
    return vagas


FONTES = [("Gupy", coletar_gupy), ("Vagas.com.br", coletar_vagascom)]


# ---------------------------------------------------------------------------
# ATALHOS: sites que nao permitem robo -> so um link de busca pronto
# ---------------------------------------------------------------------------
def atalhos():
    def q(t):
        return urllib.parse.quote_plus(t)

    def slug(t):
        return re.sub(r"[^a-z0-9]+", "-", sem_acento(t)).strip("-")

    sites = [
        ("LinkedIn", "Termos proíbem robôs",
         lambda t: "https://www.linkedin.com/jobs/search/?keywords=%s&location=Brasil&f_TPR=r604800" % q(t)),
        ("Indeed", "Bloqueia robôs",
         lambda t: "https://br.indeed.com/jobs?q=%s&fromage=7" % q(t)),
        ("Catho", "robots.txt bloqueia a busca",
         lambda t: "https://www.catho.com.br/vagas/%s/" % slug(t)),
        ("InfoJobs", "Termos proíbem robôs",
         lambda t: "https://www.infojobs.com.br/empregos.aspx?palabra=%s" % q(t)),
        ("BNE", "Termos proíbem coleta",
         lambda t: "https://www.bne.com.br/vagas-de-emprego-para-%s" % slug(t)),
        ("Sólides", "Lista carregada só no navegador",
         lambda t: "https://vagas.solides.com.br/vagas/todos/%s" % slug(t)),
        ("Glassdoor", "Bloqueia robôs",
         lambda t: "https://www.glassdoor.com.br/Vaga/vagas.htm?sc.keyword=%s" % q(t)),
        ("Google Vagas", "Junta vagas de vários sites",
         lambda t: "https://www.google.com/search?q=%s&ibp=htl;jobs" % q("vagas " + t)),
    ]
    termos = ["assistente jurídico", "advogado", "compliance", "estágio direito", "trainee direito"]
    lista = [{"site": s, "motivo": m, "links": [{"palavra": t, "url": f(t)} for t in termos]} for s, m, f in sites]
    lista.append({"site": "CIEE (estágio)", "motivo": "Exige login para buscar",
                  "links": [{"palavra": "vagas de estágio", "url": "https://portal.ciee.org.br/quero-uma-vaga/"}]})
    lista.append({"site": "Nube (estágio/trainee)", "motivo": "Exige cadastro para buscar",
                  "links": [{"palavra": "vagas de estágio", "url": "https://www.nube.com.br/estudantes/vagas"}]})
    return lista


# ---------------------------------------------------------------------------
# JUNTAR, TIRAR REPETIDAS E GRAVAR
# ---------------------------------------------------------------------------
def juntar(listas):
    por_id, por_chave = {}, {}
    for v in listas:
        if v["id"] in por_id:
            alvo = por_id[v["id"]]
        else:
            chave = (chave_texto(v["titulo"]), chave_texto(v["empresa"]), chave_texto(v["cidade"]))
            alvo = por_chave.get(chave)
            if alvo is None:
                v = dict(v, outros_links=[])
                por_id[v["id"]] = v
                por_chave[chave] = v
                continue
            # mesma vaga (mesmo titulo, empresa e cidade): mostra uma so, com o link extra
            if v["link"] != alvo["link"] and all(o["link"] != v["link"] for o in alvo["outros_links"]):
                rotulo = v["fonte"] if v["fonte"] != alvo["fonte"] else v["fonte"] + " (outra vaga igual)"
                alvo["outros_links"].append({"fonte": rotulo, "link": v["link"]})
            if v.get("publicada", "") > alvo.get("publicada", ""):
                alvo["publicada"] = v["publicada"]
            por_id[v["id"]] = alvo
        for p in v["palavras"]:
            if p not in alvo["palavras"]:
                alvo["palavras"].append(p)
    unicas = {id(v): v for v in por_id.values()}
    return list(unicas.values())


def main():
    agora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    anterior = {}
    if os.path.exists(ARQUIVO):
        try:
            with open(ARQUIVO, encoding="utf-8") as f:
                anterior = json.load(f)
        except Exception:
            anterior = {}
    vistas_antes = {v["id"]: v for v in anterior.get("vagas", [])}

    todas, situacao = [], []
    for nome, funcao in FONTES:
        try:
            lista = funcao()
            todas += lista
            situacao.append({"nome": nome, "ok": True, "qtd": len(lista), "erro": ""})
            print("%s: %d vagas" % (nome, len(lista)))
        except Exception as e:  # uma fonte com problema nao derruba as outras
            print("%s: ERRO %s" % (nome, e), file=sys.stderr)
            situacao.append({"nome": nome, "ok": False, "qtd": 0, "erro": str(e)[:200]})
            # mantem as vagas que essa fonte tinha da ultima vez
            todas += [dict(v, outros_links=[]) for v in vistas_antes.values() if v.get("fonte") == nome]

    vagas = juntar(todas)
    for v in vagas:
        antes = vistas_antes.get(v["id"])
        v["primeira_vez"] = antes.get("primeira_vez", agora) if antes else agora
    vagas.sort(key=lambda v: (v.get("publicada") or "", v["primeira_vez"]), reverse=True)

    if not any(s["ok"] for s in situacao) and vistas_antes:
        print("Nenhuma fonte respondeu; a lista anterior foi mantida.", file=sys.stderr)
        sys.exit(1)

    os.makedirs(os.path.dirname(ARQUIVO), exist_ok=True)
    with open(ARQUIVO, "w", encoding="utf-8") as f:
        json.dump({"atualizado_em": agora, "fontes": situacao, "atalhos": atalhos(), "vagas": vagas},
                  f, ensure_ascii=False, indent=1)
    print("Total sem repetidas: %d vagas -> %s" % (len(vagas), ARQUIVO))


if __name__ == "__main__":
    main()
