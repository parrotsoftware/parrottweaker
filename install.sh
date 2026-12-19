#!/bin/sh
set -e
mkdir -p "$HOME/.local/share/applications"
install -Dm755 parrottweaker.py "$HOME/.local/bin/parrottweaker"
sed "s|^Exec=.*|Exec=$HOME/.local/bin/parrottweaker|" parrottweaker.desktop \
  > "$HOME/.local/share/applications/parrottweaker.desktop"
echo "Готово. Запуск: parrottweaker или из меню приложений."
