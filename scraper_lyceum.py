import sqlite3
import os
import re
import time
from datetime import datetime, timedelta
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.keys import Keys
from selenium.common.exceptions import TimeoutException
from webdriver_manager.chrome import ChromeDriverManager
from dotenv import load_dotenv
import traceback

load_dotenv()
DATABASE = os.getenv('DATABASE', 'unievangelica.db')

CONFIG = {
    'LOGIN_TIMEOUT': 30,
    'PAGE_LOAD_WAIT': 15,  # Aumentado de 10 para 15 segundos
    'SCROLL_ITERATIONS': 60,  # Aumentado de 40 para 60 iterações
    'SCROLL_DELAY': 1.0,  # Aumentado de 0.8 para 1.0 segundo
    'RETRY_ATTEMPTS': 3,
}

DIAS_NOMES = {
    0: 'Domingo', 1: 'Segunda-feira', 2: 'Terça-feira',
    3: 'Quarta-feira', 4: 'Quinta-feira', 5: 'Sexta-feira', 6: 'Sábado',
}


def log(nivel, msg):
    ts = datetime.now().strftime('%H:%M:%S')
    icons = {'info': '📌', 'ok': '✅', 'erro': '❌', 'aviso': '⚠️', 'debug': '🔍'}
    print(f"[{ts}] {icons.get(nivel, '•')} {msg}")


def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def usuario_tem_cache_lyceum(user_id):
    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('SELECT COUNT(*) FROM notas_aluno WHERE usuario_id = ?', (user_id,))
            notas = c.fetchone()[0]
            c.execute('SELECT COUNT(*) FROM faltas_aluno WHERE usuario_id = ?', (user_id,))
            faltas = c.fetchone()[0]
            return notas > 0 or faltas > 0
    except:
        return False


def obter_ultima_sincronizacao_lyceum(user_id):
    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('SELECT ultima_atualizacao_lyceum FROM usuarios WHERE id = ?', (user_id,))
            row = c.fetchone()
            if row and row['ultima_atualizacao_lyceum']:
                return datetime.fromisoformat(row['ultima_atualizacao_lyceum'])
    except:
        pass
    return None


def limpar_texto(t):
    return re.sub(r'\s+', ' ', t).strip() if t else ""


def normalizar_disciplina(nome):
    if not nome:
        return ""
    nome = limpar_texto(nome).upper()
    nome = re.sub(r'[.,;:]+$', '', nome)
    return nome


# Blacklist global de palavras que NÃO são disciplinas
PALAVRAS_BLACKLIST_GLOBAL = [
    'FREQUÊNCIA', 'FREQUENCIA', 'PRESENÇA', 'PRESENCA',
    'VOLTAR', 'HOME', 'MENU', 'SAIR', 'PERFIL', 'AJUDA',
    'CALENDÁRIO', 'CALENDARIO', 'BOLETIM', 'NOTAS',
    'DISCIPLINAS', 'HORÁRIO', 'HORARIO', 'FALTAS',
    'CHROME', 'EDGE', 'FIREFOX', 'SAFARI', 'NAVEGADOR',
    'BIBLIOTECA', 'MICROSOFT', 'GOOGLE', 'SECRETARIA',
    'STATUS', 'ATIVO', 'INATIVO', 'PERÍODO', 'PERIODO',
    'SERIE', 'SÉRIE', 'TURMA', 'CARTÃO', 'CARTAO',
    'CRÉDITO', 'CREDITO', 'DÉBITO', 'DEBITO',
    'FINANCEIRO', 'COBRANÇA', 'COBRANCA', 'EXTRATO',
    'DECLARAÇÃO', 'DECLARACAO', 'IRPF', 'ESQUECEU',
    'SENHA', 'DADOS CADASTRAIS', 'INSTALE', 'MINHA',
    'AVALIAÇÃO', 'AVALIACAO', 'INSTITUCIONAL',
    'BLOCO', 'SALA', 'PISO', 'NENHUM RESULTADO',
    'SEMESTRE', 'AVISOS', 'OCORRÊNCIAS', 'OCORRENCIAS',
    'REPROVADO', 'APROVADO', 'CURSANDO'
]


def eh_nome_disciplina_valido(texto):
    """
    Valida se um texto é realmente um nome de disciplina.
    UNIVERSAL - funciona para TODOS os cursos sem listas específicas.
    """
    if not texto:
        return False

    t = texto.upper().strip()

    # Muito curto
    if len(t) < 10:
        return False

    # Bloqueio para nomes de professores conhecidos
    # Evita que professores sejam detectados como disciplinas
    professores_conhecidos = [
        'GIOVANA GALVÃO TAVARES', 'GIOVANA GALVAO TAVARES',
        'LÉA RESENDE MOURA', 'LEA RESENDE MOURA',
        'MARLUCE MARTINS MACHADO DA SILVEIRA',
        'MARLUCE MARTINS MACHADO', 'MARLUCE MACHADO'
    ]
    for prof in professores_conhecidos:
        if prof in t:
            return False

    # Está na blacklist global (palavras do menu/navegação)
    if any(palavra in t for palavra in PALAVRAS_BLACKLIST_GLOBAL):
        return False

    # Bloqueio específico para "NÃO INFORMADO", "NAO INFORMADO", etc.
    if 'INFORMADO' in t or 'INFORMADA' in t:
        return False

    # === BLOQUEIOS DE PADRÕES ESTRUTURAIS (não de conteúdo) ===

    # 1. Códigos de curso (ex: "0076 - AGRONOMIA")
    if re.match(r'^\d{4}\s*-\s*\w+', t):
        return False

    # 2. Horários (ex: "19:00 - 19:50")
    if re.match(r'^\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}$', t):
        return False

    # 3. Local/Sala (ex: "BLOCO I - 2º PISO - SALA 202")
    if re.search(r'BLOCO\s+[IVX]+.*PISO|SALA\s+\d+', t):
        return False

    # 4. RA: seguido de números
    if 'RA:' in t or re.match(r'^RA\s*\d+', t):
        return False

    # 5. Período/Série
    if re.search(r'(PERÍODO|PERIODO|SÉRIE|SERIE)\s*:?\s*\d+', t):
        return False

    # 6. Padrão "Xo. Semestre"
    if re.search(r'^\d+[oºª°]?\.?\s*(SEMESTRE|SEM)$', t):
        return False

    # 7. Textos com pontuação final (mensagens)
    if t.endswith('.') or t.endswith('!') or t.endswith('?'):
        return False

    # 8. Textos muito curtos tipo status
    if t.startswith('EM ') and len(t.split()) == 2:
        return False

    palavras = t.split()

    # === DETECÇÃO DE NOMES DE PESSOAS (universal) ===
    # Nomes têm 2-6 palavras, SEM palavras técnicas muito longas
    if 2 <= len(palavras) <= 6:
        preposicoes_nome = ['DE', 'DA', 'DO', 'DOS', 'DAS']
        palavras_sem_prep = [p for p in palavras if p not in preposicoes_nome]

        # Conta palavras longas (>10 chars = termos técnicos)
        palavras_longas = [p for p in palavras_sem_prep if len(p) > 10]

        # Se tem palavras técnicas longas, provavelmente é disciplina
        if len(palavras_longas) > 0:
            return True  # É disciplina

        # Verifica se tem múltiplas preposições (comum em nomes completos)
        num_preposicoes = sum(1 for p in palavras if p in preposicoes_nome)

        # ANTES de rejeitar por múltiplas preposições, verifica se tem termos acadêmicos
        # Termos acadêmicos chave que indicam disciplina
        termos_check = [
            'FUNDAMENTOS', 'INTRODUÇÃO', 'INTRODUCAO', 'ALGORITMOS', 'PROGRAMAÇÃO',
            'ENGENHARIA', 'MATEMÁTICOS', 'COMPUTAÇÃO', 'METODOLOGIA',
            'METABOLISMO', 'CONCEPÇÃO', 'CONCEPCAO', 'FORMAÇÃO', 'FORMACAO',
            'ESTUDO', 'MEDICINA', 'HABILIDADES', 'MÉDICAS', 'MEDICAS',
            'FAMÍLIA', 'FAMILIA', 'COMUNIDADE', 'CÁLCULO', 'CALCULO'
        ]
        tem_termo_academico_basico = any(termo in t for termo in termos_check)

        # Se tem 2+ preposições E não tem números E NÃO tem termos acadêmicos = nome de pessoa
        # Ex: "João Pedro DE Souza" (1 prep), "BIANCA DE OLIVEIRA HORVATH" (1 prep)
        # Mas "INTRODUÇÃO DO ESTUDO DA MEDICINA" tem termos acadêmicos = disciplina
        if num_preposicoes >= 2 and not any(char.isdigit() for char in t) and not tem_termo_academico_basico:
            return False  # É nome de pessoa com múltiplas preposições

        # NOVA REGRA: Se tem 1 preposição, 3 palavras principais e todas curtas = nome de pessoa
        # Ex: "Leonardo Rodrigues de Souza" = 3 palavras + "de" = PESSOA
        # Mas "INTRODUÇÃO À ENGENHARIA DE SOLUÇÕES" tem palavras longas = DISCIPLINA
        if num_preposicoes == 1 and len(palavras_sem_prep) == 3:
            tamanho_max = max(len(p) for p in palavras_sem_prep)
            tamanho_med = sum(len(p) for p in palavras_sem_prep) / len(palavras_sem_prep)
            # Se nenhuma palavra é muito longa E média é razoável = nome de pessoa
            if tamanho_max <= 10 and tamanho_med <= 8.5:
                return False  # É nome de pessoa

        # REGRA EXTRA: Nomes SEM preposição mas com 3 palavras curtas
        # Ex: "Holehon Santos Campos" = 3 palavras, max 7, 2+ palavras <=6 = PESSOA
        # Ex: "DESENHO TÉCNICO RURAL" = 3 palavras, max 7, só 1 palavra <=6 = DISCIPLINA
        if num_preposicoes == 0 and 2 <= len(palavras) <= 4:
            tamanho_max = max(len(p) for p in palavras)
            tamanho_med = sum(len(p) for p in palavras) / len(palavras)
            palavras_curtas = sum(1 for p in palavras if len(p) <= 6)

            # Nome de pessoa: max <=9, média <=7.5 E pelo menos 2 palavras <=6 chars
            # (nomes próprios raramente têm 7+ chars)
            if tamanho_max <= 9 and tamanho_med <= 7.5 and palavras_curtas >= 2:
                return False  # É nome de pessoa

        # Se tem preposição E não tem números, verifica tamanho das palavras
        if num_preposicoes >= 1 and not any(char.isdigit() for char in t):
            # Artigos são comuns em disciplinas, raros em nomes de pessoas
            artigos = ['UMA', 'UM', 'O', 'A', 'OS', 'AS', 'UNS', 'UMAS']
            tem_artigo = any(p in artigos for p in palavras)

            # Se tem artigo, provavelmente é disciplina, não pessoa
            # Ex: "LIMITE E DERIVADA DE UMA VARIÁVEL" tem "UMA"
            if tem_artigo:
                return True  # É disciplina

            if palavras_sem_prep:
                tamanho_max_palavra = max(len(p) for p in palavras_sem_prep)

                # Se tem 3+ palavras (além de preposições) E maior palavra <=9 chars
                # MAS verifica termos acadêmicos primeiro
                # "BIANCA OLIVEIRA HORVATH PEREIRA" = 4 palavras, max 8 chars = PESSOA
                # "LEONARDO RODRIGUES DE SOUZA" = 3 palavras, max 9 chars = PESSOA
                # "CONCEPÇÃO E FORMAÇÃO DO SER HUMANO" = tem termos acadêmicos = DISCIPLINA
                # "INTRODUÇÃO À ENGENHARIA DE SOLUÇÕES" = 4 palavras, max 10 chars = DISCIPLINA
                if len(palavras_sem_prep) >= 3 and tamanho_max_palavra <= 9 and not tem_termo_academico_basico:
                    return False  # É nome de pessoa

                # Se maior palavra é muito curta (<7), também é pessoa (mas verifica termos acadêmicos)
                # "João Pedro Gouveia" = max 7 chars
                if tamanho_max_palavra < 7 and not tem_termo_academico_basico:
                    return False  # É nome de pessoa

        # === DETECÇÃO DE NOMES SEM PREPOSIÇÕES ===
        # Ex: "Holehon Santos Campos", "FABIO PEREIRA BOTELHO"
        # Essas pessoas NÃO têm preposições, mas ainda são nomes
        if num_preposicoes == 0 and not any(char.isdigit() for char in t):
            # Verifica se todas as palavras têm tamanho típico de nome (3-10 chars)
            tamanhos = [len(p) for p in palavras]

            # Se TODAS as palavras têm 3-10 chars (tamanho típico de nomes)
            # E NÃO tem termos técnicos acadêmicos
            # E NÃO tem pontuação acadêmica (vírgulas, parênteses)
            if all(3 <= tam <= 10 for tam in tamanhos):
                # Termos acadêmicos e técnicos que indicam disciplina
                termos_academicos = [
                    # Termos metodológicos e teóricos
                    'FUNDAMENTOS', 'INTRODUÇÃO', 'ALGORITMOS', 'PROGRAMAÇÃO',
                    'ENGENHARIA', 'MATEMÁTICOS', 'COMPUTAÇÃO', 'METODOLOGIA',
                    'CIDADANIA', 'INTERPRETAÇÃO', 'TEORIA', 'PRÁTICA',
                    'DESENVOLVIMENTO', 'ANÁLISE', 'CÁLCULO', 'ESTATÍSTICA',
                    'SISTEMAS', 'APLICADA', 'APLICADO', 'TECNOLOGIA',
                    'LABORATÓRIO', 'ÉTICA', 'ESPIRITUALIDADE',
                    # Termos técnicos específicos
                    'DESENHO', 'TÉCNICO', 'RURAL', 'URBANO', 'PROJETO',
                    'PRODUÇÃO', 'FISIOLOGIA', 'ANATOMIA', 'MORFOLOGIA',
                    'TAXONOMIA', 'VEGETAL', 'ANIMAL', 'QUÍMICA', 'FÍSICA',
                    'BIOLOGIA', 'HISTÓRIA', 'GEOGRAFIA', 'SOCIOLOGIA',
                    'FILOSOFIA', 'PSICOLOGIA', 'ECONOMIA', 'CONTABILIDADE',
                    'ADMINISTRAÇÃO', 'DIREITO', 'MEDICINA', 'ENFERMAGEM',
                    'AGRONOMIA', 'VETERINÁRIA', 'ZOOTECNIA', 'FLORESTAL',
                    # Palavras que aparecem em disciplinas
                    'LEITURA', 'ESCRITA', 'LIMITE', 'DERIVADA', 'VARIÁVEL',
                    'TRABALHO', 'CIENTÍFICO', 'PESQUISA', 'EXTENSÃO',
                    # Termos matemáticos e de engenharia
                    'INTEGRAL', 'INTEGRAIS', 'MÚLTIPLA', 'MÚLTIPLAS',
                    'EQUAÇÃO', 'EQUAÇÕES', 'DIFERENCIAL', 'DIFERENCIAIS',
                    'MATRICIAL', 'MATRICIAIS', 'VETORIAL', 'VETORIAIS',
                    'ÁLGEBRA', 'GEOMETRIA', 'TRIGONOMETRIA', 'PROBABILIDADE',
                    # Termos médicos e biológicos
                    'METABOLISMO', 'CONCEPÇÃO', 'FORMAÇÃO', 'ESTUDO', 'HUMANO',
                    'COMUNIDADE', 'FAMÍLIA', 'SAÚDE', 'CLÍNICA', 'PATOLOGIA',
                    'FARMACOLOGIA', 'IMUNOLOGIA', 'MICROBIOLOGIA', 'GENÉTICA',
                    'BIOQUÍMICA', 'EPIDEMIOLOGIA', 'TERAPÊUTICA', 'DIAGNÓSTICO',
                    'CIRURGIA', 'PEDIATRIA', 'GINECOLOGIA', 'OBSTETRÍCIA'
                ]

                tem_termo_academico = any(termo in t for termo in termos_academicos)

                # Sobrenomes brasileiros comuns (indicam nome de pessoa)
                sobrenomes_comuns = [
                    'SILVA', 'SANTOS', 'SOUZA', 'OLIVEIRA', 'COSTA',
                    'RODRIGUES', 'ALMEIDA', 'NASCIMENTO', 'LIMA', 'ARAUJO',
                    'FERNANDES', 'CARVALHO', 'GOMES', 'MARTINS', 'ROCHA',
                    'RIBEIRO', 'ALVES', 'PEREIRA', 'FERREIRA', 'CAMPOS',
                    'CARDOSO', 'MONTEIRO', 'MENDES', 'BARBOSA', 'DIAS',
                    'CASTRO', 'CAVALCANTE', 'ANDRADE', 'MOREIRA', 'TEIXEIRA'
                ]

                # Se tem sobrenome brasileiro típico = pessoa
                tem_sobrenome = any(sobrenome in palavras for sobrenome in sobrenomes_comuns)

                # Se NÃO tem termo acadêmico/técnico E NÃO tem vírgula E tem 2-5 palavras
                # MAS tem sobrenome comum = pessoa
                if not tem_termo_academico and ',' not in t and 2 <= len(palavras) <= 5 and tem_sobrenome:
                    return False  # É nome de pessoa SEM preposições

    # === VALIDAÇÃO FINAL PERMISSIVA ===
    # Se passou por todos os filtros e tem 2+ palavras, é disciplina
    if len(palavras) >= 2 and len(palavras) <= 15:
        return True

    # EXCEÇÃO: Permite palavras únicas se forem termos técnicos/acadêmicos válidos
    # Ex: "METABOLISMO", "IMUNOLOGIA", "FARMACOLOGIA"
    if len(palavras) == 1 and len(t) >= 10:
        # Lista de termos acadêmicos de palavra única
        termos_unicos_validos = [
            'METABOLISMO', 'ANATOMIA', 'FISIOLOGIA', 'MORFOLOGIA',
            'IMUNOLOGIA', 'FARMACOLOGIA', 'MICROBIOLOGIA', 'GENÉTICA',
            'BIOQUÍMICA', 'EPIDEMIOLOGIA', 'PATOLOGIA', 'CITOLOGIA',
            'HISTOLOGIA', 'EMBRIOLOGIA', 'PARASITOLOGIA', 'VIROLOGIA',
            'TOXICOLOGIA', 'BACTERIOLOGIA', 'RADIOLOGIA', 'CARDIOLOGIA',
            'NEUROLOGIA', 'DERMATOLOGIA', 'OFTALMOLOGIA', 'OTORRINOLARINGOLOGIA',
            'PSIQUIATRIA', 'ONCOLOGIA', 'HEMATOLOGIA', 'ENDOCRINOLOGIA',
            'NEFROLOGIA', 'PNEUMOLOGIA', 'GASTROENTEROLOGIA', 'REUMATOLOGIA',
            'UROLOGIA', 'TRAUMATOLOGIA', 'INFECTOLOGIA'
        ]
        if t in termos_unicos_validos:
            return True

    return False


# Alias para compatibilidade
eh_disciplina = eh_nome_disciplina_valido


def scroll_super_agressivo(driver):
    """Scroll MUITO agressivo para garantir carregamento de TODAS as disciplinas"""
    log('debug', "Iniciando scroll super agressivo...")
    
    # Primeiro: scroll rápido até o fim
    for i in range(20):
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(0.3)
    
    # Segundo: volta ao topo
    driver.execute_script("window.scrollTo(0, 0);")
    time.sleep(1)
    
    # Terceiro: scroll lento e completo
    for i in range(CONFIG['SCROLL_ITERATIONS']):
        driver.execute_script(f"window.scrollTo(0, {i * 300});")
        time.sleep(0.2)
    
    # Quarto: scroll final até o fim
    for i in range(10):
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(0.5)
    
    log('debug', "Scroll concluído")


# ============================================
# LOGIN
# ============================================
def login_lyceum(driver, matricula, cpf):
    log('info', "Iniciando login no Lyceum...")
    log('info', f"Matrícula: {matricula}")

    cpf_digitos = ''.join(filter(str.isdigit, cpf))
    senhas_para_tentar = [
        cpf_digitos[:9],   # Tenta primeiro com 9 dígitos
        cpf_digitos[:11]   # Depois tenta com CPF completo (11 dígitos)
    ]

    for idx_senha, senha in enumerate(senhas_para_tentar):
        tipo_senha = "9 primeiros dígitos" if idx_senha == 0 else "CPF completo"
        log('info', f"Tentando login com senha: {tipo_senha}")

        for tentativa in range(CONFIG['RETRY_ATTEMPTS']):
            try:
                driver.get("https://portal.unievangelica.edu.br/aluno/#/login")
                time.sleep(CONFIG['PAGE_LOAD_WAIT'])

                wait = WebDriverWait(driver, CONFIG['LOGIN_TIMEOUT'])

                user_field = wait.until(EC.presence_of_element_located(
                    (By.CSS_SELECTOR, "input[type='text']")
                ))
                pass_field = driver.find_element(By.CSS_SELECTOR, "input[type='password']")

                user_field.clear()
                user_field.send_keys(matricula)
                time.sleep(0.5)

                pass_field.clear()
                pass_field.send_keys(senha)
                time.sleep(0.5)

                try:
                    btn = driver.find_element(By.CSS_SELECTOR, "button[type='submit']")
                    btn.click()
                except:
                    pass_field.send_keys(Keys.RETURN)

                time.sleep(CONFIG['PAGE_LOAD_WAIT'])

                # Verifica se o login foi bem-sucedido
                if "login" not in driver.current_url.lower() or "home" in driver.current_url.lower():
                    log('ok', f"Login realizado com sucesso usando {tipo_senha}!")
                    return True

            except Exception as e:
                log('aviso', f"Tentativa {tentativa + 1} com {tipo_senha} falhou: {e}")
                time.sleep(3)

        # Se chegou aqui, todas as tentativas com essa senha falharam
        log('aviso', f"Falha ao logar com {tipo_senha}, tentando próxima opção...")

    log('erro', "Falha no login com todas as opções de senha")
    return False


# ============================================
# EXTRAÇÃO DE FREQUÊNCIA V4 - CORREÇÃO DEFINITIVA
# ============================================
def extrair_frequencia_v4(driver):
    """
    PARSING CORRETO baseado na estrutura EXATA do Lyceum:

    [HEADER AZUL] ALGORITMOS E PROGRAMAÇÃO
    Faltas                                    0
    Frequência (%)                          100

    [HEADER AZUL] CIDADANIA, ÉTICA E ESPIRITUALIDADE
    Faltas                                    4
    Frequência (%)                           90

    REGRA: O número de FALTAS vem LOGO APÓS a palavra "Faltas"
           O número de FREQUÊNCIA vem LOGO APÓS "Frequência (%)"

    NÃO CONFUNDIR: 100 de frequência NÃO É 100 faltas!
    """
    log('info', "=== EXTRAINDO FREQUÊNCIA V4 ===")
    dados = []  # MUDANÇA: Lista ao invés de dicionário para manter duplicatas

    try:
        driver.get("https://portal.unievangelica.edu.br/aluno/#/home/frequencia")
        time.sleep(CONFIG['PAGE_LOAD_WAIT'])

        # Scroll ULTRA agressivo para garantir que TODAS as frequências sejam carregadas
        scroll_super_agressivo(driver)
        time.sleep(3)
        # Scroll adicional MASSIVO para garantir carregamento completo
        for i in range(50):
            driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(0.4)
            # A cada 10 scrolls, volta ao topo para recarregar
            if i % 10 == 0:
                driver.execute_script("window.scrollTo(0, 0);")
                time.sleep(0.5)

        body = driver.find_element(By.TAG_NAME, "body").text
        linhas = [l.strip() for l in body.split('\n') if l.strip()]

        # PARSING PRINCIPAL
        i = 0
        while i < len(linhas):
            linha = linhas[i].strip()

            # Detecta disciplina
            if eh_nome_disciplina_valido(linha):
                disciplina = limpar_texto(linha)

                # MUDANÇA: NÃO usa mais disc_key - cada ocorrência é independente

                log('info', f"📚 Disciplina encontrada: {disciplina}")

                # Procura Faltas e Frequência nas próximas linhas
                faltas_valor = None
                freq_valor = None

                j = i + 1
                while j < min(i + 12, len(linhas)):
                    prox_linha = linhas[j].strip()
                    prox_upper = prox_linha.upper()
                    
                    # Se encontrou outra disciplina, para
                    if eh_disciplina(prox_linha) or prox_upper == 'TOTAL':
                        break
                    
                    # Linha "Faltas" sozinha - próxima linha é o número
                    if prox_upper == 'FALTAS':
                        # primeira tentativa: próxima linha
                        encontrado = False
                        if j + 1 < len(linhas):
                            num_linha = linhas[j + 1].strip()
                            if re.match(r'^\d+$', num_linha):
                                val_int = int(num_linha)
                                # TOTAL pode ter valores maiores (soma de todas as disciplinas)
                                is_total = disciplina.upper() == 'TOTAL'
                                max_faltas = 200 if is_total else 20
                                faltas_valor = val_int if val_int <= max_faltas else 0
                                log('debug', f"   Faltas extraído: {faltas_valor}")
                                encontrado = True
                        # fallback: procurar até antes de 'Frequência'
                        if not encontrado:
                            k = j + 1
                            while k < len(linhas):
                                ln = linhas[k].strip()
                                up = ln.upper()
                                if 'FREQUÊNCIA' in up or 'FREQUENCIA' in up or eh_disciplina(ln) or up == 'TOTAL':
                                    break
                                if re.match(r'^\d+$', ln):
                                    val_int = int(ln)
                                    # TOTAL pode ter valores maiores (soma de todas as disciplinas)
                                    is_total = disciplina.upper() == 'TOTAL'
                                    max_faltas = 200 if is_total else 20
                                    faltas_valor = val_int if val_int <= max_faltas else 0
                                    log('debug', f"   Faltas extraído (fallback): {faltas_valor}")
                                    break
                                k += 1
                    
                    # Linha "Frequência (%)" sozinha - próxima linha é o número
                    if 'FREQUÊNCIA' in prox_upper or 'FREQUENCIA' in prox_upper:
                        if j + 1 < len(linhas):
                            num_linha = linhas[j + 1].strip()
                            match = re.match(r'^(\d+(?:[.,]\d+)?)$', num_linha)
                            if match:
                                freq_valor = float(match.group(1).replace(',', '.'))
                                log('debug', f"   Frequência extraído: {freq_valor}%")
                    
                    j += 1
                
                # Valida os valores
                # IMPORTANTE: Faltas geralmente são 0-10, Frequência é 80-100
                if faltas_valor is not None and freq_valor is not None:
                    # Verifica se não inverteu
                    if faltas_valor > 50 and freq_valor <= 10:
                        # Provavelmente inverteu - corrige
                        log('aviso', f"   CORREÇÃO: valores invertidos detectados!")
                        faltas_valor, freq_valor = int(freq_valor), float(faltas_valor)

                    # MUDANÇA: Adiciona à lista (não sobrescreve!)
                    dados.append({
                        'disciplina': disciplina,
                        'total_faltas': faltas_valor,
                        'total_aulas': 60,
                        'percentual': freq_valor
                    })
                    log('ok', f"   ✓ {disciplina[:40]}... Faltas={faltas_valor}, Freq={freq_valor}%")

                elif faltas_valor is not None:
                    # Só achou faltas, assume frequência 100
                    # TOTAL pode ter valores maiores (soma de todas as disciplinas)
                    is_total = disciplina.upper() == 'TOTAL'
                    max_faltas = 200 if is_total else 50
                    freq_calc = 100.0 - (faltas_valor / 60.0 * 100.0) if faltas_valor <= max_faltas else 100.0
                    # MUDANÇA: Adiciona à lista (não sobrescreve!)
                    dados.append({
                        'disciplina': disciplina,
                        'total_faltas': faltas_valor if faltas_valor < max_faltas else 0,
                        'total_aulas': 60,
                        'percentual': round(freq_calc, 2)
                    })
                    log('ok', f"   ✓ {disciplina[:40]}... Faltas={faltas_valor}, Freq={freq_calc:.1f}% (calc)")
            
            i += 1
        
        # Resumo
        log('info', f"\n{'='*60}")
        log('info', f"RESUMO FREQUÊNCIA: {len(dados)} disciplinas")

        # DEBUG: Conta duplicatas
        from collections import Counter
        disc_nomes = [d['disciplina'] for d in dados]
        contador = Counter(disc_nomes)
        duplicatas = {nome: count for nome, count in contador.items() if count > 1}

        if duplicatas:
            print("\n⚠️ DISCIPLINAS DUPLICADAS ENCONTRADAS:")
            for nome, count in duplicatas.items():
                print(f"  • {nome} aparece {count}x")
        else:
            print("\n✅ Nenhuma duplicata encontrada (pode ser o problema!)")

        for d in dados:
            log('info', f"  • {d['disciplina'][:50]}")
            log('info', f"    Faltas: {d['total_faltas']} | Presença: {d['percentual']}%")
        log('info', f"{'='*60}\n")
        
    except Exception as e:
        log('erro', f"Erro: {e}")
        traceback.print_exc()
    
    return dados  # Já é lista


# ============================================
# EXTRAÇÃO DE NOTAS V4 - CORREÇÃO DEFINITIVA
# ============================================
def extrair_notas_v4(driver):
    """
    PARSING CORRETO baseado na estrutura EXATA do Lyceum:
    
    Fundamentos De Engenharia De Dados
    28/11/2025 - 2ª Verificação De Aprendizagem     72
                                                   Nota
    
    Fundamentos De Engenharia De Dados  
    28/11/2025 - 1ª Verificação De Aprendizagem     21
                                                   Nota
    
    REGRA: A disciplina aparece ANTES da data com verificação
           A nota (0-100) aparece na mesma linha ou logo após
           Converter: nota_0_10 = nota_0_100 / 10
    """
    log('info', "=== EXTRAINDO NOTAS V4 ===")
    dados = []  # MUDANÇA: Lista ao invés de dicionário para manter duplicatas
    
    try:
        driver.get("https://portal.unievangelica.edu.br/aluno/#/home/boletim/notas")
        time.sleep(CONFIG['PAGE_LOAD_WAIT'])

        # Scroll ULTRA agressivo para garantir que TODAS as notas sejam carregadas
        scroll_super_agressivo(driver)
        time.sleep(3)
        # Scroll adicional MASSIVO para garantir carregamento completo
        for i in range(50):
            driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(0.4)
            # A cada 10 scrolls, volta ao topo para recarregar
            if i % 10 == 0:
                driver.execute_script("window.scrollTo(0, 0);")
                time.sleep(0.5)
        
        body = driver.find_element(By.TAG_NAME, "body").text
        
        # DEBUG
        print("\n" + "="*80)
        print("PÁGINA DE NOTAS - TEXTO COMPLETO:")
        print("="*80)
        print(body)
        print("="*80 + "\n")
        
        linhas = [l.strip() for l in body.split('\n') if l.strip()]
        
        # MUDANÇA: Padrões UNIVERSAIS para capturar QUALQUER tipo de avaliação
        # Medicina: "11/12/2025 - Nota Prática Final", "11/12/2025 - Informática Médica Nota Final"
        # Outros: "28/11/2025 - 2ª Verificação De Aprendizagem"

        # Padrão 1: Data + Número + Verificação (padrão antigo)
        padrao_verificacao = re.compile(
            r'(\d{1,2}/\d{1,2}/\d{4})\s*-\s*(\d)[ªaº]?\s*Verificação',
            re.IGNORECASE
        )

        # Padrão 2: Data + Qualquer texto (Medicina e outros formatos)
        # Ex: "11/12/2025 - Nota Prática Final", "11/12/2025 - Informática Médica Nota Final"
        padrao_avaliacao_generica = re.compile(
            r'(\d{1,2}/\d{1,2}/\d{4})\s*-\s*(.+?)(?:\s+\d{1,3})?$',
            re.IGNORECASE
        )

        # PARSING: procura padrão de avaliação e associa com disciplina anterior
        i = 0
        while i < len(linhas):
            linha = linhas[i]

            # Primeiro tenta padrão de Verificação (VA1, VA2, VA3)
            match = padrao_verificacao.search(linha)
            if not match:
                # Se não encontrou, tenta padrão genérico (Medicina e outros)
                match = padrao_avaliacao_generica.search(linha)
            if match:
                data_str = match.group(1)
                nome_avaliacao = match.group(2).strip() if len(match.groups()) > 1 else ""

                # Detecta se é padrão VA (Verificação) ou formato genérico
                eh_padrao_va = nome_avaliacao.isdigit()  # Se group(2) é número, é VA

                # Se for padrão VA, converte para int
                num_va = int(nome_avaliacao) if eh_padrao_va else None

                # Procura disciplina nas linhas ANTERIORES
                disciplina = None
                for j in range(i - 1, max(0, i - 5), -1):
                    if eh_nome_disciplina_valido(linhas[j]):
                        disciplina = limpar_texto(linhas[j])
                        break

                if not disciplina:
                    i += 1
                    continue

                # MUDANÇA: Procura ou cria o registro da disciplina na LISTA
                disc_record = None
                for d in dados:
                    if normalizar_disciplina(d['disciplina']) == normalizar_disciplina(disciplina):
                        disc_record = d
                        break

                # Se não encontrou, cria novo registro
                if not disc_record:
                    disc_record = {
                        'disciplina': disciplina,
                        'va1': 0.0, 'va2': 0.0, 'va3': 0.0,
                        'media': 0.0, 'situacao': 'Cursando',
                        'avaliacoes': []  # NOVO: Lista de todas as avaliações
                    }
                    dados.append(disc_record)

                # Procura a nota nas próximas linhas
                nota_encontrada = None
                for k in range(i + 1, min(i + 5, len(linhas))):
                    linha_nota = linhas[k].strip()

                    # Nota é um número inteiro 0-100
                    if re.match(r'^(\d{1,3})$', linha_nota):
                        val = int(linha_nota)
                        if 0 <= val <= 100:
                            nota_encontrada = val
                            break

                # Também verifica se a nota está NA MESMA LINHA (após a avaliação)
                if nota_encontrada is None:
                    # Procura número no final da linha de avaliação
                    partes = linha.split()
                    for parte in reversed(partes):
                        if re.match(r'^\d{1,3}$', parte):
                            val = int(parte)
                            if 0 <= val <= 100:
                                nota_encontrada = val
                                break

                if nota_encontrada is not None:
                    # Converter apenas quando a nota estiver na escala 0-100
                    if nota_encontrada > 10:
                        nota_convertida = round(nota_encontrada / 10, 1)
                    else:
                        nota_convertida = float(nota_encontrada)

                    # NOVO: Sempre guarda na lista de avaliações com nome original
                    disc_record['avaliacoes'].append({
                        'nome': nome_avaliacao,
                        'data': data_str,
                        'nota': nota_convertida,
                        'nota_original': nota_encontrada
                    })

                    # Se for padrão VA, também salva nas colunas VA1/VA2/VA3 (compatibilidade)
                    if eh_padrao_va and num_va:
                        if num_va == 1:
                            disc_record['va1'] = nota_convertida
                            log('ok', f"   {disciplina[:35]}... VA1: {nota_encontrada} → {nota_convertida}")
                        elif num_va == 2:
                            disc_record['va2'] = nota_convertida
                            log('ok', f"   {disciplina[:35]}... VA2: {nota_encontrada} → {nota_convertida}")
                        elif num_va == 3:
                            disc_record['va3'] = nota_convertida
                            log('ok', f"   {disciplina[:35]}... VA3: {nota_encontrada} → {nota_convertida}")
                    else:
                        # Para formatos não-VA (Medicina), loga com nome da avaliação
                        log('ok', f"   {disciplina[:35]}... {nome_avaliacao[:30]}: {nota_encontrada} → {nota_convertida}")
            
            i += 1
        
        # Calcula médias
        for d in dados:
            soma = d['va1'] + d['va2'] + d['va3']
            d['media'] = round(soma / 3, 1)

            notas_lancadas = sum(1 for n in [d['va1'], d['va2'], d['va3']] if n > 0)
            d['situacao'] = 'Cursando' if notas_lancadas < 3 else ('Aprovado' if d['media'] >= 6.0 else 'Reprovado')

        # Resumo
        log('info', f"\n{'='*60}")
        log('info', f"RESUMO NOTAS: {len(dados)} disciplinas")

        # DEBUG: Conta duplicatas
        from collections import Counter
        disc_nomes = [d['disciplina'] for d in dados]
        contador = Counter(disc_nomes)
        duplicatas = {nome: count for nome, count in contador.items() if count > 1}

        if duplicatas:
            print("\n⚠️ DISCIPLINAS DUPLICADAS EM NOTAS:")
            for nome, count in duplicatas.items():
                print(f"  • {nome} aparece {count}x")
        else:
            print("\n✅ Nenhuma duplicata em notas (pode ser o problema!)")

        for d in dados:
            log('info', f"  • {d['disciplina'][:45]}")
            log('info', f"    VA1={d['va1']} | VA2={d['va2']} | VA3={d['va3']} | Média={d['media']}")
            if d.get('avaliacoes'):
                log('info', f"    Avaliações: {len(d['avaliacoes'])} registradas")
                for av in d['avaliacoes']:
                    log('info', f"      - {av['nome']}: {av['nota']} ({av['data']})")
        log('info', f"{'='*60}\n")
        
    except Exception as e:
        log('erro', f"Erro: {e}")
        traceback.print_exc()
    
    return dados  # Já é lista


# ============================================
# EXTRAÇÃO DE DISCIPLINAS
# ============================================
def extrair_disciplinas_v4(driver):
    print("\n" + "="*80)
    print("CHAMANDO extrair_disciplinas_v4() - INICIO")
    print("="*80)
    log('info', "=== EXTRAINDO DISCIPLINAS V4 - COM PROFESSORES ===")
    disciplinas = []

    try:
        driver.get("https://portal.unievangelica.edu.br/aluno/#/home/disciplinas")
        time.sleep(CONFIG['PAGE_LOAD_WAIT'])

        log('info', "🔄 Iniciando scroll MEGA AGRESSIVO para carregar TODAS disciplinas...")

        # Scroll ULTRA agressivo para garantir que TODAS as disciplinas sejam carregadas
        scroll_super_agressivo(driver)
        time.sleep(3)

        # Scroll adicional MASSIVO para garantir carregamento completo
        log('info', "🔄 Scroll adicional (100 iterações)...")
        for i in range(100):  # Aumentado de 50 para 100
            driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(0.3)
            # A cada 10 scrolls, volta ao topo para recarregar
            if i % 10 == 0:
                driver.execute_script("window.scrollTo(0, 0);")
                time.sleep(0.5)

        # Scroll final para o fim da página e aguarda
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(2)
        log('info', "✅ Scroll concluído!")

        # TENTATIVA 1: Extrair via tabela HTML (mat-table)
        try:
            # Salva HTML para debug
            import os
            debug_path = os.path.join(os.getcwd(), 'disciplinas_debug.html')
            page_html = driver.page_source
            with open(debug_path, 'w', encoding='utf-8') as f:
                f.write(page_html)
            log('info', f"[DEBUG] HTML salvo em: {debug_path}")

            rows = driver.find_elements(By.CSS_SELECTOR, "mat-row, tr.mat-row, tbody tr")
            log('info', f"🔍 Encontradas {len(rows)} linhas de tabela HTML")

            # DEBUG: Mostra TODAS as linhas da tabela - SEMPRE ATIVO PARA MEDICINA
            log('info', f"📋 [DEBUG] Listando TODAS as {len(rows)} linhas da tabela:")
            for idx, row in enumerate(rows):
                try:
                    cells = row.find_elements(By.CSS_SELECTOR, "mat-cell, td")
                    if len(cells) >= 1:
                        primeira_celula = cells[0].text.strip()
                        log('info', f"  📌 Linha {idx}: {len(cells)} células - '{primeira_celula[:70]}'")
                        # Mostra TODAS as células para cada linha
                        for cell_idx, cell in enumerate(cells):
                            cell_text = cell.text.strip()
                            log('info', f"      Célula {cell_idx}: '{cell_text[:100]}'")
                except Exception as e:
                    log('info', f"  ⚠️ Erro lendo linha {idx}: {e}")

            linhas_processadas = 0
            for idx, row in enumerate(rows):
                try:
                    cells = row.find_elements(By.CSS_SELECTOR, "mat-cell, td")
                    linhas_processadas += 1

                    # Debug: mostra todas as células
                    if idx < 10:  # Primeiras 10 linhas para debug (era 3)
                        log('debug', f"\n🔍 Linha {idx}: {len(cells)} células")
                        for i, cell in enumerate(cells):
                            log('debug', f"  📄 Célula {i}: '{cell.text.strip()}'")

                    # MUDANÇA: Aceita linhas com QUALQUER número de células >= 1
                    # Medicina pode ter estrutura diferente
                    if len(cells) >= 1:
                        disciplina_text = cells[0].text.strip()
                        situacao_text = cells[1].text.strip() if len(cells) > 1 else ''
                        periodo_text = cells[2].text.strip() if len(cells) > 2 else ''
                        docente_text = cells[3].text.strip() if len(cells) > 3 else ''
                        data_text = cells[4].text.strip() if len(cells) > 4 else ''

                        # Valida se é uma disciplina real
                        is_valid = eh_nome_disciplina_valido(disciplina_text)

                        log('info', f"  🔍 Testando linha {idx}: '{disciplina_text[:50]}'")
                        log('info', f"     is_valid: {is_valid}, len={len(disciplina_text)}")

                        # DEBUG: Log para disciplinas com "INTEGRAL" ou "EQUAÇÕES"
                        if 'INTEGRAL' in disciplina_text.upper() or 'EQUAÇÕES' in disciplina_text.upper() or 'EQUACOES' in disciplina_text.upper():
                            log('info', f"[DEBUG INTEGRAL TABELA] Célula disciplina: '{disciplina_text}'")
                            log('info', f"[DEBUG INTEGRAL TABELA]   - is_valid: {is_valid}")
                            log('info', f"[DEBUG INTEGRAL TABELA]   - not in blacklist: {disciplina_text.upper() not in ['DISCIPLINA', 'DISCIPLINAS']}")
                            log('info', f"[DEBUG INTEGRAL TABELA]   - len > 5: {len(disciplina_text) > 5}")
                            log('info', f"[DEBUG INTEGRAL TABELA]   - situacao: '{situacao_text}'")
                            log('info', f"[DEBUG INTEGRAL TABELA]   - periodo: '{periodo_text}'")
                            log('info', f"[DEBUG INTEGRAL TABELA]   - docente: '{docente_text}'")
                            log('info', f"[DEBUG INTEGRAL TABELA]   - data: '{data_text}'")

                        if (is_valid and
                            disciplina_text.upper() not in ['DISCIPLINA', 'DISCIPLINAS'] and
                            len(disciplina_text) > 5):

                            if 'INTEGRAL' in disciplina_text.upper() or 'EQUAÇÕES' in disciplina_text.upper() or 'EQUACOES' in disciplina_text.upper():
                                log('info', f"[DEBUG INTEGRAL TABELA] ✅ PASSOU TODAS VALIDAÇÕES, ADICIONANDO!")

                            disciplinas.append({
                                'disciplina': limpar_texto(disciplina_text),
                                'situacao': situacao_text if situacao_text else 'Matriculado',
                                'periodo': periodo_text,
                                'docente': docente_text if docente_text else '',
                                'data_inicial': data_text
                            })
                            log('ok', f"   ✅ {disciplina_text[:50]} | Prof: {docente_text or 'N/A'}")
                        else:
                            # DEBUG: Log quando não passa nas validações
                            if 'INTEGRAL' in disciplina_text.upper() or 'EQUAÇÕES' in disciplina_text.upper() or 'EQUACOES' in disciplina_text.upper():
                                log('info', f"[DEBUG INTEGRAL TABELA] ❌ NÃO PASSOU NAS VALIDAÇÕES!")
                                log('info', f"[DEBUG INTEGRAL TABELA]   - is_valid: {is_valid}")
                                log('info', f"[DEBUG INTEGRAL TABELA]   - not in blacklist: {disciplina_text.upper() not in ['DISCIPLINA', 'DISCIPLINAS']}")
                                log('info', f"[DEBUG INTEGRAL TABELA]   - len > 5: {len(disciplina_text) > 5}")
                except Exception as e:
                    log('info', f"⚠️ ERRO processando linha {idx}: {e}")
                    import traceback
                    traceback.print_exc()
                    continue

            log('info', f"📊 Resumo extração HTML:")
            log('info', f"   - Total linhas na tabela: {len(rows)}")
            log('info', f"   - Linhas processadas: {linhas_processadas}")
            log('info', f"   - Disciplinas extraídas: {len(disciplinas)}")

            if disciplinas:
                log('info', f"✅ Extração via tabela HTML: {len(disciplinas)} disciplinas")
            else:
                log('info', f"⚠️ NENHUMA disciplina extraída via tabela HTML!")
        except Exception as e:
            log('info', f"❌ Extração via tabela HTML FALHOU: {e}")
            import traceback
            traceback.print_exc()

        # TENTATIVA 2: Parsing de texto (se tabela falhou)
        if not disciplinas:
            log('info', "Tentando extração via parsing de texto...")
            body = driver.find_element(By.TAG_NAME, "body").text
            linhas = [l.strip() for l in body.split('\n') if l.strip()]

            # DEBUG
            print("\n" + "="*80)
            print("PÁGINA DISCIPLINAS - PRIMEIRAS 100 LINHAS:")
            for idx, linha in enumerate(linhas[:100]):
                print(f"{idx:3d}: {linha}")
            print("="*80 + "\n")

            # Blacklist
            blacklist = [
                'DISCIPLINA', 'SITUAÇÃO', 'SITUACAO', 'PERÍODO', 'PERIODO',
                'DOCENTE', 'DATA INICIAL', 'DOWNLOAD EMENTA', 'PLANO DIDÁTICO',
                'PLANO DIDATICO', 'VISUALIZAR', 'AÇÕES', 'ACOES'
            ]

            i = 0
            while i < len(linhas):
                linha = linhas[i].strip()
                linha_upper = linha.upper()

                # Pula blacklist
                if any(palavra in linha_upper for palavra in blacklist):
                    i += 1
                    continue

                # Verifica se é disciplina
                is_disc_valid = eh_nome_disciplina_valido(linha)

                # DEBUG: Log para disciplinas com "INTEGRAL" ou "EQUAÇÕES"
                if 'INTEGRAL' in linha_upper or 'EQUAÇÕES' in linha_upper or 'EQUACOES' in linha_upper:
                    log('info', f"[DEBUG INTEGRAL TEXTO] Testando linha {i}: '{linha}'")
                    log('info', f"[DEBUG INTEGRAL TEXTO]   - is_valid: {is_disc_valid}")
                    log('info', f"[DEBUG INTEGRAL TEXTO]   - passou blacklist: {not any(palavra in linha_upper for palavra in blacklist)}")

                if is_disc_valid:
                    disciplina_nome = limpar_texto(linha)

                    # DEBUG
                    if 'INTEGRAL' in linha_upper or 'EQUAÇÕES' in linha_upper or 'EQUACOES' in linha_upper:
                        log('info', f"[DEBUG INTEGRAL TEXTO] ✅ É DISCIPLINA VÁLIDA, buscando campos...")

                    situacao = ''
                    periodo = ''
                    docente = ''
                    data_inicial = ''

                    # Busca próximos campos (nas próximas 8 linhas)
                    for offset in range(1, 8):
                        if i + offset >= len(linhas):
                            break

                        prox = linhas[i + offset].strip()
                        prox_upper = prox.upper()

                        # Pula blacklist
                        if any(palavra in prox_upper for palavra in blacklist):
                            continue

                        # Situação
                        if not situacao and prox_upper in ['MATRICULADO', 'CURSANDO']:
                            situacao = prox

                        # Período
                        elif not periodo and 'SEMESTRE' in prox_upper:
                            periodo = prox

                        # Data
                        elif not data_inicial and re.match(r'\d{2}/\d{2}/\d{4}', prox):
                            data_inicial = prox

                        # Docente (nome com 2-6 palavras, sem números)
                        elif not docente:
                            palavras = prox.split()
                            if (len(palavras) >= 2 and len(palavras) <= 6 and
                                not re.search(r'\d', prox) and
                                not eh_nome_disciplina_valido(prox)):
                                docente = prox

                    # MUDANÇA: NÃO VERIFICA DUPLICATAS - mantém todas como aparecem no Lyceum
                    # Medicina e outros cursos podem ter disciplinas repetidas com dados diferentes

                    # DEBUG
                    if 'INTEGRAL' in disciplina_nome.upper() or 'EQUAÇÕES' in disciplina_nome.upper() or 'EQUACOES' in disciplina_nome.upper():
                        log('info', f"[DEBUG INTEGRAL TEXTO] ✅✅ ADICIONANDO À LISTA!")
                        log('info', f"[DEBUG INTEGRAL TEXTO]   - situacao: '{situacao}'")
                        log('info', f"[DEBUG INTEGRAL TEXTO]   - periodo: '{periodo}'")
                        log('info', f"[DEBUG INTEGRAL TEXTO]   - docente: '{docente}'")
                        log('info', f"[DEBUG INTEGRAL TEXTO]   - data: '{data_inicial}'")

                    disciplinas.append({
                        'disciplina': disciplina_nome,
                        'situacao': situacao if situacao else 'Matriculado',
                        'periodo': periodo,
                        'docente': docente,
                        'data_inicial': data_inicial
                    })
                    log('ok', f"   {disciplina_nome[:50]} | Prof: {docente or 'N/A'}")

                i += 1

        log('info', f"✅ Total: {len(disciplinas)} disciplinas")
        com_prof = [d for d in disciplinas if d['docente']]
        log('info', f"📚 Com professor: {len(com_prof)}/{len(disciplinas)}")

        print("\n" + "="*80)
        print(f"EXTRAINDO DISCIPLINAS - FIM - Total: {len(disciplinas)}")
        print("="*80 + "\n")

    except Exception as e:
        log('erro', f"Erro: {e}")
        traceback.print_exc()
        print(f"\n[ERRO] extrair_disciplinas_v4 falhou: {e}\n")

    return disciplinas


# ============================================
# EXTRAÇÃO DE HORÁRIOS
# ============================================








































































































def extrair_horarios_v4(driver):
    log('info', "=== EXTRAINDO HORÁRIOS V4 - EXTRAÇÃO PROFUNDA ===")
    horarios = []

    try:
        driver.get("https://portal.unievangelica.edu.br/aluno/#/home/aulas")
        time.sleep(CONFIG['PAGE_LOAD_WAIT'])

        # Tenta selecionar "Todos" os horários com múltiplas estratégias
        dropdown_selecionado = False

        # Estratégia 1: mat-select
        try:
            log('debug', "Tentando abrir dropdown (mat-select)...")
            dropdown = driver.find_element(By.CSS_SELECTOR, "mat-select")
            dropdown.click()
            time.sleep(2)

            # Tenta encontrar opção "Todos" de várias formas
            try:
                todos = driver.find_element(By.XPATH, "//mat-option[contains(., 'Todos')]")
                todos.click()
                dropdown_selecionado = True
                log('ok', "Dropdown 'Todos' selecionado via mat-option")
            except:
                try:
                    todos = driver.find_element(By.XPATH, "//*[contains(text(), 'Todos')]")
                    todos.click()
                    dropdown_selecionado = True
                    log('ok', "Dropdown 'Todos' selecionado via XPath genérico")
                except:
                    pass

            time.sleep(3)
        except Exception as e:
            log('debug', f"mat-select falhou: {e}")

        # Estratégia 2: select HTML tradicional
        if not dropdown_selecionado:
            try:
                log('debug', "Tentando select tradicional...")
                from selenium.webdriver.support.ui import Select
                select_elem = driver.find_element(By.TAG_NAME, "select")
                select = Select(select_elem)

                # Tenta selecionar por texto
                for option in select.options:
                    if 'todos' in option.text.lower():
                        select.select_by_visible_text(option.text)
                        dropdown_selecionado = True
                        log('ok', f"Select tradicional: '{option.text}' selecionado")
                        break

                time.sleep(3)
            except Exception as e:
                log('debug', f"Select tradicional falhou: {e}")

        # Estratégia 3: JavaScript direto
        if not dropdown_selecionado:
            try:
                log('debug', "Tentando via JavaScript...")
                driver.execute_script("""
                    const selects = document.querySelectorAll('mat-select, select');
                    for (let sel of selects) {
                        sel.click();
                    }
                """)
                time.sleep(2)
                driver.execute_script("""
                    const options = document.querySelectorAll('mat-option, option');
                    for (let opt of options) {
                        if (opt.textContent.toLowerCase().includes('todos')) {
                            opt.click();
                            break;
                        }
                    }
                """)
                time.sleep(3)
                log('ok', "JavaScript executado")
            except Exception as e:
                log('debug', f"JavaScript falhou: {e}")

        if not dropdown_selecionado:
            log('aviso', "Não foi possível confirmar seleção de 'Todos' - prosseguindo com dados disponíveis")

        # Scroll ULTRA agressivo para garantir que TODOS os horários sejam carregados
        scroll_super_agressivo(driver)
        time.sleep(3)
        # Scroll adicional MASSIVO para garantir carregamento completo
        for i in range(50):
            driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(0.4)
            # A cada 10 scrolls, volta ao topo para recarregar
            if i % 10 == 0:
                driver.execute_script("window.scrollTo(0, 0);")
                time.sleep(0.5)
        
        body = driver.find_element(By.TAG_NAME, "body").text
        
        # DEBUG - Mostrar todo o conteúdo capturado
        print("\n" + "="*80)
        print("PÁGINA DE HORÁRIOS - TEXTO COMPLETO:")
        print("="*80)
        print(body)
        print("="*80 + "\n")
        
        linhas = [l.strip() for l in body.split('\n') if l.strip()]

        # Padrão mais flexível para detectar dias da semana
        pad_dia = re.compile(r'^(SEGUNDA|TERCA|TERÇA|QUARTA|QUINTA|SEXTA|SABADO|SÁBADO)(?:[-– ]?FEIRA)?$', re.IGNORECASE)
        
        mapa_dia = {
            'SEGUNDA': 1,
            'TERCA': 2,
            'TERÇA': 2,
            'QUARTA': 3,
            'QUINTA': 4,
            'SEXTA': 5,
            'SABADO': 6,
            'SÁBADO': 6,
        }

        # Detecta todos os blocos de dias
        blocos_dia = []
        dias_vistos = set()  # Para ignorar duplicatas (dropdown vs dados reais)

        for idx, linha in enumerate(linhas):
            linha_limpa = linha.upper().strip()
            m = pad_dia.match(linha_limpa)
            if m:
                nome_raw = m.group(1).upper()
                nome_key = nome_raw.replace('Ç','C').replace('Á','A')
                dia_num = mapa_dia.get(nome_key, 0)

                # IGNORA primeira ocorrência (dropdown) - só pega segunda (dados reais)
                if dia_num in dias_vistos:
                    dia_nome_atual = DIAS_NOMES.get(int(dia_num), f"Dia {dia_num}")
                    blocos_dia.append((dia_num, dia_nome_atual, idx))
                    log('info', f"📅 Dia DADOS: {dia_nome_atual} (linha {idx})")
                else:
                    dias_vistos.add(dia_num)
                    log('info', f"📅 Dia DROP: {DIAS_NOMES.get(int(dia_num))} (linha {idx})")
        
        if not blocos_dia:
            log('aviso', "Nenhum dia da semana foi encontrado!")
            return horarios

        # Processa cada bloco de dia
        for i, (dia_num, dia_nome, idx_inicio) in enumerate(blocos_dia):
            # Define o fim do bloco (início do próximo dia ou fim das linhas)
            idx_fim = blocos_dia[i + 1][2] if i + 1 < len(blocos_dia) else len(linhas)
            
            log('info', f"\n📚 Processando {dia_nome} (linhas {idx_inicio} a {idx_fim})...")
            
            # Coleta todas as disciplinas e horários desse dia
            j = idx_inicio + 1
            current_disciplina = None
            current_local = ""
            
            while j < idx_fim:
                linha = linhas[j].strip()
                up = linha.upper()
                
                # Verifica se é uma nova seção de dia (para segurança)
                if pad_dia.match(up):
                    break
                
                # Verifica se é nome de disciplina
                eh_valida = eh_nome_disciplina_valido(linha)
                if eh_valida:
                    current_disciplina = limpar_texto(linha)
                    # NÃO limpa current_local aqui - o local pode vir antes dos horários
                    log('info', f"   📖 Disciplina: {current_disciplina}")
                    j += 1
                    continue
                else:
                    # DEBUG: Mostrar linhas que NÃO passaram na validação
                    if len(linha) > 20 and not re.match(r'^\d{1,2}:\d{2}', linha) and 'BLOCO' not in linha.upper():
                        log('info', f"   ❌ BLOQUEADO: '{linha[:40]}'...")

                # Verifica se é informação de local (sala/bloco)
                if 'BLOCO' in up or 'SALA' in up:
                    current_local = linha
                    log('debug', f"   📍 Local: {current_local}")
                    j += 1
                    continue
                
                # Verifica se é um horário (padrão HH:MM - HH:MM)
                match_horario = re.match(r'^(\d{1,2}:\d{2})\s*[-–]\s*(\d{1,2}:\d{2})$', linha)
                if match_horario and current_disciplina:
                    h_inicio, h_fim = match_horario.group(1), match_horario.group(2)

                    # Tenta capturar o local na próxima linha
                    local_temp = current_local
                    if j + 1 < idx_fim:
                        proxima_linha = linhas[j + 1].strip()
                        proxima_upper = proxima_linha.upper()
                        if 'BLOCO' in proxima_upper or 'SALA' in proxima_upper:
                            local_temp = proxima_linha
                            log('debug', f"   📍 Local (próxima linha): {local_temp}")

                    # Verifica se já existe (evita duplicatas)
                    existe = any(
                        h['dia_semana'] == dia_num and
                        h['horario_inicio'] == h_inicio and
                        h['horario_fim'] == h_fim and
                        h['disciplina'] == current_disciplina
                        for h in horarios
                    )

                    if not existe:
                        horarios.append({
                            'dia_semana': dia_num,
                            'dia_nome': dia_nome,
                            'disciplina': current_disciplina,
                            'horario_inicio': h_inicio,
                            'horario_fim': h_fim,
                            'local': local_temp,
                            'professor': ''
                        })
                        log('ok', f"   ✅ [{dia_nome}] {current_disciplina[:35]}... {h_inicio}-{h_fim} [{local_temp}]")

                    # NÃO limpa current_disciplina aqui - uma disciplina pode ter múltiplos horários!

                j += 1
        
        horarios.sort(key=lambda x: (x['dia_semana'], x['horario_inicio']))
        
        # Resumo por dia
        log('info', f"\n{'='*60}")
        log('info', f"RESUMO HORÁRIOS: {len(horarios)} aulas encontradas")
        for dia in range(1, 7):
            aulas_dia = [h for h in horarios if h['dia_semana'] == dia]
            if aulas_dia:
                dia_nome = DIAS_NOMES.get(dia, f"Dia {dia}")
                log('info', f"  📅 {dia_nome}: {len(aulas_dia)} aulas")
                for aula in aulas_dia:
                    log('info', f"      • {aula['horario_inicio']}-{aula['horario_fim']}: {aula['disciplina'][:40]}")
        log('info', f"{'='*60}\n")
        
    except Exception as e:
        log('erro', f"Erro na extração de horários: {e}")
        traceback.print_exc()
    
    return horarios


# ============================================
# CALENDÁRIO
# ============================================
def _parse_calendario_bs(html):
    """
    Extrai eventos do calendário do Lyceum.
    Procura por padrões de data e eventos relacionados.
    """
    log('info', "=== PARSE CALENDÁRIO BS ===")
    linhas = _parse_text_nodes(html)
    eventos = []

    # Print primeiras linhas para debug
    print("\n" + "="*80)
    print("CALENDÁRIO - PRIMEIRAS 100 LINHAS:")
    for idx, linha in enumerate(linhas[:100]):
        print(f"{idx:3d}: {linha}")
    print("="*80 + "\n")

    # Padrões de data comuns: DD/MM/YYYY, DD-MM-YYYY, DD.MM.YYYY
    pad_data = re.compile(r'(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})')

    # Padrões de mês/ano: Janeiro 2025, Jan/2025, 01/2025
    pad_mes_ano = re.compile(r'(Janeiro|Fevereiro|Março|Abril|Maio|Junho|Julho|Agosto|Setembro|Outubro|Novembro|Dezembro)\s+(\d{4})', re.IGNORECASE)
    pad_mes_ano_num = re.compile(r'(\d{1,2})/(\d{4})')

    meses_map = {
        'JANEIRO': 1, 'FEVEREIRO': 2, 'MARÇO': 3, 'MARCO': 3, 'ABRIL': 4,
        'MAIO': 5, 'JUNHO': 6, 'JULHO': 7, 'AGOSTO': 8, 'SETEMBRO': 9,
        'OUTUBRO': 10, 'NOVEMBRO': 11, 'DEZEMBRO': 12
    }

    # Palavras-chave para identificar tipo de evento
    keywords_feriado = ['FERIADO', 'RECESSO', 'FÉRIAS', 'FOLGA', 'PONTO FACULTATIVO']
    keywords_aula = ['AULA', 'PROVA', 'AVALIAÇÃO', 'TRABALHO', 'SEMINÁRIO', 'APRESENTAÇÃO']
    keywords_evento = ['EVENTO', 'ENCONTRO', 'PALESTRA', 'WORKSHOP', 'REUNIÃO']

    i = 0
    current_mes = None
    current_ano = None

    while i < len(linhas):
        linha = linhas[i]
        linha_upper = linha.upper()

        # Detecta cabeçalho de mês/ano
        match_mes_ano = pad_mes_ano.search(linha)
        if match_mes_ano:
            mes_nome = match_mes_ano.group(1).upper()
            current_ano = int(match_mes_ano.group(2))
            current_mes = meses_map.get(mes_nome)
            log('debug', f"📅 Detectado mês/ano: {mes_nome}/{current_ano}")
            i += 1
            continue

        # Detecta data DD/MM/YYYY
        match_data = pad_data.search(linha)
        if match_data:
            dia = int(match_data.group(1))
            mes = int(match_data.group(2))
            ano = int(match_data.group(3))

            try:
                data_obj = datetime(ano, mes, dia)
                data_iso = data_obj.strftime('%Y-%m-%d')

                # Procura título/descrição nas próximas linhas
                titulo = None
                descricao = None
                tipo = 'evento'
                cor = '#3498db'

                # Verifica as próximas 5 linhas para encontrar o título do evento
                for j in range(i+1, min(i+6, len(linhas))):
                    linha_next = linhas[j].strip()
                    linha_next_upper = linha_next.upper()

                    # Ignora linhas muito curtas ou vazias
                    if len(linha_next) < 3:
                        continue

                    # Ignora linhas que são datas
                    if pad_data.search(linha_next):
                        break

                    # Ignora linhas que são cabeçalhos de mês
                    if pad_mes_ano.search(linha_next):
                        break

                    # Esta é provavelmente o título do evento
                    if titulo is None:
                        titulo = linha_next

                        # Determina tipo de evento baseado em palavras-chave
                        if any(kw in linha_next_upper for kw in keywords_feriado):
                            tipo = 'feriado'
                            cor = '#e74c3c'
                        elif any(kw in linha_next_upper for kw in keywords_aula):
                            tipo = 'aula'
                            cor = '#4a90e2'
                        elif any(kw in linha_next_upper for kw in keywords_evento):
                            tipo = 'evento'
                            cor = '#2ecc71'

                        log('debug', f"  📍 {data_iso}: {titulo} [{tipo}]")
                    else:
                        # Linhas adicionais são parte da descrição
                        if descricao is None:
                            descricao = linha_next
                        else:
                            descricao += f"\n{linha_next}"

                # Se não encontrou título, usa a própria linha que contém a data
                if titulo is None:
                    titulo = linha.replace(match_data.group(0), '').strip()
                    if not titulo:
                        titulo = "Evento"

                # Adiciona evento
                eventos.append({
                    'titulo': titulo,
                    'data': data_iso,
                    'tipo': tipo,
                    'cor': cor,
                    'descricao': descricao or titulo
                })

            except ValueError as e:
                log('aviso', f"Data inválida: {dia}/{mes}/{ano} - {e}")

        i += 1

    # Remove duplicatas (mesma data + mesmo título)
    eventos_unicos = []
    seen = set()
    for evt in eventos:
        chave = f"{evt['data']}|{evt['titulo']}"
        if chave not in seen:
            seen.add(chave)
            eventos_unicos.append(evt)

    # Ordena por data
    eventos_unicos.sort(key=lambda x: x['data'])

    log('info', f"{'='*60}")
    log('info', f"CALENDÁRIO: {len(eventos_unicos)} eventos encontrados")

    # Agrupa por mês para resumo
    eventos_por_mes = {}
    for evt in eventos_unicos:
        mes_ano = evt['data'][:7]  # YYYY-MM
        if mes_ano not in eventos_por_mes:
            eventos_por_mes[mes_ano] = []
        eventos_por_mes[mes_ano].append(evt)

    for mes_ano in sorted(eventos_por_mes.keys()):
        eventos_mes = eventos_por_mes[mes_ano]
        log('info', f"  📅 {mes_ano}: {len(eventos_mes)} eventos")
        for evt in eventos_mes[:3]:  # Mostra os 3 primeiros de cada mês
            log('info', f"      • {evt['data']}: {evt['titulo'][:40]}")

    log('info', f"{'='*60}\n")

    return eventos_unicos


def extrair_calendario_selenium(driver):
    """
    Extrai calendário do Lyceum usando Selenium para navegar entre os meses.
    O calendário do Lyceum usa carregamento dinâmico (AJAX), então precisamos
    navegar mês a mês para coletar todos os eventos.
    """
    log('info', "=== EXTRAINDO CALENDÁRIO COM SELENIUM ===")
    eventos = []

    try:
        # Navega para a página de calendário
        driver.get("https://portal.unievangelica.edu.br/aluno/#/home/agenda")
        time.sleep(5)

        # Lista de meses para extrair
        meses_para_extrair = [
            'agosto 2025',
            'setembro 2025',
            'outubro 2025',
            'novembro 2025',
            'dezembro 2025',
            'janeiro 2026'
        ]

        # Primeiro, volta para agosto 2025 clicando em "anterior" várias vezes
        log('info', "Voltando para agosto 2025...")
        for _ in range(15):
            try:
                btn_anterior = driver.find_element(By.XPATH, "//button[contains(@aria-label, 'Mês anterior') or contains(@aria-label, 'anterior')]")
                btn_anterior.click()
                time.sleep(0.8)
            except:
                try:
                    # Tenta outro seletor
                    btn_anterior = driver.find_elements(By.TAG_NAME, "button")
                    for btn in btn_anterior:
                        if 'chevron_left' in btn.get_attribute('innerHTML') or 'navigate_before' in btn.get_attribute('innerHTML'):
                            btn.click()
                            time.sleep(0.8)
                            break
                except:
                    break

        # Agora extrai eventos de cada mês navegando com setas
        for idx_mes, mes_nome in enumerate(meses_para_extrair):
            log('info', f"\n{'='*70}")
            log('info', f"📅 EXTRAINDO MÊS {idx_mes + 1}/6: {mes_nome.upper()}")
            log('info', f"{'='*70}\n")

            # Espera carregar o mês
            time.sleep(3)

            # Clica no botão "Lista" para ver eventos em formato de lista
            try:
                btn_lista = driver.find_element(By.XPATH, "//button[contains(text(), 'Lista')]")
                btn_lista.click()
                time.sleep(2)
                log('ok', "Mudou para visualização de Lista")

                # Rola a página para carregar eventos deste mês
                log('info', f"Rolando página para carregar eventos de {mes_nome}...")
                for _ in range(30):  # 30 scrolls
                    driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                    time.sleep(0.5)

                time.sleep(2)

            except Exception as e:
                log('aviso', f"Erro ao mudar para Lista: {e}")

            # Extrai eventos da visualização de lista deste mês
            body_text = driver.find_element(By.TAG_NAME, "body").text
            linhas = body_text.split('\n')

            print("\n" + "="*80)
            print(f"CALENDÁRIO - TOTAL DE LINHAS EXTRAÍDAS: {len(linhas)}")
            print("CALENDÁRIO - PRIMEIRAS 500 LINHAS:")
            print("="*80)
            for idx, linha in enumerate(linhas[:500]):
                print(f"{idx:3d}: {linha}")
            print("="*80 + "\n")

            # Mostra também as últimas 100 linhas para ver o final
            print("\n" + "="*80)
            print("CALENDÁRIO - ÚLTIMAS 100 LINHAS:")
            print("="*80)
            for idx, linha in enumerate(linhas[-100:], start=len(linhas)-100):
                print(f"{idx:3d}: {linha}")
            print("="*80 + "\n")

            # Parser melhorado de eventos da lista
            # Estrutura comum:
            # aula
            # Evento: | Turma: XXX | Disciplina: YYY | Dependencia: ZZZ
            # DD/MM/YYYY - HH:MM - HH:MM
            # OU
            # Feriado
            # Evento: Nome do Feriado
            # DD/MM/YYYY

            i = 0
            while i < len(linhas):
                linha = linhas[i].strip()

                # Detecta tipo de evento
                if linha.lower() in ['aula', 'feriado', 'evento']:
                    tipo = linha.lower()

                    # Próxima linha tem detalhes
                    titulo = "Evento"
                    descricao = ""
                    data_iso = None

                    if i + 1 < len(linhas):
                        linha_evento = linhas[i + 1].strip()
                        descricao = linha_evento

                        # Para feriados, pega o nome após "Evento:"
                        if tipo == 'feriado':
                            match_feriado = re.search(r'Evento:\s*(.+)', linha_evento)
                            if match_feriado:
                                titulo = match_feriado.group(1).strip()
                            else:
                                titulo = "Feriado"
                        else:
                            # Para aulas, mantém título simples
                            titulo = "aula"

                    # Próximas linhas: procura por data
                    for j in range(i + 1, min(i + 5, len(linhas))):
                        linha_data = linhas[j].strip()

                        # Tenta extrair data (DD/MM/YYYY)
                        match_data = re.search(r'(\d{2})/(\d{2})/(\d{4})', linha_data)
                        if match_data:
                            dia = int(match_data.group(1))
                            mes = int(match_data.group(2))
                            ano = int(match_data.group(3))

                            try:
                                data_obj = datetime(ano, mes, dia)
                                data_iso = data_obj.strftime('%Y-%m-%d')

                                # Extrai horário se houver (HH:MM - HH:MM)
                                match_horario = re.search(r'(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})', linha_data)
                                if match_horario:
                                    h_inicio = match_horario.group(1)
                                    h_fim = match_horario.group(2)
                                    # Título = "aula" + quebra de linha + horário
                                    if tipo == 'aula':
                                        titulo = f"aula\n{h_inicio} - {h_fim}"

                                break
                            except ValueError:
                                pass

                    # Se encontrou data, adiciona evento
                    if data_iso:
                        cor = '#4a90e2' if tipo == 'aula' else '#e74c3c' if tipo == 'feriado' else '#2ecc71'

                        eventos.append({
                            'titulo': titulo[:100],
                            'data': data_iso,
                            'tipo': tipo,
                            'cor': cor,
                            'descricao': descricao[:200]
                        })

                        log('debug', f"📅 {data_iso}: {titulo[:50]} [{tipo}]")

                i += 1

            log('info', f"Eventos extraídos de {mes_nome}: {len([e for e in eventos if mes_nome.split()[1] in e['data'] and str(mes_nome.split()[0]).zfill(2) in e['data']])}")

            # Volta para visualização Mês
            try:
                btn_mes = driver.find_element(By.XPATH, "//button[contains(text(), 'Mês')]")
                btn_mes.click()
                time.sleep(2)
            except:
                pass

            # Avança para próximo mês (exceto no último)
            if idx_mes < len(meses_para_extrair) - 1:
                try:
                    btn_proximo = driver.find_element(By.XPATH, "//button[contains(@aria-label, 'Próximo') or contains(@aria-label, 'próximo')]")
                    btn_proximo.click()
                    time.sleep(2)
                except:
                    break

        # Remove duplicatas
        eventos_unicos = []
        seen = set()
        for evt in eventos:
            chave = f"{evt['data']}|{evt['titulo']}"
            if chave not in seen:
                seen.add(chave)
                eventos_unicos.append(evt)

        # Ordena por data
        eventos_unicos.sort(key=lambda x: x['data'])

        log('info', f"{'='*60}")
        log('info', f"CALENDÁRIO: {len(eventos_unicos)} eventos encontrados")

        # Agrupa por mês
        eventos_por_mes = {}
        for evt in eventos_unicos:
            mes_ano = evt['data'][:7]
            if mes_ano not in eventos_por_mes:
                eventos_por_mes[mes_ano] = []
            eventos_por_mes[mes_ano].append(evt)

        for mes_ano in sorted(eventos_por_mes.keys()):
            eventos_mes = eventos_por_mes[mes_ano]
            log('info', f"  📅 {mes_ano}: {len(eventos_mes)} eventos")

        log('info', f"{'='*60}\n")

        return eventos_unicos

    except Exception as e:
        log('erro', f"Erro ao extrair calendário: {e}")
        traceback.print_exc()
        return []


def extrair_calendario_html_completo(driver):
    """
    Extração do calendário navegando pelos botões de navegação do mês.
    Simplesmente rola a página para ver os eventos embaixo.
    """
    log('info', "=== EXTRAÇÃO CALENDÁRIO (NAVEGAÇÃO SIMPLES) ===")
    eventos = []

    try:
        driver.get("https://portal.unievangelica.edu.br/aluno/#/home/agenda")
        time.sleep(4)

        # DEBUG: Descobre como são os botões navegação
        log('info', "🔍 DEBUG: Analisando botões de navegação do calendário...")
        debug_info = driver.execute_script("""
            const botoes = document.querySelectorAll('button');
            const info = [];
            botoes.forEach((btn, idx) => {
                const text = btn.textContent.trim();
                const html = btn.innerHTML;
                const aria = btn.getAttribute('aria-label');

                // Só mostra botões que parecem ser de navegação (tem setas ou estão vazios)
                if (html.includes('chevron') || html.includes('arrow') || html.includes('navigate') ||
                    text === '' || aria && (aria.includes('anterior') || aria.includes('próx') || aria.includes('next') || aria.includes('prev'))) {
                    info.push({
                        idx: idx,
                        text: text.substring(0, 30),
                        aria: aria,
                        hasChevron: html.includes('chevron'),
                        htmlSnippet: html.substring(0, 100)
                    });
                }
            });
            return info;
        """)

        if debug_info:
            log('info', f"Encontrados {len(debug_info)} botões de navegação:")
            for btn in debug_info:
                log('debug', f"  Botão {btn['idx']}: aria='{btn['aria']}' texto='{btn['text']}' chevron={btn['hasChevron']}")

        # Meses para extrair
        meses_alvo = ['agosto', 'setembro', 'outubro', 'novembro', 'dezembro', 'janeiro']

        # Navega até agosto 2025 - usa os botões pelo ÍNDICE descoberto
        log('info', "\nNavegando para agosto 2025...")
        for i in range(4):
            try:
                # Clica no primeiro botão com ícone (normalmente é o "anterior")
                botoes_elementos = driver.find_elements(By.TAG_NAME, "button")

                # Procura botão com ícone de seta esquerda
                clicou = False
                for btn in botoes_elementos[:20]:  # Checa apenas os primeiros 20 botões
                    try:
                        html_btn = btn.get_attribute('innerHTML')
                        aria_label = btn.get_attribute('aria-label') or ''

                        # Verifica se é botão de voltar
                        if ('chevron_left' in html_btn or 'navigate_before' in html_btn or
                            'keyboard_arrow_left' in html_btn or 'arrow_back' in html_btn or
                            'anterior' in aria_label.lower() or 'prev' in aria_label.lower()):
                            btn.click()
                            clicou = True
                            time.sleep(1.5)
                            log('info', f"  ← Voltou 1 mês ({i+1}/4)")
                            break
                    except:
                        continue

                if not clicou:
                    log('aviso', f"Botão anterior não encontrado na tentativa {i+1}")
                    break

            except Exception as e:
                log('aviso', f"Erro ao voltar mês {i+1}: {e}")
                break

        time.sleep(2)

        # Extrai cada mês
        for idx, mes_nome in enumerate(meses_alvo):
            log('info', f"\n{'='*60}")
            log('info', f"📅 EXTRAINDO: {mes_nome.upper()} 2025 ({idx+1}/{len(meses_alvo)})")
            log('info', f"{'='*60}")

            # Rola a página para baixo para carregar os eventos
            log('info', "  Rolando página para carregar eventos...")
            for _ in range(30):
                driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                time.sleep(0.2)

            time.sleep(2)

            # Extrai o texto da página
            body_text = driver.find_element(By.TAG_NAME, "body").text
            linhas = body_text.split('\n')

            eventos_mes = 0

            # Parser de eventos
            i = 0
            while i < len(linhas):
                linha = linhas[i].strip()

                if linha.lower() in ['aula', 'feriado', 'evento']:
                    tipo = linha.lower()
                    titulo = "aula"
                    descricao = ""
                    data_iso = None

                    if i + 1 < len(linhas):
                        linha_evento = linhas[i + 1].strip()
                        descricao = linha_evento

                        if tipo == 'feriado':
                            match_feriado = re.search(r'Evento:\s*(.+)', linha_evento)
                            if match_feriado:
                                titulo = match_feriado.group(1).strip()

                    # Procura data
                    for j in range(i + 1, min(i + 6, len(linhas))):
                        linha_data = linhas[j].strip()
                        match_data = re.search(r'(\d{2})/(\d{2})/(\d{4})', linha_data)

                        if match_data:
                            dia = int(match_data.group(1))
                            mes = int(match_data.group(2))
                            ano = int(match_data.group(3))

                            try:
                                data_obj = datetime(ano, mes, dia)
                                data_iso = data_obj.strftime('%Y-%m-%d')

                                # Extrai horário
                                match_horario = re.search(r'(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})', linha_data)
                                if match_horario and tipo == 'aula':
                                    h_inicio = match_horario.group(1)
                                    h_fim = match_horario.group(2)
                                    titulo = f"aula\n{h_inicio} - {h_fim}"

                                break
                            except ValueError:
                                pass

                    if data_iso:
                        cor = '#4a90e2' if tipo == 'aula' else '#e74c3c' if tipo == 'feriado' else '#2ecc71'

                        eventos.append({
                            'titulo': titulo[:100],
                            'data': data_iso,
                            'tipo': tipo,
                            'cor': cor,
                            'descricao': descricao[:200]
                        })
                        eventos_mes += 1

                i += 1

            log('ok', f"  ✅ {eventos_mes} eventos extraídos")

            # Avança para próximo mês (exceto no último)
            if idx < len(meses_alvo) - 1:
                try:
                    # Rola para o topo antes de clicar no botão
                    driver.execute_script("window.scrollTo(0, 0);")
                    time.sleep(1)

                    # Procura botão de próximo usando Selenium
                    botoes_elementos = driver.find_elements(By.TAG_NAME, "button")

                    clicou = False
                    for btn in botoes_elementos[:20]:  # Checa apenas os primeiros 20 botões
                        try:
                            html_btn = btn.get_attribute('innerHTML')
                            aria_label = btn.get_attribute('aria-label') or ''

                            # Verifica se é botão de avançar
                            if ('chevron_right' in html_btn or 'navigate_next' in html_btn or
                                'keyboard_arrow_right' in html_btn or 'arrow_forward' in html_btn or
                                'próximo' in aria_label.lower() or 'next' in aria_label.lower()):
                                btn.click()
                                clicou = True
                                time.sleep(1.5)
                                log('info', f"  → Avançou para próximo mês")
                                break
                        except:
                            continue

                    if not clicou:
                        log('erro', f"  ✗ Botão próximo não encontrado")
                        break
                except Exception as e:
                    log('erro', f"  ✗ Erro ao avançar: {e}")
                    break

        # Remove duplicatas
        eventos_unicos = []
        seen = set()
        for evt in eventos:
            chave = f"{evt['data']}|{evt['titulo']}"
            if chave not in seen:
                seen.add(chave)
                eventos_unicos.append(evt)

        eventos_unicos.sort(key=lambda x: x['data'])

        # Resumo por mês
        eventos_por_mes = {}
        for evt in eventos_unicos:
            mes_ano = evt['data'][:7]
            if mes_ano not in eventos_por_mes:
                eventos_por_mes[mes_ano] = []
            eventos_por_mes[mes_ano].append(evt)

        log('info', f"\n{'='*70}")
        log('info', f"📅 CALENDÁRIO: {len(eventos_unicos)} eventos extraídos")
        log('info', f"{'='*70}")
        for mes_ano in sorted(eventos_por_mes.keys()):
            log('info', f"  📅 {mes_ano}: {len(eventos_por_mes[mes_ano])} eventos")
        log('info', f"{'='*70}\n")

        return eventos_unicos

    except Exception as e:
        log('erro', f"Erro: {e}")
        traceback.print_exc()
        return []


def extrair_calendario_v4(driver=None, horarios=None, html_calendario=None):
    """
    Extrai calendário do Lyceum.
    - Se driver fornecido, usa Selenium para navegar e extrair eventos
    - Se html_calendario for fornecido, usa _parse_calendario_bs() para extrair dados reais
    - Caso contrário, retorna lista vazia (não gera mais dados fictícios)
    """
    log('info', "=== EXTRAIR CALENDÁRIO V4 ===")

    # Se temos driver, usa Selenium para navegação dinâmica
    if driver:
        log('info', "Usando Selenium para extrair calendário (navegação entre meses)")
        return extrair_calendario_html_completo(driver)

    # Se temos HTML do calendário, extrai dados reais
    if html_calendario:
        log('info', "Usando HTML real do calendário do Lyceum")
        eventos = _parse_calendario_bs(html_calendario)
        return eventos

    # Sem HTML, retorna vazio (não gera mais dados fictícios)
    log('aviso', "Nenhum HTML de calendário fornecido - retornando lista vazia")
    return []


# ============================================
# SALVAR NO BANCO
# ============================================
def salvar_dados_lyceum(user_id, notas, faltas, horarios, disciplinas, calendario=None):
    log('info', "=== SALVANDO NO BANCO ===")
    timestamp = datetime.now().isoformat()
    
    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            
            # NOTAS
            # Adiciona coluna avaliacoes se não existir
            try:
                c.execute("ALTER TABLE notas_aluno ADD COLUMN avaliacoes TEXT")
            except:
                pass  # Coluna já existe

            c.execute('DELETE FROM notas_aluno WHERE usuario_id = ?', (user_id,))
            print("\n🔍 DEBUG - SALVANDO NOTAS:")
            for idx, n in enumerate(notas, 1):
                avaliacoes_json = None
                if 'avaliacoes' in n and n['avaliacoes']:
                    import json
                    avaliacoes_json = json.dumps(n['avaliacoes'], ensure_ascii=False)
                    print(f"  [{idx}] {n['disciplina'][:50]} - {len(n['avaliacoes'])} avaliações - Média:{n['media']}")
                    for av in n['avaliacoes'][:3]:
                        print(f"      • {av['nome'][:40]} = {av['nota']}")
                else:
                    print(f"  [{idx}] {n['disciplina'][:50]} - VA1:{n['va1']} VA2:{n['va2']} VA3:{n['va3']} - Média:{n['media']}")

                c.execute('''
                    INSERT INTO notas_aluno (usuario_id, disciplina, va1, va2, va3, media, situacao, avaliacoes)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ''', (user_id, n['disciplina'], n['va1'], n['va2'], n['va3'], n['media'], n['situacao'], avaliacoes_json))
            log('ok', f"Notas: {len(notas)} registros")
            
            # FALTAS
            c.execute('DELETE FROM faltas_aluno WHERE usuario_id = ?', (user_id,))
            print("\n🔍 DEBUG - SALVANDO FALTAS:")
            for idx, f in enumerate(faltas, 1):
                print(f"  [{idx}] {f['disciplina'][:50]} - Faltas:{f['total_faltas']} Total:{f.get('total_aulas', 60)} - {f['percentual']}%")
                c.execute('''
                    INSERT INTO faltas_aluno (usuario_id, disciplina, total_faltas, total_aulas, percentual_presenca)
                    VALUES (?, ?, ?, ?, ?)
                ''', (user_id, f['disciplina'], f['total_faltas'], f.get('total_aulas', 60), f['percentual']))
            log('ok', f"Faltas: {len(faltas)} registros")
            
            # HORÁRIOS
            c.execute('''
                CREATE TABLE IF NOT EXISTS horarios_aluno (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    usuario_id INTEGER NOT NULL,
                    dia_semana INTEGER NOT NULL,
                    dia_nome TEXT,
                    disciplina TEXT NOT NULL,
                    horario_inicio TEXT,
                    horario_fim TEXT,
                    local TEXT,
                    professor TEXT
                )
            ''')
            c.execute('DELETE FROM horarios_aluno WHERE usuario_id = ?', (user_id,))
            for h in horarios:
                c.execute('''
                    INSERT INTO horarios_aluno (usuario_id, dia_semana, dia_nome, disciplina, horario_inicio, horario_fim, local, professor)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ''', (user_id, h['dia_semana'], h['dia_nome'], h['disciplina'],
                      h['horario_inicio'], h['horario_fim'], h['local'], h.get('professor', '')))
            log('ok', f"Horários: {len(horarios)} registros")
            
            # DISCIPLINAS
            c.execute('''
                CREATE TABLE IF NOT EXISTS disciplinas_aluno (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    usuario_id INTEGER NOT NULL,
                    disciplina TEXT NOT NULL,
                    situacao TEXT,
                    periodo TEXT,
                    docente TEXT,
                    data_inicial TEXT
                )
            ''')
            c.execute('DELETE FROM disciplinas_aluno WHERE usuario_id = ?', (user_id,))
            for d in disciplinas:
                c.execute('''
                    INSERT INTO disciplinas_aluno (usuario_id, disciplina, situacao, periodo, docente, data_inicial)
                    VALUES (?, ?, ?, ?, ?, ?)
                ''', (user_id, d['disciplina'], d['situacao'], d['periodo'], d['docente'], d['data_inicial']))
            log('ok', f"Disciplinas: {len(disciplinas)} registros")
            
            # CALENDÁRIO
            if calendario:
                c.execute('''
                    CREATE TABLE IF NOT EXISTS calendario_lyceum (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        usuario_id INTEGER NOT NULL,
                        titulo TEXT NOT NULL,
                        data_evento DATE NOT NULL,
                        tipo TEXT,
                        cor TEXT,
                        descricao TEXT
                    )
                ''')
                c.execute('DELETE FROM calendario_lyceum WHERE usuario_id = ?', (user_id,))
                for e in calendario:
                    c.execute('''
                        INSERT INTO calendario_lyceum (usuario_id, titulo, data_evento, tipo, cor, descricao)
                        VALUES (?, ?, ?, ?, ?, ?)
                    ''', (user_id, e['titulo'], e['data'], e['tipo'], e['cor'], e.get('descricao', '')))
                log('ok', f"Calendário: {len(calendario)} eventos")
            
            c.execute('UPDATE usuarios SET ultima_atualizacao_lyceum = ? WHERE id = ?', (timestamp, user_id))
            conn.commit()
            log('ok', f"Dados salvos!")
            
    except Exception as e:
        log('erro', f"Erro ao salvar: {e}")
        traceback.print_exc()


# ============================================
# FUNÇÕES PRINCIPAIS
# ============================================
def sincronizar_dados_lyceum(user_id, matricula, cpf, forcar_atualizacao=False):
    return sincronizar_dados_lyceum_v2(user_id, matricula, cpf, forcar_atualizacao)


def sincronizar_dados_lyceum_v2(user_id, matricula, cpf, forcar_atualizacao=False):
    print("\n" + "="*70)
    print("🚀 LYCEUM SCRAPER V4.0 - CORREÇÃO DEFINITIVA")
    print("="*70)
    log('info', f"User ID: {user_id} | Matrícula: {matricula}")
    print("="*70 + "\n")
    
    if not forcar_atualizacao and usuario_tem_cache_lyceum(user_id):
        ultima = obter_ultima_sincronizacao_lyceum(user_id)
        if ultima:
            log('ok', f"Cache válido: {ultima.strftime('%d/%m/%Y %H:%M')}")
            return
    
    options = webdriver.ChromeOptions()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1920x1080")
    
    driver = None
    
    try:
        from typing import Any
        service: Any = Service(ChromeDriverManager().install())
        driver = webdriver.Chrome(service=service, options=options)
        driver.set_page_load_timeout(120)
        driver.implicitly_wait(20)
        
        if not login_lyceum(driver, matricula, cpf):
            log('erro', "Falha no login!")
            return

        disciplinas = extrair_disciplinas_v4(driver)
        faltas = extrair_frequencia_v4(driver)
        notas = extrair_notas_v4(driver)
        horarios = extrair_horarios_v4(driver)
        calendario = extrair_calendario_v4(driver, horarios)
        
        # Garante disciplinas nas faltas
        print("\n🔍 DEBUG - ANTES DE ADICIONAR FALTAS FALTANTES:")
        print(f"  Disciplinas extraídas: {len(disciplinas)}")
        print(f"  Faltas extraídas: {len(faltas)}")

        # MUDANÇA: Não usa SET para evitar perder duplicatas
        # Apenas adiciona faltas para disciplinas que não têm NENHUM registro
        faltas_disc_list = [normalizar_disciplina(f['disciplina']) for f in faltas]

        for d in disciplinas:
            dk = normalizar_disciplina(d['disciplina'])
            # Verifica se essa disciplina tem PELO MENOS UMA falta
            if dk not in faltas_disc_list:
                print(f"  ➕ Adicionando falta zero para: {d['disciplina']}")
                faltas.append({
                    'disciplina': d['disciplina'],
                    'total_faltas': 0,
                    'total_aulas': 60,
                    'percentual': 100.0
                })

        print(f"\n  Faltas após adicionar faltantes: {len(faltas)}")
        
        if notas or faltas or horarios or disciplinas:
            salvar_dados_lyceum(user_id, notas, faltas, horarios, disciplinas, calendario)
            log('ok', "SINCRONIZAÇÃO CONCLUÍDA!")
            log('info', f"Notas: {len(notas)} | Faltas: {len(faltas)} | Horários: {len(horarios)} | Calendário: {len(calendario)} eventos")
        else:
            log('aviso', "Nenhum dado extraído!")
        
    except Exception as e:
        log('erro', f"Erro fatal: {e}")
        traceback.print_exc()
        
    finally:
        if driver:
            driver.quit()
            log('info', "Driver encerrado")


if __name__ == "__main__":
    print("="*70)
    print("LYCEUM SCRAPER V4.0")
    print("Execute via app.py!")
    print("="*70)
def _build_session_from_driver(driver):
    import requests as _rq
    s = _rq.Session()
    try:
        ua = driver.execute_script("return navigator.userAgent") or "Mozilla/5.0"
    except Exception:
        ua = "Mozilla/5.0"
    s.headers.update({
        "User-Agent": ua,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8"
    })
    try:
        for c in driver.get_cookies() or []:
            s.cookies.set(c.get('name'), c.get('value'))
    except Exception:
        pass
    return s

def _fetch_hybrid(url, driver, session, wait=6, keywords=None):
    keywords = keywords or []
    try:
        r = session.get(url, timeout=30)
        if r.status_code == 200 and (len(r.text) > 500):
            if not keywords or any(k.lower() in r.text.lower() for k in keywords):
                return r.text
    except Exception:
        pass
    try:
        driver.get(url)
        time.sleep(wait)
        return driver.page_source
    except Exception:
        return ""

def _parse_text_nodes(html):
    from bs4 import BeautifulSoup as _BS
    soup = _BS(html, 'html.parser')
    return [t.strip() for t in soup.get_text("\n").split('\n') if t.strip()]

def _parse_disciplinas_bs(html):
    """Parse disciplinas usando BeautifulSoup - universal para todos os cursos"""
    linhas = _parse_text_nodes(html)
    dados = []

    # DEBUG: Log primeiras linhas (comentado para produção)
    # log('info', f"🔍 [DEBUG BS] Total de linhas extraídas do HTML: {len(linhas)}")
    # log('info', f"🔍 [DEBUG BS] Primeiras 100 linhas:")
    # for idx, linha in enumerate(linhas[:100]):
    #     log('info', f"  {idx:3d}: {linha[:80]}")

    # Blacklist de palavras que NÃO são disciplinas nem professores
    blacklist = [
        'DISCIPLINA', 'SITUAÇÃO', 'SITUACAO', 'PERÍODO', 'PERIODO',
        'DOCENTE', 'DATA INICIAL', 'DOWNLOAD EMENTA', 'PLANO DIDÁTICO',
        'PLANO DIDATICO', 'VISUALIZAR', 'MATRÍCULA',
        'MATRICULA', 'CANCELAR', 'TRANCAR', 'EDITAR', 'DIÁRIO DE CLASSE',
        'DIARIO DE CLASSE', 'DIÁRIO', 'DIARIO', 'GOOGLE CHROME',
        'MICROSOFT EDGE', 'FIREFOX', 'SAFARI', 'ESQUECEU', 'SENHA',
        'TURMA:', 'STATUS:', 'HORÁRIO', 'SECRETARIA', 'COBRANCAS',
        'CARTÃO', 'EXTRATO', 'FINANCEIRO', 'AVALIAÇÃO', 'INSTITUCIONAL',
        'BIBLIOTECA', 'DOWNLOAD', 'EMENTA', 'VOLTAR', 'SAIR', 'MENU',
        'FÓRMULAS', 'FORMULAS', 'CRITÉRIO', 'CRITERIO',
        # Nomes dos alunos (para evitar detectar como disciplinas)
        'FELIPPE ALMEIDA RODRIGUES', 'JOÃO PEDRO GOUVEIA DE SOUZA', 'MANUEL PINHO COSTA'
    ]

    # Blacklist de nomes de professores que NÃO devem ser detectados como disciplinas
    blacklist_professores = [
        'GIOVANA GALVÃO TAVARES', 'GIOVANA GALVAO TAVARES',
        'LÉA RESENDE MOURA', 'LEA RESENDE MOURA',
        'MARLUCE MARTINS MACHADO DA SILVEIRA',
        'MARLUCE MARTINS MACHADO', 'MARLUCE MACHADO'
    ]

    # Blacklist de palavras INTEIRAS (word boundaries) - evita false positives como "AÇÕES" em "EQUAÇÕES"
    blacklist_palavras_inteiras = ['AÇÕES', 'ACOES', 'PUBLICAÇÕES', 'PUBLICACOES']

    def linha_na_blacklist(texto_upper, incluir_professores=True):
        """Verifica se a linha está na blacklist com match inteligente

        Args:
            texto_upper: Texto em maiúsculas para verificar
            incluir_professores: Se False, não considera blacklist_professores
                                (útil ao buscar nomes de professores)
        """
        # Blacklist normal (substring match)
        for palavra in blacklist:
            if palavra in texto_upper:
                return True

        # Blacklist de palavras inteiras (word boundary match)
        palavras_linha = texto_upper.split()
        for palavra in blacklist_palavras_inteiras:
            if palavra in palavras_linha:
                return True

        # Blacklist de professores (apenas se incluir_professores=True)
        # Usado para evitar detectar professores como disciplinas
        # MAS permitir detectá-los como professores
        if incluir_professores:
            for prof in blacklist_professores:
                if prof in texto_upper:
                    return True

        return False

    i = 0
    while i < len(linhas):
        linha = linhas[i].strip()
        linha_upper = linha.upper()

        # Pula linhas da blacklist
        if linha_na_blacklist(linha_upper):
            i += 1
            continue

        # Verifica se é uma disciplina
        is_valid = eh_nome_disciplina_valido(linha)

        # DEBUG: Log candidatos a disciplina (comentado para produção)
        # if len(linha.split()) >= 3 and len(linha) >= 15:
        #     log('debug', f"🔍 [DEBUG] Testando linha {i}: '{linha[:60]}...' => {'✅ DISCIPLINA' if is_valid else '❌ REJEITADO'}")

        if is_valid:
            nome = limpar_texto(linha)

            # MUDANÇA: NÃO EVITA DUPLICATAS - mantém todas como aparecem no Lyceum
            # Medicina e outros cursos podem ter disciplinas repetidas com dados diferentes

            situacao = ''
            periodo = ''
            docente = ''
            data_inicial = ''

            # Procura informações ANTES E DEPOIS da disciplina (busca bidirecional)
            # Primeiro busca depois (offset positivo), depois busca antes (offset negativo)
            busca_offsets = list(range(1, 11)) + list(range(-1, -6, -1))

            for offset in busca_offsets:
                idx = i + offset
                if idx < 0 or idx >= len(linhas):
                    continue

                prox = linhas[idx].strip()
                prox_upper = prox.upper()

                # Pula blacklist (MAS permite professores - não bloqueia nomes de prof aqui)
                if linha_na_blacklist(prox_upper, incluir_professores=False):
                    continue

                # Se encontrou outra disciplina, para de procurar
                if offset > 0 and eh_nome_disciplina_valido(prox):
                    break

                # Situação (Matriculado, Cursando, etc)
                if not situacao and prox_upper in ['MATRICULADO', 'CURSANDO', 'APROVADO']:
                    situacao = prox

                # Período (formato: 2º SEMESTRE DE 2025)
                elif not periodo and ('SEMESTRE' in prox_upper or 'SEM' in prox_upper):
                    periodo = prox

                # Data (formato: DD/MM/YYYY)
                elif not data_inicial and re.match(r'\d{2}/\d{2}/\d{4}', prox):
                    data_inicial = prox

                # Docente (nome de pessoa - critérios flexíveis)
                elif not docente:
                    # Verifica se NÃO está na blacklist (MAS permite professores)
                    if not linha_na_blacklist(prox_upper, incluir_professores=False):
                        palavras = prox.split()

                        # Critérios RELAXADOS para nome de professor:
                        # - Aceita 1 palavra se >= 6 chars (ex: "SILVA")
                        # - Aceita múltiplas palavras mesmo com preposições
                        # - SEM números (exceto pontos/vírgulas de abreviação)
                        # - Tamanho mínimo de 5 caracteres
                        # - NÃO é uma disciplina válida
                        # - NÃO contém palavras típicas de UI
                        tem_palavras_ui = any(x in prox_upper for x in ['DOWNLOAD', 'VISUALIZAR', 'CLIQUE', 'BOTÃO', 'LINK', 'EMENTA', 'PLANO', 'DIDÁTICO'])

                        # Remove pontos e vírgulas para verificar se tem dígitos
                        prox_sem_pont = prox.replace('.', '').replace(',', '').replace('-', '')

                        eh_nome_valido = (
                            (len(palavras) >= 1 and (len(prox) >= 6 or len(palavras) >= 2)) and
                            not re.search(r'\d', prox_sem_pont) and
                            len(prox) >= 5 and
                            not eh_nome_disciplina_valido(prox) and
                            not tem_palavras_ui and
                            len(palavras) <= 7  # Máximo 7 palavras (evita pegar sentenças grandes)
                        )

                        if eh_nome_valido:
                            docente = prox
                            log('debug', f"  ✅ Professor: {docente}")

            dados.append({
                'disciplina': nome,
                'situacao': situacao if situacao else 'Matriculado',
                'periodo': periodo,
                'docente': docente,
                'data_inicial': data_inicial
            })

            # Log de debug
            log('debug', f"📚 Disciplina: {nome[:40]}... | Prof: {docente or 'N/A'}")

        i += 1

    # Resumo final
    com_prof = [d for d in dados if d['docente']]
    sem_prof = [d for d in dados if not d['docente']]

    log('info', f"\n{'='*60}")
    log('info', f"📊 RESUMO DA EXTRAÇÃO DE DISCIPLINAS")
    log('info', f"{'='*60}")
    log('info', f"Total disciplinas: {len(dados)}")
    log('info', f"✅ Com professor: {len(com_prof)}")
    log('info', f"❌ Sem professor: {len(sem_prof)}")

    if sem_prof:
        log('warning', f"\n⚠️  Disciplinas sem professor extraído:")
        for d in sem_prof:
            log('warning', f"  • {d['disciplina'][:50]}")

    log('info', f"{'='*60}\n")

    return dados

def _parse_frequencia_bs(html):
    """Parse frequência usando BeautifulSoup - universal para todos os cursos"""
    linhas = _parse_text_nodes(html)
    dados_list = []  # MUDANÇA: Lista para manter duplicatas

    def is_header(t):
        """Verifica se é cabeçalho de disciplina (universal)"""
        u = t.upper().strip()
        if u == 'TOTAL':
            return True
        return eh_nome_disciplina_valido(t)
    def num_mais_proximo(idx_label, inicio_bloco, fim_bloco, aceitar_decimal=False):
        # procura nos arredores do label priorizando linhas seguintes, depois anteriores
        offsets = [1,2,3,4,5, -1,-2]
        for off in offsets:
            idx = idx_label + off
            if idx < inicio_bloco or idx >= fim_bloco:
                continue
            v = linhas[idx].replace('%','').strip()
            pad = r"\d{1,3}(?:[.,]\d+)?" if aceitar_decimal else r"\d{1,3}"
            if re.fullmatch(pad, v):
                return v
        return None
    i = 0
    while i < len(linhas):
        if not is_header(linhas[i]):
            i += 1; continue
        titulo = linhas[i]
        j = i+1
        while j < len(linhas) and not is_header(linhas[j]):
            j += 1
        faltas = None; freq = None
        idx_faltas = None; idx_freq = None
        for k in range(i+1, j):
            u = linhas[k].upper()
            if idx_faltas is None and 'FALTAS' in u:
                idx_faltas = k
            if idx_freq is None and ('FREQUÊNCIA' in u or 'FREQUENCIA' in u):
                idx_freq = k
        if idx_faltas is not None:
            # CORREÇÃO: O número vem ANTES da palavra "Faltas", não depois!
            # Estrutura: [numero] [Faltas] [numero] [Frequência (%)]
            n = None

            # Primeiro tenta a linha ANTERIOR (onde está o número das faltas)
            if idx_faltas > i+1:
                v = linhas[idx_faltas - 1].strip()
                if re.fullmatch(r"\d+", v):
                    n = v

            # Fallback: procura depois (caso antigo ainda funcione)
            if n is None:
                limite = idx_freq if idx_freq is not None else j
                for k in range(idx_faltas + 1, limite):
                    v = linhas[k].strip()
                    if re.fullmatch(r"\d+", v):
                        n = v
                        break

            # Fallback final: proximidade padrão
            if n is None:
                n = num_mais_proximo(idx_faltas, i+1, j, aceitar_decimal=False)

            if n and n.isdigit():
                try:
                    val = int(n)
                    # TOTAL pode ter valores maiores (soma de todas as disciplinas)
                    is_total = titulo.upper() == 'TOTAL'
                    max_faltas = 200 if is_total else 20
                    faltas = val if val <= max_faltas else 0
                except:
                    faltas = 0
        if idx_freq is not None:
            # CORREÇÃO: O número também vem ANTES de "Frequência (%)"
            n = None

            # Primeiro tenta a linha ANTERIOR
            if idx_freq > i+1:
                v = linhas[idx_freq - 1].strip().replace('%', '').replace(',', '.')
                if re.fullmatch(r"\d+(?:\.\d+)?", v):
                    n = v

            # Fallback: proximidade padrão
            if n is None:
                n = num_mais_proximo(idx_freq, i+1, j, aceitar_decimal=True)

            if n:
                try:
                    f = float(n.replace(',', '.'))
                    if 0 <= f <= 100:
                        freq = f
                except:
                    pass
        # correção de inversão: se faltas parece frequência e freq parece faltas
        if (faltas is not None and freq is not None) and (faltas > 50 and freq <= 10):
            faltas, freq = int(freq), float(faltas)

        # sanear faixas
        if faltas is None:
            faltas = 0
        if freq is None:
            freq = 100.0
        faltas = max(0, min(faltas, 60))
        freq = max(0.0, min(freq, 100.0))

        # MUDANÇA: Adiciona TODAS as ocorrências, sem verificar duplicatas
        dados_list.append({
            'disciplina': limpar_texto(titulo),
            'total_faltas': max(0, min(faltas, 200)),
            'total_aulas': 60,
            'percentual': max(0.0, min(freq, 100.0))
        })

        i = j

    # DEBUG: Conta duplicatas
    print("\n🔍 DEBUG _parse_frequencia_bs:")
    print(f"  Total registros: {len(dados_list)}")
    from collections import Counter
    disc_nomes = [d['disciplina'] for d in dados_list]
    contador = Counter(disc_nomes)
    duplicatas = {nome: count for nome, count in contador.items() if count > 1}
    if duplicatas:
        print("  ⚠️ DUPLICATAS ENCONTRADAS:")
        for nome, count in duplicatas.items():
            print(f"    • {nome}: {count}x")
    else:
        print("  ✅ Sem duplicatas")

    return dados_list

def _parse_notas_bs(html):
    """Parse notas usando BeautifulSoup - universal para todos os cursos (VA1-3 e Np1-7)"""
    linhas = _parse_text_nodes(html)
    dados = []  # MUDANÇA: Lista para manter duplicatas

    # DEBUG: Log primeiras linhas (comentado para produção)
    # log('info', f"🔍 [DEBUG NOTAS] Total de linhas extraídas: {len(linhas)}")
    # log('info', f"🔍 [DEBUG NOTAS] Primeiras 150 linhas:")
    # for idx, linha in enumerate(linhas[:150]):
    #     log('info', f"  {idx:3d}: {linha[:80]}")

    # Padrão para VA (ex: "1ª Verificação", "2ª Verificação")
    pad_va = re.compile(r'(\d{1,2}/\d{1,2}/\d{4}).*?(\d)[ªaº]?\s*Verificação', re.IGNORECASE)

    # Padrão para Np (ex: "Np1", "Np2", "Np3")
    pad_np = re.compile(r'Np(\d+)', re.IGNORECASE)

    # NOVO: Padrão genérico para avaliações personalizadas (ex: "05/11/2025 - Informática Médica Nota Final")
    pad_generico = re.compile(r'(\d{1,2}/\d{1,2}/\d{4})\s*-\s*(.+)', re.IGNORECASE)

    i = 0
    while i < len(linhas):
        # Tenta padrão VA primeiro, depois Np, depois genérico
        m_va = pad_va.search(linhas[i])
        m_np = pad_np.search(linhas[i])
        m_gen = pad_generico.search(linhas[i]) if not m_va and not m_np else None

        if m_va or m_np or m_gen:
            # Determina qual sistema de avaliação e EXTRAI A DATA
            data_avaliacao = None
            num_avaliacao = 0
            nome_avaliacao_original = linhas[i].strip()  # Guarda o nome completo

            if m_va:
                num_avaliacao = int(m_va.group(2))
                tipo_avaliacao = 'va'
                data_avaliacao = m_va.group(1)  # Extrai data
            elif m_np:
                num_avaliacao = int(m_np.group(1))
                tipo_avaliacao = 'np'
                # Para Np, busca data no formato "DD/MM/YYYY - Np"
                m_data = re.search(r'(\d{1,2}/\d{1,2}/\d{4})', linhas[i])
                if m_data:
                    data_avaliacao = m_data.group(1)
            else:  # m_gen
                # Avaliação genérica (Tutoria, Informática Médica, etc.)
                data_avaliacao = m_gen.group(1)
                nome_avaliacao_original = m_gen.group(2).strip()
                tipo_avaliacao = 'generico'
                num_avaliacao = 1  # Usa 1 como padrão para avaliações genéricas

            # Busca disciplina nas linhas anteriores
            disc = None
            for j in range(i-1, max(0, i-5), -1):
                if eh_nome_disciplina_valido(linhas[j]):
                    disc = limpar_texto(linhas[j]); break
            if not disc:
                i += 1; continue

            # Busca nota nas linhas seguintes
            nota = None
            for k in range(i+1, min(i+6, len(linhas))):
                ln = linhas[k].strip()
                if re.fullmatch(r'\d{1,3}', ln):
                    val = int(ln);
                    if 0 <= val <= 100:
                        nota = val; break

            # Fallback: busca na mesma linha
            if nota is None:
                parts = linhas[i].split()
                for p in reversed(parts):
                    if re.fullmatch(r'\d{1,3}', p):
                        val = int(p);
                        if 0 <= val <= 100:
                            nota = val; break

            if nota is not None:
                # Converter apenas se nota estiver na escala 0-100
                conv = float(nota) if nota <= 10 else round(nota/10.0, 1)

                # MUDANÇA: Agrupa por disciplina - procura ou cria registro
                disc_record = None
                for d in dados:
                    if d['disciplina'] == disc:
                        disc_record = d
                        break

                if disc_record is None:
                    # Cria novo registro para essa disciplina
                    disc_record = {
                        'disciplina': disc,
                        'avaliacoes': []  # Lista de todas as avaliações
                    }
                    dados.append(disc_record)

                # Adiciona esta avaliação à lista
                disc_record['avaliacoes'].append({
                    'nome': nome_avaliacao_original,
                    'data': data_avaliacao if data_avaliacao else '',
                    'nota': conv
                })

        i += 1

    # MUDANÇA: Converte para formato do banco
    # Cada disciplina = 1 registro com TODAS as avaliações
    resultado = []
    for d in dados:
        avaliacoes = d.get('avaliacoes', [])

        # Calcula média de todas as avaliações
        if avaliacoes:
            notas_valores = [av['nota'] for av in avaliacoes]
            media = round(sum(notas_valores) / len(notas_valores), 1)
        else:
            media = 0.0

        resultado_item = {
            'disciplina': d['disciplina'],
            'avaliacoes': avaliacoes,  # TODAS as avaliações com nome, data e nota
            'va1': 0.0,  # Não usa mais VA1/VA2/VA3
            'va2': 0.0,
            'va3': 0.0,
            'media': media,
            'situacao': 'Cursando'
        }

        resultado.append(resultado_item)

    # DEBUG: Mostra disciplinas e suas avaliações
    print("\n🔍 DEBUG _parse_notas_bs:")
    print(f"  Total disciplinas: {len(resultado)}")
    for r in resultado:
        print(f"  📚 {r['disciplina']}: {len(r['avaliacoes'])} avaliações")
        for av in r['avaliacoes'][:5]:  # Mostra até 5 avaliações
            print(f"      • {av['nome'][:50]} = {av['nota']}")

    return resultado

def _parse_horarios_bs(html):
    """
    Extrai horários de aula do HTML usando BeautifulSoup.
    Estrutura esperada:
    - Dia da Semana (Segunda-Feira, Terça-Feira, etc.)
    - Disciplina
    - Local (BLOCO X - Xº PISO - SALA XXX)
    - Horário (HH:MM - HH:MM)
    """
    log('info', "=== PARSE HORÁRIOS BS ===")

    # DEBUG - Mostra conteúdo capturado
    print("\n" + "="*80)
    print("HTML HORÁRIOS - TEXTO EXTRAÍDO:")
    print("="*80)
    linhas = _parse_text_nodes(html)
    for idx, linha in enumerate(linhas[:100]):  # Mostra primeiras 100 linhas
        print(f"{idx:3d}: {linha}")
    print("="*80 + "\n")

    horarios = []

    # Mapeamento de dias da semana
    mapa_dia = {
        'SEGUNDA': 1, 'SEGUNDA-FEIRA': 1,
        'TERCA': 2, 'TERÇA': 2, 'TERÇA-FEIRA': 2, 'TERCA-FEIRA': 2,
        'QUARTA': 3, 'QUARTA-FEIRA': 3,
        'QUINTA': 4, 'QUINTA-FEIRA': 4,
        'SEXTA': 5, 'SEXTA-FEIRA': 5,
        'SABADO': 6, 'SÁBADO': 6, 'SÁBADO-FEIRA': 6, 'SABADO-FEIRA': 6,
    }

    # Padrão para detectar dias da semana
    pad_dia = re.compile(r'^(SEGUNDA|TERCA|TERÇA|QUARTA|QUINTA|SEXTA|SABADO|SÁBADO)(?:[-– ]?FEIRA)?$', re.IGNORECASE)

    def eh_local(texto):
        t = texto.upper()
        return 'BLOCO' in t or 'SALA' in t or 'PISO' in t

    # Processa linha por linha
    dia_atual = None
    dia_nome_atual = None
    disciplina_atual = None
    local_atual = ""

    i = 0
    while i < len(linhas):
        linha = linhas[i].strip()
        linha_upper = linha.upper()

        # Detecta dia da semana
        m = pad_dia.match(linha_upper)
        if m:
            nome_raw = m.group(1).upper()
            nome_key = nome_raw.replace('Ç','C').replace('Á','A')
            dia_atual = mapa_dia.get(nome_key, 0)
            dia_nome_atual = DIAS_NOMES.get(dia_atual, f"Dia {dia_atual}")
            log('debug', f"📅 Dia encontrado: {dia_nome_atual}")
            i += 1
            continue

        # Se não tem dia definido ainda, pula
        if dia_atual is None:
            i += 1
            continue

        # Detecta disciplina
        if eh_nome_disciplina_valido(linha):
            disciplina_atual = limpar_texto(linha)
            local_atual = ""
            log('debug', f"   📖 Disciplina: {disciplina_atual}")
            i += 1
            continue

        # Detecta local
        if eh_local(linha):
            local_atual = linha
            log('debug', f"   📍 Local: {local_atual}")
            i += 1
            continue

        # Detecta horário (padrão HH:MM - HH:MM)
        match_horario = re.match(r'^(\d{1,2}:\d{2})\s*[-–]\s*(\d{1,2}:\d{2})$', linha)
        if match_horario and disciplina_atual:
            h_inicio, h_fim = match_horario.group(1), match_horario.group(2)

            # Verifica se já existe (evita duplicatas)
            existe = any(
                h['dia_semana'] == dia_atual and
                h['horario_inicio'] == h_inicio and
                h['horario_fim'] == h_fim and
                h['disciplina'] == disciplina_atual
                for h in horarios
            )

            if not existe:
                horarios.append({
                    'dia_semana': dia_atual,
                    'dia_nome': dia_nome_atual,
                    'disciplina': disciplina_atual,
                    'horario_inicio': h_inicio,
                    'horario_fim': h_fim,
                    'local': local_atual,
                    'professor': ''
                })
                log('ok', f"   ✅ [{dia_nome_atual}] {disciplina_atual[:35]}... {h_inicio}-{h_fim}")

        i += 1

    # Ordena por dia e horário
    horarios.sort(key=lambda x: (x['dia_semana'], x['horario_inicio']))

    # Log resumo
    log('info', f"Total de horários extraídos: {len(horarios)}")
    for dia in range(1, 7):
        aulas_dia = [h for h in horarios if h['dia_semana'] == dia]
        if aulas_dia:
            dia_nome = DIAS_NOMES.get(dia, f"Dia {dia}")
            log('info', f"  📅 {dia_nome}: {len(aulas_dia)} aulas")

    return horarios

def sincronizar_dados_lyceum_v3(user_id, matricula, cpf, forcar_atualizacao=False):
    log('info', "=== LYCEUM SCRAPER V3 (HÍBRIDO) ===")
    if not forcar_atualizacao and usuario_tem_cache_lyceum(user_id):
        ultima = obter_ultima_sincronizacao_lyceum(user_id)
        if ultima:
            log('ok', f"Cache válido: {ultima.strftime('%d/%m/%Y %H:%M')}")
            return
    opts = webdriver.ChromeOptions()
    opts.add_argument("--headless=new"); opts.add_argument("--no-sandbox"); opts.add_argument("--disable-dev-shm-usage"); opts.add_argument("--disable-gpu"); opts.add_argument("--window-size=1920x1080")
    driver = None
    try:
        from typing import Any
        svc: Any = Service(ChromeDriverManager().install())
        driver = webdriver.Chrome(service=svc, options=opts)
        driver.set_page_load_timeout(120); driver.implicitly_wait(20)
        if not login_lyceum(driver, matricula, cpf):
            log('erro', "Login falhou"); return
        sess = _build_session_from_driver(driver)
        h_disc = _fetch_hybrid("https://portal.unievangelica.edu.br/aluno/#/home/disciplinas", driver, sess, 6, ["Disciplinas"])
        disciplinas = _parse_disciplinas_bs(h_disc)
        h_freq = _fetch_hybrid("https://portal.unievangelica.edu.br/aluno/#/home/frequencia", driver, sess, 6, ["Frequência"])
        faltas = _parse_frequencia_bs(h_freq)
        h_not = _fetch_hybrid("https://portal.unievangelica.edu.br/aluno/#/home/boletim/notas", driver, sess, 6, ["Notas"])
        notas = _parse_notas_bs(h_not)

        # Extração de horários usando abordagem híbrida
        log('info', "=== EXTRAINDO HORÁRIOS (HÍBRIDO) ===")
        h_aulas = _fetch_hybrid("https://portal.unievangelica.edu.br/aluno/#/home/aulas", driver, sess, 10, ["Horário", "Segunda", "Terça"])
        horarios = _parse_horarios_bs(h_aulas)

        # Se não encontrou horários suficientes, tenta Selenium direto
        if len(horarios) < 3:
            log('aviso', f"Poucos horários encontrados ({len(horarios)}), tentando Selenium...")
            horarios = extrair_horarios_v4(driver)

        # Extração de calendário usando método RÁPIDO (1 acesso)
        log('info', "=== EXTRAINDO CALENDÁRIO (RÁPIDO) ===")
        calendario = extrair_calendario_html_completo(driver)
        # validação simples
        log('info', f"Contagens: disciplinas={len(disciplinas)} faltas={len(faltas)} notas={len(notas)} eventos={len(calendario)}")
        salvar_dados_lyceum(user_id, notas, faltas, horarios, disciplinas, calendario)
        log('ok', "LYCEUM V3 concluído")
    except Exception as e:
        log('erro', f"Erro V3: {e}"); traceback.print_exc()
    finally:
        if driver:
            driver.quit(); log('info', "Driver encerrado")
