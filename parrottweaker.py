#!/usr/bin/env python3
"""ParrotTweaker: настройка оформления и окон в разных окружениях.

Поддерживаются: GNOME (и Budgie/Unity/Ubuntu), MATE, Cinnamon, XFCE, KDE Plasma.
Окружение определяется автоматически; принудительно: --de gnome|mate|cinnamon|xfce|kde
Опции, которых нет в вашей версии окружения, скрываются автоматически.
Док: GNOME (Dash to Dock / Ubuntu Dock) и панель XFCE.

Зависимости: python3-gi и gir1.2-gtk-4.0 (Debian/Ubuntu/Parrot).
  XFCE: утилита xfconf-query.  KDE: kreadconfig5/6, kwriteconfig5/6, plasma-apply-*.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.parse
import urllib.request
import zipfile

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk

APP_NAME = "ParrotTweaker"
HOME = os.path.expanduser("~")
THEME_DIRS = [f"{HOME}/.themes", f"{HOME}/.local/share/themes", "/usr/share/themes"]
ICON_DIRS = [f"{HOME}/.icons", f"{HOME}/.local/share/icons", "/usr/share/icons"]
KDE_SHARE = [f"{HOME}/.local/share", "/usr/share"]
PROFILE_DIR = os.path.join(GLib.get_user_config_dir(), "parrottweaker", "profiles")

DE_NAMES = {"gnome": "GNOME", "mate": "MATE", "cinnamon": "Cinnamon",
            "xfce": "XFCE", "kde": "KDE Plasma"}
DE = None  # текущее окружение, задаётся в main()

# Одна и та же настройка лежит в разных схемах GSettings у разных окружений.
SCHEMAS = {
    "iface": {"gnome": "org.gnome.desktop.interface",
              "cinnamon": "org.cinnamon.desktop.interface",
              "mate": "org.mate.interface"},
    "wm": {"gnome": "org.gnome.desktop.wm.preferences",
           "cinnamon": "org.cinnamon.desktop.wm.preferences",
           "mate": "org.mate.Marco.general"},
    "mutter": {"gnome": "org.gnome.mutter",
               "cinnamon": "org.cinnamon.muffin",
               "mate": "org.mate.Marco.general"},
    "bg": {"gnome": "org.gnome.desktop.background",
           "cinnamon": "org.cinnamon.desktop.background",
           "mate": "org.mate.background"},
    "night": {"gnome": "org.gnome.settings-daemon.plugins.color",
              "cinnamon": "org.cinnamon.settings-daemon.plugins.color"},
    "mouse": {"mate": "org.mate.peripherals-mouse"},
    "shell": {"gnome": "org.gnome.shell.extensions.user-theme",
              "cinnamon": "org.cinnamon.theme"},
    "winsw": {"gnome": "org.gnome.shell.window-switcher"},
    "appsw": {"gnome": "org.gnome.shell.app-switcher"},
    # Dash to Dock и Ubuntu Dock используют одну и ту же схему
    "dock": {"gnome": "org.gnome.shell.extensions.dash-to-dock"},
}

LAYOUTS = {
    "gnome": ["appmenu:close", "appmenu:minimize,maximize,close",
              ":minimize,maximize,close", "close,minimize,maximize:appmenu", "close:"],
    "cinnamon": ["menu:minimize,maximize,close", ":minimize,maximize,close",
                 "close,minimize,maximize:", "close:"],
    "mate": ["menu:minimize,maximize,close", "menu:close",
             "close,minimize,maximize:menu", ":minimize,maximize,close"],
}
MODIFIERS = ["<Super>", "<Alt>", "<Control>"]
POST = {"kwin": ["dbus-send", "--session", "--type=method_call",
                 "--dest=org.kde.KWin", "/KWin", "org.kde.KWin.reconfigure"]}


INSTALL_HELP = """1. Скачайте архив (.tar.xz, .tar.gz или .zip). На GitHub берите файл из раздела Releases, а не «Source code»: в исходниках готовой темы нет.

2. Распакуйте архив в нужную папку (кнопки ниже открывают их):
   • курсоры и иконки: ~/.local/share/icons
   • темы: ~/.local/share/themes
   • шрифты: ~/.local/share/fonts
   Через терминал:
   tar -xf файл.tar.xz -C ~/.local/share/icons
   unzip файл.zip -d ~/.local/share/icons

3. Проверьте вложенность. Внутри ~/.local/share/icons/ИмяКурсора должна сразу лежать папка cursors (у иконок это файл index.theme), а не ещё одна папка с таким же именем. Если так, поднимите содержимое на уровень выше.

4. Для шрифтов нажмите «Обновить кэш шрифтов».

5. Перезапустите ParrotTweaker, выберите новую тему на вкладке «Внешний вид» и нажмите «Применить».

Если тема не появилась в списке:
   • проверьте командой ls ~/.local/share/icons, что папка лежит именно там;
   • убедитесь, что скачан готовый архив, а не исходники;
   • курсор должен содержать папку cursors, иначе он не считается курсором;
   • тема GTK должна содержать папку gtk-3.0 или gtk-4.0."""


def resources():
    """Где скачать шрифты, курсоры, иконки и темы для текущего окружения."""
    gnome_look = ("GNOME-Look: темы, иконки, курсоры", "https://www.gnome-look.org")
    store = {
        "gnome": [gnome_look, ("GNOME Shell Extensions", "https://extensions.gnome.org")],
        "mate": [gnome_look],
        "cinnamon": [gnome_look, ("Cinnamon Spices: темы, апплеты, расширения",
                                  "https://cinnamon-spices.linuxmint.com")],
        "xfce": [("XFCE-Look: темы, иконки, курсоры", "https://www.xfce-look.org"),
                 gnome_look],
        "kde": [("KDE Store: глобальные темы, курсоры, схемы",
                 "https://store.kde.org")],
    }[DE]
    themes_hint = "Распакуйте тему в ~/.local/share/themes и перезапустите ParrotTweaker."
    if DE == "kde":
        themes_hint = ("Проще всего ставить темы через «Системные параметры» → "
                       "«Внешний вид» → «Получить новое». Вручную: темы Plasma в "
                       "~/.local/share/plasma/desktoptheme, схемы в "
                       "~/.local/share/color-schemes.")
    return [
        ("Шрифты",
         "Распакуйте шрифты в ~/.local/share/fonts, нажмите «Обновить кэш шрифтов» "
         "и выберите шрифт на вкладке «Шрифты».",
         [("Google Fonts", "https://fonts.google.com"),
          ("Nerd Fonts (для терминала)", "https://www.nerdfonts.com/font-downloads"),
          ("Font Squirrel", "https://www.fontsquirrel.com"),
          ("JetBrains Mono", "https://www.jetbrains.com/lp/mono/")]),
        ("Курсоры",
         "Распакуйте папку курсора в ~/.local/share/icons и перезапустите "
         "ParrotTweaker, тема появится в списке.",
         [("Bibata (GitHub)", "https://github.com/ful1e5/Bibata_Cursor")] + store),
        ("Иконки",
         "Распакуйте тему иконок в ~/.local/share/icons.",
         [("Papirus (GitHub)",
           "https://github.com/PapirusDevelopmentTeam/papirus-icon-theme")] + store),
        ("Темы оформления", themes_hint, store),
        ("Доки",
         "Скачайте архив темы дока и установите его на вкладке «Док» (можно по "
         "прямой ссылке на файл). Разработка Plank остановлена, но его темы "
         "продолжают работать.",
         [("GNOME-Look: Docks", GNOME_LOOK_DOCKS)]),
    ]


# ---------- вспомогательные функции ----------
def run(cmd, timeout=15):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return subprocess.CompletedProcess(cmd, 1, "", f"не удалось запустить {cmd[0]}")


def list_dirs(dirs, pred=None):
    """Имена папок, для которых pred(путь) истинно."""
    found = set()
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for name in os.listdir(d):
            path = os.path.join(d, name)
            if os.path.isdir(path) and (pred is None or pred(path)):
                found.add(name)
    return sorted(found)


def list_files(dirs, ext):
    found = set()
    for d in dirs:
        if os.path.isdir(d):
            found.update(f[:-len(ext)] for f in os.listdir(d) if f.endswith(ext))
    return sorted(found)


_cache = {}


def get_settings(schema_id, path=None):
    """(Gio.Settings, схема) или (None, None), если схемы нет в системе."""
    key = (schema_id, path)
    if key not in _cache:
        source = Gio.SettingsSchemaSource.get_default()
        schema = source.lookup(schema_id, True) if source else None
        settings = Gio.Settings.new_full(schema, None, path) if schema else None
        _cache[key] = (settings, schema)
    return _cache[key]


def detect_de(override=None):
    if override:
        return override
    raw = ":".join(os.environ.get(v, "")
                   for v in ("XDG_CURRENT_DESKTOP", "DESKTOP_SESSION")).lower()
    for de, words in (("cinnamon", ("cinnamon",)), ("mate", ("mate",)),
                      ("xfce", ("xfce",)), ("kde", ("kde", "plasma")),
                      ("gnome", ("gnome", "ubuntu", "unity", "budgie"))):
        if any(w in raw for w in words):
            return de
    return "gnome" if get_settings(SCHEMAS["iface"]["gnome"])[0] else None


# ---------- источники значений ----------
class Source:
    """Где лежит настройка: GSettings, xfconf или конфиги KDE."""
    de = None
    post = None
    uid = ""

    def available(self):
        return False

    def read(self):
        raise NotImplementedError

    def write(self, v):
        raise NotImplementedError

    def reset(self):
        raise NotImplementedError

    def enum_items(self):
        return None


class GSource(Source):
    def __init__(self, de, schema_id, key, path=None):
        self.de, self.schema_id, self.key = de, schema_id, key
        self.settings, self.schema = get_settings(schema_id, path)
        self.uid = f"gs:{schema_id}/{key}"

    def available(self):
        return bool(self.settings and self.schema.has_key(self.key))

    def read(self):
        return self.settings.get_value(self.key).unpack()

    def write(self, v):
        t = self.settings.get_value(self.key).get_type_string()
        if t in ("i", "u", "x", "t"):
            v = int(v)
        elif t == "d":
            v = float(v)
        self.settings.set_value(self.key, GLib.Variant(t, v))

    def reset(self):
        self.settings.reset(self.key)

    def enum_items(self):
        rng = self.schema.get_key(self.key).get_range().unpack()
        return list(rng[1]) if rng[0] == "enum" else None


DEFAULTS = {"bool": False, "int": 0, "uint": 0, "double": 0.0, "string": ""}


def parse_value(text, vtype, default):
    text = text.strip()
    if not text:
        return default
    try:
        if vtype == "bool":
            return text.lower() == "true"
        if vtype in ("int", "uint"):
            return int(float(text))
        if vtype == "double":
            return float(text)
    except ValueError:
        return default
    return text


def format_value(v, vtype):
    if vtype == "bool":
        return "true" if v else "false"
    if vtype in ("int", "uint"):
        return str(int(v))
    if vtype == "double":
        return str(float(v))
    return str(v)


class XSource(Source):
    """Свойство xfconf (XFCE)."""
    de = "xfce"

    def __init__(self, channel, prop, vtype, default=None):
        self.channel, self.prop, self.vtype = channel, prop, vtype
        self.default = DEFAULTS[vtype] if default is None else default
        self.uid = f"xf:{channel}:{prop}"

    def available(self):
        return shutil.which("xfconf-query") is not None

    def read(self):
        res = run(["xfconf-query", "-c", self.channel, "-p", self.prop])
        if res.returncode != 0 or not res.stdout.strip():
            return self.default
        return parse_value(res.stdout.splitlines()[0], self.vtype, self.default)

    def write(self, v):
        run(["xfconf-query", "-c", self.channel, "-p", self.prop, "-n",
             "-t", self.vtype, "-s", format_value(v, self.vtype)])

    def reset(self):
        run(["xfconf-query", "-c", self.channel, "-p", self.prop, "-r"])


class KSource(Source):
    """Ключ конфигурации KDE; cmd — команда, которой надо применять значение."""
    de = "kde"

    def __init__(self, file, group, key, vtype, default=None, post=None, cmd=None):
        self.file, self.group, self.key, self.vtype = file, group, key, vtype
        self.default = DEFAULTS[vtype] if default is None else default
        self.post, self.cmd = post, cmd
        self.uid = f"kde:{file}/{group}/{key}"

    @staticmethod
    def tool(prefix):
        for ver in ("6", "5"):
            path = shutil.which(f"{prefix}{ver}")
            if path:
                return path
        return None

    def available(self):
        ok = self.tool("kreadconfig") and self.tool("kwriteconfig")
        return bool(ok and (self.cmd is None or shutil.which(self.cmd[0])))

    def _base(self, tool):
        return [self.tool(tool), "--file", self.file, "--group", self.group,
                "--key", self.key]

    def read(self):
        res = run(self._base("kreadconfig"))
        if res.returncode != 0:
            return self.default
        return parse_value(res.stdout, self.vtype, self.default)

    def write(self, v):
        if self.cmd:
            run([c.replace("{v}", str(v)) for c in self.cmd])
            return
        cmd = self._base("kwriteconfig")
        if self.vtype == "bool":
            cmd += ["--type", "bool"]
        run(cmd + [format_value(v, self.vtype)])

    def reset(self):
        run(self._base("kwriteconfig") + ["--delete"])


def G(group, key, des=None):
    """Источники GSettings для текущего окружения (des — список допустимых)."""
    return [GSource(de, schema, key) for de, schema in SCHEMAS[group].items()
            if de == DE and (des is None or de in des)]


X, K = XSource, KSource


# ---------- строка настроек ----------
class Row:
    """Одна настройка: источник значения + виджет."""

    def __init__(self, label, kind, sources, **opt):
        self.label, self.kind, self.opt = label, kind, opt
        self.source = next(
            (s for s in sources if s.de == DE and s.available()), None)
        self.available = self.source is not None
        self.items = []
        self._last = None
        if self.available:
            value = self.source.read()
            self._build(value)
            self.set_widget(value)
            self._last = self.get_widget()

    @property
    def uid(self):
        return self.source.uid

    def _build(self, current):
        k = self.kind
        if k == "bool":
            self.widget = Gtk.Switch(valign=Gtk.Align.CENTER)
        elif k in ("choice", "enum"):
            items = list((self.source.enum_items() if k == "enum" else None)
                         or self.opt.get("items", []))
            if current not in items:
                items.insert(0, current)
            self.items = items
            self.widget = Gtk.DropDown.new_from_strings(items)
        elif k == "font":
            self.widget = Gtk.FontButton()
        elif k == "number":
            adj = Gtk.Adjustment(
                lower=self.opt["lo"], upper=self.opt["hi"],
                step_increment=self.opt["step"],
                page_increment=self.opt["step"] * 5)
            self.widget = Gtk.SpinButton(
                adjustment=adj, digits=self.opt.get("digits", 0))
        else:
            self.widget = Gtk.Entry()

    def ui_row(self):
        box = Gtk.Box(spacing=12)
        box.append(Gtk.Label(label=self.label, xalign=0, hexpand=True, wrap=True))
        self.widget.set_valign(Gtk.Align.CENTER)
        box.append(self.widget)
        return box

    def get_widget(self):
        k = self.kind
        if k == "bool":
            return self.widget.get_active()
        if k in ("choice", "enum"):
            return self.items[self.widget.get_selected()]
        if k == "font":
            return self.widget.get_font()
        if k == "number":
            return self.widget.get_value()
        return self.widget.get_text()

    def set_widget(self, v):
        k = self.kind
        if k == "bool":
            self.widget.set_active(bool(v))
        elif k in ("choice", "enum"):
            if v in self.items:
                self.widget.set_selected(self.items.index(v))
        elif k == "font":
            self.widget.set_font(v)
        elif k == "number":
            self.widget.set_value(float(v))
        else:
            self.widget.set_text(str(v))

    def apply(self):
        """Записывает значение, если оно изменилось. True — если записано."""
        v = self.get_widget()
        if v == self._last:
            return False
        self.source.write(v)
        self._last = v
        return True

    def reset(self):
        self.source.reset()
        self.set_widget(self.source.read())
        self._last = self.get_widget()


# ---------- обои ----------
def current_wallpaper():
    if DE in ("gnome", "cinnamon"):
        settings, _ = get_settings(SCHEMAS["bg"][DE])
        uri = settings.get_string("picture-uri") if settings else ""
        if uri.startswith("file://"):
            return GLib.filename_from_uri(uri)[0]
    elif DE == "mate":
        settings, _ = get_settings(SCHEMAS["bg"][DE])
        return settings.get_string("picture-filename") if settings else None
    elif DE == "xfce":
        props = xfce_wallpaper_props()
        if props:
            return run(["xfconf-query", "-c", "xfce4-desktop", "-p",
                        props[0]]).stdout.strip() or None
    return None


def xfce_wallpaper_props():
    res = run(["xfconf-query", "-c", "xfce4-desktop", "-l"])
    return [p for p in res.stdout.split() if p.endswith("/last-image")]


def set_wallpaper(path):
    if DE in ("gnome", "cinnamon"):
        settings, schema = get_settings(SCHEMAS["bg"][DE])
        uri = GLib.filename_to_uri(path)
        settings.set_string("picture-uri", uri)
        if schema.has_key("picture-uri-dark"):
            settings.set_string("picture-uri-dark", uri)
    elif DE == "mate":
        get_settings(SCHEMAS["bg"][DE])[0].set_string("picture-filename", path)
    elif DE == "xfce":
        for prop in xfce_wallpaper_props():
            run(["xfconf-query", "-c", "xfce4-desktop", "-p", prop, "-s", path])
    elif DE == "kde":
        run(["plasma-apply-wallpaperimage", path])


def reset_wallpaper():
    if DE in SCHEMAS["bg"]:
        settings, schema = get_settings(SCHEMAS["bg"][DE])
        for key in ("picture-uri", "picture-uri-dark", "picture-filename"):
            if settings and schema.has_key(key):
                settings.reset(key)


# ---------- доки: Plank и установка тем ----------
PLANK_SCHEMA = "net.launchpad.plank.dock.settings"
PLANK_PATH = "/net/launchpad/plank/docks/dock1/"
PLANK_THEME_DIRS = [f"{HOME}/.local/share/plank/themes", "/usr/share/plank/themes"]
DOCK_KINDS = {
    "Тема Plank": f"{HOME}/.local/share/plank/themes",
    "Тема Cairo-Dock": f"{HOME}/.config/cairo-dock/themes",
    "Layout Latte Dock": f"{HOME}/.config/latte",
}
ARCHIVE_SUFFIX = re.compile(r"(\.tar\.[a-z0-9]+|\.tgz|\.tar|\.zip)$", re.I)
GNOME_LOOK_DOCKS = "https://www.gnome-look.org/browse?cat=277&ord=latest"


def P(key):
    """Настройка Plank (dock1); работает в любом окружении, где Plank установлен."""
    return [GSource(DE, PLANK_SCHEMA, key, PLANK_PATH)] if DE else []


def _inside(root, name):
    root = os.path.realpath(root)
    target = os.path.realpath(os.path.join(root, name))
    return target == root or target.startswith(root + os.sep)


def safe_extract(path, dest):
    """Распаковывает zip/tar, отвергая пути за пределами dest и ссылки."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            if not all(_inside(dest, n) for n in z.namelist()):
                raise ValueError("Архив содержит небезопасные пути")
            z.extractall(dest)
        return
    with tarfile.open(path) as t:
        for m in t.getmembers():
            if m.issym() or m.islnk() or not _inside(dest, m.name):
                raise ValueError("Архив содержит небезопасные пути или ссылки")
        kwargs = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
        t.extractall(dest, **kwargs)


def install_dock(path, kind, name=None):
    """Устанавливает тему дока из архива. Возвращает сообщение для статуса."""
    dest_root = DOCK_KINDS[kind]
    stem = ARCHIVE_SUFFIX.sub("", name or os.path.basename(path)) or "dock"
    os.makedirs(dest_root, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        safe_extract(path, tmp)
        if kind == "Layout Latte Dock":
            files = [os.path.join(r, f) for r, _, fs in os.walk(tmp)
                     for f in fs if f.endswith(".latte")]
            if not files:
                raise ValueError("В архиве нет файлов .latte")
            for f in files:
                shutil.copy2(f, dest_root)
            return f"Layout установлено: {len(files)}. Импортируйте в Latte Dock"
        if kind == "Тема Plank":
            srcs = [r for r, _, fs in os.walk(tmp) if "dock.theme" in fs]
            if not srcs:
                raise ValueError("В архиве нет dock.theme: это не тема Plank")
        else:
            entries = os.listdir(tmp)
            one = len(entries) == 1 and os.path.isdir(os.path.join(tmp, entries[0]))
            srcs = [os.path.join(tmp, entries[0]) if one else tmp]
        names = []
        for src in srcs:
            theme = stem if src == tmp else os.path.basename(src)
            target = os.path.join(dest_root, theme)
            if os.path.isdir(target):
                shutil.rmtree(target)
            shutil.copytree(src, target)
            names.append(theme)
    return f"Установлено: {', '.join(names)}. Перезапустите ParrotTweaker"


# ---------- свой GTK CSS ----------
class CssStyle:
    """Свой стиль окон GTK: скругление углов и высота заголовка.

    Пишет блок в ~/.config/gtk-3.0/gtk.css и ~/.config/gtk-4.0/gtk.css.
    """

    START = "/* parrottweaker:start */"
    END = "/* parrottweaker:end */"
    BLOCK = re.compile(re.escape(START) + r".*?" + re.escape(END), re.S)
    DEFAULTS = {"enabled": False, "radius": 12, "header": 46}

    def __init__(self):
        self.enable = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.radius = Gtk.SpinButton(adjustment=Gtk.Adjustment(
            lower=0, upper=32, step_increment=1, page_increment=4))
        self.header = Gtk.SpinButton(adjustment=Gtk.Adjustment(
            lower=24, upper=80, step_increment=2, page_increment=8))
        self.set_values(self._read_existing())

    @staticmethod
    def path(version):
        return os.path.join(GLib.get_user_config_dir(), f"gtk-{version}", "gtk.css")

    def _read_existing(self):
        values = dict(self.DEFAULTS)
        try:
            with open(self.path("4.0")) as f:
                m = self.BLOCK.search(f.read())
        except OSError:
            return values
        if m:
            values["enabled"] = True
            r = re.search(r"border-radius:\s*(\d+)px", m.group(0))
            h = re.search(r"min-height:\s*(\d+)px", m.group(0))
            if r:
                values["radius"] = int(r.group(1))
            if h:
                values["header"] = int(h.group(1))
        return values

    def ui(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        title = Gtk.Label(label="Стиль окон (свой GTK CSS)", xalign=0)
        title.add_css_class("heading")
        box.append(Gtk.Separator())
        box.append(title)
        for text, widget in (("Включить", self.enable),
                             ("Скругление углов, px", self.radius),
                             ("Высота заголовка, px", self.header)):
            row = Gtk.Box(spacing=12)
            row.append(Gtk.Label(label=text, xalign=0, hexpand=True))
            row.append(widget)
            box.append(row)
        hint = Gtk.Label(
            label="Действует в приложениях GTK с собственным заголовком "
                  "после их перезапуска. Чтобы убрать стиль, выключите "
                  "переключатель и нажмите «Применить».",
            xalign=0, wrap=True)
        hint.add_css_class("dim-label")
        box.append(hint)
        return box

    def values(self):
        return {"enabled": self.enable.get_active(),
                "radius": int(self.radius.get_value()),
                "header": int(self.header.get_value())}

    def set_values(self, v):
        self.enable.set_active(bool(v.get("enabled", False)))
        self.radius.set_value(v.get("radius", self.DEFAULTS["radius"]))
        self.header.set_value(v.get("header", self.DEFAULTS["header"]))

    def write(self):
        v = self.values()
        rules = {
            "3.0": f"decoration {{ border-radius: {v['radius']}px {v['radius']}px 0 0; }}",
            "4.0": f"window.csd {{ border-radius: {v['radius']}px; }}",
        }
        for ver, rule in rules.items():
            path = self.path(ver)
            try:
                with open(path) as f:
                    text = f.read()
            except OSError:
                text = ""
            text = self.BLOCK.sub("", text).strip()
            if v["enabled"]:
                block = (f"{self.START}\nheaderbar {{ min-height: {v['header']}px; }}\n"
                         f"{rule}\n{self.END}")
                text = f"{text}\n\n{block}" if text else block
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(text + "\n" if text else "")

    def reset(self):
        self.set_values(self.DEFAULTS)
        self.write()


# ---------- описание страниц ----------
def build_pages():
    def has(sub):
        return lambda p: os.path.isdir(f"{p}/{sub}")

    gtk_themes = list_dirs(THEME_DIRS, lambda p: has("gtk-3.0")(p) or has("gtk-4.0")(p))
    icon_themes = list_dirs(
        ICON_DIRS, lambda p: os.path.isfile(f"{p}/index.theme") and not has("cursors")(p))
    cursor_themes = list_dirs(ICON_DIRS, has("cursors"))
    gnome_shell = [""] + list_dirs(THEME_DIRS, has("gnome-shell"))
    cinnamon_shell = [""] + list_dirs(THEME_DIRS, has("cinnamon"))
    xfwm_themes = list_dirs(THEME_DIRS, has("xfwm4"))
    metacity_themes = list_dirs(THEME_DIRS, has("metacity-1"))
    kde_colors = list_files([f"{d}/color-schemes" for d in KDE_SHARE], ".colors")
    kde_plasma = list_dirs([f"{d}/plasma/desktoptheme" for d in KDE_SHARE])
    kde_look = list_dirs([f"{d}/plasma/look-and-feel" for d in KDE_SHARE])
    layouts = LAYOUTS.get(DE, [])
    kw = "kwin"
    plank_themes = list_dirs(PLANK_THEME_DIRS,
                             lambda p: os.path.isfile(f"{p}/dock.theme"))

    return {
        "Внешний вид": [
            Row("Глобальная тема Plasma", "choice",
                [K("kdeglobals", "KDE", "LookAndFeelPackage", "string",
                   cmd=["lookandfeeltool", "-a", "{v}"])], items=kde_look),
            Row("Тема GTK", "choice",
                G("iface", "gtk-theme") + [X("xsettings", "/Net/ThemeName", "string")],
                items=gtk_themes),
            Row("Цветовая схема", "enum", G("iface", "color-scheme", ["gnome"])),
            Row("Акцентный цвет", "enum", G("iface", "accent-color", ["gnome"])),
            Row("Цветовая схема KDE", "choice",
                [K("kdeglobals", "General", "ColorScheme", "string",
                   cmd=["plasma-apply-colorscheme", "{v}"])], items=kde_colors),
            Row("Тема оформления Plasma", "choice",
                [K("plasmarc", "Theme", "name", "string",
                   cmd=["plasma-apply-desktoptheme", "{v}"])], items=kde_plasma),
            Row("Стиль виджетов Qt", "choice",
                [K("kdeglobals", "KDE", "widgetStyle", "string")],
                items=["Breeze", "Fusion", "Windows"]),
            Row("Иконки", "choice",
                G("iface", "icon-theme") + [
                    X("xsettings", "/Net/IconThemeName", "string"),
                    K("kdeglobals", "Icons", "Theme", "string")],
                items=icon_themes),
            Row("Курсор", "choice",
                G("iface", "cursor-theme", ["gnome", "cinnamon"])
                + G("mouse", "cursor-theme") + [
                    X("xsettings", "/Gtk/CursorThemeName", "string"),
                    K("kcminputrc", "Mouse", "cursorTheme", "string",
                      cmd=["plasma-apply-cursortheme", "{v}"])],
                items=cursor_themes),
            Row("Размер курсора", "number",
                G("iface", "cursor-size", ["gnome", "cinnamon"])
                + G("mouse", "cursor-size") + [
                    X("xsettings", "/Gtk/CursorThemeSize", "int", 24),
                    K("kcminputrc", "Mouse", "cursorSize", "int", 24)],
                lo=16, hi=96, step=8),
            Row("Анимации", "bool",
                G("iface", "enable-animations")
                + [X("xsettings", "/Gtk/EnableAnimations", "bool", True)]),
            Row("Длительность анимаций (0 = выкл.)", "number",
                [K("kdeglobals", "KDE", "AnimationDurationFactor", "double", 1.0)],
                lo=0, hi=4, step=0.25, digits=2),
        ],
        "Шрифты": [
            Row("Интерфейс", "font",
                G("iface", "font-name")
                + [X("xsettings", "/Gtk/FontName", "string")]),
            Row("Документы", "font", G("iface", "document-font-name")),
            Row("Моноширинный", "font",
                G("iface", "monospace-font-name")
                + [X("xsettings", "/Gtk/MonospaceFontName", "string")]),
            Row("Масштаб текста", "number",
                G("iface", "text-scaling-factor", ["gnome", "cinnamon"]),
                lo=0.5, hi=3.0, step=0.05, digits=2),
            Row("DPI шрифтов", "number",
                [X("xsettings", "/Xft/DPI", "int", 96)], lo=48, hi=300, step=6),
        ],
        "Окна": [
            # GNOME / Cinnamon / MATE
            Row("Фокус окна", "enum", G("wm", "focus-mode")),
            Row("Фокус новых окон", "enum", G("wm", "focus-new-windows")),
            Row("Поднимать окно по клику", "bool", G("wm", "raise-on-click")),
            Row("Поднимать окно при наведении", "bool", G("wm", "auto-raise")),
            Row("Задержка подъёма, мс", "number", G("wm", "auto-raise-delay"),
                lo=0, hi=2000, step=50),
            Row("Клавиша перетаскивания окон", "choice",
                G("wm", "mouse-button-modifier"), items=MODIFIERS),
            Row("Менять размер правой кнопкой мыши", "bool",
                G("wm", "resize-with-right-button")),
            Row("Новые окна по центру", "bool",
                G("mutter", "center-new-windows")),
            Row("Прилипание к краям экрана", "bool",
                G("mutter", "edge-tiling", ["gnome", "cinnamon"])
                + G("mutter", "side-by-side-tiling", ["mate"])
                + [X("xfwm4", "/general/tile_on_move", "bool", True),
                   K("kwinrc", "Windows", "ElectricBorderTiling", "bool", True,
                     post=kw)]),
            Row("Авто-развёртывание больших окон", "bool",
                G("mutter", "auto-maximize", ["gnome"])),
            Row("Прикреплять диалоги к родителю", "bool",
                G("mutter", "attach-modal-dialogs")),
            Row("Динамические рабочие столы", "bool",
                G("mutter", "dynamic-workspaces", ["gnome"])),
            Row("Столы только на основном мониторе", "bool",
                G("mutter", "workspaces-only-on-primary", ["gnome", "cinnamon"])),
            Row("Число рабочих столов", "number",
                G("wm", "num-workspaces")
                + [X("xfwm4", "/general/workspace_count", "int", 4)],
                lo=1, hi=16, step=1),
            Row("Alt+Tab: только текущий стол (окна)", "bool",
                G("winsw", "current-workspace-only")),
            Row("Alt+Tab: только текущий стол (приложения)", "bool",
                G("appsw", "current-workspace-only")),
            Row("Активные углы", "bool", G("iface", "enable-hot-corners", ["gnome"])),
            # XFCE
            Row("Фокус по клику (иначе по наведению)", "bool",
                [X("xfwm4", "/general/click_to_focus", "bool", True)]),
            Row("Поднимать окно при фокусе", "bool",
                [X("xfwm4", "/general/raise_on_focus", "bool", False)]),
            Row("Поднимать окно по клику", "bool",
                [X("xfwm4", "/general/raise_on_click", "bool", True)]),
            Row("Задержка подъёма, мс", "number",
                [X("xfwm4", "/general/raise_delay", "int", 250)],
                lo=0, hi=2000, step=50),
            Row("Фокус новых окон", "bool",
                [X("xfwm4", "/general/focus_new", "bool", True)]),
            Row("Размещение новых окон", "choice",
                [X("xfwm4", "/general/placement_mode", "string", "center")],
                items=["center", "mouse"]),
            Row("Прилипание к краям окон", "bool",
                [X("xfwm4", "/general/snap_to_border", "bool", True)]),
            Row("Прилипание к другим окнам", "bool",
                [X("xfwm4", "/general/snap_to_windows", "bool", False)]),
            Row("Дистанция прилипания, px", "number",
                [X("xfwm4", "/general/snap_width", "int", 10)], lo=1, hi=50, step=1),
            Row("Переход между столами по краю экрана", "bool",
                [X("xfwm4", "/general/wrap_workspaces", "bool", False)]),
            # KDE
            Row("Политика фокуса", "choice",
                [K("kwinrc", "Windows", "FocusPolicy", "string", "ClickToFocus",
                   post=kw)],
                items=["ClickToFocus", "FocusFollowsMouse", "FocusUnderMouse",
                       "FocusStrictlyUnderMouse"]),
            Row("Поднимать окно при наведении", "bool",
                [K("kwinrc", "Windows", "AutoRaise", "bool", False, post=kw)]),
            Row("Задержка подъёма, мс", "number",
                [K("kwinrc", "Windows", "AutoRaiseInterval", "int", 750, post=kw)],
                lo=0, hi=3000, step=50),
            Row("Поднимать окно по клику", "bool",
                [K("kwinrc", "Windows", "ClickRaise", "bool", True, post=kw)]),
            Row("Размещение новых окон", "choice",
                [K("kwinrc", "Windows", "Placement", "string", "Centered", post=kw)],
                items=["Centered", "Smart", "Maximizing", "Random", "Cascade",
                       "UnderMouse"]),
            Row("Развёртывание у верхнего края", "bool",
                [K("kwinrc", "Windows", "ElectricBorderMaximize", "bool", True,
                   post=kw)]),
            Row("Развёрнутые окна без рамки", "bool",
                [K("kwinrc", "Windows", "BorderlessMaximizedWindows", "bool", False,
                   post=kw)]),
        ],
        "Заголовок окна": [
            Row("Кнопки окна", "choice", G("wm", "button-layout"), items=layouts),
            Row("Двойной клик по заголовку", "enum",
                G("wm", "action-double-click-titlebar")),
            Row("Средний клик по заголовку", "enum",
                G("wm", "action-middle-click-titlebar")),
            Row("Правый клик по заголовку", "enum",
                G("wm", "action-right-click-titlebar")),
            Row("Тема границ окон", "choice",
                G("wm", "theme", ["cinnamon", "mate"]), items=metacity_themes),
            Row("Шрифт заголовка как в системе", "bool",
                G("wm", "titlebar-uses-system-font", ["gnome", "cinnamon", "mate"])),
            Row("Шрифт заголовка", "font",
                G("wm", "titlebar-font")
                + [X("xfwm4", "/general/title_font", "string")]),
            # XFCE
            Row("Тема окон (xfwm4)", "choice",
                [X("xfwm4", "/general/theme", "string", "Default")],
                items=xfwm_themes),
            Row("Кнопки окна", "choice",
                [X("xfwm4", "/general/button_layout", "string", "O|SHMC")],
                items=["O|SHMC", "O|HMC", "|HMC", "CHM|O"]),
            Row("Выравнивание заголовка", "choice",
                [X("xfwm4", "/general/title_alignment", "string", "center")],
                items=["left", "center", "right"]),
            Row("Двойной клик по заголовку", "choice",
                [X("xfwm4", "/general/double_click_action", "string", "maximize")],
                items=["maximize", "shade", "hide", "fill", "none"]),
            Row("Развёрнутые окна без заголовка", "bool",
                [X("xfwm4", "/general/titleless_maximize", "bool", False)]),
            Row("Развёрнутые окна без рамки", "bool",
                [X("xfwm4", "/general/borderless_maximize", "bool", True)]),
            # KDE
            Row("Кнопки слева", "choice",
                [K("kwinrc", "org.kde.kdecoration2", "ButtonsOnLeft", "string", "M",
                   post=kw)], items=["M", "MS", ""]),
            Row("Кнопки справа", "choice",
                [K("kwinrc", "org.kde.kdecoration2", "ButtonsOnRight", "string",
                   "IAX", post=kw)], items=["IAX", "HIAX", "X", "IX"]),
            Row("Толщина рамки", "choice",
                [K("kwinrc", "org.kde.kdecoration2", "BorderSize", "string",
                   "Normal", post=kw)],
                items=["None", "NoSides", "Tiny", "Normal", "Large", "VeryLarge",
                       "Huge", "VeryHuge", "Oversized"]),
            Row("Двойной клик по заголовку", "choice",
                [K("kwinrc", "Windows", "TitlebarDoubleClickCommand", "string",
                   "Maximize", post=kw)],
                items=["Maximize", "Shade", "Lower", "Minimize", "OnAllDesktops",
                       "Close", "Nothing"]),
        ],
        "Эффекты окон": [
            Row("Композитинг", "bool",
                G("wm", "compositing-manager", ["mate"])
                + [X("xfwm4", "/general/use_compositing", "bool", True)]),
            Row("Быстрое переключение Alt+Tab", "bool",
                G("wm", "compositing-fast-alt-tab", ["mate"])),
            Row("Непрозрачность окон, %", "number",
                [X("xfwm4", "/general/frame_opacity", "int", 100)],
                lo=10, hi=100, step=5),
            Row("Непрозрачность неактивных окон, %", "number",
                [X("xfwm4", "/general/inactive_opacity", "int", 100)],
                lo=10, hi=100, step=5),
            Row("Непрозрачность при перемещении, %", "number",
                [X("xfwm4", "/general/move_opacity", "int", 100)],
                lo=10, hi=100, step=5),
            Row("Непрозрачность при изменении размера, %", "number",
                [X("xfwm4", "/general/resize_opacity", "int", 100)],
                lo=10, hi=100, step=5),
            Row("Непрозрачность всплывающих окон, %", "number",
                [X("xfwm4", "/general/popup_opacity", "int", 100)],
                lo=10, hi=100, step=5),
            Row("Тень окон", "bool",
                [X("xfwm4", "/general/show_frame_shadow", "bool", True)]),
            Row("Тень панелей", "bool",
                [X("xfwm4", "/general/show_dock_shadow", "bool", True)]),
            Row("Тень всплывающих окон", "bool",
                [X("xfwm4", "/general/show_popup_shadow", "bool", False)]),
            Row("Размытие фона (Blur)", "bool",
                [K("kwinrc", "Plugins", "blurEnabled", "bool", False, post=kw)]),
            Row("Дрожащие окна", "bool",
                [K("kwinrc", "Plugins", "wobblywindowsEnabled", "bool", False,
                   post=kw)]),
            Row("Эффект «лампа» при сворачивании", "bool",
                [K("kwinrc", "Plugins", "magiclampEnabled", "bool", False, post=kw)]),
        ],
        "Панель": [
            Row("Формат часов", "enum", G("iface", "clock-format", ["gnome"])),
            Row("24-часовой формат", "bool", G("iface", "clock-use-24h", ["cinnamon"])),
            Row("Секунды", "bool",
                G("iface", "clock-show-seconds", ["gnome", "cinnamon"])),
            Row("День недели", "bool", G("iface", "clock-show-weekday", ["gnome"])),
            Row("Дата", "bool", G("iface", "clock-show-date", ["gnome", "cinnamon"])),
            Row("Процент заряда", "bool",
                G("iface", "show-battery-percentage", ["gnome"])),
            Row("Тема оболочки (нужно User Themes)", "choice",
                G("shell", "name", ["gnome"]), items=gnome_shell),
            Row("Тема оболочки", "choice",
                G("shell", "name", ["cinnamon"]), items=cinnamon_shell),
        ],
        "Док": [
            # GNOME: Dash to Dock / Ubuntu Dock
            Row("Положение дока", "enum", G("dock", "dock-position")),
            Row("Размер значков, px", "number", G("dock", "dash-max-icon-size"),
                lo=16, hi=64, step=2),
            Row("Растянуть на всю высоту (ширину)", "bool",
                G("dock", "extend-height")),
            Row("Всегда на виду (панель)", "bool", G("dock", "dock-fixed")),
            Row("Автоскрытие", "bool", G("dock", "autohide")),
            Row("Умное скрытие (если мешает окнам)", "bool", G("dock", "intellihide")),
            Row("Кнопка «Приложения» сверху (слева)", "bool",
                G("dock", "show-apps-at-top")),
            Row("Показывать корзину", "bool", G("dock", "show-trash")),
            Row("Показывать диски", "bool", G("dock", "show-mounts")),
            Row("Показывать на всех мониторах", "bool", G("dock", "multi-monitor")),
            Row("Только окна текущего стола", "bool", G("dock", "isolate-workspaces")),
            Row("Прозрачность", "enum", G("dock", "transparency-mode")),
            Row("Действие по клику на значок", "enum", G("dock", "click-action")),
            Row("Стиль индикатора запущенных", "enum",
                G("dock", "running-indicator-style")),
            # Plank (любое окружение)
            Row("Plank: тема", "choice", P("theme"), items=plank_themes),
            Row("Plank: положение", "enum", P("position")),
            Row("Plank: размер значков, px", "number", P("icon-size"),
                lo=16, hi=128, step=4),
            Row("Plank: скрытие", "enum", P("hide-mode")),
            # XFCE: панель (panel-1)
            Row("Размер панели, px", "number",
                [X("xfce4-panel", "/panels/panel-1/size", "uint", 30)],
                lo=16, hi=128, step=2),
            Row("Размер значков панели (0 = авто)", "number",
                [X("xfce4-panel", "/panels/panel-1/icon-size", "uint", 0)],
                lo=0, hi=128, step=2),
            Row("Длина панели, %", "number",
                [X("xfce4-panel", "/panels/panel-1/length", "uint", 100)],
                lo=10, hi=100, step=5),
            Row("Автоскрытие (0 — нет, 1 — умное, 2 — всегда)", "number",
                [X("xfce4-panel", "/panels/panel-1/autohide-behavior", "uint", 0)],
                lo=0, hi=2, step=1),
            Row("Число рядов", "number",
                [X("xfce4-panel", "/panels/panel-1/nrows", "uint", 1)],
                lo=1, hi=6, step=1),
            Row("Вертикальная панель", "bool",
                [X("xfce4-panel", "/panels/panel-1/mode", "uint", 0)]),
        ],
        "Ночной свет": [
            Row("Включить", "bool",
                G("night", "night-light-enabled")
                + [K("kwinrc", "NightColor", "Active", "bool", False, post=kw)]),
            Row("Автоматическое расписание", "bool",
                G("night", "night-light-schedule-automatic")),
            Row("Режим", "choice",
                [K("kwinrc", "NightColor", "Mode", "string", "Automatic", post=kw)],
                items=["Automatic", "Location", "Times", "Constant"]),
            Row("Температура (K)", "number",
                G("night", "night-light-temperature")
                + [K("kwinrc", "NightColor", "NightTemperature", "int", 4500,
                     post=kw)],
                lo=1000, hi=6500, step=100),
        ],
    }


class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        title = APP_NAME + (f" — {DE_NAMES[DE]}" if DE else "")
        super().__init__(application=app, title=title)
        self.set_default_size(680, 640)
        self.wallpaper = None
        self.rows = []

        if DE is None:
            self.set_child(Gtk.Label(
                label="Не удалось определить рабочее окружение.\n"
                      "Запустите с параметром: --de gnome|mate|cinnamon|xfce|kde",
                margin_top=40, margin_bottom=40, margin_start=40, margin_end=40))
            return

        self.css = CssStyle()
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_child(outer)
        nb = self.nb = Gtk.Notebook(tab_pos=Gtk.PositionType.LEFT, vexpand=True)
        outer.append(nb)

        for name, rows in build_pages().items():
            shown = [r for r in rows if r.available]
            extra = self._extra(name)
            if not shown and extra is None:
                continue
            self.rows += shown
            nb.append_page(self._scroll(self._page(shown, extra)),
                           Gtk.Label(label=name))
        nb.append_page(self._scroll(self._wallpaper_page()), Gtk.Label(label="Обои"))
        self.res_page = nb.append_page(self._scroll(self._resources_page()),
                                       Gtk.Label(label="Где скачать"))
        if DE == "gnome":
            nb.append_page(self._scroll(self._extensions_page()),
                           Gtk.Label(label="Расширения"))
        nb.append_page(self._scroll(self._profiles_page()),
                       Gtk.Label(label="Профили"))

        bar = Gtk.Box(spacing=8, margin_top=8, margin_bottom=8,
                      margin_start=12, margin_end=12)
        apply_btn = Gtk.Button(label="Применить")
        apply_btn.add_css_class("suggested-action")
        apply_btn.connect("clicked", lambda _b: self.apply())
        reset_btn = Gtk.Button(label="Сбросить к стандартным")
        reset_btn.connect("clicked", lambda _b: self.reset_all())
        self.status = Gtk.Label(label="", xalign=0, hexpand=True)
        bar.append(apply_btn)
        bar.append(reset_btn)
        bar.append(self.status)
        outer.append(bar)

    # --- построение страниц ---
    @staticmethod
    def _scroll(child):
        return Gtk.ScrolledWindow(child=child, hscrollbar_policy=Gtk.PolicyType.NEVER)

    @staticmethod
    def _box():
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(16)
        return box

    def _page(self, rows, extra=None):
        box = self._box()
        for r in rows:
            box.append(r.ui_row())
        if extra is not None:
            box.append(extra)
        return box

    def _extra(self, name):
        parts = []
        if name == "Заголовок окна" and DE != "kde":
            parts.append(self.css.ui())
        if name == "Док" and DE in ("gnome", "xfce"):
            if DE == "gnome" and not get_settings(SCHEMAS["dock"]["gnome"])[0]:
                text = ("Док не найден. Установите расширение Dash to Dock "
                        "(пакет gnome-shell-extension-dash-to-dock) или используйте "
                        "Ubuntu Dock и перезапустите ParrotTweaker.")
            elif DE == "gnome":
                text = "Настройки Dash to Dock / Ubuntu Dock. Расширение должно быть включено."
            else:
                text = "Настройки первой панели XFCE (panel-1)."
            note = Gtk.Label(label=text, xalign=0, wrap=True)
            note.add_css_class("dim-label")
            parts.append(note)
        if name == "Док":
            parts.append(self._dock_install_ui())
        jump = {"Внешний вид": "Где скачать темы, иконки и курсоры →",
                "Шрифты": "Где скачать шрифты →"}.get(name)
        if jump:
            btn = Gtk.Button(label=jump, halign=Gtk.Align.START)
            btn.connect("clicked", lambda _b: self.nb.set_current_page(self.res_page))
            parts.append(btn)
        if not parts:
            return None
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for part in parts:
            box.append(part)
        return box

    def _dock_install_ui(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(Gtk.Separator())
        head = Gtk.Label(label="Загрузить свой док (gnome-look.org)", xalign=0)
        head.add_css_class("heading")
        box.append(head)
        note = Gtk.Label(
            label="Откройте категорию Docks, скачайте архив с темой и выберите его "
                  "ниже. Либо вставьте прямую ссылку на файл (адрес кнопки "
                  "скачивания на странице темы). Укажите тип темы.",
            xalign=0, wrap=True)
        note.add_css_class("dim-label")
        box.append(note)
        box.append(Gtk.LinkButton(uri=GNOME_LOOK_DOCKS, label="Открыть GNOME-Look: Docks",
                                  halign=Gtk.Align.START))
        row = Gtk.Box(spacing=12)
        row.append(Gtk.Label(label="Тип темы", xalign=0, hexpand=True))
        self.dock_kind = Gtk.DropDown.new_from_strings(list(DOCK_KINDS))
        row.append(self.dock_kind)
        box.append(row)
        pick = Gtk.Button(label="Выбрать архив…", halign=Gtk.Align.START)
        pick.connect("clicked", self._pick_dock_archive)
        box.append(pick)
        self.dock_url = Gtk.Entry(placeholder_text="Прямая ссылка на архив (https://…)")
        box.append(self.dock_url)
        dl = Gtk.Button(label="Скачать и установить", halign=Gtk.Align.START)
        dl.connect("clicked", lambda _b: self._download_dock())
        box.append(dl)
        return box

    def _dock_kind(self):
        return list(DOCK_KINDS)[self.dock_kind.get_selected()]

    def _pick_dock_archive(self, _btn):
        dialog = Gtk.FileChooserNative(
            title="Выберите архив с темой дока", transient_for=self,
            action=Gtk.FileChooserAction.OPEN)
        flt = Gtk.FileFilter()
        flt.set_name("Архивы")
        for pat in ("*.zip", "*.tar", "*.tar.*", "*.tgz"):
            flt.add_pattern(pat)
        dialog.add_filter(flt)

        def on_response(d, resp):
            if resp == Gtk.ResponseType.ACCEPT and d.get_file().get_path():
                self._install_dock(d.get_file().get_path())

        dialog.connect("response", on_response)
        dialog.show()
        self._dialog = dialog

    def _install_dock(self, path):
        try:
            self.say(install_dock(path, self._dock_kind()))
        except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as e:
            self.say(f"Ошибка установки: {e}")

    def _download_dock(self):
        url = self.dock_url.get_text().strip()
        if not url.lower().startswith(("http://", "https://")):
            self.say("Вставьте прямую ссылку на архив (http или https)")
            return
        kind = self._dock_kind()
        name = os.path.basename(urllib.parse.urlparse(url).path)
        self.say("Скачивание…")

        def work():
            tmp = None
            try:
                fd, tmp = tempfile.mkstemp(prefix="parrottweaker-")
                with os.fdopen(fd, "wb") as out, \
                        urllib.request.urlopen(url, timeout=60) as resp:
                    shutil.copyfileobj(resp, out)
                msg = install_dock(tmp, kind, name)
            except Exception as e:  # сеть, формат архива, права доступа
                msg = f"Ошибка: {e}"
            finally:
                if tmp and os.path.exists(tmp):
                    os.remove(tmp)
            GLib.idle_add(self.say, msg)

        threading.Thread(target=work, daemon=True).start()

    def _resources_page(self):
        box = self._box()
        for title, hint, links in resources():
            head = Gtk.Label(label=title, xalign=0)
            head.add_css_class("heading")
            box.append(head)
            note = Gtk.Label(label=hint, xalign=0, wrap=True)
            note.add_css_class("dim-label")
            box.append(note)
            for text, url in links:
                box.append(Gtk.LinkButton(uri=url, label=text, halign=Gtk.Align.START))
        box.append(Gtk.Separator())
        head = Gtk.Label(label="Как установить курсор, иконки, тему или шрифт", xalign=0)
        head.add_css_class("heading")
        box.append(head)
        box.append(Gtk.Label(label=INSTALL_HELP, xalign=0, wrap=True, selectable=True))
        box.append(Gtk.Separator())
        box.append(Gtk.Label(label="Папки для установки", xalign=0))
        row = Gtk.Box(spacing=8, homogeneous=True)
        folders = (("Шрифты", f"{HOME}/.local/share/fonts"),
                   ("Курсоры и иконки", f"{HOME}/.local/share/icons"),
                   ("Темы", f"{HOME}/.local/share/themes"))
        for text, path in folders:
            btn = Gtk.Button(label=text)
            btn.connect("clicked", lambda _b, p=path: self.open_dir(p))
            row.append(btn)
        box.append(row)
        cache = Gtk.Button(label="Обновить кэш шрифтов", halign=Gtk.Align.START)
        cache.connect("clicked", lambda _b: self.refresh_fonts())
        box.append(cache)
        return box

    def open_dir(self, path):
        os.makedirs(path, exist_ok=True)
        try:
            Gio.AppInfo.launch_default_for_uri(GLib.filename_to_uri(path), None)
        except GLib.Error as e:
            self.say(f"Не удалось открыть папку: {e.message}")

    def refresh_fonts(self):
        res = run(["fc-cache", "-f"], timeout=120)
        self.say("Кэш шрифтов обновлён" if res.returncode == 0
                 else "Не удалось выполнить fc-cache")

    def _wallpaper_page(self):
        box = self._box()
        self.preview = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.COVER)
        self.preview.set_size_request(-1, 220)
        box.append(self.preview)
        btn = Gtk.Button(label="Выбрать картинку…")
        btn.connect("clicked", self._pick_wallpaper)
        box.append(btn)
        row = Row("Режим отображения", "enum", G("bg", "picture-options"))
        if row.available:
            self.rows.append(row)
            box.append(row.ui_row())
        path = current_wallpaper()
        if path and os.path.isfile(path):
            self.preview.set_filename(path)
        return box

    def _pick_wallpaper(self, _btn):
        dialog = Gtk.FileChooserNative(
            title="Выберите обои", transient_for=self,
            action=Gtk.FileChooserAction.OPEN)
        flt = Gtk.FileFilter()
        flt.set_name("Изображения")
        for mime in ("image/jpeg", "image/png", "image/webp"):
            flt.add_mime_type(mime)
        dialog.add_filter(flt)

        def on_response(d, resp):
            if resp == Gtk.ResponseType.ACCEPT and d.get_file().get_path():
                self._set_wallpaper(d.get_file().get_path())

        dialog.connect("response", on_response)
        dialog.show()
        self._dialog = dialog  # чтобы объект не удалился сборщиком мусора

    def _set_wallpaper(self, path):
        self.wallpaper = path
        if os.path.isfile(path):
            self.preview.set_filename(path)

    def _extensions_page(self):
        box = self._box()
        note = Gtk.Label(
            label="Расширения включаются и выключаются сразу, без кнопки «Применить».",
            xalign=0, wrap=True)
        note.add_css_class("dim-label")
        box.append(note)
        if not shutil.which("gnome-extensions"):
            box.append(Gtk.Label(label="Утилита gnome-extensions не найдена."))
            return box
        all_ext = run(["gnome-extensions", "list"]).stdout.split()
        enabled = set(run(["gnome-extensions", "list", "--enabled"]).stdout.split())
        if not all_ext:
            box.append(Gtk.Label(label="Расширения не установлены."))
        for uuid in sorted(all_ext):
            row = Gtk.Box(spacing=12)
            row.append(Gtk.Label(label=uuid, xalign=0, hexpand=True, ellipsize=3))
            sw = Gtk.Switch(active=uuid in enabled, valign=Gtk.Align.CENTER)
            sw.connect("notify::active", self._toggle_extension, uuid)
            row.append(sw)
            box.append(row)
        return box

    def _toggle_extension(self, sw, _param, uuid):
        cmd = "enable" if sw.get_active() else "disable"
        res = run(["gnome-extensions", cmd, uuid])
        self.say(f"{uuid}: {'включено' if cmd == 'enable' else 'выключено'}"
                 if res.returncode == 0 else f"Ошибка: {res.stderr.strip()}")

    def _profiles_page(self):
        box = self._box()
        box.append(Gtk.Label(
            label="Профиль — сохранённый набор всех настроек, стиля окон и обоев "
                  "для этого окружения.", xalign=0, wrap=True))
        self.profile_dd = Gtk.DropDown()
        box.append(self.profile_dd)
        buttons = Gtk.Box(spacing=8)
        load = Gtk.Button(label="Загрузить и применить")
        load.connect("clicked", lambda _b: self.load_profile())
        delete = Gtk.Button(label="Удалить")
        delete.connect("clicked", lambda _b: self.delete_profile())
        buttons.append(load)
        buttons.append(delete)
        box.append(buttons)
        box.append(Gtk.Separator())
        self.profile_name = Gtk.Entry(placeholder_text="Имя нового профиля")
        box.append(self.profile_name)
        save = Gtk.Button(label="Сохранить текущие настройки")
        save.connect("clicked", lambda _b: self.save_profile())
        box.append(save)
        self.refresh_profiles()
        return box

    # --- действия ---
    def say(self, text):
        self.status.set_text(text)

    def apply(self):
        post = set()
        for r in self.rows:
            if r.apply() and r.source.post:
                post.add(r.source.post)
        if self.wallpaper:
            set_wallpaper(self.wallpaper)
        if DE != "kde":
            self.css.write()
        for p in post:
            run(POST[p])
        Gio.Settings.sync()
        self.say("Применено")

    def reset_all(self):
        post = set()
        for r in self.rows:
            r.reset()
            if r.source.post:
                post.add(r.source.post)
        reset_wallpaper()
        self.wallpaper = None
        if DE != "kde":
            self.css.reset()
        for p in post:
            run(POST[p])
        Gio.Settings.sync()
        self.say("Настройки сброшены")

    def profile_names(self):
        os.makedirs(PROFILE_DIR, exist_ok=True)
        return sorted(f[:-5] for f in os.listdir(PROFILE_DIR) if f.endswith(".json"))

    def refresh_profiles(self):
        self.profile_dd.set_model(Gtk.StringList.new(self.profile_names()))

    def selected_profile(self):
        names = self.profile_names()
        i = self.profile_dd.get_selected()
        return names[i] if names and i < len(names) else None

    def save_profile(self):
        name = re.sub(r"[^\w\- ]", "", self.profile_name.get_text()).strip()
        if not name:
            self.say("Введите имя профиля")
            return
        data = {
            "de": DE,
            "values": {r.uid: r.get_widget() for r in self.rows},
            "wallpaper": self.wallpaper,
            "css": self.css.values(),
        }
        os.makedirs(PROFILE_DIR, exist_ok=True)
        with open(os.path.join(PROFILE_DIR, name + ".json"), "w") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        self.refresh_profiles()
        self.say(f"Профиль «{name}» сохранён")

    def load_profile(self):
        name = self.selected_profile()
        if not name:
            self.say("Нет сохранённых профилей")
            return
        with open(os.path.join(PROFILE_DIR, name + ".json")) as f:
            data = json.load(f)
        if data.get("de") not in (None, DE):
            self.say(f"Профиль создан для {DE_NAMES.get(data['de'], data['de'])}")
            return
        for r in self.rows:
            if r.uid in data.get("values", {}):
                r.set_widget(data["values"][r.uid])
        if data.get("wallpaper"):
            self._set_wallpaper(data["wallpaper"])
        if "css" in data:
            self.css.set_values(data["css"])
        self.apply()
        self.say(f"Профиль «{name}» применён")

    def delete_profile(self):
        name = self.selected_profile()
        if name:
            os.remove(os.path.join(PROFILE_DIR, name + ".json"))
            self.refresh_profiles()
            self.say(f"Профиль «{name}» удалён")


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="local.parrottweaker")

    def do_activate(self):
        Window(self).present()


def main():
    global DE
    parser = argparse.ArgumentParser(description=f"{APP_NAME}: настройка окружения")
    parser.add_argument("--de", choices=list(DE_NAMES),
                        help="принудительно выбрать окружение")
    args, _ = parser.parse_known_args()
    DE = detect_de(args.de)
    App().run([sys.argv[0]])


if __name__ == "__main__":
    main()
