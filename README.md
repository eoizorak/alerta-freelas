# Alerta 99Freelas

Avisa no Discord quando aparece projeto bom no 99Freelas. Roda grátis no GitHub Actions a cada 15 minutos.

- **Projeto novo:** aviso azul com o horário em que ele libera. Nas primeiras 24h, só contas Premium podem mandar proposta.
- **Liberou:** aviso verde quando já dá pra mandar proposta com conta gratuita.

O bot **só avisa**. Ele lê a lista pública de projetos, sem login, e nunca envia proposta.

## Configurar

1. No Discord, crie um canal (ex.: `#freelas`) e vá em **Editar canal → Integrações → Webhooks → Novo webhook → Copiar URL**.
2. No GitHub, abra **Settings → Secrets and variables → Actions → New repository secret**:
   - Name: `DISCORD_WEBHOOK_URL`
   - Secret: a URL copiada
3. Em **Actions**, ative os workflows se o GitHub pedir. Depois rode uma vez em **Alerta 99Freelas → Run workflow**.

Na primeira execução o bot só marca o que já existe, pra não lotar o canal. A partir da segunda, ele avisa o que for novo.

## Ajustar os filtros

Edite o `config.json`:

| Campo | O que faz |
|---|---|
| `palavras_chave` | O projeto precisa ter pelo menos uma |
| `palavras_bloqueadas` | Se tiver qualquer uma, é ignorado |
| `max_propostas` | Ignora projeto com mais propostas que isso |
| `janela_liberado_horas` | Até quantas horas depois de liberar ainda vale avisar |
| `avisar_quando_publicar` | `false` desliga o aviso azul de projeto novo |
| `categorias` | Categorias do 99Freelas (o pedaço depois de `categoria=` na URL) |

## Rodar no PC

```bash
pip install -r requirements.txt
python monitor.py --simular   # só imprime, não manda nada pro Discord
```
