#!/bin/bash
# Claude Code latex-math eklentisi (github.com/atomashevic/claude-latex-math):
# yanıtlardaki LaTeX formüllerini kitty grafik protokolüyle terminalde resim olarak çizer.
# Gereken araçlar eklentinin README'sindeki Arch satırından: TeX Live (latex, dvipng, kpsewhich,
# amsmath/mathtools/bm/preview paketleri) ve ImageMagick.
set -euo pipefail

PKGS=(texlive-bin texlive-basic texlive-latex texlive-latexrecommended texlive-latexextra imagemagick)
missing=()
for p in "${PKGS[@]}"; do pacman -Q "$p" >/dev/null 2>&1 || missing+=("$p"); done
if [ ${#missing[@]} -gt 0 ]; then
    echo "Kuruluyor: ${missing[*]}"
    sudo pacman -S --needed --noconfirm "${missing[@]}"
fi

command -v claude >/dev/null || { echo "HATA: claude bulunamadı (önce Claude CLI'yi kur)" >&2; exit 1; }
if ! grep -qs '"claude-latex-math"' "$HOME/.claude/plugins/known_marketplaces.json"; then
    claude plugin marketplace add atomashevic/claude-latex-math
fi
claude plugin install latex-math@claude-latex-math
echo "latex-math kuruldu. Açık Claude oturumlarında /reload-plugins ile ya da yeni oturumda etkin olur."
