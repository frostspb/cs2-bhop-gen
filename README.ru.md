[English](README.md) | [Русский](README.ru.md)

# CS2 Bhop Map Generator

`cs2-bhop-gen` — процедурный генератор карт для bunny-hop в Counter-Strike 2: Python-пакет без
сторонних runtime-зависимостей (`dependencies = []`), который выдаёт файлы `.vmap` для Source 2, и
отдельный Windows-лаунчер на WPF, который запускает генерацию, компиляцию и игру. Лаунчер лежит на
странице [Releases](https://github.com/frostspb/cs2-bhop-gen/releases); ему не нужны ни Python, ни
установленный .NET.

## 1. Для пользователей

### Установка и запуск

1. Скачайте `BhopLauncher-win-x64-v1.0.0.zip` со страницы [GitHub Releases](https://github.com/frostspb/cs2-bhop-gen/releases) и распакуйте в любое место.
2. Запустите `BhopLauncher.exe`, проверьте папку CS2 (по умолчанию `C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive`), задайте имя карты, seed, количество платформ и пресет, нажмите **«Собрать всё (all)»**, затем **«Запустить в CS2»**.

Требования: Windows x64 и установленная Counter-Strike 2.

### Возможности

| Область | Что есть |
| --- | --- |
| Трассы | Многоярусные трассы строятся по баллистической модели прыжка и проверяются валидатором досягаемости до записи `.vmap`; при блокирующем нарушении файл не создаётся, сборка прерывается. |
| Пресеты | `easy`, `medium` (по умолчанию), `hard`. Меняются диапазоны зазора и перепада высоты, ограничения поворота, плотность surf-рамп (одна рампа на 5 / 4 / 3 сегмента) и высота подъёма push. |
| Push-зоны | Шахты `trigger_push` с рассчитанной дугой полёта и ярусные волны, которые поднимаются push-зонами (по умолчанию) или ступенчатым подъёмом. |
| Surf-рампы | Клиновидные surf-рампы вдоль трассы; на картах от 24 платформ встречается одна зеркальная пара рамп с перелётом между ними. |
| Желоба | U-образные жёлоба (пол и две боковые стенки) для крутых спусков между ярусами. |
| Секреты | Несколько скрытых боковых платформ в стороне от основного пути (по умолчанию 1-2 на карту); отключаются флагом `--secrets off`. |
| Темы | Четыре темы: `hazard_industrial` (по умолчанию), `greybox_dev`, `flat_plastic_lab`, `concrete_facility`; каждая доступна в режиме `day` (по умолчанию) или `night`. |
| Серверные cvar | Bhop-cvar вшиваются в карту через `logic_auto` и `point_servercommand` (отключаются флагом `--no-cvars`). |
| Запуск | **«Запустить в CS2»** стартует CS2 с `-insecure` и bhop-cvar (`sv_cheats 1`, `sv_autobunnyhopping 1`, `sv_enablebunnyhopping 1`, `sv_airaccelerate 1000`, `sv_maxspeed 3500`). |
| Превью | После генерации лаунчер рисует 2D-превью трассы (рядом лежит `<name>.preview.json`): панели **«Сверху»** и **«Сбоку»**. |
| Ход сборки | Полоса этапов со временем и логом: «Генерация», «Проверка досягаемости», «Геометрия», «Видимость (VIS3)», «Запекание света vrad3», «Упаковка .vpk», «Локальная копия в game/csgo/maps», «Готово». По завершении лаунчер подаёт системный звук успеха или ошибки; **«Отмена»** прерывает текущий шаг. |
| Каталог карт | Список имён карт показывает уже собранные карты из папок CS2; кнопка **«📁»** открывает папку карт. |
| Очистка | **«Очистить старые .vpk»** после подтверждения удаляет все `bhop_*.vpk` из папки карт аддона и из `game\csgo\maps`. |

### Куда попадают файлы

| Артефакт | Путь (от папки CS2) |
| --- | --- |
| Исходный `.vmap` и `<name>.preview.json` | `content\csgo_addons\bhop_ai\maps` |
| Скомпилированный VPK аддона (`<name>.vpk`) | `game\csgo_addons\bhop_ai\maps` |
| Опубликованная копия (отсюда CS2 загружает карту) | `game\csgo\maps` |

**«Запустить в CS2»** при необходимости копирует свежий VPK в `game\csgo\maps` и запускает CS2 без
`-addon`: только что собранный VPK аддона игра не монтирует.

### Известные ограничения

- Основное время компиляции уходит на видимость (VIS3): полная сборка занимает около 15 минут даже для небольшой карты.
- Очень длинные сложные трассы (60+ платформ) на части seed'ов падают с `TrajectoryError`; выберите другой seed.
- Карты запускаются только локально (`-insecure`); в Steam Workshop ничего не выгружается.

## 2. Для разработчиков

### Структура репозитория

```text
src/bhop_gen/               Python-пакет генератора
  kv3/                      текстовый KV3 и сборщики схемы .vmap (сущности, браши, I/O)
  geometry/                 AABB, меши, баллистика, рампы, жёлоба, пары рамп, секреты
  geometry/trajectory/      планировщик траектории, пресеты, волны, генерация рамп
  geometry/reachability/    модель досягаемости, правила и валидатор
  layouts/                  раскладка карты: push, телепорты, геометрия, комнаты, декор, скайлайн, орнаменты
  compiler/runner.py        обёртка над resourcecompiler.exe (потоковый вывод компилятора)
  data/themes.json          материалы, небо и свет тем
  cli.py, preview.py, push_lab.py, themes.py
launcher/                   WPF-лаунчер на C# (.NET 8) и xUnit-тесты; подробности в launcher/README.md
scripts/                    package_launcher.ps1, snapshot_hashes.py, play_map.ps1
docs/                       DEVLOG.md (история), DESIGN.md (бэклог), specs/stage2.md
tests/                      набор тестов pytest
```

### Локальная настройка

Python >= 3.11 и, для лаунчера, .NET 8 SDK:

```powershell
uv venv
uv pip install -e .[dev]
```

Дополнение `dev` ставит `pytest` и `ruff`; список runtime-зависимостей `dependencies` пуст.

### CLI

Модуль запускается с `PYTHONPATH=src` и через `.venv` репозитория:

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -m bhop_gen all --name bhop_demo --seed 7 --count 12 --preset medium
```

| Команда | Назначение |
| --- | --- |
| `gen` | Записать `.vmap` (и файл превью) и проверить траекторию валидатором. |
| `compile` | Скомпилировать готовый `<name>.vmap` из папки карт аддона. |
| `all` | `gen` + `compile`, затем публикация VPK в `game\csgo\maps`. |
| `lab` | Собрать тестовую карту `trigger_push`. |

| Флаг | Значение |
| --- | --- |
| `--name` | Имя карты; шаблон в CLI `^[a-z][a-z0-9_]{0,63}$` (лаунчер разрешает до 32 символов). |
| `--seed` | Seed генератора траектории (по умолчанию `0`). |
| `--count` | Число платформ (по умолчанию `24`; лаунчер разрешает 4-200). |
| `--preset easy\|medium\|hard` | Пресет сложности (по умолчанию `medium`). |
| `--ramp-every` | Одна surf-рампа на N сегментов; `0` отключает рампы (по умолчанию значение пресета). |
| `--waves off\|push\|ramp` | Ярусные волны: выключены или тип подъёма (по умолчанию значение пресета, `push`). |
| `--ascent-height` | Высота push-подъёма в юнитах (по умолчанию значение пресета). |
| `--secrets on\|off` | Скрытые боковые платформы (по умолчанию `on`). |
| `--theme` | Ключ темы или `random` (по умолчанию `hazard_industrial`). |
| `--time day\|night` | Время суток (по умолчанию `day`). |
| `--no-cvars` | Не вшивать цепочку cvar (`logic_auto` + `point_servercommand`). |
| `--no-validate` | Пропустить валидатор досягаемости (также `BHOP_SKIP_REACHABILITY=1`). |
| `--out` | Путь выходного `.vmap` (`gen`/`all`; по умолчанию папка карт аддона). |
| `--cs2-root` | Папка установки CS2 (`compile`/`all`/`lab`; по умолчанию стандартный путь Steam). |

`gen` и `all` без `--out` пишут в `content\csgo_addons\bhop_ai\maps`. `all` публикует VPK в
`game\csgo\maps`; `compile` сам по себе оставляет его в `game\csgo_addons\bhop_ai\maps`, и лаунчер
копирует VPK в `game\csgo\maps` при запуске карты.

### Тесты и линтеры

```powershell
.\.venv\Scripts\pytest.exe -q --tb=short -p no:cacheprovider
.\.venv\Scripts\python.exe -m ruff check src tests
dotnet build launcher\BhopLauncher.sln --nologo -v q
dotnet test launcher\BhopLauncher.sln --nologo -v q
```

В Python-наборе 497 тестов, идёт около 8 минут; в наборе лаунчера 120 xUnit-тестов. Для рефакторингов
без изменения поведения `.\.venv\Scripts\python.exe scripts\snapshot_hashes.py` сравнивает хеши
замаскированных `.vmap` для 10 seed'ов x 3 пресета с закоммиченным снимком.

### Сборка автономной поставки

```powershell
pwsh -NoProfile -File scripts\package_launcher.ps1
pwsh -NoProfile -File scripts\package_launcher.ps1 -SelfContained
```

По умолчанию сборка framework-dependent (нужен .NET 8 Runtime); с `-SelfContained` получается
однофайловый exe со встроенным рантаймом (~177 МБ на диске, ~76 МБ в архиве). Оба варианта пишут в
`launcher\dist\`, куда входят закреплённый встраиваемый Python 3.12.10 и копия `src\bhop_gen`.
Перед упаковкой закройте запущенный лаунчер (он держит файлы в `dist`). Запускайте через `pwsh`:
стандартный `powershell.exe` может блокироваться политикой выполнения.

### Соглашения

- Conventional Commits; один коммит на одно логическое изменение.
- Комментарии в коде и документация на английском; интерфейс лаунчера на русском.
- Python-файлы стремимся держать меньше 350 строк (жёсткий предел 450); функции — с одной ответственностью.
- Готово значит, что `ruff`, `pytest` и `dotnet test` зелёные.
