import sqlite3
from werkzeug.security import generate_password_hash
from datetime import datetime, timedelta
import random

DATABASE = 'unievangelica.db'


def popular_dados_ficticios():
    """Popular banco com usuários, posts, curtidas e comentários fictícios organizados por período"""

    conn = sqlite3.connect(DATABASE)
    c = conn.cursor()

    print("[*] Iniciando populacao de dados ficticios...\n")

    # 1. CRIAR USUÁRIOS FICTÍCIOS DE IA
    print("[*] Criando usuarios ficticios de IA...")
    usuarios_ficticios = [
        # Alunos de diferentes períodos
        ('Maria Santos', '2521001', 'maria.santos@aluno.unievangelica.edu.br', 'Inteligência Artificial', 1),
        ('Carlos Mendes', '2521002', 'carlos.mendes@aluno.unievangelica.edu.br', 'Inteligência Artificial', 2),
        ('Ana Costa', '2521003', 'ana.costa@aluno.unievangelica.edu.br', 'Inteligência Artificial', 3),
        ('Thiago Ribeiro', '2521013', 'thiago.ribeiro@aluno.unievangelica.edu.br', 'Inteligência Artificial', 4),
        ('Larissa Santos', '2521014', 'larissa.santos@aluno.unievangelica.edu.br', 'Inteligência Artificial', 5),
        ('Bruno Silva', '2521015', 'bruno.silva@aluno.unievangelica.edu.br', 'Inteligência Artificial', 6),
        ('Camila Oliveira', '2521016', 'camila.oliveira@aluno.unievangelica.edu.br', 'Inteligência Artificial', 7),
        ('Diego Souza', '2521017', 'diego.souza@aluno.unievangelica.edu.br', 'Inteligência Artificial', 8),
        ('Eduardo Lima', '2521018', 'eduardo.lima@aluno.unievangelica.edu.br', 'Inteligência Artificial', 1),
        ('Fernanda Rocha', '2521019', 'fernanda.rocha@aluno.unievangelica.edu.br', 'Inteligência Artificial', 2),
        ('Gabriel Martins', '2521020', 'gabriel.martins@aluno.unievangelica.edu.br', 'Inteligência Artificial', 3),
        ('Helena Costa', '2521021', 'helena.costa@aluno.unievangelica.edu.br', 'Inteligência Artificial', 4),
        # Professores
        ('Prof. Fábio Botelho', '1001', 'fabio.botelho@unievangelica.edu.br', 'Inteligência Artificial', None),
        ('Prof. Henrique Valle', '1002', 'henrique.valle@unievangelica.edu.br', 'Inteligência Artificial', None),
        ('Prof. Eder José', '1003', 'eder.jose@unievangelica.edu.br', 'Inteligência Artificial', None),
    ]

    senha_padrao = generate_password_hash('senha123')

    for nome, matricula, email, curso, periodo in usuarios_ficticios:
        try:
            c.execute('''
                INSERT INTO usuarios (nome, matricula, email, curso, senha, periodo)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (nome, matricula, email, curso, senha_padrao, periodo))
        except sqlite3.IntegrityError:
            pass  # Usuário já existe

    conn.commit()
    print(f"[OK] {len(usuarios_ficticios)} usuarios ficticios criados!\n")

    # 2. CRIAR POSTS POR PERÍODO
    print("[*] Criando posts por periodo...")

    posts_por_periodo = [
        # PERÍODO 1
        ('post-ia-1p-1', 'ia', 1, 'duvida', 'Dúvida sobre Python Básico',
         'Pessoal, como faço pra ler um arquivo CSV com Pandas? Tentei usar read_csv mas deu erro.', 'Maria Santos'),
        ('post-ia-1p-2', 'ia', 1, 'projeto', 'Meu Primeiro Programa em Python 🐍',
         'Galera, fiz uma calculadora simples! Foi meu primeiro código sem olhar tutorial. Que orgulho!', 'Eduardo Lima'),

        # PERÍODO 2
        ('post-ia-2p-1', 'ia', 2, 'discussao', 'Estruturas de Dados: Lista vs Array',
         'Alguém pode explicar quando usar lista e quando usar array em Python? Qual a diferença de performance?', 'Carlos Mendes'),
        ('post-ia-2p-2', 'ia', 2, 'projeto', 'Algoritmo de Ordenação QuickSort',
         'Implementei QuickSort do zero! Complexidade O(n log n). Alguém quer comparar com a implementação de vocês?', 'Fernanda Rocha'),

        # PERÍODO 3
        ('post-ia-3p-1', 'ia', 3, 'duvida', 'Programação Orientada a Objetos',
         'Estou com dificuldade em entender herança múltipla. Alguém tem um exemplo prático?', 'Ana Costa'),
        ('post-ia-3p-2', 'ia', 3, 'projeto', 'Sistema de Biblioteca com POO 📚',
         'Criei um sistema de biblioteca usando classes, herança e polimorfismo. Ficou bem organizado!', 'Gabriel Martins'),

        # PERÍODO 4
        ('post-ia-4p-1', 'ia', 4, 'discussao', 'Machine Learning: Supervisionado vs Não-Supervisionado',
         'Qual tipo de aprendizado vocês acham mais importante pra mercado? Vamos debater!', 'Thiago Ribeiro'),
        ('post-ia-4p-2', 'ia', 4, 'projeto', 'Modelo de Regressão Linear 📊',
         'Treinei meu primeiro modelo! Previ preços de imóveis com 85% de acurácia usando scikit-learn.', 'Helena Costa'),

        # PERÍODO 5
        ('post-ia-5p-1', 'ia', 5, 'projeto', 'Rede Neural com TensorFlow 🧠',
         'Implementei uma rede neural do zero! 3 camadas, ativação ReLU e backpropagation funcionando.', 'Larissa Santos'),
        ('post-ia-5p-2', 'ia', 5, 'duvida', 'Ajuda com Overfitting',
         'Meu modelo tá com 99% no treino mas só 60% no teste. Como resolver overfitting?', 'Larissa Santos'),

        # PERÍODO 6
        ('post-ia-6p-1', 'ia', 6, 'projeto', 'Chatbot com NLP e BERT 🤖',
         'Criei um chatbot usando BERT pra classificação de intenções. Acurácia de 92%!', 'Bruno Silva'),
        ('post-ia-6p-2', 'ia', 6, 'discussao', 'Transformers vs RNNs',
         'Transformers dominaram NLP, mas RNNs ainda são úteis? Qual usar em 2025?', 'Bruno Silva'),

        # PERÍODO 7
        ('post-ia-7p-1', 'ia', 7, 'projeto', 'Visão Computacional com YOLO 👁️',
         'Implementei detecção de objetos em tempo real! YOLO v8 rodando a 30 FPS.', 'Camila Oliveira'),
        ('post-ia-7p-2', 'ia', 7, 'discussao', 'Edge AI vs Cloud AI',
         'Vale a pena investir em Edge Computing pra IA? Ou cloud ainda é melhor?', 'Camila Oliveira'),

        # PERÍODO 8
        ('post-ia-8p-1', 'ia', 8, 'projeto', 'TCC: Sistema de Recomendação 🎯',
         'Defendi meu TCC! Sistema de recomendação usando Collaborative Filtering + Deep Learning. Nota 10!', 'Diego Souza'),
        ('post-ia-8p-2', 'ia', 8, 'discussao', 'Carreira em IA: Pesquisa vs Indústria',
         'Vocês pretendem seguir carreira acadêmica ou ir direto pro mercado? Vantagens e desvantagens?', 'Diego Souza'),
    ]

    posts_criados = 0
    for post_id, curso, periodo, tipo, titulo, conteudo, nome_usuario in posts_por_periodo:
        # Buscar ID do usuário
        c.execute('SELECT id FROM usuarios WHERE nome = ?', (nome_usuario,))
        result = c.fetchone()

        if result:
            usuario_id = result[0]
            try:
                c.execute('''
                    INSERT INTO posts (post_id, curso, periodo, tipo, titulo, conteudo, usuario_id, nome_usuario)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ''', (post_id, curso, periodo, tipo, titulo, conteudo, usuario_id, nome_usuario))
                posts_criados += 1
            except sqlite3.IntegrityError:
                pass  # Post já existe

    conn.commit()
    print(f"[OK] {posts_criados} posts criados (distribuidos do 1 ao 8 periodo)!\n")

    # 3. ADICIONAR CURTIDAS
    print("[*] Adicionando curtidas...")

    # Pegar IDs dos usuários
    c.execute('SELECT id FROM usuarios')
    usuario_ids = [row[0] for row in c.fetchall()]

    posts_ids = [p[0] for p in posts_por_periodo]

    curtidas_adicionadas = 0
    for post_id in posts_ids:
        # Cada post recebe curtidas de 3 a 8 usuários aleatórios
        num_curtidas = random.randint(3, 8)
        usuarios_curtiram = random.sample(usuario_ids, min(num_curtidas, len(usuario_ids)))

        for usuario_id in usuarios_curtiram:
            try:
                c.execute('''
                    INSERT INTO curtidas (post_id, usuario_id)
                    VALUES (?, ?)
                ''', (post_id, usuario_id))
                curtidas_adicionadas += 1
            except sqlite3.IntegrityError:
                pass  # Curtida já existe

    conn.commit()
    print(f"[OK] {curtidas_adicionadas} curtidas adicionadas!")
    print(f"   Media de {curtidas_adicionadas // len(posts_ids)} curtidas por post\n")

    # 4. ADICIONAR COMENTÁRIOS POR PERÍODO
    print("[*] Adicionando comentarios por periodo...\n")

    comentarios_por_post = {
        # ===== PERÍODO 1 =====
        'post-ia-1p-1': [
            ('Eduardo Lima', 'Usa pd.read_csv("arquivo.csv") e não esquece de importar pandas!'),
            ('Prof. Fábio Botelho', 'Verifica se o caminho do arquivo está correto. Tenta usar caminho absoluto primeiro.'),
            ('Maria Santos', 'Consegui! Era só colocar encoding="utf-8". Obrigada pessoal!'),
        ],
        'post-ia-1p-2': [
            ('Maria Santos', 'Parabéns! Também fiz uma calculadora, é muito gratificante né?'),
            ('Prof. Fábio Botelho', 'Ótimo progresso! Agora tenta adicionar funções mais complexas.'),
            ('Carlos Mendes', 'Show! Posta no GitHub pra gente dar uma olhada!'),
        ],

        # ===== PERÍODO 2 =====
        'post-ia-2p-1': [
            ('Fernanda Rocha', 'Lista é mais flexível, array é mais rápido pra operações numéricas!'),
            ('Prof. Henrique Valle', 'Usa lista pra dados gerais, NumPy array pra operações matemáticas.'),
            ('Ana Costa', 'Array do NumPy é muito mais rápido pra grandes volumes de dados!'),
        ],
        'post-ia-2p-2': [
            ('Carlos Mendes', 'Ficou ótimo! Testou com lista grande pra ver a performance?'),
            ('Gabriel Martins', 'QuickSort é muito elegante! Já implementou MergeSort também?'),
            ('Eduardo Lima', 'Vou comparar com o meu! Usei pivô aleatório.'),
        ],

        # ===== PERÍODO 3 =====
        'post-ia-3p-1': [
            ('Gabriel Martins', 'Herança múltipla pode gerar conflito de métodos. Usa super() com cuidado!'),
            ('Prof. Eder José', 'Recomendo ler sobre MRO (Method Resolution Order) do Python.'),
            ('Thiago Ribeiro', 'Prefiro composição a herança múltipla na maioria dos casos.'),
        ],
        'post-ia-3p-2': [
            ('Ana Costa', 'Adorei o projeto! Usou algum padrão de projeto?'),
            ('Fernanda Rocha', 'Sistema ficou bem estruturado. Tem tratamento de exceções?'),
            ('Prof. Eder José', 'Excelente aplicação dos conceitos de POO!'),
        ],

        # ===== PERÍODO 4 =====
        'post-ia-4p-1': [
            ('Helena Costa', 'Supervisionado é mais usado no mercado, mas não-supervisionado tem crescido!'),
            ('Ana Costa', 'Clustering é essencial pra análise exploratória de dados.'),
            ('Prof. Henrique Valle', 'Ambos são importantes. Depende muito do problema que você quer resolver.'),
            ('Larissa Santos', 'Reinforcement Learning também tá em alta!'),
        ],
        'post-ia-4p-2': [
            ('Thiago Ribeiro', 'Parabéns! 85% é ótimo pra primeiro modelo. Usou validação cruzada?'),
            ('Ana Costa', 'Que features você usou? Tamanho, localização, número de quartos?'),
            ('Gabriel Martins', 'Testa Gradient Boosting, geralmente melhora a acurácia!'),
        ],

        # ===== PERÍODO 5 =====
        'post-ia-5p-1': [
            ('Thiago Ribeiro', 'Implementar do zero é a melhor forma de aprender! Parabéns!'),
            ('Bruno Silva', 'Usou batch normalization? Ajuda muito na convergência.'),
            ('Prof. Henrique Valle', 'Excelente trabalho! Apresente na aula de Deep Learning.'),
        ],
        'post-ia-5p-2': [
            ('Helena Costa', 'Tenta usar dropout e regularização L2!'),
            ('Bruno Silva', 'Data augmentation também ajuda se for imagem.'),
            ('Thiago Ribeiro', 'Early stopping é teu amigo! Para quando validação começar a piorar.'),
            ('Prof. Eder José', 'Cross-validation e mais dados de treino também resolvem.'),
        ],

        # ===== PERÍODO 6 =====
        'post-ia-6p-1': [
            ('Larissa Santos', 'BERT é incrível! Quanto tempo levou pra treinar?'),
            ('Camila Oliveira', 'Você fez fine-tuning do BERT ou usou pré-treinado?'),
            ('Helena Costa', '92% é excelente! Quantas intenções o bot reconhece?'),
        ],
        'post-ia-6p-2': [
            ('Camila Oliveira', 'Transformers dominaram! RNNs só em casos muito específicos agora.'),
            ('Larissa Santos', 'Pra séries temporais curtas, LSTM ainda funciona bem.'),
            ('Prof. Henrique Valle', 'Transformers são o estado da arte, mas RNNs são mais leves.'),
        ],

        # ===== PERÍODO 7 =====
        'post-ia-7p-1': [
            ('Bruno Silva', '30 FPS é impressionante! Qual GPU você usou?'),
            ('Diego Souza', 'YOLO v8 é muito bom mesmo! Testou com vídeos em 4K?'),
            ('Larissa Santos', 'Consegue detectar quantos objetos simultaneamente?'),
        ],
        'post-ia-7p-2': [
            ('Diego Souza', 'Edge AI é o futuro! Latência menor e privacidade melhor.'),
            ('Bruno Silva', 'Mas cloud tem poder computacional infinito e é mais barato.'),
            ('Prof. Eder José', 'Depende da aplicação. IoT precisa de edge, análise em lote usa cloud.'),
        ],

        # ===== PERÍODO 8 =====
        'post-ia-8p-1': [
            ('Camila Oliveira', 'Parabéns pela defesa! Nota 10 é merecido! 🎉'),
            ('Bruno Silva', 'Que tipo de dados você usou? Filmes, produtos?'),
            ('Larissa Santos', 'Collaborative Filtering + Deep Learning é combinação top!'),
            ('Prof. Eder José', 'Trabalho excelente! Considere publicar em conferência.'),
        ],
        'post-ia-8p-2': [
            ('Camila Oliveira', 'Vou pro mercado primeiro, depois mestrado se rolar.'),
            ('Bruno Silva', 'Pesquisa acadêmica paga pouco, mas é gratificante.'),
            ('Diego Souza', 'Mercado paga bem, mas rotina é mais corrida.'),
            ('Prof. Henrique Valle', 'Ambas carreiras são válidas. Sigam o que faz sentido pra vocês!'),
        ],
    }

    comentarios_adicionados = 0

    for post_id, comentarios in comentarios_por_post.items():
        for nome_usuario, texto_comentario in comentarios:
            # Buscar ID do usuário pelo nome
            c.execute('SELECT id FROM usuarios WHERE nome = ?', (nome_usuario,))
            result = c.fetchone()

            if result:
                usuario_id = result[0]

                # Calcular data do comentário (últimas 48 horas)
                horas_atras = random.randint(1, 48)
                data_comentario = datetime.now() - timedelta(hours=horas_atras)

                try:
                    c.execute('''
                        INSERT INTO comentarios (post_id, usuario_id, nome_usuario, comentario, data_comentario)
                        VALUES (?, ?, ?, ?, ?)
                    ''', (post_id, usuario_id, nome_usuario, texto_comentario, data_comentario))

                    comentarios_adicionados += 1
                except sqlite3.IntegrityError:
                    pass  # Comentário já existe

    conn.commit()
    print(f"[OK] {comentarios_adicionados} comentarios adicionados!\n")

    # 5. ESTATÍSTICAS FINAIS
    print("ESTATISTICAS FINAIS:")
    print("=" * 60)

    c.execute('SELECT COUNT(*) FROM usuarios WHERE curso = "Inteligência Artificial"')
    total_usuarios = c.fetchone()[0]
    print(f"[+] Total de usuarios de IA: {total_usuarios}")

    c.execute('SELECT COUNT(*) FROM posts WHERE curso = "ia"')
    total_posts = c.fetchone()[0]
    print(f"[+] Total de posts de IA: {total_posts}")

    c.execute('SELECT COUNT(*) FROM curtidas')
    total_curtidas = c.fetchone()[0]
    print(f"[+] Total de curtidas: {total_curtidas}")

    c.execute('SELECT COUNT(*) FROM comentarios')
    total_comentarios = c.fetchone()[0]
    print(f"[+] Total de comentarios: {total_comentarios}")

    print("=" * 60)

    # Posts por período
    print("\nPosts por periodo:")
    for periodo in range(1, 9):
        c.execute('SELECT COUNT(*) FROM posts WHERE periodo = ?', (periodo,))
        qtd = c.fetchone()[0]
        print(f"  - {periodo} periodo: {qtd} posts")

    # Comentários por período
    print("\nComentarios por periodo:")
    for periodo in range(1, 9):
        c.execute('''
            SELECT COUNT(*) FROM comentarios
            WHERE post_id IN (SELECT post_id FROM posts WHERE periodo = ?)
        ''', (periodo,))
        qtd = c.fetchone()[0]
        print(f"  - {periodo} periodo: {qtd} comentarios")

    conn.close()

    print("\n[OK] Populacao de dados concluida com sucesso!")
    print("Comunidade de IA organizada por periodos (1 ao 8)!\n")


if __name__ == '__main__':
    print("=" * 60)
    print("    IAUniev - Popular Dados Ficticios v2.0")
    print("    Comunidade de IA Organizada por Periodos")
    print("=" * 60)
    print()

    try:
        popular_dados_ficticios()
    except Exception as e:
        print(f"\nErro ao popular dados: {e}")
        import traceback
        traceback.print_exc()
        print("\nCertifique-se de que o app.py foi executado pelo menos uma vez")
        print("para criar as tabelas do banco de dados.\n")
