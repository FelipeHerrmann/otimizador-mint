# Otimizador Mint

Limpa o lixo e deixa o **Linux Mint 22.x XFCE** mais rápido, com segurança e botão de desfazer.

![Janela do Otimizador Mint](site/static/tela.png)

- **Limpeza segura:** APT, Flatpak, logs, temporários e kernels antigos. Do cache, só sai o que está sem uso há 30 dias ou mais.
- **Desempenho:** zram, ajuste de memória virtual, earlyoom contra travamentos, preload e o agendador de disco certo para HD ou SSD.
- **Perfis de RAM:** 4 GB (máquinas fracas) e 8 GB ou mais, detectados automaticamente.
- **7 abas:** Otimizar, Navegador, Monitor, Inicialização, Serviços, Espaço e Sistema.
- **Desfazer:** backups em `/var/backups/otimizador-mint` e modo `--simular`, que mostra o que seria feito sem mudar nada.
- **Desinstalar com um clique:** na aba Sistema. Você escolhe se as otimizações ficam ou são desfeitas.

## Instalar
```bash
git clone https://github.com/FelipeHerrmann/otimizador-mint.git
cd otimizador-mint/otimizador-mint
bash instalar.sh
```
Depois procure **Otimizador Mint** no menu. Rode como seu usuário (sem sudo): a senha é pedida quando precisa.

## Desinstalar
Na janela: aba **Sistema → Desinstalar**. Pelo terminal:
```bash
otimizador-mint --desinstalar                    # desfaz as otimizações e remove o app
otimizador-mint --desinstalar --purgar           # ...e remove também zram, earlyoom, preload e TLP
otimizador-mint --desinstalar --manter-ajustes   # remove só o app, o PC continua otimizado
```

Manual completo: [otimizador-mint/LEIAME.md](otimizador-mint/LEIAME.md)

## Estrutura
```
otimizador-mint/   o app (script de terminal, janela GTK, instalador, ícone)
site/              site em Flask que apresenta o app e distribui o .zip
requirements.txt   dependências do site
Procfile           comando de produção do site
```

## Site
O site monta o `otimizador-mint.zip` na hora, a partir da pasta `otimizador-mint/`.
Por isso, ao atualizar o app, o site já distribui a versão nova.

Rodar localmente:
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python site/app.py        # http://localhost:5000
```

| Endereço | O que faz |
|---|---|
| `/` | página de apresentação |
| `/baixar` | baixa o `otimizador-mint.zip` |
| `/baixar/<arquivo>` | baixa um arquivo avulso do app |
| `/instalar` | script do comando `wget -qO- SEU-SITE/instalar \| bash` |
| `/saude` | versão e SHA-256 em JSON |

### Publicar de graça no Render
1. Em https://render.com: **New → Web Service** e escolha este repositório.
2. Build command: `pip install -r requirements.txt`
3. Start command: `gunicorn --chdir site app:app`

Com domínio próprio, defina a variável `SITE_URL=https://seu-dominio.com`.

## Aviso
Projeto independente, sem ligação oficial com o Linux Mint. Use por sua conta e risco.
Recomendamos criar um ponto de restauração no Timeshift antes.

## Licença
[MIT](LICENSE)
