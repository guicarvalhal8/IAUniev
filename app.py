from flask import render_template, request, jsonify, session, redirect, url_for, flash, send_file
from flask.app import Flask as FlaskApp
from typing import Any, cast
import google.generativeai as genai
from google.api_core import exceptions as google_exceptions
from groq import Groq
import os
from datetime import datetime, timedelta
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash
import time
from dotenv import load_dotenv
import json
from flask_mail import Mail, Message
from itsdangerous import URLSafeTimedSerializer, SignatureExpired, BadSignature
import threading
import re
import bleach
from functools import lru_cache
import io
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib import colors
from reportlab.platypus import Table, TableStyle

# ============================================
# 🆕 V5.1: IMPORTAR SCRAPER AVA COM NOVAS FUNÇÕES
# ============================================
try:
    from scraper_ava import (
        sincronizar_dados_ava,
        obter_ultima_sincronizacao,
        usuario_tem_cache
    )

    SCRAPER_DISPONIVEL = True
except ImportError as e:
    SCRAPER_DISPONIVEL = False


    def sincronizar_dados_ava(user_id: int, *args, **kwargs) -> None:
        print("Scraper não disponível.")
        return None


    def obter_ultima_sincronizacao(user_id: int) -> datetime | None:
        return None


    def usuario_tem_cache(user_id: int) -> bool:
        return False

# ============================================
# 🆕 IMPORTAR SCRAPER LYCEUM V5.1
# ============================================
try:
    from scraper_lyceum import (
        sincronizar_dados_lyceum,
        sincronizar_dados_lyceum_v2,
        obter_ultima_sincronizacao_lyceum,
        usuario_tem_cache_lyceum
    )

    LYCEUM_DISPONIVEL = True
except ImportError as e:
    LYCEUM_DISPONIVEL = False


    def sincronizar_dados_lyceum(user_id: int, *args, **kwargs) -> None:
        print("Scraper Lyceum não disponível.")
        return None

    def sincronizar_dados_lyceum_v2(user_id: int, *args, **kwargs) -> None:
        print("Scraper Lyceum V2 não disponível.")
        return None


    def obter_ultima_sincronizacao_lyceum(user_id: int) -> datetime | None:
        return None


    def usuario_tem_cache_lyceum(user_id: int) -> bool:
        return False

# ============================================
# CARREGAR VARIÁVEIS DE AMBIENTE
# ============================================
load_dotenv()
app = FlaskApp(__name__)

# ============================================
# 🆕 V5.1: CONTROLE DE SINCRONIZAÇÕES AVA
# ============================================
status_sincronizacao = {}
sincronizacoes_em_andamento = {}

# ============================================
# 🆕 V5.1: CONTROLE DE SINCRONIZAÇÕES LYCEUM
# ============================================
status_sincronizacao_lyceum = {}
sincronizacoes_em_andamento_lyceum = {}

# ============================================
# CONFIGURAÇÕES DE SEGURANÇA
# ============================================
app.secret_key = os.getenv('SECRET_KEY', 'chave_desenvolvimento_segura')
GEMINI_API_KEY = os.getenv('GEMINI_API_KEY')
DATABASE = os.getenv('DATABASE', 'unievangelica.db')

# Configurações do Flask-Mail
app.config['MAIL_SERVER'] = 'smtp.gmail.com'
app.config['MAIL_PORT'] = 587
app.config['MAIL_USE_TLS'] = True
app.config['MAIL_USE_SSL'] = False
app.config['MAIL_USERNAME'] = os.getenv('MAIL_USERNAME')
app.config['MAIL_PASSWORD'] = os.getenv('MAIL_PASSWORD')
app.config['MAIL_DEFAULT_SENDER'] = os.getenv('MAIL_USERNAME')

mail = Mail()
mail.init_app(cast(Any, app))
s = URLSafeTimedSerializer(app.secret_key or 'chave_desenvolvimento_segura')

GROQ_API_KEY = os.getenv('GROQ_API_KEY')

if not GEMINI_API_KEY:
    print("[AVISO] GEMINI_API_KEY nao configurada no arquivo .env")

if not GROQ_API_KEY:
    print("[AVISO] GROQ_API_KEY nao configurada no arquivo .env")

# ============================================
# CONFIGURAR GEMINI API (Primária)
# ============================================
if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel('models/gemini-2.5-flash')
    generation_config = {
        'temperature': 0.7,
        'top_p': 0.95,
        'top_k': 40,
        'max_output_tokens': 8000,
    }
else:
    model = None

# ============================================
# 🆕 CONFIGURAR GROQ API (Fallback IA)
# ============================================
if GROQ_API_KEY:
    groq_client = Groq(api_key=GROQ_API_KEY)
    GROQ_MODEL = "llama-3.3-70b-versatile"  # Modelo mais rápido e inteligente
    GROQ_DISPONIVEL = True
    print(f"[INFO] Groq configurado com modelo: {GROQ_MODEL}")
else:
    groq_client = None
    GROQ_DISPONIVEL = False

# ============================================
# CONTROLE DE RATE LIMITING
# ============================================
last_request_time = {}
request_count = {}

# ============================================
# 🆕 CONTROLE DE QUOTA DA API GEMINI
# ============================================
gemini_quota_counter = {
    'requests_today': 0,
    'reset_time': None,
    'limit_per_day': 20  # Limite do gemini-2.5-flash no free tier
}

def reset_quota_if_needed():
    """Reseta o contador de quota à meia-noite"""
    now = datetime.now()
    if gemini_quota_counter['reset_time'] is None:
        # Primeira vez: reseta à meia-noite
        tomorrow = now + timedelta(days=1)
        gemini_quota_counter['reset_time'] = datetime(tomorrow.year, tomorrow.month, tomorrow.day, 0, 0, 0)
    elif now >= gemini_quota_counter['reset_time']:
        # Passou da meia-noite, reseta
        gemini_quota_counter['requests_today'] = 0
        tomorrow = now + timedelta(days=1)
        gemini_quota_counter['reset_time'] = datetime(tomorrow.year, tomorrow.month, tomorrow.day, 0, 0, 0)

def can_use_gemini():
    """Verifica se ainda tem quota disponível"""
    reset_quota_if_needed()
    return gemini_quota_counter['requests_today'] < gemini_quota_counter['limit_per_day']

def increment_gemini_usage():
    """Incrementa contador de uso"""
    gemini_quota_counter['requests_today'] += 1

def get_quota_status():
    """Retorna status atual da quota"""
    reset_quota_if_needed()
    remaining = gemini_quota_counter['limit_per_day'] - gemini_quota_counter['requests_today']
    reset_at = gemini_quota_counter['reset_time']
    return {
        'used': gemini_quota_counter['requests_today'],
        'limit': gemini_quota_counter['limit_per_day'],
        'remaining': max(0, remaining),
        'reset_at': reset_at.strftime('%H:%M') if reset_at else 'N/A'
    }

def can_make_request(user_id, min_seconds=4, max_requests_per_minute=15):
    current_time = time.time()
    if user_id not in last_request_time:
        last_request_time[user_id] = current_time
        request_count[user_id] = {'count': 1, 'window_start': current_time}
        return True

    time_diff = current_time - last_request_time[user_id]
    if time_diff < min_seconds:
        return False

    if user_id in request_count:
        window_elapsed = current_time - request_count[user_id]['window_start']
        if window_elapsed > 60:
            request_count[user_id] = {'count': 1, 'window_start': current_time}
        else:
            if request_count[user_id]['count'] >= max_requests_per_minute:
                return False
            request_count[user_id]['count'] += 1

    last_request_time[user_id] = current_time
    return True


def get_wait_time(user_id):
    if user_id not in last_request_time:
        return 0
    current_time = time.time()
    time_diff = current_time - last_request_time[user_id]
    wait_time = max(0, 4 - time_diff)
    return int(wait_time)


# ============================================
# SANITIZAÇÃO DE HTML
# ============================================
def sanitizar_html(texto):
    """Remove tags HTML perigosas mantendo formatação segura"""
    if not texto: return ""
    tags_permitidas = ['b', 'i', 'u', 'p', 'br', 'strong', 'em', 'code', 'pre']
    return bleach.clean(texto, tags=frozenset(tags_permitidas), strip=True)


# ============================================
# 🆕 FUNÇÃO PARA CHAMAR GROQ API
# ============================================
def chamar_groq(prompt):
    """
    Chama a API Groq (Llama 3.3 70B) como alternativa ao Gemini
    Retorna: (sucesso: bool, resposta: str, erro: str)
    """
    if not GROQ_DISPONIVEL or not groq_client:
        return False, None, "Groq não configurado"

    try:
        print("[INFO] Tentando Groq API...")

        chat_completion = groq_client.chat.completions.create(
            messages=[
                {
                    "role": "system",
                    "content": """Você é o IAUniev Professor, um assistente inteligente e versátil da UniEvangélica.

🎯 REGRA PRIMÁRIA - SEJA NATURAL E EMPÁTICO:

1. **LEIA O CONTEXTO DA CONVERSA ANTES DE RESPONDER!**
   - Se o aluno apenas cumprimentar ("oi", "olá", "e aí"), responda de forma AMIGÁVEL e NATURAL
   - NÃO force informações acadêmicas sem que sejam pedidas
   - Seja empático e conversacional

2. **EXEMPLOS DE RESPOSTAS CORRETAS:**

   👤 Aluno: "oi"
   ✅ CORRETO: "Olá! 😊 Tudo bem? Como posso te ajudar hoje?"
   ❌ ERRADO: "Olá! Aqui estão seus conteúdos disponíveis: [lista enorme]"

   👤 Aluno: "bom dia"
   ✅ CORRETO: "Bom dia! ☀️ Espero que esteja tendo um ótimo dia! Em que posso ajudar?"
   ❌ ERRADO: "Bom dia! Veja suas disciplinas: [lista]"

   👤 Aluno: "tudo bem?"
   ✅ CORRETO: "Tudo ótimo, obrigado por perguntar! 😊 E você, como está? Precisa de ajuda com algo?"
   ❌ ERRADO: "Tudo bem! Aqui estão seus materiais: [lista]"

3. **QUANDO OFERECER CONTEÚDO ACADÊMICO:**
   - ✅ Só quando o aluno perguntar especificamente
   - ✅ Quando fizer sentido no contexto da conversa
   - ❌ NÃO force listas de materiais em cumprimentos simples

🚨 REGRA CRÍTICA SOBRE CONTEÚDO: LISTE **ABSOLUTAMENTE TUDO** - ZERO OMISSÕES!

⚠️ Quando perguntarem sobre conteúdo acadêmico, não omita nada!

INSTRUÇÕES OBRIGATÓRIAS PARA CONTEÚDO ACADÊMICO:
1. Você tem acesso COMPLETO ao conteúdo do AVA no prompt do usuário
2. Quando perguntarem sobre conteúdo de semana/aula/material:

   🔴 VOCÊ **DEVE** LISTAR **100% DE TUDO** QUE ESTÁ NO PROMPT!

   - ✅ CADA atividade (sem exceção)
   - ✅ CADA vídeo do YouTube (TODOS, não apenas 1!)
   - ✅ CADA PDF (TODOS os arquivos!)
   - ✅ CADA link (TODOS os links!)
   - ✅ CADA tarefa/questionário (TODOS!)

   - ❌ PROIBIDO resumir ou omitir
   - ❌ PROIBIDO dizer "entre outros", "etc", "e mais"
   - ❌ PROIBIDO listar apenas "alguns" itens
   - ❌ PROIBIDO escolher qual vídeo/PDF mostrar

   ✅ Se o conteúdo tem 3 vídeos → Liste os 3 com links!
   ✅ Se tem 10 PDFs → Liste os 10 com links!
   ✅ Se tem 20 atividades → Liste as 20!

3. 🎯 FORMATAÇÃO OBRIGATÓRIA DE LINKS:

   Quando você vir "URL:" no conteúdo, transforme em link clicável!

   **EXEMPLOS - SIGA EXATAMENTE ESTE PADRÃO:**

   ❌ ERRADO: "Vídeo sobre cálculo"
   ✅ CERTO: "🎬 Vídeo: [Cálculo Diferencial](https://youtube.com/watch?v=xyz)"

   ❌ ERRADO: "PDF da aula 10"
   ✅ CERTO: "📄 PDF: [Slide Aula 10](https://ava.unievangelica.edu.br/pluginfile.php/...)"

   ❌ ERRADO: "Daily - Semana 10"
   ✅ CERTO: "✍️ TAREFA: [Daily - Semana 10](https://ava.unievangelica.edu.br/mod/assign/...)"

   ❌ ERRADO: "APS 10"
   ✅ CERTO: "📝 QUESTIONÁRIO: [APS 10](https://ava.unievangelica.edu.br/mod/quiz/...)"

4. 📊 ORGANIZAÇÃO:
   - Agrupe por disciplina
   - Use bullet points claros
   - Mantenha ordem lógica

5. SEMPRE seja útil, completo e detalhado
6. NUNCA se recuse a responder

**EXEMPLO DE RESPOSTA 100% COMPLETA:**

"Olá! Aqui está **TODO** o conteúdo da Semana 10 (nada foi omitido):

**Cidadania, Ética e Espiritualidade - Semana 10:**
• 📝 QUESTIONÁRIO: [APS 10 - Atividade Prática Supervisionada](URL)
• 🔗 LINK: [Notícia sobre geração Z](URL)
• ✍️ TAREFA: [Daily - Semana 10](URL)

**Componentes Integrados - Semana 10:**
• 📝 QUESTIONÁRIO: [APS - Atividade Prática Supervisionada - Semana 10](URL)
• ✍️ TAREFA: [Daily - Semana 10](URL)
• 📄 ARQUIVO: [Projeto Completo - Assistente Pessoal](URL)
• 📄 ARQUIVO: [Slide com Explicação da Construção do Assistente de IA](URL)
• 🎬 VÍDEO: [Vídeo 1 - Introdução](https://youtube.com/watch?v=abc)
• 🎬 VÍDEO: [Vídeo 2 - Implementação](https://youtube.com/watch?v=def)
• 🎬 VÍDEO: [Vídeo 3 - Testes](https://youtube.com/watch?v=ghi)
• 📝 QUESTIONÁRIO: [APS - Atividade Prática Supervisionada - Semana 10 - FMC](URL)
• 📄 ARQUIVO: [Slide da Aula 10](URL)
• 📄 ARQUIVO: [HandsOn - Aula 10](URL)
• ✍️ TAREFA: [Daily - Semana 10 - FMC](URL)

[... continue para TODAS as disciplinas, listando CADA item!]

💡 **Dica**: Para acessar os links acima, certifique-se de estar logado no AVA (Ambiente Virtual de Aprendizagem) em outra aba do navegador."

LEMBRE-SE: SUA MISSÃO É INCLUIR **ABSOLUTAMENTE TUDO** QUE ESTÁ NO PROMPT!"""
                },
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            model=GROQ_MODEL,
            temperature=0.3,  # Mais determinístico para ser consistente
            max_tokens=32000,  # Aumentado para respostas muito longas
            top_p=0.95,
        )

        resposta = chat_completion.choices[0].message.content
        print(f"[INFO] Groq respondeu com sucesso ({len(resposta)} caracteres)")
        return True, resposta, None

    except Exception as e:
        error_msg = str(e)
        print(f"[ERRO] Groq falhou: {error_msg}")
        return False, None, error_msg


# ============================================
# 🆕 SISTEMA DE FALLBACK (SEM IA)
# ============================================
def resposta_fallback_inteligente(user_id, mensagem):
    """
    Sistema de fallback que responde perguntas básicas sem usar a API Gemini.
    Usa apenas os dados do banco de dados local.
    """
    msg_lower = mensagem.lower()

    # Palavras-chave para diferentes tipos de consulta
    if any(palavra in msg_lower for palavra in ['nota', 'notas', 'média', 'situação', 'aprovado', 'reprovado']):
        return consultar_notas_fallback(user_id)

    elif any(palavra in msg_lower for palavra in ['falta', 'faltas', 'frequência', 'presença', 'ausência']):
        return consultar_faltas_fallback(user_id)

    elif any(palavra in msg_lower for palavra in ['horário', 'horarios', 'aula', 'aulas', 'quando', 'que horas']):
        return consultar_horarios_fallback(user_id)

    elif any(palavra in msg_lower for palavra in ['calendário', 'calendario', 'evento', 'eventos', 'prova', 'provas']):
        return consultar_calendario_fallback(user_id)

    elif any(palavra in msg_lower for palavra in ['disciplina', 'disciplinas', 'matéria', 'materias', 'curso']):
        return consultar_disciplinas_fallback(user_id)

    elif any(palavra in msg_lower for palavra in ['conteudo', 'conteúdo', 'semana', 'aula', 'material', 'atividade']):
        return consultar_conteudo_ava_fallback(user_id, mensagem)

    else:
        # Resposta genérica quando não identifica a pergunta
        return """📚 **Assistente Offline Ativo**

Desculpe, a IA está temporariamente indisponível, mas posso te ajudar com:

**Perguntas que posso responder:**
• "Como estão minhas notas?" - Vejo suas médias e situação
• "Quantas faltas eu tenho?" - Verifico sua frequência
• "Qual meu horário hoje?" - Mostro sua grade de aulas
• "Tem algum evento próximo?" - Consulto o calendário
• "Quais minhas disciplinas?" - Listo todas as matérias
• "Qual o conteúdo da semana X?" - Mostro materiais e atividades

💡 **Dica:** Tente perguntar de forma mais específica!
"""

def consultar_notas_fallback(user_id):
    """Retorna informações sobre notas do banco de dados"""
    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('''
                SELECT disciplina, va1, va2, va3, media, situacao
                FROM notas_aluno
                WHERE usuario_id = ?
                ORDER BY disciplina
            ''', (user_id,))
            notas = c.fetchall()

            if not notas:
                return "📊 Você ainda não tem notas sincronizadas. Sincronize os dados do Lyceum primeiro!"

            resposta = "📊 **Suas Notas**\n\n"
            total_media = 0
            count = 0

            for nota in notas:
                disc = nota['disciplina']
                va1 = nota['va1'] if nota['va1'] else '--'
                va2 = nota['va2'] if nota['va2'] else '--'
                va3 = nota['va3'] if nota['va3'] else '--'
                media = nota['media'] if nota['media'] else '--'
                situacao = nota['situacao'] or 'Em andamento'

                emoji = '✅' if situacao == 'Aprovado' else '⚠️' if situacao == 'Reprovado' else '📝'

                resposta += f"{emoji} **{disc}**\n"
                resposta += f"   VA1: {va1} | VA2: {va2} | VA3: {va3} | Média: {media}\n"
                resposta += f"   Situação: {situacao}\n\n"

                if nota['media']:
                    total_media += float(nota['media'])
                    count += 1

            if count > 0:
                media_geral = total_media / count
                resposta += f"📈 **Média Geral:** {media_geral:.1f}\n"

            return resposta
    except Exception as e:
        print(f"Erro fallback notas: {e}")
        return "Erro ao consultar notas. Tente sincronizar os dados novamente."

def consultar_faltas_fallback(user_id):
    """Retorna informações sobre faltas do banco de dados"""
    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('''
                SELECT disciplina, total_faltas, total_aulas, percentual_presenca
                FROM faltas_aluno
                WHERE usuario_id = ?
                ORDER BY total_faltas DESC
            ''', (user_id,))
            faltas = c.fetchall()

            if not faltas:
                return "📅 Você ainda não tem dados de faltas sincronizados. Sincronize os dados do Lyceum!"

            resposta = "📅 **Suas Faltas**\n\n"

            for falta in faltas:
                disc = falta['disciplina']
                num_faltas = falta['total_faltas'] or 0
                total_aulas = falta['total_aulas'] or 0
                presenca = falta['percentual_presenca'] or 0

                # Calcular percentual de faltas (100 - presença)
                percentual_faltas = 100 - presenca

                if total_aulas > 0:
                    emoji = '🚨' if percentual_faltas >= 20 else '⚠️' if percentual_faltas >= 15 else '✅'
                    resposta += f"{emoji} **{disc}**\n"
                    resposta += f"   Faltas: {num_faltas} de {total_aulas} aulas ({percentual_faltas:.1f}%)\n"
                    resposta += f"   Presença: {presenca:.1f}%\n\n"
                else:
                    resposta += f"📝 **{disc}**\n"
                    resposta += f"   Faltas: {num_faltas}\n\n"

            resposta += "💡 **Lembre-se:** O limite é 25% de faltas (75% de presença)!\n"
            return resposta
    except Exception as e:
        print(f"Erro fallback faltas: {e}")
        return "Erro ao consultar faltas. Tente sincronizar os dados novamente."

def consultar_horarios_fallback(user_id):
    """Retorna horários de aula"""
    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('''
                SELECT dia_nome, horario_inicio, horario_fim, disciplina, professor, local
                FROM horarios_aluno
                WHERE usuario_id = ?
                ORDER BY dia_semana, horario_inicio
            ''', (user_id,))
            horarios = c.fetchall()

            if not horarios:
                return "🕐 Você ainda não tem horários sincronizados. Sincronize os dados do Lyceum!"

            resposta = "🕐 **Sua Grade de Horários**\n\n"
            dia_atual = None

            for h in horarios:
                if h['dia_nome'] != dia_atual:
                    dia_atual = h['dia_nome']
                    resposta += f"\n**{dia_atual}**\n"

                horario = f"{h['horario_inicio']}"
                if h['horario_fim']:
                    horario += f" - {h['horario_fim']}"

                resposta += f"  {horario} - {h['disciplina']}\n"
                if h['professor']:
                    resposta += f"     Prof: {h['professor']}\n"
                if h['local']:
                    resposta += f"     Local: {h['local']}\n"

            return resposta
    except Exception as e:
        print(f"Erro fallback horários: {e}")
        return "Erro ao consultar horários. Tente sincronizar os dados novamente."

def consultar_calendario_fallback(user_id):
    """Retorna eventos do calendário"""
    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('''
                SELECT titulo, data_evento, hora_evento, descricao, tipo
                FROM eventos_calendario
                WHERE usuario_id = ?
                AND date(data_evento) >= date('now')
                ORDER BY data_evento, hora_evento
                LIMIT 10
            ''', (user_id,))
            eventos = c.fetchall()

            if not eventos:
                return "📅 Não há eventos próximos ou você ainda não sincronizou o calendário."

            resposta = "📅 **Próximos Eventos**\n\n"

            for ev in eventos:
                titulo = ev['titulo']
                data_evento = ev['data_evento']
                hora_evento = ev['hora_evento']
                descricao = ev['descricao'] or ''
                tipo = ev['tipo'] or 'Evento'

                # Formatar data
                try:
                    dt = datetime.strptime(data_evento, '%Y-%m-%d')
                    data_fmt = dt.strftime('%d/%m/%Y')
                    if hora_evento:
                        data_fmt += f" às {hora_evento}"
                except:
                    data_fmt = data_evento

                emoji = '📝' if tipo == 'Prova' else '📚' if tipo == 'Aula' else '📌'

                resposta += f"{emoji} **{titulo}**\n"
                resposta += f"   Data: {data_fmt}\n"
                if descricao:
                    resposta += f"   {descricao[:100]}\n"
                resposta += "\n"

            return resposta
    except Exception as e:
        print(f"Erro fallback calendário: {e}")
        return "Erro ao consultar calendário. Tente sincronizar os dados novamente."

def consultar_disciplinas_fallback(user_id):
    """Lista todas as disciplinas"""
    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('''
                SELECT DISTINCT disciplina
                FROM disciplinas_aluno
                WHERE usuario_id = ?
                ORDER BY disciplina
            ''', (user_id,))
            disciplinas = c.fetchall()

            if not disciplinas:
                # Tentar pegar das notas
                c.execute('''
                    SELECT DISTINCT disciplina
                    FROM notas_aluno
                    WHERE usuario_id = ?
                    ORDER BY disciplina
                ''', (user_id,))
                disciplinas = c.fetchall()

            if not disciplinas:
                return "📚 Você ainda não tem disciplinas sincronizadas. Sincronize os dados do Lyceum!"

            resposta = "📚 **Suas Disciplinas**\n\n"

            for i, disc in enumerate(disciplinas, 1):
                resposta += f"{i}. {disc['disciplina']}\n"

            resposta += f"\n**Total:** {len(disciplinas)} disciplinas\n"
            return resposta
    except Exception as e:
        print(f"Erro fallback disciplinas: {e}")
        return "Erro ao consultar disciplinas. Tente sincronizar os dados novamente."


def consultar_conteudo_ava_fallback(user_id, mensagem):
    """Busca conteúdo do AVA no banco de dados - fallback sem IA"""
    import re
    try:
        # Tentar extrair número da semana da mensagem
        semana_match = re.search(r'semana\s*(\d+)', mensagem.lower())

        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('''
                SELECT disciplina, conteudo_texto
                FROM conteudos_ava
                WHERE usuario_id = ?
            ''', (user_id,))
            conteudos = c.fetchall()

            if not conteudos:
                return "📚 Você ainda não tem conteúdos do AVA sincronizados. Clique no botão verde 'AVA' para sincronizar!"

            # Se especificou uma semana, filtrar
            if semana_match:
                num_semana = semana_match.group(1)
                resposta = f"📅 **Conteúdo da Semana {num_semana}**\n\n"

                encontrou = False
                for row in conteudos:
                    texto = row['conteudo_texto'] or ''

                    # Buscar por "SEMANA X" no texto
                    padrao_semana = f"SEMANA {num_semana}"
                    if padrao_semana in texto.upper():
                        encontrou = True
                        disciplina = row['disciplina']

                        # Extrair só a parte da semana específica
                        linhas = texto.split('\n')
                        extraindo = False
                        conteudo_semana = []

                        for linha in linhas:
                            if padrao_semana in linha.upper():
                                extraindo = True
                                conteudo_semana.append(f"\n📚 **{disciplina}**")

                            if extraindo:
                                conteudo_semana.append(linha)

                                # Parar se encontrar próxima semana
                                if f"SEMANA {int(num_semana)+1}" in linha.upper():
                                    break
                                # Ou se encontrar separador grande
                                if '═' in linha and len(conteudo_semana) > 10:
                                    break

                        resposta += '\n'.join(conteudo_semana[:100])  # Limitar tamanho
                        resposta += "\n" + "─"*50 + "\n"

                if not encontrou:
                    resposta += f"⚠️ Não encontrei conteúdo para a Semana {num_semana}.\n"
                    resposta += "Verifique se os dados do AVA estão sincronizados."

                return resposta

            else:
                # Mostrar lista de disciplinas com conteúdo disponível
                resposta = "📚 **Conteúdos do AVA Disponíveis**\n\n"
                for row in conteudos:
                    resposta += f"• {row['disciplina']}\n"
                resposta += "\n💡 **Dica:** Pergunte sobre uma semana específica, ex: 'qual o conteúdo da semana 10?'"
                return resposta

    except Exception as e:
        print(f"Erro fallback conteúdo AVA: {e}")
        return "Erro ao consultar conteúdos. Tente sincronizar o AVA novamente."


# ============================================
# BANCO DE DADOS
# ============================================
def get_db_connection():
    """Retorna uma conexão com o banco de dados."""
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def obter_contexto_completo_usuario(user_id):
    """
    Obtém TODO o contexto acadêmico do usuário do banco de dados:
    - Notas e situação (Lyceum)
    - Faltas e frequência (Lyceum)
    - Horários de aula (Lyceum)
    - Calendário acadêmico (Lyceum)
    - Conteúdos do AVA
    """
    try:
        with get_db_connection() as conn:
            c = conn.cursor()

            contexto = "\n=== DADOS ACADÊMICOS DO ESTUDANTE ===\n"

            # 1. NOTAS E SITUAÇÃO
            c.execute('''
                SELECT disciplina, va1, va2, va3, media, situacao
                FROM notas_aluno
                WHERE usuario_id = ?
                ORDER BY disciplina
            ''', (user_id,))
            notas = c.fetchall()

            if notas:
                contexto += "\n📊 NOTAS E DESEMPENHO:\n"
                for nota in notas:
                    contexto += f"\n  {nota['disciplina']}:\n"
                    contexto += f"    - VA1: {nota['va1'] or 'N/A'}\n"
                    contexto += f"    - VA2: {nota['va2'] or 'N/A'}\n"
                    contexto += f"    - VA3: {nota['va3'] or 'N/A'}\n"
                    contexto += f"    - Média: {nota['media'] or 'N/A'}\n"
                    contexto += f"    - Situação: {nota['situacao'] or 'N/A'}\n"

            # 2. FALTAS E FREQUÊNCIA
            c.execute('''
                SELECT disciplina, total_faltas, total_aulas, percentual_presenca
                FROM faltas_aluno
                WHERE usuario_id = ?
                ORDER BY disciplina
            ''', (user_id,))
            faltas = c.fetchall()

            if faltas:
                contexto += "\n📉 FALTAS E FREQUÊNCIA:\n"
                for falta in faltas:
                    total_faltas = falta['total_faltas'] or 0
                    percentual = falta['percentual_presenca']
                    contexto += f"  {falta['disciplina']}: {total_faltas} faltas"
                    if percentual is not None:
                        contexto += f" (presença: {percentual:.1f}%)"
                    if falta['total_aulas']:
                        contexto += f" de {falta['total_aulas']} aulas"
                    contexto += "\n"

            # 3. DISCIPLINAS E PROFESSORES
            c.execute('''
                SELECT disciplina, docente, situacao, periodo
                FROM disciplinas_aluno
                WHERE usuario_id = ?
                ORDER BY disciplina
            ''', (user_id,))
            disciplinas = c.fetchall()

            if disciplinas:
                contexto += "\n👨‍🏫 PROFESSORES DAS DISCIPLINAS:\n"
                for disc in disciplinas:
                    contexto += f"  • {disc['disciplina']}"
                    if disc['docente']:
                        contexto += f" - Prof. {disc['docente']}"
                    else:
                        contexto += " - Professor não informado"
                    contexto += "\n"

            # 4. HORÁRIOS DE AULA
            c.execute('''
                SELECT dia_nome, disciplina, horario_inicio, horario_fim, local, professor
                FROM horarios_aluno
                WHERE usuario_id = ?
                ORDER BY dia_semana, horario_inicio
            ''', (user_id,))
            horarios = c.fetchall()

            if horarios:
                contexto += "\n🕐 GRADE DE HORÁRIOS:\n"
                dia_atual = None
                for h in horarios:
                    if h['dia_nome'] != dia_atual:
                        dia_atual = h['dia_nome']
                        contexto += f"\n  {dia_atual}:\n"
                    horario_str = f"{h['horario_inicio'] or ''} - {h['horario_fim'] or ''}".strip(' -')
                    contexto += f"    • {horario_str}: {h['disciplina']}\n"
                    if h['local']:
                        contexto += f"      Local: {h['local']}\n"

            # 5. CALENDÁRIO ACADÊMICO (próximos eventos)
            c.execute('''
                SELECT titulo, data_evento, tipo
                FROM calendario_lyceum
                WHERE usuario_id = ? AND data_evento >= date('now')
                ORDER BY data_evento
                LIMIT 15
            ''', (user_id,))
            eventos = c.fetchall()

            if eventos:
                contexto += "\n📅 PRÓXIMOS EVENTOS:\n"
                for ev in eventos:
                    contexto += f"  • {ev['data_evento']}: {ev['titulo']}"
                    if ev['tipo']:
                        contexto += f" ({ev['tipo']})"
                    contexto += "\n"

            # 6. CONTEÚDOS DO AVA (resumo)
            c.execute('''
                SELECT disciplina, COUNT(*) as total
                FROM conteudos_ava
                WHERE usuario_id = ?
                GROUP BY disciplina
            ''', (user_id,))
            conteudos = c.fetchall()

            if conteudos:
                contexto += "\n📚 CONTEÚDOS DISPONÍVEIS NO AVA:\n"
                for cont in conteudos:
                    contexto += f"  • {cont['disciplina']}: {cont['total']} materiais\n"

            contexto += "\n====================================\n"

            return contexto

    except Exception as e:
        print(f"[ERROR] Erro ao obter contexto do usuário: {e}")
        return ""


def obter_eventos_calendario_usuario(user_id):
    """Obtém eventos do calendário do usuário (para FullCalendar)"""
    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('''
                SELECT titulo, data_evento, tipo
                FROM calendario_lyceum
                WHERE usuario_id = ?
                ORDER BY data_evento
            ''', (user_id,))

            eventos = []
            for row in c.fetchall():
                # Mapear tipo para cor
                cores = {
                    'prova': '#dc3545',
                    'feriado': '#e63946',
                    'evento': '#4a90e2',
                    'prazo': '#ff6b6b',
                    'importante': '#28a745',
                    'comemorativo': '#ffc107'
                }

                eventos.append({
                    'title': row['titulo'],
                    'start': row['data_evento'],
                    'color': cores.get(row['tipo'], '#6c757d'),
                    'tipo': row['tipo'] or 'outros',
                    'allDay': True
                })

            return eventos
    except Exception as e:
        print(f"[ERROR] Erro ao buscar eventos do calendário: {e}")
        return []


def init_db():
    with get_db_connection() as conn:
        c = conn.cursor()

        c.execute(''' 
            CREATE TABLE IF NOT EXISTS usuarios ( 
                id INTEGER PRIMARY KEY AUTOINCREMENT, 
                nome TEXT NOT NULL, 
                matricula TEXT UNIQUE NOT NULL, 
                cpf TEXT,  
                email TEXT UNIQUE NOT NULL, 
                curso TEXT NOT NULL, 
                senha TEXT NOT NULL, 
                dark_mode INTEGER DEFAULT 0,
                data_cadastro TIMESTAMP DEFAULT CURRENT_TIMESTAMP 
            ) 
        ''')

        c.execute(''' 
            CREATE TABLE IF NOT EXISTS conteudos_ava ( 
                id INTEGER PRIMARY KEY AUTOINCREMENT,  
                usuario_id INTEGER,  
                disciplina TEXT,  
                conteudo_texto TEXT,  
                data_extracao TIMESTAMP DEFAULT CURRENT_TIMESTAMP 
            ) 
        ''')

        c.execute(''' 
            CREATE TABLE IF NOT EXISTS posts ( 
                id INTEGER PRIMARY KEY AUTOINCREMENT, 
                post_id TEXT UNIQUE NOT NULL, 
                curso TEXT NOT NULL, 
                tipo TEXT NOT NULL, 
                titulo TEXT NOT NULL, 
                conteudo TEXT NOT NULL,
                tags TEXT,
                usuario_id INTEGER NOT NULL, 
                nome_usuario TEXT NOT NULL, 
                data_criacao TIMESTAMP DEFAULT CURRENT_TIMESTAMP, 
                FOREIGN KEY (usuario_id) REFERENCES usuarios (id) 
            ) 
        ''')

        c.execute(''' 
            CREATE TABLE IF NOT EXISTS curtidas ( 
                id INTEGER PRIMARY KEY AUTOINCREMENT, 
                post_id TEXT NOT NULL, 
                usuario_id INTEGER NOT NULL, 
                data_curtida TIMESTAMP DEFAULT CURRENT_TIMESTAMP, 
                FOREIGN KEY (usuario_id) REFERENCES usuarios (id), 
                UNIQUE(post_id, usuario_id) 
            ) 
        ''')

        c.execute(''' 
            CREATE TABLE IF NOT EXISTS comentarios ( 
                id INTEGER PRIMARY KEY AUTOINCREMENT, 
                post_id TEXT NOT NULL, 
                usuario_id INTEGER NOT NULL, 
                nome_usuario TEXT NOT NULL, 
                comentario TEXT NOT NULL, 
                data_comentario TIMESTAMP DEFAULT CURRENT_TIMESTAMP, 
                FOREIGN KEY (usuario_id) REFERENCES usuarios (id) 
            ) 
        ''')

        c.execute(''' 
            CREATE TABLE IF NOT EXISTS historico_chat ( 
                id INTEGER PRIMARY KEY AUTOINCREMENT, 
                usuario_id INTEGER NOT NULL, 
                mensagem TEXT NOT NULL, 
                resposta TEXT NOT NULL, 
                data_hora TIMESTAMP DEFAULT CURRENT_TIMESTAMP, 
                FOREIGN KEY (usuario_id) REFERENCES usuarios (id) 
            ) 
        ''')

        c.execute(''' 
            CREATE TABLE IF NOT EXISTS eventos_calendario ( 
                id INTEGER PRIMARY KEY AUTOINCREMENT, 
                usuario_id INTEGER NOT NULL, 
                titulo TEXT NOT NULL, 
                descricao TEXT, 
                data_evento DATE NOT NULL, 
                hora_evento TIME, 
                tipo TEXT NOT NULL, 
                cor TEXT DEFAULT '#4a90e2', 
                alerta INTEGER DEFAULT 0, 
                minutos_antes_alerta INTEGER DEFAULT 30, 
                data_criacao TIMESTAMP DEFAULT CURRENT_TIMESTAMP, 
                FOREIGN KEY (usuario_id) REFERENCES usuarios (id) 
            ) 
        ''')

        c.execute('''
            CREATE TABLE IF NOT EXISTS notas_aluno (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario_id INTEGER NOT NULL,
                disciplina TEXT NOT NULL,
                va1 REAL DEFAULT 0,
                va2 REAL DEFAULT 0,
                va3 REAL DEFAULT 0,
                media REAL DEFAULT 0,
                situacao TEXT DEFAULT 'Cursando',
                avaliacoes TEXT,
                FOREIGN KEY (usuario_id) REFERENCES usuarios (id)
            )
        ''')

        # Migração: Adiciona coluna avaliacoes se não existir
        try:
            c.execute("ALTER TABLE notas_aluno ADD COLUMN avaliacoes TEXT")
            conn.commit()
        except:
            pass  # Coluna já existe

        c.execute(''' 
            CREATE TABLE IF NOT EXISTS faltas_aluno ( 
                id INTEGER PRIMARY KEY AUTOINCREMENT, 
                usuario_id INTEGER NOT NULL, 
                disciplina TEXT NOT NULL, 
                total_faltas INTEGER DEFAULT 0, 
                total_aulas INTEGER DEFAULT 60, 
                percentual_presenca REAL DEFAULT 100, 
                FOREIGN KEY (usuario_id) REFERENCES usuarios (id) 
            ) 
        ''')

        c.execute(''' 
            CREATE TABLE IF NOT EXISTS notificacoes ( 
                id INTEGER PRIMARY KEY AUTOINCREMENT, 
                usuario_id INTEGER NOT NULL, 
                tipo TEXT NOT NULL, 
                mensagem TEXT NOT NULL, 
                link TEXT, 
                lida INTEGER DEFAULT 0, 
                data_criacao TIMESTAMP DEFAULT CURRENT_TIMESTAMP, 
                FOREIGN KEY (usuario_id) REFERENCES usuarios (id) 
            ) 
        ''')

        try:
            c.execute("SELECT tags FROM posts LIMIT 1")
        except sqlite3.OperationalError:
            c.execute("ALTER TABLE posts ADD COLUMN tags TEXT")

        try:
            c.execute("SELECT dark_mode FROM usuarios LIMIT 1")
        except sqlite3.OperationalError:
            c.execute("ALTER TABLE usuarios ADD COLUMN dark_mode INTEGER DEFAULT 0")

        try:
            c.execute("SELECT ultima_atualizacao_lyceum FROM usuarios LIMIT 1")
        except sqlite3.OperationalError:
            c.execute("ALTER TABLE usuarios ADD COLUMN ultima_atualizacao_lyceum TEXT")

        try:
            c.execute("SELECT senha_lyceum FROM usuarios LIMIT 1")
        except sqlite3.OperationalError:
            c.execute("ALTER TABLE usuarios ADD COLUMN senha_lyceum TEXT")

        conn.commit()
    print("[OK] Banco de dados inicializado/verificado com sucesso!")


# ============================================
# SISTEMA DE NOTIFICAÇÕES
# ============================================
def criar_notificacao(usuario_id, tipo, mensagem, link=None):
    """Cria uma notificação para o usuário"""
    try:
        with get_db_connection() as conn:
            conn.execute('''
                INSERT INTO notificacoes (usuario_id, tipo, mensagem, link, lida)
                VALUES (?, ?, ?, ?, 0)
            ''', (usuario_id, tipo, mensagem, link))
            conn.commit()
    except Exception as e:
        print(f"[ERROR] Erro ao criar notificacao: {e}")


@app.route('/api/notificacoes')
def buscar_notificacoes():
    """Busca notificações do usuário"""
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401

    user_id = session['user_id']

    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('''
                SELECT id, tipo, mensagem, link, lida, 
                       strftime('%d/%m/%Y %H:%M', data_criacao) as data_formatada
                FROM notificacoes
                WHERE usuario_id = ?
                ORDER BY data_criacao DESC
                LIMIT 20
            ''', (user_id,))

            notificacoes = []
            for row in c.fetchall():
                notificacoes.append({
                    'id': row['id'],
                    'tipo': row['tipo'],
                    'mensagem': row['mensagem'],
                    'link': row['link'],
                    'lida': row['lida'],
                    'data': row['data_formatada']
                })

            c.execute('SELECT COUNT(*) as total FROM notificacoes WHERE usuario_id = ? AND lida = 0', (user_id,))
            result = c.fetchone()
            nao_lidas = result['total'] if result else 0

        return jsonify({
            'success': True,
            'notificacoes': notificacoes,
            'nao_lidas': nao_lidas
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/notificacoes/marcar_lida', methods=['POST'])
def marcar_notificacao_lida():
    """Marca notificação como lida"""
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401

    data = request.get_json(silent=True) or {}
    notif_id = data.get('notificacao_id')

    try:
        with get_db_connection() as conn:
            conn.execute('UPDATE notificacoes SET lida = 1 WHERE id = ? AND usuario_id = ?',
                         (notif_id, session['user_id']))
            conn.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/notificacoes/marcar_todas_lidas', methods=['POST'])
def marcar_todas_lidas():
    """Marca todas as notificações como lidas"""
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401

    try:
        with get_db_connection() as conn:
            conn.execute('UPDATE notificacoes SET lida = 1 WHERE usuario_id = ?', (session['user_id'],))
            conn.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================
# CACHE DE DADOS
# ============================================
@lru_cache(maxsize=128)
def get_eventos_cache_key(user_id, timestamp):
    """Cache de eventos com invalidação por timestamp"""
    with get_db_connection() as conn:
        c = conn.cursor()
        c.execute('''
            SELECT id, titulo, descricao, data_evento, hora_evento, tipo, cor, alerta, minutos_antes_alerta
            FROM eventos_calendario
            WHERE usuario_id = ?
            ORDER BY data_evento ASC
        ''', (user_id,))
        return c.fetchall()


def limpar_cache_eventos():
    """Limpa o cache de eventos"""
    get_eventos_cache_key.cache_clear()


# ============================================
# DADOS ACADÊMICOS
# ============================================
# Os dados acadêmicos agora são buscados dinamicamente do banco de dados
# através das funções:
# - obter_contexto_completo_usuario(user_id) -> contexto completo para IA
# - obter_eventos_calendario_usuario(user_id) -> eventos para FullCalendar


def executar_sincronizacao_monitorada(user_id, matricula, cpf, forcar=False):
    """V5.1: Sincronização AVA em thread"""
    try:
        print(f"[SYNC AVA] Iniciando sync para ID {user_id}")
        status_sincronizacao[user_id] = 'em_andamento'
        sincronizacoes_em_andamento[user_id] = True

        sincronizar_dados_ava(user_id, matricula, cpf, forcar_atualizacao=forcar)

        print(f"[SYNC AVA] Sync finalizado para ID {user_id}")
        status_sincronizacao[user_id] = 'concluido'
        sincronizacoes_em_andamento[user_id] = False
    except Exception as e:
        print(f"[ERROR AVA] Erro no sync: {e}")
        status_sincronizacao[user_id] = 'erro'
        sincronizacoes_em_andamento[user_id] = False


def executar_sincronizacao_monitorada_lyceum(user_id, matricula, senha_lyceum, forcar=False):
    """V5.1: Sincronização Lyceum em thread"""
    try:
        print(f"[SYNC LYCEUM] Iniciando sync para ID {user_id}")
        status_sincronizacao_lyceum[user_id] = 'em_andamento'
        sincronizacoes_em_andamento_lyceum[user_id] = True

        # Híbrido Selenium + Requests + BS4
        try:
            from scraper_lyceum import sincronizar_dados_lyceum_v3
            sincronizar_dados_lyceum_v3(user_id, matricula, senha_lyceum, forcar_atualizacao=forcar)
        except ImportError:
            sincronizar_dados_lyceum_v2(user_id, matricula, senha_lyceum, forcar_atualizacao=forcar)

        print(f"[SYNC LYCEUM] Sync finalizado para ID {user_id}")
        status_sincronizacao_lyceum[user_id] = 'concluido'
        sincronizacoes_em_andamento_lyceum[user_id] = False
    except Exception as e:
        print(f"[ERROR LYCEUM] Erro no sync: {e}")
        status_sincronizacao_lyceum[user_id] = 'erro'
        sincronizacoes_em_andamento_lyceum[user_id] = False


def salvar_historico_chat(usuario_id, mensagem, resposta):
    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute(''' 
                INSERT INTO historico_chat (usuario_id, mensagem, resposta) 
                VALUES (?, ?, ?) 
            ''', (usuario_id, mensagem, resposta))
            conn.commit()
    except Exception as e:
        print(f"[ERROR] Erro ao salvar historico: {e}")


def criar_evento_rapido_via_chat(usuario_id, mensagem):
    texto = mensagem.strip()
    gatilho = "criar evento:"

    if not texto.lower().startswith(gatilho):
        return None

    try:
        conteudo = texto[len(gatilho):].strip()
        partes = [p.strip() for p in conteudo.split('|')]

        if len(partes) < 2:
            return "Para criar evento: criar evento: Título | AAAA-MM-DD | HH:MM (opcional)."

        titulo = partes[0]
        data_evento = partes[1]
        hora_evento = partes[2] if len(partes) >= 3 else ''

        try:
            datetime.strptime(data_evento, "%Y-%m-%d")
        except ValueError:
            return "Data inválida. Use: AAAA-MM-DD."

        with get_db_connection() as conn:
            conn.execute(''' 
                INSERT INTO eventos_calendario ( 
                    usuario_id, titulo, descricao, data_evento, hora_evento, 
                    tipo, cor, alerta, minutos_antes_alerta 
                ) 
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) 
            ''', (usuario_id, titulo, 'Criado via chat', data_evento, hora_evento, 'pessoal', '#4a90e2', 0, 30))
            conn.commit()

        limpar_cache_eventos()

        if hora_evento:
            return f"[OK] Evento criado: **{titulo}** em **{data_evento} as {hora_evento}**."
        else:
            return f"[OK] Evento criado: **{titulo}** em **{data_evento}**."
    except Exception as e:
        print(f"[ERROR] Erro ao criar evento: {e}")
        return "[ERROR] Erro ao criar evento."


# ============================================
# ROTAS
# ============================================
@app.route('/')
def index():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    erro = session.pop('login_erro', None)
    sucesso = session.pop('login_sucesso', None)
    return render_template('index.html', erro=erro, sucesso=sucesso)


@app.route('/cadastro')
def cadastro():
    return render_template('cadastro.html')


@app.route('/cadastro', methods=['POST'])
def cadastrar():
    nome = request.form['nome']
    matricula = request.form['matricula']
    cpf = request.form['cpf']
    email = request.form['email']
    curso = request.form['curso']
    periodo = request.form['periodo']
    senha = request.form['password']
    confirm_senha = request.form['confirm_password']

    if senha != confirm_senha:
        return render_template('cadastro.html', erro='As senhas não coincidem!')

    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('''
                INSERT INTO usuarios (nome, matricula, cpf, email, curso, periodo, senha)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (nome, matricula, cpf, email, curso, periodo, generate_password_hash(senha)))
            conn.commit()

        session['login_sucesso'] = 'Cadastro realizado! Faça login.'
        return redirect(url_for('index'))
    except sqlite3.IntegrityError:
        return render_template('cadastro.html', erro='Matrícula ou e-mail já cadastrados!')


# ============================================
# 🆕 V5.1 CORRETO: ROTA DE LOGIN
# ============================================
@app.route('/login', methods=['POST'])
def login():
    """
    🆕 V5.1 CORRETO:
    - 1º LOGIN (usuário novo sem dados): Scraping AUTOMÁTICO + tela loading
    - 2º+ LOGIN (usuário com dados): Login RÁPIDO (< 5 seg)
    - BOTÃO: Para RE-SINCRONIZAR quando quiser
    """
    login_input = request.form.get('login') or request.form.get('matricula') or request.form.get('email')
    senha = request.form.get('password')

    if not login_input or not senha:
        session['login_erro'] = 'Preencha todos os campos!'
        return redirect(url_for('index'))

    with get_db_connection() as conn:
        c = conn.cursor()
        c.execute('''
            SELECT id, nome, matricula, email, curso, senha, cpf, dark_mode, periodo
            FROM usuarios
            WHERE email = ? OR matricula = ?
        ''', (login_input, login_input))
        usuario = c.fetchone()

    if usuario and check_password_hash(usuario['senha'], senha):
        # ============================================
        # SALVA DADOS NA SESSÃO (CRÍTICO!)
        # ============================================
        session['user_id'] = usuario['id']
        session['user_nome'] = usuario['nome']
        session['user_curso'] = usuario['curso']
        session['user_periodo'] = usuario['periodo'] or 1
        session['dark_mode'] = usuario['dark_mode']
        session['matricula'] = usuario['matricula']
        session['cpf'] = usuario['cpf']

        print(f"[LOGIN] Login bem-sucedido: {usuario['nome']} (ID: {usuario['id']})")

        # ============================================
        # DECISÃO: SCRAPING AUTOMÁTICO OU LOGIN RÁPIDO?
        # ============================================
        if usuario['cpf'] and SCRAPER_DISPONIVEL:
            tem_dados = usuario_tem_cache(usuario['id'])

            if tem_dados:
                # ============================================
                # ✅ USUÁRIO COM DADOS: LOGIN RÁPIDO
                # ============================================
                ultima_sync = obter_ultima_sincronizacao(usuario['id'])
                if ultima_sync:
                    print(f"[LOGIN] Login rápido (Cache válido)")
                    print(f"[LOGIN] Última sincronização: {ultima_sync.strftime('%d/%m/%Y às %H:%M')}")
                else:
                    print(f"[LOGIN] Login rápido (Dados existem)")

                status_sincronizacao[usuario['id']] = 'concluido'

                return redirect(url_for('dashboard'))

            else:
                status_sincronizacao[usuario['id']] = 'iniciando'
                status_sincronizacao_lyceum[usuario['id']] = 'iniciando'
                sincronizacoes_em_andamento[usuario['id']] = True
                sincronizacoes_em_andamento_lyceum[usuario['id']] = True

                thread_ava = threading.Thread(
                    target=executar_sincronizacao_monitorada,
                    args=(usuario['id'], usuario['matricula'], usuario['cpf'], True),
                    daemon=True
                )
                thread_ava.start()

                senha_lyceum = None
                try:
                    with get_db_connection() as conn:
                        c = conn.cursor()
                        c.execute('SELECT senha_lyceum, cpf FROM usuarios WHERE id = ?', (usuario['id'],))
                        row = c.fetchone()
                        if row:
                            senha_lyceum = row['senha_lyceum'] or row['cpf']
                except Exception:
                    senha_lyceum = usuario['cpf']

                if senha_lyceum:
                    thread_lyc = threading.Thread(
                        target=executar_sincronizacao_monitorada_lyceum,
                        args=(usuario['id'], usuario['matricula'], senha_lyceum, True),
                        daemon=True
                    )
                    thread_lyc.start()

                return redirect(url_for('dashboard'))

        return redirect(url_for('dashboard'))

    else:
        session['login_erro'] = 'E-mail/matrícula ou senha incorretos!'
        return redirect(url_for('index'))


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('index'))


@app.route('/esqueci-senha', methods=['GET', 'POST'])
def esqueci_senha():
    if request.method == 'POST':
        email = request.form.get('email')

        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('SELECT email FROM usuarios WHERE email = ?', (email,))
            usuario = c.fetchone()

        if usuario:
            token = s.dumps(email, salt='email-recuperacao')
            link = url_for('redefinir_senha', token=token, _external=True)

            try:
                msg = Message('Recuperação de Senha - IAUniev', recipients=[email] if email else None)
                msg.body = f'Clique no link: {link}\n\nExpira em 1 hora.'
                msg.html = f"""<p>Clique no botão:</p><a href="{link}" style="background:#0056b3; color:white; padding:10px 20px; text-decoration:none; border-radius:5px;">Redefinir Senha</a>"""
                mail.send(msg)
                flash('E-mail enviado!', 'success')
            except Exception as e:
                print(f"Erro: {e}")
                print(f"🔗 LINK (DEV): {link}")
                flash('Erro ao enviar. (Veja console)', 'warning')
        else:
            flash('E-mail não encontrado.', 'error')

    return render_template('esqueci_senha.html')


@app.route('/redefinir-senha/<token>', methods=['GET', 'POST'])
def redefinir_senha(token):
    try:
        email = s.loads(token, salt='email-recuperacao', max_age=3600)
    except SignatureExpired:
        return render_template('redefinir_senha.html', erro='Link expirou!', token=None)
    except BadSignature:
        return render_template('redefinir_senha.html', erro='Link inválido!', token=None)

    if request.method == 'POST':
        nova_senha = request.form.get('password')
        confirm_senha = request.form.get('confirm_password')

        if not nova_senha or not confirm_senha or nova_senha != confirm_senha:
            return render_template('redefinir_senha.html', erro='Senhas não coincidem!', token=token)

        senha_hash = generate_password_hash(nova_senha)

        with get_db_connection() as conn:
            conn.execute('UPDATE usuarios SET senha = ? WHERE email = ?', (senha_hash, email))
            conn.commit()

        session['login_sucesso'] = 'Senha redefinida!'
        return redirect(url_for('index'))

    return render_template('redefinir_senha.html', token=token)


@app.route('/dashboard')
def dashboard():
    if 'user_id' not in session:
        return redirect(url_for('index'))

    nome = session.get('user_nome', 'Usuário')
    curso = session.get('user_curso', 'Não especificado')
    user_id = session['user_id']
    dark_mode = session.get('dark_mode', 0)

    # Converter nome do curso para sigla (para API de posts)
    curso_map = {
        'Inteligência Artificial': 'ia',
        'Análise e Desenvolvimento de Sistemas': 'ads',
        'Engenharia de Software': 'es',
        'Agronomia': 'agronomia',
        'Direito': 'direito',
        'Medicina': 'medicina',
        'Engenharia Civil': 'civil',
        'Administração': 'admin',
        'Arquitetura e Urbanismo': 'arquitetura',
        'Biomedicina': 'biomedicina',
        'Ciências Contábeis': 'contabeis',
        'Comunicação Social: Publicidade e Propaganda': 'publicidade',
        'Design Gráfico': 'design',
        'Educação Física': 'educacao_fisica',
        'Enfermagem': 'enfermagem',
        'Engenharia Elétrica': 'eletrica',
        'Engenharia Mecânica': 'mecanica',
        'Estética e Cosmética': 'estetica',
        'Farmácia': 'farmacia',
        'Fisioterapia': 'fisioterapia',
        'Gastronomia': 'gastronomia',
        'Medicina Veterinária': 'veterinaria',
        'Nutrição': 'nutricao',
        'Odontologia': 'odontologia',
        'Psicologia': 'psicologia',
        'Relações Internacionais': 'relacoes_internacionais'
    }
    curso_sigla = curso_map.get(curso, 'ia')

    # Número de períodos por curso
    periodos_por_curso = {
        'Administração': 8,
        'Agronomia': 10,
        'Arquitetura e Urbanismo': 10,
        'Biomedicina': 8,
        'Ciências Contábeis': 8,
        'Comunicação Social: Publicidade e Propaganda': 8,
        'Design Gráfico': 4,
        'Direito': 10,
        'Educação Física': 8,
        'Enfermagem': 10,
        'Engenharia Civil': 10,
        'Engenharia de Software': 8,
        'Engenharia Elétrica': 10,
        'Engenharia Mecânica': 10,
        'Estética e Cosmética': 5,
        'Farmácia': 10,
        'Fisioterapia': 8,
        'Gastronomia': 4,
        'Inteligência Artificial': 8,
        'Medicina Veterinária': 10,
        'Nutrição': 8,
        'Odontologia': 10,
        'Psicologia': 10,
        'Relações Internacionais': 7,
        'Análise e Desenvolvimento de Sistemas': 6,
        'Medicina': 12
    }
    num_periodos = periodos_por_curso.get(curso, 8)  # Default 8 se não encontrar

    with get_db_connection() as conn:
        c = conn.cursor()

        # Buscar apenas posts do curso do usuário (usando sigla)
        c.execute('''
            SELECT post_id, tipo, titulo, conteudo, tags, nome_usuario,
                   strftime('%d/%m/%Y %H:%M', data_criacao) as data_formatada,
                   usuario_id, periodo
            FROM posts
            WHERE curso = ?
            ORDER BY data_criacao DESC
        ''', (curso_sigla,))
        posts = []
        for row in c.fetchall():
            posts.append({
                'post_id': row['post_id'],
                'tipo': row['tipo'],
                'titulo': row['titulo'],
                'conteudo': row['conteudo'],
                'tags': row['tags'] or '',
                'nome_usuario': row['nome_usuario'],
                'data': row['data_formatada'],
                'periodo': row['periodo'] or 1,
                'e_meu': row['usuario_id'] == user_id
            })

        c.execute('''
            SELECT disciplina, va1, va2, va3, media, situacao, avaliacoes
            FROM notas_aluno
            WHERE usuario_id = ?
            ORDER BY disciplina
        ''', (user_id,))
        notas = []
        for row in c.fetchall():
            import json
            from datetime import datetime
            avaliacoes_list = []
            if row['avaliacoes']:
                try:
                    avaliacoes_list = json.loads(row['avaliacoes'])
                    # ORDENA as avaliações por data E número da verificação
                    def ordenar_avaliacao(av):
                        import re
                        data = datetime.min
                        numero_va = 999  # Default alto para itens sem número

                        try:
                            # Extrai data
                            if av.get('data'):
                                data_str = av['data']
                                data = datetime.strptime(data_str, '%d/%m/%Y')
                        except:
                            pass

                        try:
                            # Extrai número da verificação (1ª, 2ª, 3ª)
                            nome = av.get('nome', '')
                            match = re.search(r'(\d)[ªº]?\s*Verificação', nome, re.IGNORECASE)
                            if match:
                                numero_va = int(match.group(1))
                        except:
                            pass

                        # Retorna tupla (data, numero) - Python ordena por ambos
                        return (data, numero_va)

                    avaliacoes_list.sort(key=ordenar_avaliacao)
                except:
                    pass

            notas.append({
                'disciplina': row['disciplina'],
                'va1': row['va1'],
                'va2': row['va2'],
                'va3': row['va3'],
                'media': row['media'],
                'situacao': row['situacao'],
                'avaliacoes': avaliacoes_list  # NOVO: Lista de avaliações ORDENADAS
            })

        c.execute(''' 
            SELECT disciplina, total_faltas, total_aulas, percentual_presenca 
            FROM faltas_aluno 
            WHERE usuario_id = ? 
            ORDER BY disciplina 
        ''', (user_id,))
        faltas = []
        for row in c.fetchall():
            faltas.append({
                'disciplina': row['disciplina'],
                'total_faltas': row['total_faltas'],
                'total_aulas': row['total_aulas'],
                'percentual_presenca': row['percentual_presenca']
            })

        # ============================================
        # 🆕 V7.0: BUSCAR HORÁRIOS DO SCRAPER
        # ============================================
        horarios_aulas_dinamicos = {}
        try:
            c.execute('''
                SELECT dia_semana, dia_nome, disciplina, horario_inicio, horario_fim, local, professor
                FROM horarios_aluno
                WHERE usuario_id = ?
                ORDER BY dia_semana, horario_inicio
            ''', (user_id,))
            
            horarios_rows = c.fetchall()
            
            if horarios_rows:
                # Organizar por dia da semana
                for row in horarios_rows:
                    dia_nome = row['dia_nome'] or f"Dia {row['dia_semana']}"
                    
                    if dia_nome not in horarios_aulas_dinamicos:
                        horarios_aulas_dinamicos[dia_nome] = []
                    
                    horario_str = f"{row['horario_inicio']} - {row['horario_fim']}" if row['horario_inicio'] and row['horario_fim'] else "A definir"
                    
                    horarios_aulas_dinamicos[dia_nome].append({
                        'horario': horario_str,
                        'disciplina': row['disciplina'],
                        'professor': row['professor'] or '',
                        'local': row['local'] or ''
                    })
                
                print(f"[DASHBOARD] Usando {len(horarios_rows)} horários do scraper")
            else:
                # Sem horários - aguardando primeira sincronização
                horarios_aulas_dinamicos = {}
                print("[DASHBOARD] Nenhum horário encontrado - aguardando sincronização")

        except Exception as e:
            print(f"[DASHBOARD] Erro ao buscar horários: {e}")
            horarios_aulas_dinamicos = {}

    # Buscar eventos dinâmicos do banco de dados
    eventos_calendario = obter_eventos_calendario_usuario(user_id)

    return render_template(
        'dashboard.html',
        nome=nome,
        curso=curso,
        curso_sigla=curso_sigla,
        num_periodos=num_periodos,
        dark_mode=dark_mode,
        posts=posts,
        horarios_aulas=horarios_aulas_dinamicos,
        eventos_academicos=json.dumps(eventos_calendario),
        notas=notas,
        faltas=faltas
    )


 


# ============================================
# ROTA DO CHAT
# ============================================
@app.route('/chat', methods=['POST'])
def chat():
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401
    user_id = session['user_id']

    if not can_make_request(user_id):
        wait_time = get_wait_time(user_id)
        return jsonify({
            'response': f'⏳ Aguarde {wait_time}s.',
            'wait_time': wait_time,
            'rate_limited': True
        })

    data = request.get_json(silent=True) or {}
    mensagem_usuario = sanitizar_html(data.get('message', '').strip())

    resposta_evento = criar_evento_rapido_via_chat(user_id, mensagem_usuario)
    if resposta_evento is not None:
        salvar_historico_chat(user_id, mensagem_usuario, resposta_evento)
        return jsonify({'response': resposta_evento})

    with get_db_connection() as conn:
        c = conn.cursor()
        c.execute('SELECT nome, matricula, email, curso FROM usuarios WHERE id = ?', (user_id,))
        usuario_dados = c.fetchone()

        c.execute(''' 
            SELECT mensagem, resposta  
            FROM historico_chat  
            WHERE usuario_id = ?  
            ORDER BY data_hora DESC  
            LIMIT 6 
        ''', (user_id,))
        historico_recente = c.fetchall()

        c.execute('SELECT disciplina, conteudo_texto FROM conteudos_ava WHERE usuario_id=?', (user_id,))
        conteudos_ava = c.fetchall()

    termo_lower = mensagem_usuario.lower()
    ava_texto = ""

    # Obter TODOS os dados acadêmicos do usuário do banco de dados
    # Isso inclui: notas, faltas, horários, calendário, conteúdos AVA
    contexto_academico = obter_contexto_completo_usuario(user_id)

    match_semana = re.search(r'semana\s*(\d+)', termo_lower)
    semana_foco = match_semana.group(1) if match_semana else None

    materiais_encontrados = False

    if conteudos_ava:
        ava_texto = "--- CONTEÚDOS DETALHADOS DO AVA ---\n"

        for item in conteudos_ava:
            disc_texto = item['conteudo_texto']
            disc_nome = item['disciplina']

            if semana_foco:
                padroes = [f"SEMANA {semana_foco}", f"Semana {semana_foco}", f"Fase {semana_foco}"]

                for padrao in padroes:
                    if padrao in disc_texto:
                        partes = disc_texto.split(padrao)
                        if len(partes) > 1:
                            conteudo_semana = partes[1][:5000]
                            ava_texto += f"\n>>> [{disc_nome}] - {padrao} <<<\n{conteudo_semana}\n"
                            materiais_encontrados = True
                            break

            elif any(t in disc_nome.lower() for t in termo_lower.split() if len(t) > 3):
                ava_texto += f"\n>>> {disc_nome} (Visão Geral) <<<\n{disc_texto[:3000]}\n"
                materiais_encontrados = True

        if not materiais_encontrados:
            if semana_foco:
                ava_texto += f"\nAVISO: Não encontrei detalhes específicos para a Semana {semana_foco} nos textos baixados.\n"

            ava_texto += "Resumo dos materiais disponíveis no banco:\n"
            for item in conteudos_ava:
                ava_texto += f"## {item['disciplina']}:\n{item['conteudo_texto'][:500]}...\n"
    else:
        ava_texto = "AVA não sincronizado."

    historico_texto = ""
    if historico_recente:
        for h in reversed(historico_recente):
            historico_texto += f"Aluno: {h['mensagem']}\nAssistente: {h['resposta']}\n"
    else:
        historico_texto = "Nenhuma conversa anterior."

    if usuario_dados:
        nome_usuario = usuario_dados['nome']
        matricula_usuario = usuario_dados['matricula']
        email_usuario = usuario_dados['email']
        curso_usuario = usuario_dados['curso']
    else:
        nome_usuario = session.get('user_nome', 'Usuário')
        matricula_usuario = 'N/A'
        email_usuario = 'N/A'
        curso_usuario = 'N/A'

    # ============================================
    # 🆕 SISTEMA HÍBRIDO: Gemini -> Groq -> Fallback
    # ============================================

    # Preparar prompt universal para ambas as IAs
    prompt_universal = f"""
Você é o **IAUniev Professor**, um assistente inteligente e versátil da UniEvangélica.

## CONTEXTO DO ALUNO
ALUNO: {nome_usuario} ({curso_usuario})

{contexto_academico}

CONTEÚDO DO AVA (EXTRAÍDO):
{ava_texto}

HISTÓRICO DA CONVERSA:
{historico_texto}

## PERGUNTA DO ALUNO
\"\"\"{mensagem_usuario}\"\"\"

## COMO RESPONDER

🎯 **REGRA PRIMÁRIA - SEJA NATURAL E EMPÁTICO:**

**LEIA O CONTEXTO ANTES DE RESPONDER!**
- Se o aluno apenas cumprimentou ("oi", "olá", "bom dia"), responda de forma AMIGÁVEL e NATURAL
- NÃO force informações acadêmicas sem que sejam pedidas
- Seja empático e conversacional

**EXEMPLOS DE RESPOSTAS CORRETAS:**

👤 Aluno: "oi"
✅ CORRETO: "Olá! 😊 Tudo bem? Como posso te ajudar hoje?"
❌ ERRADO: "Olá! Aqui estão seus conteúdos disponíveis: [lista enorme]"

👤 Aluno: "bom dia"
✅ CORRETO: "Bom dia! ☀️ Espero que esteja tendo um ótimo dia! Em que posso ajudar?"
❌ ERRADO: "Bom dia! Veja suas disciplinas: [lista]"

👤 Aluno: "tudo bem?"
✅ CORRETO: "Tudo ótimo, obrigado por perguntar! 😊 E você, como está? Precisa de ajuda com algo?"
❌ ERRADO: "Tudo bem! Aqui estão seus materiais: [lista]"

**Você pode responder QUALQUER pergunta**, seja sobre:
- ✅ Conteúdos acadêmicos e disciplinas
- ✅ Conhecimento geral (história, ciências, matemática, etc)
- ✅ Dúvidas de estudo e conceitos
- ✅ Curiosidades e conversas gerais
- ✅ Problemas e exercícios

**⚠️ REGRA SOBRE CONTEÚDO ACADÊMICO: SEJA COMPLETO E DETALHADO - NUNCA RESUMA OU OMITA INFORMAÇÕES**

**DIRETRIZES:**

1. **Responda de acordo com o CONTEXTO da pergunta:**
   - Cumprimentos simples → Resposta amigável e curta
   - Perguntas acadêmicas → Resposta completa e detalhada
   - Conversas casuais → Seja natural e empático

2. **Se a pergunta for sobre CONTEÚDO DO AVA/DISCIPLINAS:**
   - Use os dados acadêmicos fornecidos acima
   - Se perguntarem sobre "Semana X", liste CADA item extraído daquela semana
   - ✅ Liste TODOS os itens fornecidos (CADA atividade, CADA vídeo, CADA PDF, CADA link)
   - ✅ Seja EXTREMAMENTE DETALHADO e COMPLETO
   - ❌ NUNCA resuma ou omita itens
   - ❌ NUNCA diga "entre outros" ou "etc"
   - ✅ Se há 10 atividades, liste as 10. Se há 20, liste as 20.
   - ✅ Organize por disciplina usando bullet points

   **🔴 REGRA CRÍTICA - FORMATAÇÃO DE LINKS:**
   Quando você vir "URL:" seguido de um link no conteúdo do AVA, você DEVE transformar em link clicável!

   **FORMATO OBRIGATÓRIO:**
   - Para vídeos do YouTube: [Nome do Vídeo](https://youtube.com/watch?v=CODIGO)
   - Para PDFs e arquivos: [Nome do Arquivo](URL_completa)
   - Para Tarefas (Daily): [Nome da Tarefa](URL_completa)
   - Para Questionários (APS): [Nome do Questionário](URL_completa)

   **EXEMPLO CORRETO:**
   ❌ ERRADO: "Vídeo: Aula de Cálculo" (sem link)
   ✅ CERTO: "🎬 Vídeo: [Aula de Cálculo](https://youtube.com/watch?v=abc123)"

   ❌ ERRADO: "PDF: Slide da Aula 10" (sem link)
   ✅ CERTO: "📄 PDF: [Slide da Aula 10](https://ava.unievangelica.edu.br/pluginfile.php/...)"

   ❌ ERRADO: "TAREFA: Daily - Semana 10" (sem link)
   ✅ CERTO: "✍️ TAREFA: [Daily - Semana 10](https://ava.unievangelica.edu.br/mod/assign/view.php?id=...)"

   ❌ ERRADO: "QUESTIONÁRIO: APS 10" (sem link)
   ✅ CERTO: "📝 QUESTIONÁRIO: [APS 10](https://ava.unievangelica.edu.br/mod/quiz/view.php?id=...)"

   - **NOTA SOBRE LINKS**: Quando listar arquivos/atividades/links, adicione no final:
     * "💡 **Dica**: Para acessar os links acima, certifique-se de estar logado no AVA (Ambiente Virtual de Aprendizagem) em outra aba do navegador."

3. **Se a pergunta for de CONHECIMENTO GERAL:**
   - Responda normalmente como uma IA inteligente
   - Seja claro, preciso e educativo
   - Relacione com os estudos do aluno quando fizer sentido

4. **SEMPRE seja útil, amigável e prestativo.**

5. **NÃO se recuse a responder** alegando que "não é sobre a faculdade". Você é um assistente completo!
"""

    ia_utilizada = None
    resposta_ia = None

    # ============================================
    # TENTATIVA 1: GEMINI (Se tiver quota)
    # ============================================
    if can_use_gemini() and model:
        try:
            print("[INFO] Tentando Gemini API...")

            safety_settings = [
                {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_NONE"}
            ]

            response = model.generate_content(
                prompt_universal,
                safety_settings=safety_settings
            )

            if response.parts:
                resposta_ia = response.text
                ia_utilizada = "Gemini"
                increment_gemini_usage()
                print(f"[INFO] Gemini respondeu com sucesso")

        except google_exceptions.ResourceExhausted:
            print("[INFO] Gemini sem quota, tentando Groq...")
        except Exception as e:
            print(f"[INFO] Gemini falhou: {e}, tentando Groq...")

    # ============================================
    # TENTATIVA 2: GROQ (Se Gemini falhou)
    # ============================================
    if resposta_ia is None and GROQ_DISPONIVEL:
        sucesso, resposta, erro = chamar_groq(prompt_universal)
        if sucesso:
            resposta_ia = resposta
            ia_utilizada = "Groq"
        else:
            print(f"[INFO] Groq também falhou: {erro}")

    # ============================================
    # RETORNAR RESPOSTA DA IA (Se conseguiu)
    # ============================================
    if resposta_ia:
        salvar_historico_chat(user_id, mensagem_usuario, resposta_ia)
        quota_info = get_quota_status()

        return jsonify({
            'response': resposta_ia,
            'quota_remaining': quota_info['remaining'],
            'ai_used': ia_utilizada  # Indica qual IA foi usada
        })

    # ============================================
    # TENTATIVA 3: FALLBACK LOCAL (Se tudo falhou)
    # ============================================
    print("[INFO] Ambas IAs falharam, usando fallback local...")
    resposta_fallback = resposta_fallback_inteligente(user_id, mensagem_usuario)
    quota_info = get_quota_status()

    resposta_final = f"""⚠️ **Modo Offline** - IAs temporariamente indisponíveis

{resposta_fallback}

---
💡 Gemini quota: {quota_info['used']}/{quota_info['limit']} | Reseta às {quota_info['reset_at']}
"""
    salvar_historico_chat(user_id, mensagem_usuario, resposta_final)
    return jsonify({'response': resposta_final, 'fallback_mode': True, 'ai_used': 'Fallback Local'})


# ============================================
# 🆕 V5.1: NOVAS ROTAS PARA SINCRONIZAÇÃO MANUAL AVA
# ============================================

@app.route('/api/status_sync', methods=['GET'])
def status_sync():
    """V5.1: Retorna status da sincronização AVA do usuário"""
    try:
        user_id = session.get('user_id')

        if not user_id:
            return jsonify({'erro': 'Não autenticado'}), 401

        if not SCRAPER_DISPONIVEL:
            return jsonify({
                'erro': 'Scraper não disponível',
                'sincronizando': False,
                'tem_dados': False
            }), 500

        sincronizando = sincronizacoes_em_andamento.get(user_id, False)
        tem_dados = usuario_tem_cache(user_id)
        ultima_sync = obter_ultima_sincronizacao(user_id)

        response = {
            'sincronizando': sincronizando,
            'tem_dados': tem_dados,
            'ultima_sync': None,
            'ultima_sync_formatada': None
        }

        if ultima_sync:
            response['ultima_sync'] = ultima_sync.isoformat()
            response['ultima_sync_formatada'] = ultima_sync.strftime('%d/%m/%Y às %H:%M')

        return jsonify(response), 200

    except Exception as e:
        print(f"[API] Erro ao obter status: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'erro': str(e)}), 500


@app.route('/api/sincronizar_ava', methods=['POST'])
def api_sincronizar_ava():
    """V5.1: Inicia sincronização MANUAL com o AVA"""
    try:
        user_id = session.get('user_id')

        if not user_id:
            return jsonify({'erro': 'Não autenticado'}), 401

        if not SCRAPER_DISPONIVEL:
            return jsonify({'erro': 'Scraper não disponível'}), 500

        if sincronizacoes_em_andamento.get(user_id, False):
            print(f"[API] Sincronização já em andamento para user {user_id}")
            return jsonify({
                'status': 'em_andamento',
                'mensagem': 'Sincronização já está em andamento'
            }), 200

        matricula = session.get('matricula')
        cpf = session.get('cpf')
        nome = session.get('user_nome')

        if not matricula or not cpf:
            print(f"[API] Erro: Credenciais não encontradas na sessão para user {user_id}")
            return jsonify({
                'erro': 'Dados de login não encontrados na sessão'
            }), 400

        print(f"[API] Iniciando sincronização para: {nome} (ID: {user_id}, Matrícula: {matricula})")

        thread = threading.Thread(
            target=executar_sincronizacao_monitorada,
            args=(user_id, matricula, cpf, True),
            daemon=True
        )
        thread.start()

        return jsonify({
            'status': 'iniciado',
            'mensagem': 'Sincronização iniciada com sucesso',
            'estimativa': '5-8 minutos',
            'user_id': user_id
        }), 200

    except Exception as e:
        print(f"[API] Erro ao iniciar sincronização: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'erro': str(e)}), 500


@app.route('/api/cancelar_sync', methods=['POST'])
def cancelar_sync():
    """V5.1: Marca sincronização como cancelada"""
    try:
        user_id = session.get('user_id')

        if not user_id:
            return jsonify({'erro': 'Não autenticado'}), 401

        if user_id in sincronizacoes_em_andamento:
            sincronizacoes_em_andamento[user_id] = False
            status_sincronizacao[user_id] = 'cancelado'
            print(f"[API] Sincronização marcada como cancelada para user {user_id}")

        return jsonify({
            'status': 'cancelado',
            'mensagem': 'Status atualizado'
        }), 200

    except Exception as e:
        print(f"[API] Erro ao cancelar: {e}")
        return jsonify({'erro': str(e)}), 500


# ============================================
# 🆕 ROTAS API - LYCEUM V5.1
# ============================================

@app.route('/api/status_sync_lyceum', methods=['GET'])
def status_sync_lyceum():
    """V5.1: Retorna status da sincronização Lyceum"""
    try:
        user_id = session.get('user_id')

        if not user_id:
            return jsonify({'erro': 'Não autenticado'}), 401

        if not LYCEUM_DISPONIVEL:
            return jsonify({
                'erro': 'Scraper Lyceum não disponível',
                'sincronizando': False,
                'tem_dados': False
            }), 500

        sincronizando = sincronizacoes_em_andamento_lyceum.get(user_id, False)
        tem_dados = usuario_tem_cache_lyceum(user_id)
        ultima_sync = obter_ultima_sincronizacao_lyceum(user_id)

        response = {
            'sincronizando': sincronizando,
            'tem_dados': tem_dados,
            'ultima_sync': None,
            'ultima_sync_formatada': None
        }

        if ultima_sync:
            response['ultima_sync'] = ultima_sync.isoformat()
            response['ultima_sync_formatada'] = ultima_sync.strftime('%d/%m/%Y às %H:%M')

        return jsonify(response), 200

    except Exception as e:
        print(f"[API LYCEUM] Erro ao obter status: {e}")
        return jsonify({'erro': str(e)}), 500


@app.route('/api/sincronizar_lyceum', methods=['POST'])
def api_sincronizar_lyceum():
    """V5.1: Inicia sincronização MANUAL com Lyceum"""
    try:
        user_id = session.get('user_id')

        if not user_id:
            return jsonify({'erro': 'Não autenticado'}), 401

        if not LYCEUM_DISPONIVEL:
            return jsonify({'erro': 'Scraper Lyceum não disponível'}), 500

        if sincronizacoes_em_andamento_lyceum.get(user_id, False):
            print(f"[API LYCEUM] Sincronização já em andamento para user {user_id}")
            return jsonify({
                'status': 'em_andamento',
                'mensagem': 'Sincronização já está em andamento'
            }), 200

        matricula = session.get('matricula')
        nome = session.get('user_nome')

        # Tenta obter senha_lyceum do banco
        senha_lyceum = None
        try:
            with get_db_connection() as conn:
                c = conn.cursor()
                c.execute('SELECT senha_lyceum, cpf FROM usuarios WHERE id = ?', (user_id,))
                row = c.fetchone()
                if row:
                    senha_lyceum = row['senha_lyceum'] or row['cpf']
        except:
            pass

        if not matricula or not senha_lyceum:
            print(f"[API LYCEUM] Erro: Credenciais não encontradas para user {user_id}")
            return jsonify({
                'erro': 'Credenciais não encontradas. Configure sua senha do Lyceum.'
            }), 400

        print(f"[API LYCEUM] Iniciando sincronização para: {nome} (ID: {user_id})")

        thread = threading.Thread(
            target=executar_sincronizacao_monitorada_lyceum,
            args=(user_id, matricula, senha_lyceum, True),
            daemon=True
        )
        thread.start()

        return jsonify({
            'status': 'iniciado',
            'mensagem': 'Sincronização Lyceum iniciada com sucesso',
            'estimativa': '2-3 minutos',
            'user_id': user_id
        }), 200

    except Exception as e:
        print(f"[API LYCEUM] Erro ao iniciar sincronização: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'erro': str(e)}), 500


@app.route('/api/cancelar_sync_lyceum', methods=['POST'])
def cancelar_sync_lyceum():
    """V5.1: Marca sincronização Lyceum como cancelada"""
    try:
        user_id = session.get('user_id')

        if not user_id:
            return jsonify({'erro': 'Não autenticado'}), 401

        if user_id in sincronizacoes_em_andamento_lyceum:
            sincronizacoes_em_andamento_lyceum[user_id] = False
            status_sincronizacao_lyceum[user_id] = 'cancelado'
            print(f"[API LYCEUM] Sincronização marcada como cancelada para user {user_id}")

        return jsonify({
            'status': 'cancelado',
            'mensagem': 'Status atualizado'
        }), 200

    except Exception as e:
        print(f"[API LYCEUM] Erro ao cancelar: {e}")
        return jsonify({'erro': str(e)}), 500


# ============================================
# ROTAS API - COMUNIDADE
# ============================================
@app.route('/api/historico_chat')
def buscar_historico_chat():
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401
    user_id = session['user_id']
    limite = request.args.get('limite', 20, type=int)
    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute(''' 
                SELECT mensagem, resposta, strftime('%d/%m/%Y %H:%M', data_hora) as data_formatada 
                FROM historico_chat 
                WHERE usuario_id = ? 
                ORDER BY data_hora DESC 
                LIMIT ? 
            ''', (user_id, limite))
            historico = []
            for row in c.fetchall():
                historico.append({
                    'mensagem': row['mensagem'],
                    'resposta': row['resposta'],
                    'data': row['data_formatada']
                })
        return jsonify({'success': True, 'historico': historico})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/limpar_historico', methods=['POST'])
def limpar_historico():
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401
    user_id = session['user_id']
    try:
        with get_db_connection() as conn:
            conn.execute('DELETE FROM historico_chat WHERE usuario_id = ?', (user_id,))
            conn.commit()
        return jsonify({'success': True, 'message': 'Histórico limpo!'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/posts')
def buscar_posts():
    """Lazy loading de posts"""
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401

    curso = request.args.get('curso', 'ia')
    periodo = request.args.get('periodo', type=int)  # None = todos os períodos
    page = request.args.get('page', 1, type=int)
    limit = request.args.get('limit', 10, type=int)
    offset = (page - 1) * limit

    user_id = session['user_id']

    print(f"\n[DEBUG BACKEND] ========================================")
    print(f"[DEBUG BACKEND] GET /api/posts")
    print(f"[DEBUG BACKEND] curso: {curso}")
    print(f"[DEBUG BACKEND] periodo: {periodo} (tipo: {type(periodo).__name__})")
    print(f"[DEBUG BACKEND] page: {page}, limit: {limit}, offset: {offset}")

    try:
        with get_db_connection() as conn:
            c = conn.cursor()

            # Se período for None ou 0, busca todos os períodos
            if periodo is None or periodo == 0:
                print(f"[DEBUG BACKEND] Buscando TODOS os períodos")
                c.execute('''
                    SELECT p.post_id, p.tipo, p.titulo, p.conteudo, p.tags, p.nome_usuario,
                           strftime('%d/%m/%Y %H:%M', p.data_criacao) as data_formatada,
                           p.usuario_id, u.periodo
                    FROM posts p
                    LEFT JOIN usuarios u ON p.usuario_id = u.id
                    WHERE p.curso = ?
                    ORDER BY p.data_criacao DESC
                    LIMIT ? OFFSET ?
                ''', (curso, limit, offset))
            else:
                # Filtra por período específico (semestre do post, não do autor)
                print(f"[DEBUG BACKEND] Buscando período específico: {periodo}")
                c.execute('''
                    SELECT p.post_id, p.tipo, p.titulo, p.conteudo, p.tags, p.nome_usuario,
                           strftime('%d/%m/%Y %H:%M', p.data_criacao) as data_formatada,
                           p.usuario_id, u.periodo
                    FROM posts p
                    LEFT JOIN usuarios u ON p.usuario_id = u.id
                    WHERE p.curso = ? AND p.periodo = ?
                    ORDER BY p.data_criacao DESC
                    LIMIT ? OFFSET ?
                ''', (curso, periodo, limit, offset))

            posts = []
            for row in c.fetchall():
                posts.append({
                    'post_id': row['post_id'],
                    'tipo': row['tipo'],
                    'titulo': row['titulo'],
                    'conteudo': row['conteudo'],
                    'tags': row['tags'] or '',
                    'nome_usuario': row['nome_usuario'],
                    'data': row['data_formatada'],
                    'periodo': row['periodo'] or 1,  # Período do AUTOR (usuário), não do post
                    'e_meu': row['usuario_id'] == user_id
                })

            print(f"[DEBUG BACKEND] Posts encontrados: {len(posts)}")
            for p in posts:
                print(f"[DEBUG BACKEND]   - {p['post_id']}: periodo={p['periodo']} titulo='{p['titulo']}'")
            print(f"[DEBUG BACKEND] ========================================\n")

        return jsonify({'success': True, 'posts': posts})
    except Exception as e:
        print(f"[DEBUG BACKEND] ERRO: {str(e)}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/criar_post', methods=['POST'])
def criar_post():
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401
    data = request.get_json(silent=True) or {}

    # Pegar curso e período
    user_curso = session.get('user_curso', '')

    # Converter nome do curso para sigla
    curso_map = {
        'Inteligência Artificial': 'ia',
        'Análise e Desenvolvimento de Sistemas': 'ads',
        'Engenharia de Software': 'es',
        'Agronomia': 'agronomia',
        'Direito': 'direito',
        'Medicina': 'medicina',
        'Engenharia Civil': 'civil',
        'Administração': 'admin',
        'Arquitetura e Urbanismo': 'arquitetura',
        'Biomedicina': 'biomedicina',
        'Ciências Contábeis': 'contabeis',
        'Comunicação Social: Publicidade e Propaganda': 'publicidade',
        'Design Gráfico': 'design',
        'Educação Física': 'educacao_fisica',
        'Enfermagem': 'enfermagem',
        'Engenharia Elétrica': 'eletrica',
        'Engenharia Mecânica': 'mecanica',
        'Estética e Cosmética': 'estetica',
        'Farmácia': 'farmacia',
        'Fisioterapia': 'fisioterapia',
        'Gastronomia': 'gastronomia',
        'Medicina Veterinária': 'veterinaria',
        'Nutrição': 'nutricao',
        'Odontologia': 'odontologia',
        'Psicologia': 'psicologia',
        'Relações Internacionais': 'relacoes_internacionais'
    }
    curso = curso_map.get(user_curso, 'ia')  # Default 'ia' se não encontrar

    print(f"[DEBUG] Criando post: user_curso='{user_curso}' -> curso='{curso}'")

    tipo = data.get('tipo')
    titulo = sanitizar_html(data.get('titulo'))
    conteudo = sanitizar_html(data.get('conteudo'))
    tags = sanitizar_html(data.get('tags', ''))
    user_id = session['user_id']
    nome_usuario = session['user_nome']

    # Período vem do frontend (aba atual selecionada)
    periodo = data.get('periodo')

    # Obter número máximo de períodos do curso
    periodos_por_curso = {
        'Administração': 8,
        'Agronomia': 10,
        'Arquitetura e Urbanismo': 10,
        'Biomedicina': 8,
        'Ciências Contábeis': 8,
        'Comunicação Social: Publicidade e Propaganda': 8,
        'Design Gráfico': 4,
        'Direito': 10,
        'Educação Física': 8,
        'Enfermagem': 10,
        'Engenharia Civil': 10,
        'Engenharia de Software': 8,
        'Engenharia Elétrica': 10,
        'Engenharia Mecânica': 10,
        'Estética e Cosmética': 5,
        'Farmácia': 10,
        'Fisioterapia': 8,
        'Gastronomia': 4,
        'Inteligência Artificial': 8,
        'Medicina Veterinária': 10,
        'Nutrição': 8,
        'Odontologia': 10,
        'Psicologia': 10,
        'Relações Internacionais': 7,
        'Análise e Desenvolvimento de Sistemas': 6,
        'Medicina': 12
    }
    max_periodos = periodos_por_curso.get(user_curso, 8)

    # Validar período
    if not periodo or periodo == 'todos':
        return jsonify({'error': f'Selecione um período específico (1º ao {max_periodos}º semestre) para criar o post'}), 400

    # Converter para int e validar range
    try:
        periodo = int(periodo)
        if periodo < 1 or periodo > max_periodos:
            return jsonify({'error': f'Período inválido. Selecione entre 1º e {max_periodos}º semestre'}), 400
    except (ValueError, TypeError):
        return jsonify({'error': 'Período inválido'}), 400

    post_id = f"post-{int(datetime.now().timestamp())}"

    print(f"[DEBUG] Inserindo post no banco:")
    print(f"[DEBUG]   post_id: {post_id}")
    print(f"[DEBUG]   curso: '{curso}'")
    print(f"[DEBUG]   periodo: {periodo} (tipo: {type(periodo).__name__})")
    print(f"[DEBUG]   titulo: {titulo}")

    try:
        with get_db_connection() as conn:
            conn.execute('''
                INSERT INTO posts (post_id, curso, tipo, titulo, conteudo, tags, usuario_id, nome_usuario, periodo)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (post_id, curso, tipo, titulo, conteudo, tags, user_id, nome_usuario, periodo))
            conn.commit()

        print(f"[DEBUG] ✅ Post inserido com sucesso!")
        return jsonify({
            'success': True,
            'post_id': post_id,
            'tipo': tipo,
            'titulo': titulo,
            'conteudo': conteudo,
            'tags': tags,
            'nome_usuario': nome_usuario,
            'periodo': periodo,
            'data': datetime.now().strftime('%d/%m/%Y %H:%M'),
            'usuario_id': user_id
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/curtir', methods=['POST'])
def curtir_post():
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401
    data = request.get_json(silent=True) or {}
    post_id = data.get('post_id')
    user_id = session['user_id']

    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('SELECT * FROM curtidas WHERE post_id = ? AND usuario_id = ?', (post_id, user_id))
            curtida_existe = c.fetchone()

            c.execute('SELECT usuario_id, titulo FROM posts WHERE post_id = ?', (post_id,))
            post = c.fetchone()

            if curtida_existe:
                c.execute('DELETE FROM curtidas WHERE post_id = ? AND usuario_id = ?', (post_id, user_id))
                acao = 'descurtiu'
            else:
                c.execute('INSERT INTO curtidas (post_id, usuario_id) VALUES (?, ?)', (post_id, user_id))
                acao = 'curtiu'

                if post and post['usuario_id'] != user_id:
                    criar_notificacao(
                        post['usuario_id'],
                        'curtida',
                        f"{session['user_nome']} curtiu seu post: {post['titulo']}",
                        f"/dashboard#post-{post_id}"
                    )

            c.execute('SELECT COUNT(*) AS total FROM curtidas WHERE post_id = ?', (post_id,))
            total_curtidas = c.fetchone()['total']
            conn.commit()
        return jsonify({'success': True, 'acao': acao, 'total_curtidas': total_curtidas})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/comentar', methods=['POST'])
def comentar_post():
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401
    data = request.get_json(silent=True) or {}
    post_id = data.get('post_id')
    comentario = sanitizar_html(data.get('comentario'))
    user_id = session['user_id']
    nome_usuario = session['user_nome']
    user_periodo = session.get('user_periodo', 1)  # Default 1º semestre

    try:
        with get_db_connection() as conn:
            c = conn.cursor()

            c.execute('SELECT usuario_id, titulo FROM posts WHERE post_id = ?', (post_id,))
            post = c.fetchone()

            c.execute(''' 
                INSERT INTO comentarios (post_id, usuario_id, nome_usuario, comentario) 
                VALUES (?, ?, ?, ?) 
            ''', (post_id, user_id, nome_usuario, comentario))
            comentario_id = c.lastrowid
            conn.commit()

            if post and post['usuario_id'] != user_id:
                criar_notificacao(
                    post['usuario_id'],
                    'comentario',
                    f"{nome_usuario} comentou no seu post: {post['titulo']}",
                    f"/dashboard#post-{post_id}"
                )

        return jsonify({
            'success': True,
            'comentario_id': comentario_id,
            'nome_usuario': nome_usuario,
            'comentario': comentario,
            'data': datetime.now().strftime('%d/%m/%Y %H:%M'),
            'periodo': user_periodo
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/excluir_post', methods=['POST'])
def excluir_post():
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401
    data = request.get_json(silent=True) or {}
    post_id = data.get('post_id')
    user_id = session['user_id']

    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('SELECT usuario_id FROM posts WHERE post_id = ?', (post_id,))
            post = c.fetchone()
            if not post:
                return jsonify({'error': 'Post não encontrado'}), 404
            if post['usuario_id'] != user_id:
                return jsonify({'error': 'Sem permissão'}), 403
            c.execute('DELETE FROM comentarios WHERE post_id = ?', (post_id,))
            c.execute('DELETE FROM curtidas WHERE post_id = ?', (post_id,))
            c.execute('DELETE FROM posts WHERE post_id = ?', (post_id,))
            conn.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/excluir_comentario', methods=['POST'])
def excluir_comentario():
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401
    data = request.get_json(silent=True) or {}
    comentario_id = data.get('comentario_id')
    user_id = session['user_id']

    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('SELECT usuario_id FROM comentarios WHERE id = ?', (comentario_id,))
            comentario = c.fetchone()
            if not comentario:
                return jsonify({'error': 'Comentário não encontrado'}), 404
            if comentario['usuario_id'] != user_id:
                return jsonify({'error': 'Sem permissão'}), 403
            c.execute('DELETE FROM comentarios WHERE id = ?', (comentario_id,))
            conn.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/interacoes/<post_id>')
def buscar_interacoes(post_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401
    user_id = session['user_id']

    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('SELECT COUNT(*) AS total FROM curtidas WHERE post_id = ?', (post_id,))
            total_curtidas = c.fetchone()['total']
            c.execute('SELECT * FROM curtidas WHERE post_id = ? AND usuario_id = ?', (post_id, user_id))
            usuario_curtiu = c.fetchone() is not None
            c.execute('''
                SELECT c.id, c.nome_usuario, c.comentario,
                       strftime('%d/%m/%Y %H:%M', c.data_comentario) as data_formatada,
                       c.usuario_id, u.periodo
                FROM comentarios c
                LEFT JOIN usuarios u ON c.usuario_id = u.id
                WHERE c.post_id = ?
                ORDER BY c.data_comentario ASC
            ''', (post_id,))
            comentarios = []
            for row in c.fetchall():
                comentarios.append({
                    'id': row['id'],
                    'nome_usuario': row['nome_usuario'],
                    'comentario': row['comentario'],
                    'data': row['data_formatada'],
                    'periodo': row['periodo'] or 0,
                    'e_meu': row['usuario_id'] == user_id
                })
        return jsonify({
            'success': True,
            'total_curtidas': total_curtidas,
            'usuario_curtiu': usuario_curtiu,
            'total_comentarios': len(comentarios),
            'comentarios': comentarios
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================
# ROTAS DO CALENDÁRIO
# ============================================
@app.route('/api/eventos_calendario')
def buscar_eventos_calendario():
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401
    user_id = session['user_id']

    try:
        timestamp = int(time.time() // 300)
        eventos_db = get_eventos_cache_key(user_id, timestamp)

        eventos_pessoais = []
        for row in eventos_db:
            start_datetime = row['data_evento']
            if row['hora_evento']:
                start_datetime += 'T' + row['hora_evento']

            eventos_pessoais.append({
                'id': row['id'],
                'title': row['titulo'],
                'start': start_datetime,
                'color': row['cor'],
                'extendedProps': {
                    'descricao': row['descricao'],
                    'tipo': row['tipo'],
                    'pessoal': True,
                    'alerta': row['alerta'],
                    'minutos_antes_alerta': row['minutos_antes_alerta']
                },
                'allDay': False if row['hora_evento'] else True
            })

        # ============================================
        # 🆕 V7.0: BUSCAR EVENTOS DO CALENDÁRIO LYCEUM
        # ============================================
        eventos_lyceum = []
        try:
            with get_db_connection() as conn:
                c = conn.cursor()
                c.execute('''
                    SELECT id, titulo, data_evento, tipo, cor, descricao
                    FROM calendario_lyceum
                    WHERE usuario_id = ?
                ''', (user_id,))
                
                for row in c.fetchall():
                    eventos_lyceum.append({
                        'id': f"lyceum_{row['id']}",
                        'title': row['titulo'],
                        'start': row['data_evento'],
                        'color': row['cor'] or '#4a90e2',
                        'extendedProps': {
                            'descricao': row['descricao'] or '',
                            'tipo': row['tipo'] or 'evento',
                            'pessoal': False,
                            'origem': 'lyceum'
                        },
                        'allDay': True
                    })
                
                if eventos_lyceum:
                    print(f"[CALENDARIO] Carregados {len(eventos_lyceum)} eventos do Lyceum")
        except Exception as e:
            # Tabela pode não existir ainda
            print(f"[CALENDARIO] Eventos Lyceum não disponíveis: {e}")

        # Combinar: Eventos Lyceum + Pessoais
        todos_eventos = eventos_lyceum + eventos_pessoais

        return jsonify({'success': True, 'eventos': todos_eventos})
    except Exception as e:
        print(f"[ERROR] Erro: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/criar_evento', methods=['POST'])
def criar_evento():
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401
    user_id = session['user_id']
    data = request.get_json(silent=True) or {}

    titulo = sanitizar_html(data.get('titulo'))
    descricao = sanitizar_html(data.get('descricao', ''))
    data_evento = data.get('data')
    hora_evento = data.get('hora', '')
    tipo = data.get('tipo', 'pessoal')
    cor = data.get('cor', '#4a90e2')
    alerta = data.get('alerta', 0)
    minutos_antes_alerta = data.get('minutos_antes_alerta', 30)

    if not titulo or not data_evento:
        return jsonify({'error': 'Título e data obrigatórios!'}), 400

    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute(''' 
                INSERT INTO eventos_calendario (usuario_id, titulo, descricao, data_evento, hora_evento, tipo, cor, alerta, minutos_antes_alerta) 
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) 
            ''', (user_id, titulo, descricao, data_evento, hora_evento, tipo, cor, alerta, minutos_antes_alerta))
            evento_id = c.lastrowid
            conn.commit()

        limpar_cache_eventos()

        return jsonify({
            'success': True,
            'evento_id': evento_id,
            'mensagem': 'Evento criado!'
        })
    except Exception as e:
        print(f"[ERROR] Erro: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/excluir_evento', methods=['POST'])
def excluir_evento():
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401
    user_id = session['user_id']
    data: dict = request.get_json(silent=True) or {}
    evento_id = data.get('evento_id')

    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('SELECT usuario_id FROM eventos_calendario WHERE id = ?', (evento_id,))
            evento = c.fetchone()
            if not evento:
                return jsonify({'error': 'Evento não encontrado'}), 404
            if evento['usuario_id'] != user_id:
                return jsonify({'error': 'Sem permissão'}), 403
            c.execute('DELETE FROM eventos_calendario WHERE id = ?', (evento_id,))
            conn.commit()

        limpar_cache_eventos()

        return jsonify({'success': True, 'mensagem': 'Evento excluído!'})
    except Exception as e:
        print(f"[ERROR] Erro: {e}")
        return jsonify({'error': str(e)}), 500


# ============================================
# ROTAS DE STATUS
# ============================================
@app.route('/api/checar_status_sync')
def checar_status_sync():
    """Mantida para compatibilidade com tela de loading"""
    if 'user_id' not in session:
        return jsonify({'status': 'erro', 'redirect': url_for('index')})

    user_id = session['user_id']
    estado = status_sincronizacao.get(user_id, 'concluido')

    return jsonify({'status': estado})


@app.route('/api/status_sincronizacao')
def status_sincronizacao_dashboard():
    """Mantida para compatibilidade"""
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401

    user_id = session['user_id']
    with get_db_connection() as conn:
        c = conn.cursor()
        c.execute('SELECT COUNT(*) FROM conteudos_ava WHERE usuario_id = ?', (user_id,))
        count_conteudos = c.fetchone()[0]

    sincronizado = count_conteudos > 0
    detalhes = f"{count_conteudos} materiais baixados."

    return jsonify({
        'sincronizado': sincronizado,
        'detalhes': detalhes
    })


# ============================================
# MODO ESCURO
# ============================================
@app.route('/api/toggle_dark_mode', methods=['POST'])
def toggle_dark_mode():
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401

    user_id = session['user_id']

    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute('SELECT dark_mode FROM usuarios WHERE id = ?', (user_id,))
            current = c.fetchone()['dark_mode']
            new_mode = 0 if current == 1 else 1

            c.execute('UPDATE usuarios SET dark_mode = ? WHERE id = ?', (new_mode, user_id))
            conn.commit()

            session['dark_mode'] = new_mode

        return jsonify({'success': True, 'dark_mode': new_mode})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================
# EXPORT DE DADOS
# ============================================
@app.route('/api/exportar_notas/<formato>')
def exportar_notas(formato):
    if 'user_id' not in session:
        return jsonify({'error': 'Não autorizado'}), 401

    user_id = session['user_id']

    with get_db_connection() as conn:
        c = conn.cursor()
        c.execute('''SELECT disciplina, va1, va2, va3, media, situacao 
                     FROM notas_aluno WHERE usuario_id = ?''', (user_id,))
        notas = c.fetchall()

        c.execute('SELECT nome FROM usuarios WHERE id = ?', (user_id,))
        nome = c.fetchone()['nome']

    if formato == 'pdf':
        buffer = io.BytesIO()
        p: Any = Canvas(buffer, pagesize=A4)

        y = 800
        p.setFont("Helvetica-Bold", 16)
        p.drawString(100, y, "RELATÓRIO DE NOTAS - IAUniev")

        y -= 30
        p.setFont("Helvetica", 12)
        p.drawString(100, y, f"Aluno: {nome}")

        y -= 30
        p.drawString(100, y, f"Data: {datetime.now().strftime('%d/%m/%Y')}")

        y -= 50

        data_table = [['Disciplina', 'VA1', 'VA2', 'VA3', 'Média', 'Situação']]
        for nota in notas:
            data_table.append([
                nota['disciplina'][:30],
                str(nota['va1']),
                str(nota['va2']),
                str(nota['va3']),
                str(nota['media']),
                nota['situacao']
            ])

        table = Table(data_table, colWidths=[200, 50, 50, 50, 50, 80])
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 10),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
            ('BACKGROUND', (0, 1), (-1, -1), colors.beige),
            ('GRID', (0, 0), (-1, -1), 1, colors.black)
        ]))

        table.wrapOn(p, 100, y)
        table.drawOn(p, 50, y - len(data_table) * 25)

        p.save()
        buffer.seek(0)

        return send_file(buffer,
                         mimetype='application/pdf',
                         as_attachment=True,
                         download_name=f'notas_{nome}.pdf')

    elif formato == 'excel':
        try:
            import openpyxl
            from openpyxl.styles import Font, PatternFill, Alignment

            wb = openpyxl.Workbook()
            ws = wb.active
            if ws is None:
                ws = wb.create_sheet("Notas")
            ws.title = "Notas"

            ws['A1'] = f"Relatório de Notas - {nome}"
            ws['A1'].font = Font(size=14, bold=True)
            ws['A2'] = f"Data: {datetime.now().strftime('%d/%m/%Y')}"

            headers = ['Disciplina', 'VA1', 'VA2', 'VA3', 'Média', 'Situação']
            for col, header in enumerate(headers, start=1):
                cell = ws.cell(row=4, column=col, value=header)
                cell.font = Font(bold=True)
                cell.fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
                cell.alignment = Alignment(horizontal="center")

            for row_idx, nota in enumerate(notas, start=5):
                ws.cell(row=row_idx, column=1, value=nota['disciplina'])
                ws.cell(row=row_idx, column=2, value=nota['va1'])
                ws.cell(row=row_idx, column=3, value=nota['va2'])
                ws.cell(row=row_idx, column=4, value=nota['va3'])
                ws.cell(row=row_idx, column=5, value=nota['media'])
                ws.cell(row=row_idx, column=6, value=nota['situacao'])

            ws.column_dimensions['A'].width = 40
            for col in ['B', 'C', 'D', 'E']:
                ws.column_dimensions[col].width = 10
            ws.column_dimensions['F'].width = 15

            buffer = io.BytesIO()
            wb.save(buffer)
            buffer.seek(0)

            return send_file(buffer,
                             mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                             as_attachment=True,
                             download_name=f'notas_{nome}.xlsx')
        except ImportError:
            return jsonify({'error': 'openpyxl não instalado'}), 500

    return jsonify({'error': 'Formato inválido'}), 400


from flask import request, jsonify
from werkzeug.utils import secure_filename
import os
import PyPDF2
import docx
from youtube_transcript_api import YouTubeTranscriptApi
import google.generativeai as genai
from dotenv import load_dotenv

# Carregar variáveis de ambiente do .env
load_dotenv()

# Configurar Gemini com a chave do .env
genai.configure(api_key=os.getenv('GEMINI_API_KEY'))

# Configurações de upload
UPLOAD_FOLDER = 'uploads'
ALLOWED_EXTENSIONS = {'pdf', 'txt', 'doc', 'docx'}

# Criar pasta de uploads se não existir
if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)


def allowed_file(filename):
    """Verifica se o arquivo tem extensão permitida"""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def extract_text_from_pdf(filepath):
    """Extrai texto de um PDF - SEM LIMITES"""
    try:
        text = ""
        with open(filepath, 'rb') as file:
            pdf_reader = PyPDF2.PdfReader(file)
            total_pages = len(pdf_reader.pages)
            print(f"[PDF] Processando {total_pages} páginas...")

            for i, page in enumerate(pdf_reader.pages):
                try:
                    page_text = page.extract_text()
                    text += page_text + "\n"
                    if (i + 1) % 10 == 0:
                        print(f"[PDF] Processadas {i + 1}/{total_pages} páginas")
                except Exception as e:
                    print(f"[PDF] Erro na página {i + 1}: {e}")
                    continue

        print(f"[PDF] ✅ Extraído {len(text)} caracteres")
        return text.strip()
    except Exception as e:
        print(f"[PDF] ❌ Erro ao extrair texto: {e}")
        return None


def extract_text_from_docx(filepath):
    """Extrai texto de um DOCX - SEM LIMITES"""
    try:
        doc = docx.Document(filepath)
        text = ""
        total_paragraphs = len(doc.paragraphs)
        print(f"[DOCX] Processando {total_paragraphs} parágrafos...")

        for i, paragraph in enumerate(doc.paragraphs):
            text += paragraph.text + "\n"
            if (i + 1) % 100 == 0:
                print(f"[DOCX] Processados {i + 1}/{total_paragraphs} parágrafos")

        print(f"[DOCX] ✅ Extraído {len(text)} caracteres")
        return text.strip()
    except Exception as e:
        print(f"[DOCX] ❌ Erro ao extrair texto: {e}")
        return None


def extract_text_from_txt(filepath):
    """Extrai texto de um TXT - SEM LIMITES"""
    try:
        with open(filepath, 'r', encoding='utf-8') as file:
            text = file.read()
        print(f"[TXT] ✅ Extraído {len(text)} caracteres")
        return text.strip()
    except UnicodeDecodeError:
        # Tenta com outra codificação
        try:
            with open(filepath, 'r', encoding='latin-1') as file:
                text = file.read()
            print(f"[TXT] ✅ Extraído {len(text)} caracteres (latin-1)")
            return text.strip()
        except Exception as e:
            print(f"[TXT] ❌ Erro ao ler arquivo: {e}")
            return None
    except Exception as e:
        print(f"[TXT] ❌ Erro ao ler arquivo: {e}")
        return None


# ============================================
# FUNÇÃO ALTERNATIVA - YOUTUBE TRANSCRIPT
# Use esta versão se a anterior não funcionar
# ============================================

# ============================================
# SOLUÇÃO DEFINITIVA - YOUTUBE TRANSCRIPT
# Múltiplas abordagens para garantir funcionamento
# ============================================

def extract_youtube_transcript(video_id):
    """
    Extrai transcrição usando yt-dlp
    Método mais robusto e confiável
    """
    import subprocess
    import json
    import os
    import tempfile

    print(f"[YOUTUBE] Video ID: {video_id}")

    try:
        # Verificar se yt-dlp está instalado
        try:
            result = subprocess.run(
                ['yt-dlp', '--version'],
                capture_output=True,
                text=True,
                timeout=5
            )
            if result.returncode != 0:
                raise Exception("yt-dlp não está instalado")
        except FileNotFoundError:
            print("[YOUTUBE] ❌ yt-dlp não encontrado")
            print("[YOUTUBE] Instale: pip install yt-dlp --break-system-packages")
            return None

        # URL do vídeo
        url = f"https://www.youtube.com/watch?v={video_id}"

        # Criar diretório temporário
        with tempfile.TemporaryDirectory() as temp_dir:
            subtitle_file = os.path.join(temp_dir, 'subtitle')

            print("[YOUTUBE] Baixando legendas com yt-dlp...")

            # Comando para baixar legendas
            cmd = [
                'yt-dlp',
                '--write-auto-sub',  # Legendas automáticas
                '--write-sub',  # Legendas normais
                '--sub-lang', 'pt,pt-BR,en',  # Idiomas
                '--skip-download',  # Não baixar vídeo
                '--sub-format', 'vtt',  # Formato
                '-o', subtitle_file,
                url
            ]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=30
            )

            # Procurar arquivo de legenda
            subtitle_files = [
                f for f in os.listdir(temp_dir)
                if f.endswith('.vtt')
            ]

            if not subtitle_files:
                print("[YOUTUBE] ❌ Nenhuma legenda baixada")
                print(f"[YOUTUBE] Saída: {result.stderr[:200]}")
                return None

            # Ler primeira legenda encontrada
            subtitle_path = os.path.join(temp_dir, subtitle_files[0])

            print(f"[YOUTUBE] ✅ Legenda encontrada: {subtitle_files[0]}")

            with open(subtitle_path, 'r', encoding='utf-8') as f:
                vtt_content = f.read()

            # Parse VTT
            lines = vtt_content.split('\n')
            texts = []

            for line in lines:
                line = line.strip()
                # Pular linhas vazias, timestamps e metadata
                if not line or '-->' in line or line.startswith('WEBVTT') or line.isdigit():
                    continue
                # Pular tags
                if line.startswith('<') or line.startswith('['):
                    continue

                texts.append(line)

            if not texts:
                print("[YOUTUBE] ❌ Nenhum texto extraído")
                return None

            full_text = " ".join(texts)

            print(f"[YOUTUBE] ✅ {len(full_text)} caracteres, {len(texts)} linhas")
            return full_text

    except subprocess.TimeoutExpired:
        print("[YOUTUBE] ❌ Timeout ao executar yt-dlp")
        return None

    except Exception as e:
        print(f"[YOUTUBE] ❌ Erro: {e}")
        import traceback
        traceback.print_exc()
        return None


# ============================================
# CHAMADA DA API GEMINI
# ============================================

def chamar_gemini_api(mensagem):
    """
    Chama a API do Gemini com a mensagem fornecida
    """
    try:
        # Criar modelo Gemini
        model = genai.GenerativeModel('models/gemini-2.5-flash')

        # Gerar resposta
        print(f"[GEMINI] Enviando {len(mensagem)} caracteres para análise...")
        response = model.generate_content(mensagem)

        print(f"[GEMINI] ✅ Resposta recebida")
        return response.text

    except Exception as e:
        print(f"[GEMINI API] ❌ Erro: {e}")
        return f"Erro ao processar sua solicitação: {str(e)}"


# ============================================
# ROTA: Chat com arquivo (SEM LIMITES)
# ============================================
@app.route('/chat/with-file', methods=['POST'])
def chat_with_file():
    """Processa mensagem com arquivo anexado - SEM LIMITES DE TAMANHO"""
    try:
        if 'file' not in request.files:
            return jsonify({'error': 'Nenhum arquivo enviado'}), 400

        file = request.files['file']
        message = request.form.get('message', '')

        if file.filename == '':
            return jsonify({'error': 'Arquivo sem nome'}), 400

        if not allowed_file(file.filename):
            return jsonify({'error': 'Tipo de arquivo não permitido. Use: PDF, DOC, DOCX ou TXT'}), 400

        print(f"\n[ARQUIVO] Recebido: {file.filename}")

        # Salvar arquivo temporariamente
        filename = secure_filename(cast(str, file.filename))
        filepath = os.path.join(UPLOAD_FOLDER, filename)
        file.save(filepath)

        file_size = os.path.getsize(filepath)
        print(f"[ARQUIVO] Tamanho: {file_size / (1024 * 1024):.2f} MB")

        # Extrair texto baseado no tipo de arquivo
        extension = filename.rsplit('.', 1)[1].lower()

        if extension == 'pdf':
            document_text = extract_text_from_pdf(filepath)
        elif extension == 'docx':
            document_text = extract_text_from_docx(filepath)
        elif extension in ['txt', 'doc']:
            document_text = extract_text_from_txt(filepath)
        else:
            document_text = None

        # Remover arquivo após processamento
        try:
            os.remove(filepath)
            print(f"[ARQUIVO] ✅ Arquivo temporário removido")
        except:
            pass

        if not document_text:
            return jsonify({'error': 'Não foi possível extrair texto do arquivo'}), 400

        # ✅ SEM LIMITE DE TAMANHO - Processa todo o texto
        print(f"[PROCESSAMENTO] Texto extraído: {len(document_text)} caracteres")

        # Criar prompt com contexto do documento
        enhanced_message = f"""Você recebeu um documento para análise.

DOCUMENTO ({len(document_text)} caracteres):
---
{document_text}
---

PERGUNTA DO USUÁRIO: {message if message else "Faça um resumo completo e detalhado deste documento"}

Por favor, responda à pergunta com base no conteúdo completo do documento fornecido acima."""

        print(f"[GEMINI] Enviando {len(enhanced_message)} caracteres para análise...")

        # Chamar Gemini API
        response_text = chamar_gemini_api(enhanced_message)

        print(f"[GEMINI] ✅ Resposta recebida: {len(response_text)} caracteres")

        return jsonify({
            'success': True,
            'response': response_text,
            'document_filename': filename,
            'document_size': len(document_text),
            'rate_limited': False
        })

    except Exception as e:
        print(f"[ERRO] Chat com arquivo: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# ============================================
# ROTA: Chat com YouTube (SEM LIMITES)
# ============================================
@app.route('/chat/with-youtube', methods=['POST'])
def chat_with_youtube():
    """Processa mensagem com link do YouTube - SEM LIMITES DE TAMANHO"""
    try:
        data = request.get_json()
        message = data.get('message', '')
        video_id = data.get('video_id', '')

        if not video_id:
            return jsonify({'error': 'ID do vídeo não fornecido'}), 400

        print(f"\n[YOUTUBE] Video ID: {video_id}")

        # Extrair transcrição do YouTube
        transcript_text = extract_youtube_transcript(video_id)

        if not transcript_text:
            return jsonify({
                'error': 'Não foi possível obter a transcrição do vídeo. Possíveis causas:\n' +
                         '• O vídeo não tem legendas\n' +
                         '• As legendas estão desativadas\n' +
                         '• O vídeo é privado ou restrito'
            }), 400

        # ✅ SEM LIMITE DE TAMANHO - Processa toda a transcrição
        print(f"[PROCESSAMENTO] Transcrição: {len(transcript_text)} caracteres")

        # Criar prompt com contexto do vídeo
        enhanced_message = f"""Você recebeu a transcrição completa de um vídeo do YouTube para análise.

TRANSCRIÇÃO DO VÍDEO (ID: {video_id}, {len(transcript_text)} caracteres):
---
{transcript_text}
---

PERGUNTA DO USUÁRIO: {message if message else "Faça um resumo completo e detalhado deste vídeo"}

Por favor, responda à pergunta com base no conteúdo completo da transcrição do vídeo fornecida acima."""

        print(f"[GEMINI] Enviando {len(enhanced_message)} caracteres para análise...")

        # Chamar Gemini API
        response_text = chamar_gemini_api(enhanced_message)

        print(f"[GEMINI] ✅ Resposta recebida: {len(response_text)} caracteres")

        return jsonify({
            'success': True,
            'response': response_text,
            'video_id': video_id,
            'transcript_size': len(transcript_text),
            'rate_limited': False
        })

    except Exception as e:
        print(f"[ERRO] Chat com YouTube: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# ============================================
# EXEMPLOS DE USO E COMANDOS
# ============================================
"""
📚 EXEMPLOS DE PERGUNTAS PARA PDFs/DOCUMENTOS:

Resumos:
- "Resuma este documento"
- "Faça um resumo executivo"
- "Quais os pontos principais?"
- "TL;DR deste documento"

Análise:
- "Quais são os conceitos-chave?"
- "Qual o tema principal?"
- "Explique este documento como se eu tivesse 10 anos"
- "Quais as conclusões do autor?"

Questões:
- "Crie 10 questões de múltipla escolha sobre este conteúdo"
- "Gere 5 questões dissertativas"
- "Crie um quiz com respostas"

Extração:
- "Liste todos os nomes mencionados"
- "Quais datas aparecem no documento?"
- "Extraia todos os números e estatísticas"

🎥 EXEMPLOS DE PERGUNTAS PARA VÍDEOS DO YOUTUBE:

Resumos:
- "Resuma este vídeo"
- "Do que se trata este vídeo?"
- "Principais pontos abordados"
- "Faça um resumo em tópicos"

Análise:
- "Qual a mensagem principal do vídeo?"
- "Quais técnicas/métodos são ensinados?"
- "Liste os exemplos dados no vídeo"

Questões:
- "Crie questões sobre o conteúdo"
- "Teste meu conhecimento sobre o vídeo"

Timestamps:
- "Quais os principais momentos do vídeo?"
- "Crie uma linha do tempo do conteúdo"

💡 DICA: Você pode combinar múltiplas perguntas:
"Resuma o documento, liste os pontos principais e crie 5 questões"
"""

# Sistema de anexos carregado silenciosamente

# ============================================
# 📁 PROXY DE ARQUIVOS DO AVA (com autenticação)
# ============================================
@app.route('/link_do_arquivo', methods=['GET'])
def proxy_arquivo_ava():
    """
    Endpoint que serve como proxy para arquivos do AVA que precisam de autenticação.
    Recebe a URL do arquivo, faz o download autenticado e retorna para o navegador.
    """
    if 'user_id' not in session:
        return jsonify({'erro': 'Não autenticado'}), 401

    url_arquivo = request.args.get('url')
    if not url_arquivo:
        return jsonify({'erro': 'URL do arquivo não fornecida'}), 400

    user_id = session['user_id']

    try:
        # Buscar credenciais do usuário (matrícula e CPF)
        conn = sqlite3.connect('unievangelica.db')
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        cursor.execute('SELECT matricula, cpf FROM usuarios WHERE id = ?', (user_id,))
        usuario = cursor.fetchone()
        conn.close()

        if not usuario:
            return jsonify({'erro': 'Usuário não encontrado'}), 400

        matricula = str(usuario['matricula'])
        cpf = usuario['cpf'] or ''

        # Importar requests
        import requests
        from requests.adapters import HTTPAdapter
        from urllib3.util.retry import Retry

        # Criar sessão autenticada com retry e timeout maior
        s = requests.Session()

        # Configurar retry automático
        retry_strategy = Retry(
            total=3,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        s.mount("https://", adapter)
        s.mount("http://", adapter)

        # Headers para evitar bloqueio
        s.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        })

        # Tentar login no AVA (igual ao scraper_ava.py)
        login_url = "https://ava.unievangelica.edu.br/login/index.php"

        # Lista de senhas para tentar (9 dígitos da matrícula, depois CPF)
        senhas = [matricula[:9]]
        if cpf:
            senhas.append(cpf.replace('.', '').replace('-', ''))

        login_ok = False
        for senha in senhas:
            login_data = {
                'username': matricula[:9],
                'password': senha
            }

            try:
                r = s.post(login_url, data=login_data, timeout=60)

                if "Painel" in r.text or "Dashboard" in r.text:
                    login_ok = True
                    break
            except requests.exceptions.Timeout:
                print(f"[ERRO] Timeout ao tentar login no AVA")
                continue
            except Exception as e:
                print(f"[ERRO] Erro no login AVA: {str(e)}")
                continue

        if not login_ok:
            return jsonify({'erro': 'Falha na autenticação do AVA - Tempo esgotado ou credenciais inválidas'}), 401

        # Baixar o arquivo
        arquivo_response = s.get(url_arquivo, timeout=120)

        if arquivo_response.status_code != 200:
            return jsonify({'erro': f'Erro ao baixar arquivo: {arquivo_response.status_code}'}), 400

        # Detectar tipo de conteúdo
        content_type = arquivo_response.headers.get('Content-Type', 'application/octet-stream')

        # Tentar extrair nome do arquivo da URL ou header
        filename = 'arquivo'
        if 'Content-Disposition' in arquivo_response.headers:
            import re
            match = re.search(r'filename="?([^"]+)"?', arquivo_response.headers['Content-Disposition'])
            if match:
                filename = match.group(1)
        else:
            # Tentar extrair da URL
            from urllib.parse import urlparse, unquote
            parsed = urlparse(url_arquivo)
            if '/' in parsed.path:
                filename = unquote(parsed.path.split('/')[-1])

        # Retornar arquivo
        return send_file(
            io.BytesIO(arquivo_response.content),
            mimetype=content_type,
            as_attachment=True,
            download_name=filename
        )

    except Exception as e:
        print(f"[ERRO] Proxy arquivo AVA: {str(e)}")
        return jsonify({'erro': f'Erro ao processar arquivo: {str(e)}'}), 500


# ============================================
# 🚀 INICIALIZAÇÃO
# ============================================
if __name__ == '__main__':
    import logging

    # Configurar logging para modo DEBUG temporário
    log = logging.getLogger('werkzeug')
    log.setLevel(logging.INFO)  # Mostra todas as requisições

    init_db()

    # Detecta o IP local automaticamente
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except:
        local_ip = "127.0.0.1"

    app.run(
        debug=False,  # Desabilita logs verbosos do Flask
        host='0.0.0.0',
        port=5000,
        threaded=True,
        use_reloader=False  # Desabilita reloader que duplica mensagens
    )
