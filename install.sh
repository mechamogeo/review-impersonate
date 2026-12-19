#!/usr/bin/env bash
# Liga as skills e os agentes deste repo ao Claude Code do usuário, por symlink.
# Nada é copiado: editar os arquivos aqui muda o comportamento na próxima sessão.
#
#   ./install.sh                  instala
#   ./install.sh --forge github   instala e define a plataforma padrão (gitlab, github ou gitea)
#   ./install.sh --remove         desfaz
set -euo pipefail

ROOT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
REMOVE=0; [ "${1:-}" = "--remove" ] && REMOVE=1
FORGE=""; [ "${1:-}" = "--forge" ] && FORGE="${2:?informe a plataforma: gitlab, github ou gitea}"

link() { # origem destino
  local src="$1" dst="$2"
  if [ "$REMOVE" = 1 ]; then
    if [ -L "$dst" ] && [ "$(readlink -f "$dst")" = "$(readlink -f "$src")" ]; then rm "$dst"; echo "removido  $dst"; fi
    return
  fi
  if [ -e "$dst" ] && [ ! -L "$dst" ]; then echo "pulado    $dst (já existe e não é link)"; return; fi
  ln -sfn "$src" "$dst"; echo "ligado    $dst -> $src"
}

mkdir -p "$CLAUDE_DIR/skills" "$CLAUDE_DIR/agents"
for s in "$ROOT"/skills/*/; do link "${s%/}" "$CLAUDE_DIR/skills/$(basename "$s")"; done
for a in "$ROOT"/agents/*.md; do link "$a" "$CLAUDE_DIR/agents/$(basename "$a")"; done

# Comandos no terminal: links em ~/.local/bin (ou em RI_BIN_DIR). O atalho `ri` só entra se não
# houver outro `ri` no PATH, porque o Ruby instala uma ferramenta com esse nome.
BIN_DIR="${RI_BIN_DIR:-$HOME/.local/bin}"
if [ "$REMOVE" = 1 ] || [ -d "$BIN_DIR" ]; then
  for c in "$ROOT"/bin/*; do
    name="$(basename "$c")"
    if [ "$name" = "ri" ] && [ "$REMOVE" = 0 ]; then
      other="$(command -v ri 2>/dev/null || true)"
      if [ -n "$other" ] && [ "$(readlink -f "$other")" != "$(readlink -f "$c")" ]; then
        echo "pulado    $BIN_DIR/ri (já existe outro \`ri\` em $other; use \`review-impersonate\`)"
        continue
      fi
    fi
    link "$c" "$BIN_DIR/$name"
  done
else
  echo "aviso: $BIN_DIR não existe; os comandos ficam só em $ROOT/bin (defina RI_BIN_DIR para escolher outra pasta)"
fi

[ "$REMOVE" = 1 ] && exit 0

chmod +x "$ROOT"/bin/*
for t in jq python3 docker git uv; do
  command -v "$t" >/dev/null || echo "aviso: '$t' não está no PATH"
done
# A CLI da plataforma é quem autentica: glab no GitLab, gh no GitHub. Sem nenhuma, só repositório público.
command -v glab >/dev/null || command -v gh >/dev/null \
  || echo "aviso: nem 'glab' nem 'gh' no PATH; sem credencial só dá para ler repositório público"
command -v uv >/dev/null || echo "aviso: 'uv' não encontrado; bin/ri (route, stats, db, export) não vai rodar"
# Só PyPI, nas versões de uv.lock: índices extras do ambiente são ignorados (veja bin/ri).
if [ "${RI_UV_KEEP_INDEXES:-0}" = "1" ]; then
  (cd "$ROOT" && uv sync --quiet --locked)
else
  (cd "$ROOT" && env -u UV_EXTRA_INDEX_URL -u UV_INDEX_URL -u UV_DEFAULT_INDEX -u UV_INDEX -u UV_FIND_LINKS \
    -u PIP_EXTRA_INDEX_URL -u PIP_INDEX_URL -u PIP_FIND_LINKS \
    uv sync --quiet --locked --no-config --default-index https://pypi.org/simple)
fi
"$ROOT/bin/ri" check
[ -z "$FORGE" ] || echo "plataforma padrão: $("$ROOT/bin/ri" forge default "$FORGE")"
DATA="${RI_DATA:-${XDG_DATA_HOME:-$HOME/.local/share}/review-impersonate}"
mkdir -p "$DATA/personas"
[ -f "$DATA/targets.yaml" ] || cp "$ROOT/targets.example.yaml" "$DATA/targets.yaml"
echo
echo "Seus dados (personas, execuções, corpus) ficam em $DATA"
echo
case ":$PATH:" in *":$BIN_DIR:"*) ;; *) echo "aviso: $BIN_DIR não está no PATH; rode os comandos como $ROOT/bin/review-impersonate" ;; esac
echo "No terminal: review-impersonate check   (atalho: ri)"
echo
echo "Abra uma sessão nova do Claude Code e rode:"
echo "  /review-impersonate mr:<url-da-mr>                  # perfil neutro (dentro do repositório, mr:<número>)"
echo "  /review-impersonate as:<usuario> mr:<url-da-mr>     # depois de bin/ri import <pacote> ou /review-persona-build"
