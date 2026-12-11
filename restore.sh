#!/bin/bash
echo "1. Установка программ..."
sudo apt update
xargs -a packages/apt-packages.txt sudo apt install -y
if [ -s packages/flatpak-packages.txt ]; then
    xargs -a packages/flatpak-packages.txt flatpak install -y
fi

echo "2. Восстановление конфигов, шрифтов, иконок и курсоров..."
mkdir -p ~/.config ~/.icons ~/.themes ~/.local/share/fonts
cp -r configs/kitty ~/.config/ 2>/dev/null
cp -r configs/rclone ~/.config/ 2>/dev/null
cp -r configs/conky ~/.config/ 2>/dev/null
cp -r configs/autostart ~/.config/ 2>/dev/null
cp configs/bashrc ~/.bashrc 2>/dev/null
cp -rn configs/icons/* ~/.icons/ 2>/dev/null
cp -rn configs/themes/* ~/.themes/ 2>/dev/null
cp -rn configs/fonts/* ~/.local/share/fonts/ 2>/dev/null
fc-cache -f

if [ -d "configs/ak820-linux-lifeline" ]; then
    echo "3. Установка фикса для беспроводной клавиатуры AK820..."
    cp -r configs/ak820-linux-lifeline ~/
    cd ~/ak820-linux-lifeline && chmod +x install && sudo ./install
    cd - > /dev/null
fi

echo "4. Восстановление всех настроек GNOME..."
dconf load / < gnome/dconf-settings.ini

echo "Готово! Перезайдите в систему (Log Out / Log In)."
