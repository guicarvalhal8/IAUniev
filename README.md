# 🤖 IAUniev - Assistente Virtual Acadêmico

![IAUniev Banner](https://img.shields.io/badge/Status-Desenvolvimento-green?style=for-the-badge)
![Python](https://img.shields.io/badge/Python-3.8+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.0.0-000000?style=for-the-badge&logo=flask&logoColor=white)
![Google Gemini](https://img.shields.io/badge/Google_Gemini-IA-blue?style=for-the-badge&logo=google&logoColor=white)

O **IAUniev** é um ecossistema inteligente desenvolvido para alunos da **UniEvangélica**. Ele atua como um tutor acadêmico personalizado, integrando dados reais das plataformas institucionais (AVA e Lyceum) para fornecer insights, acompanhamento de notas, faltas e auxílio nos estudos através de Inteligência Artificial.

---

## 🚀 Principais Funcionalidades

- **🔄 Sincronização Inteligente:**
  - **Lyceum:** Captura automática de notas, faltas, horários de aula e calendário de provas.
  - **AVA (Moodle):** Extração de tópicos, materiais de aula, vídeos, PDFs e links de todas as disciplinas.
- **💬 Chatbot Tutor (IA):**
  - Respostas baseadas no contexto acadêmico real do aluno.
  - Explicação de conteúdos complexos.
  - Geração de roteiros de estudo personalizados.
- **📊 Dashboard do Estudante:**
  - Visão geral de desempenho (Médias, VA1, VA2, VA3).
  - Controle de frequência e alerta de risco de reprovação.
  - Grade de horários do dia.
- **📄 Relatórios e Documentos:**
  - Geração de PDFs com resumos de desempenho e horários.
- **🛡️ Sistema de Fallback:**
  - Caso as APIs de IA estejam indisponíveis, o sistema entra em modo offline, respondendo consultas básicas diretamente do banco de dados local.

---

## 🛠️ Tecnologias Utilizadas

- **Linguagem:** [Python 3.x](https://www.python.org/)
- **Web Framework:** [Flask](https://flask.palletsprojects.com/)
- **Banco de Dados:** SQLite (leve e embutido)
- **Motores de IA:** 
  - [Google Gemini API](https://ai.google.dev/) (Principal)
  - [Groq / Llama 3](https://groq.com/) (Fallback de alta performance)
- **Automação (Scrapers):** [Selenium WebDriver](https://www.selenium.dev/)
- **Geração de PDF:** [ReportLab](https://www.reportlab.com/)
- **E-mail:** Flask-Mail (para recuperação de senha)

---

## 📦 Instalação e Configuração

### 1. Clonar o Repositório
```bash
git clone https://github.com/seu-usuario/IAUniev.git
cd IAUniev
```

### 2. Criar e Ativar Ambiente Virtual
```bash
python -m venv .venv
# No Windows:
.venv\Scripts\activate
# No Linux/Mac:
source .venv/bin/activate
```

### 3. Instalar Dependências
```bash
pip install -r requirements.txt
```

### 4. Configurar Variáveis de Ambiente
Crie um arquivo chamado `.env` na raiz do projeto e adicione suas chaves:
```env
# Segurança
SECRET_KEY=sua_chave_secreta_aqui

# APIs de IA
GEMINI_API_KEY=sua_chave_gemini
GROQ_API_KEY=sua_chave_groq

# Configuração de E-mail (Gmail Exemplo)
MAIL_USERNAME=seu-email@gmail.com
MAIL_PASSWORD=sua-senha-de-app
```

---

## 🏃 Como Rodar o Projeto

1. Certifique-se de que o ambiente virtual está ativo.
2. Execute o comando:
   ```bash
   python app.py
   ```
3. O servidor estará disponível em: `http://localhost:5000`

---

## 📁 Estrutura do Projeto

```text
IAUniev/
├── app.py              # Arquivo principal (Rotas e Lógica)
├── scraper_ava.py      # Automação do Ambiente Virtual (Moodle)
├── scraper_lyceum.py   # Automação do sistema Lyceum
├── popular_banco.py    # Script de inicialização do banco
├── requirements.txt    # Lista de dependências
├── static/             # Arquivos CSS, JS e Imagens
├── templates/          # Arquivos HTML (Jinja2)
├── uploads/            # Armazenamento temporário de arquivos
└── unievangelica.db    # Banco de dados local (gerado ao rodar)
```

---

## ⚖️ Licença

Este projeto foi desenvolvido para fins acadêmicos e educacionais. Todos os direitos reservados.

---
*Desenvolvido com ❤️ para a comunidade UniEvangélica.*
