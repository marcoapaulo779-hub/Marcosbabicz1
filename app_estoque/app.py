from flask import Flask, request, redirect, render_template, flash, session
import sqlite3
import json
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "kitchenflow_super_secreto_e_seguro"

LIMITE_GRAMA = 200
LIMITE_UNIDADE = 10

# Configuração do Banco de Dados
def get_db():
    conn = sqlite3.connect('kitchenflow.db')
    conn.row_factory = sqlite3.Row 
    return conn

# Cria as novas tabelas (COM SUPORTE A MÚLTIPLAS EMPRESAS)
with app.app_context():
    with get_db() as conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS empresas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT UNIQUE
        )''')
        conn.execute('''CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE,
            senha_hash TEXT,
            empresa_id INTEGER,
            FOREIGN KEY(empresa_id) REFERENCES empresas(id)
        )''')
        conn.execute('''CREATE TABLE IF NOT EXISTS ingredientes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT, quantidade REAL, unidade TEXT, preco REAL, custo_unitario REAL,
            empresa_id INTEGER,
            FOREIGN KEY(empresa_id) REFERENCES empresas(id)
        )''')
        conn.execute('''CREATE TABLE IF NOT EXISTS pratos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT, preco_venda REAL, ingredientes_json TEXT,
            empresa_id INTEGER,
            FOREIGN KEY(empresa_id) REFERENCES empresas(id)
        )''')

def converter_para_base(qtd, unidade):
    return qtd * 1000 if unidade == "kg" else qtd

def estoque_baixo(ing):
    if ing["unidade"] == "un":
        return ing["quantidade"] <= LIMITE_UNIDADE
    return ing["quantidade"] <= LIMITE_GRAMA

# 🛡️ O GUARDA-COSTAS (Agora verifica se o usuário está logado na sessão)
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('usuario_id'):
            flash("🔒 Faça login para acessar o sistema.", "error")
            return redirect('/login')
        return f(*args, **kwargs)
    return decorated_function


# ==========================================
# ROTAS DE AUTENTICAÇÃO (LOGIN E REGISTRO)
# ==========================================

@app.route("/registro", methods=["GET", "POST"])
def registro():
    if request.method == "POST":
        nome_empresa = request.form.get("nome_empresa")
        username = request.form.get("username")
        senha = request.form.get("senha")

        if not nome_empresa or not username or not senha:
            flash("⚠️ Preencha todos os campos!", "error")
        else:
            try:
                with get_db() as conn:
                    # 1. Cria a empresa
                    cursor = conn.execute("INSERT INTO empresas (nome) VALUES (?)", (nome_empresa,))
                    empresa_id = cursor.lastrowid
                    
                    # 2. Criptografa a senha e cria o usuário vinculado à empresa
                    senha_hash = generate_password_hash(senha)
                    conn.execute("INSERT INTO usuarios (username, senha_hash, empresa_id) VALUES (?, ?, ?)", 
                                 (username, senha_hash, empresa_id))
                    
                flash("✅ Empresa e usuário criados! Faça o seu login.", "success")
                return redirect("/login")
            except sqlite3.IntegrityError:
                flash("❌ Nome de usuário ou empresa já existe. Tente outro.", "error")

    return render_template("registro.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username")
        senha = request.form.get("senha")

        with get_db() as conn:
            user = conn.execute("SELECT * FROM usuarios WHERE username = ?", (username,)).fetchone()

            if user and check_password_hash(user['senha_hash'], senha):
                # Guarda as informações do usuário e da empresa no "crachá" (session)
                session['usuario_id'] = user['id']
                session['empresa_id'] = user['empresa_id']
                session['username'] = user['username']
                flash(f"👋 Bem-vindo, {username}!", "success")
                return redirect("/")
            else:
                flash("❌ Usuário ou senha incorretos!", "error")

    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("👋 Você saiu do sistema.", "success")
    return redirect("/login")


# ==========================================
# ROTAS DO SISTEMA (FILTRADAS POR EMPRESA_ID)
# ==========================================

@app.route("/", methods=["GET", "POST"])
@login_required
def home():
    empresa_id = session['empresa_id']

    if request.method == "POST":
        nome = request.form.get("nome")
        quantidade = float(request.form.get("quantidade", 0))
        unidade = request.form.get("unidade")
        preco = float(request.form.get("preco", 0))

        if not nome or quantidade <= 0 or preco <= 0:
            flash("⚠️ Preencha todos os campos corretamente!", "error")
        else:
            qtd_base = converter_para_base(quantidade, unidade)
            custo = preco / qtd_base
            with get_db() as conn:
                # Adiciona o ingrediente com o carimbo da empresa
                conn.execute("INSERT INTO ingredientes (nome, quantidade, unidade, preco, custo_unitario, empresa_id) VALUES (?, ?, ?, ?, ?, ?)", 
                             (nome, qtd_base, unidade, preco, custo, empresa_id))
            flash(f"✅ {nome} adicionado ao estoque!", "success")
        return redirect("/")

    with get_db() as conn:
        ingredientes = conn.execute("SELECT * FROM ingredientes WHERE empresa_id = ?", (empresa_id,)).fetchall()
    
    total_baixo = sum(1 for ing in ingredientes if estoque_baixo(ing))
    return render_template("index.html", ingredientes=ingredientes, 
                           total_estoque_baixo=total_baixo, estoque_baixo=estoque_baixo)

@app.route("/editar/<int:id>", methods=["GET", "POST"])
@login_required
def editar(id):
    empresa_id = session['empresa_id']
    with get_db() as conn:
        ing = conn.execute("SELECT * FROM ingredientes WHERE id = ? AND empresa_id = ?", (id, empresa_id)).fetchone()
        if not ing: return redirect("/")

        if request.method == "POST":
            quantidade = float(request.form.get("quantidade", 0))
            unidade = request.form.get("unidade")
            if quantidade > 0:
                qtd_base = converter_para_base(quantidade, unidade)
                conn.execute("UPDATE ingredientes SET quantidade = ?, unidade = ? WHERE id = ? AND empresa_id = ?", 
                             (qtd_base, unidade, id, empresa_id))
                flash("✅ Ingrediente atualizado!", "success")
            return redirect("/")
    return render_template("editar.html", ing=ing)

@app.route("/remover/<int:id>")
@login_required
def remover(id):
    empresa_id = session['empresa_id']
    with get_db() as conn:
        conn.execute("DELETE FROM ingredientes WHERE id = ? AND empresa_id = ?", (id, empresa_id))
        flash("🗑️ Ingrediente removido.", "error")
    return redirect("/")

@app.route("/pratos", methods=["GET", "POST"])
@login_required
def pratos_page():
    empresa_id = session['empresa_id']

    if request.method == "POST":
        nome = request.form.get("nome")
        preco_venda = float(request.form.get("preco_venda", 0))

        if not nome or preco_venda <= 0:
            flash("⚠️ Preencha nome e preço!", "error")
        else:
            with get_db() as conn:
                ingredientes_db = conn.execute("SELECT * FROM ingredientes WHERE empresa_id = ?", (empresa_id,)).fetchall()
                composicao = {}
                for ing in ingredientes_db:
                    qtd = request.form.get(f"ing_{ing['id']}")
                    if qtd and float(qtd) > 0:
                        composicao[ing["nome"]] = float(qtd)
                
                if composicao:
                    conn.execute("INSERT INTO pratos (nome, preco_venda, ingredientes_json, empresa_id) VALUES (?, ?, ?, ?)",
                                 (nome, preco_venda, json.dumps(composicao), empresa_id))
                    flash(f"🍔 Prato '{nome}' salvo!", "success")
                else:
                    flash("⚠️ O prato precisa ter pelo menos um ingrediente!", "error")
        return redirect("/pratos")

    pratos_processados = []
    with get_db() as conn:
        pratos_db = conn.execute("SELECT * FROM pratos WHERE empresa_id = ?", (empresa_id,)).fetchall()
        ingredientes_db = conn.execute("SELECT * FROM ingredientes WHERE empresa_id = ?", (empresa_id,)).fetchall()
        
        dict_ings = {ing["nome"]: {"custo_unitario": ing["custo_unitario"], "quantidade": ing["quantidade"]} for ing in ingredientes_db}

        for prato in pratos_db:
            composicao = json.loads(prato["ingredientes_json"])
            custo = 0
            pode = True
            
            for nome_ing, qtd in composicao.items():
                if nome_ing in dict_ings:
                    custo += qtd * dict_ings[nome_ing]["custo_unitario"]
                    if dict_ings[nome_ing]["quantidade"] < qtd:
                        pode = False
                else:
                    pode = False
            
            pratos_processados.append({
                "id": prato["id"], "nome": prato["nome"], "preco_venda": prato["preco_venda"],
                "custo": custo, "lucro": prato["preco_venda"] - custo, "pode_produzir": pode
            })

    return render_template("pratos.html", ingredientes=ingredientes_db, pratos=pratos_processados)

@app.route("/produzir/<int:id>", methods=["POST"])
@login_required
def produzir(id):
    empresa_id = session['empresa_id']
    with get_db() as conn:
        prato = conn.execute("SELECT * FROM pratos WHERE id = ? AND empresa_id = ?", (id, empresa_id)).fetchone()
        if prato:
            composicao = json.loads(prato["ingredientes_json"])
            for nome_ing, qtd in composicao.items():
                conn.execute("UPDATE ingredientes SET quantidade = quantidade - ? WHERE nome = ? AND empresa_id = ?", 
                             (qtd, nome_ing, empresa_id))
            flash(f"✅ Produzido com sucesso!", "success")
    return redirect("/pratos")

@app.route("/desfazer/<int:id>", methods=["POST"])
@login_required
def desfazer(id):
    empresa_id = session['empresa_id']
    with get_db() as conn:
        prato = conn.execute("SELECT * FROM pratos WHERE id = ? AND empresa_id = ?", (id, empresa_id)).fetchone()
        if prato:
            composicao = json.loads(prato["ingredientes_json"])
            for nome_ing, qtd in composicao.items():
                conn.execute("UPDATE ingredientes SET quantidade = quantidade + ? WHERE nome = ? AND empresa_id = ?", 
                             (qtd, nome_ing, empresa_id))
            flash("↩️ Desfeito.", "success")
    return redirect("/pratos")

@app.route("/remover_prato/<int:id>", methods=["POST"])
@login_required
def remover_prato(id):
    empresa_id = session['empresa_id']
    with get_db() as conn:
        conn.execute("DELETE FROM pratos WHERE id = ? AND empresa_id = ?", (id, empresa_id))
        flash("🗑️ Prato excluído.", "error")
    return redirect("/pratos")

@app.route("/lista-compras")
@login_required
def lista_compras():
    empresa_id = session['empresa_id']
    with get_db() as conn:
        ingredientes = conn.execute("SELECT * FROM ingredientes WHERE empresa_id = ?", (empresa_id,)).fetchall()
    itens_comprar = [ing for ing in ingredientes if estoque_baixo(ing)]
    return render_template("lista.html", itens=itens_comprar)

@app.route("/catalogo")
@login_required
def catalogo():
    empresa_id = session['empresa_id']
    with get_db() as conn:
        pratos_db = conn.execute("SELECT * FROM pratos WHERE empresa_id = ?", (empresa_id,)).fetchall()
        
        pratos_formatados = []
        for prato in pratos_db:
            composicao = json.loads(prato["ingredientes_json"])
            lista_ings = list(composicao.keys())
            descricao = ", ".join(lista_ings)
            
            pratos_formatados.append({
                "nome": prato["nome"],
                "preco_venda": prato["preco_venda"],
                "descricao": descricao
            })
    return render_template("catalogo.html", pratos=pratos_formatados)

if __name__ == "__main__":
    app.run(debug=True)