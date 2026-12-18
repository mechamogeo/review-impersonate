#!/usr/bin/env bash
# Liga as skills e os agentes deste repo ao Claude Code do usuário, por symlink.
# Nada é copiado: editar os arquivos aqui muda o comportamento na próxima sessão.
#
#   ./install.sh            instala
#   ./install.sh --remove   desfaz
set -euo pipefail

ROOT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
REMOVE=0; [ "${1:-}" = "--remove" ] && REMOVE=1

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

[ "$REMOVE" = 1 ] && exit 0

chmod +x "$ROOT"/bin/*
for t in glab jq python3 docker git uv; do
  command -v "$t" >/dev/null || echo "aviso: '$t' não está no PATH"
done
command -v uv >/dev/null || echo "aviso: 'uv' não encontrado; bin/ri (route, stats, db, export) não vai rodar"
(cd "$ROOT" && uv sync --quiet --locked) && "$ROOT/bin/ri" check
DATA="${RI_DATA:-${XDG_DATA_HOME:-$HOME/.local/share}/review-impersonate}"
mkdir -p "$DATA/personas"
[ -f "$DATA/targets.yaml" ] || cp "$ROOT/targets.example.yaml" "$DATA/targets.yaml"
echo
echo "Seus dados (personas, execuções, corpus) ficam em $DATA"
echo
echo "Abra uma sessão nova do Claude Code e rode:"
echo "  /review-impersonate mr:<url-da-mr>                  # perfil neutro"
echo "  /review-impersonate as:<usuario> mr:<url-da-mr>     # depois de bin/ri import <pacote> ou /review-persona-build"
