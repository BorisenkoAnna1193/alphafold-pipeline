# alphafold-pipeline

Веб-приложение на Flask для выборочной загрузки предсказанных структур белков из [AlphaFold DB](https://alphafold.ebi.ac.uk/).
Белки ищутся в [UniProt](https://www.uniprot.org/) по гену, названию, организму или ключевому слову.
Найденные файлы моделей сохраняются в объектное хранилище MinIO и проходят слои **raw → bronze → silver → gold**.

## Как это работает

```
форма ──► поиск в UniProt ──► AlphaFold API ──► MinIO: raw ──► bronze (parquet) ──► silver ──► gold
                                                    │
                                                    └─ SQLite: журнал загрузок
```

1. Из фильтра в форме строится запрос к UniProt (`database:alphafolddb AND ...`). Берутся первые 50 найденных белков.
2. Для каждого белка запрашивается AlphaFold API. Ответ API и выбранные файлы сохраняются в бакет `raw`.
3. Каждая попытка скачивания записывается в SQLite (`data/downloads/downloads.db`). При повторном запуске уже скачанные файлы и ответы 404 пропускаются.
4. Кнопка «Перенести в бронзу» переводит JSON-ответы API в parquet и составляет опись файлов. Результат попадает в бакет `bronze`.

Запросы к UniProt и AlphaFold повторяются при ошибках 429 и 5xx. Частота запросов к каждому хосту ограничена.

### Что лежит в бакетах

| Бакет | Ключ | Содержимое |
|---|---|---|
| `raw` | `alphafold/api/{UniProt ID}/{sha256}.json` | ответ AlphaFold API без изменений |
| `raw` | `alphafold/files/{entryId}/{имя файла}` | файлы модели: cif, pdb, PAE-картинка, AlphaMissense |
| `raw` | `metadata/{sha256}.tsv` | результаты поиска в UniProt |
| `bronze` | `alphafold/proteins/{UniProt ID}/{sha256}.parquet` | ответ API в parquet и колонки `source_key`, `loaded_at` |
| `bronze` | `metadata.parquet` | опись файлов из `raw` |

В имени файла стоит хэш содержимого. Неизменившийся ответ повторно не сохраняется.

## Требования

- Python 3.11 или новее (проект разрабатывается на 3.14)
- Docker, чтобы запустить MinIO

## Запуск

**1. Склонировать репозиторий и установить зависимости**

```bash
git clone https://github.com/BorisenkoAnna1193/alphafold-pipeline.git
cd alphafold-pipeline
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**2. Создать файл `.env` в корне проекта**

```
MINIO_ROOT_USER=ваш_логин
MINIO_ROOT_PASSWORD=ваш_пароль
```

MinIO требует пароль не короче 8 символов. Файл `.env` в git не попадает.

Необязательные переменные:

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `MINIO_ENDPOINT` | `http://localhost:9000` | адрес MinIO |
| `MINIO_RAW_BUCKET` | `raw` | бакет для сырых данных |
| `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY` | значения `MINIO_ROOT_*` | ключи отдельного пользователя MinIO вместо root |

**3. Запустить MinIO**

```bash
docker compose up -d
```

Веб-консоль MinIO откроется на http://localhost:9001, логин и пароль берутся из `.env`.
Данные хранятся в Docker volume `minio-data` и не пропадают после перезапуска контейнера.

**4. Запустить приложение**

```bash
python app.py
```

Приложение откроется на http://127.0.0.1:5002.

## Как пользоваться

1. На вкладке «Скачивание» выберите фильтр, введите значение и тип файла, затем нажмите «Скачать». Например: фильтр «Ген», значение `TP53`, тип `cif`.
   - Организм задаётся NCBI Taxonomy ID (`9606`) или латинским названием (`Homo sapiens`).
   - Ключевое слово задаётся кодом `KW-0001` или названием.
   - Готовые ID есть на вкладке «Справочники для фильтрации».
2. Ход загрузки выводится в терминал. Скачанные файлы видны в консоли MinIO, в бакете `raw`.
3. Нажмите «Перенести в бронзу», чтобы собрать parquet-файлы в бакете `bronze`.

Журнал загрузок можно посмотреть так:

```bash
sqlite3 data/downloads/downloads.db \
  "SELECT status, COUNT(*) FROM downloads_current_state GROUP BY status;"
```

`downloads_history` хранит все попытки. `downloads_current_state` — представление (VIEW) с последней попыткой по каждому файлу.

## Структура проекта

```
app.py                      Flask: форма, построение запроса к UniProt, запуск загрузки
docker-compose.yml          MinIO
protein_api/
  config.py                 пути и настройки MinIO из .env
  downloader_to_raw.py      поиск в UniProt, запросы к AlphaFold API, базовый загрузчик
  minio_downloader_to_raw.py  загрузчик, который пишет в бакет raw
  loader_raw_to_bronze.py   raw → bronze (parquet)
  loader_bronze_to_silver.py  bronze → silver (в работе)
  loader_silver_to_golden.py  silver → gold (в работе)
  s3_service.py             обёртка над boto3 для одного бакета
  tracker.py                журнал загрузок в SQLite (Flask-SQLAlchemy)
  rate_limiter.py           ограничение частоты запросов
templates/                  HTML-шаблоны
uniprot_dicts/              справочники организмов и ключевых слов для вкладки «Справочники»
notebooks/                  исследование UniProt API
data/                       локальные данные и база журнала (в git не попадают)
```

## Статус

- Готово: поиск в UniProt, загрузка в `raw`, журнал загрузок, перенос в `bronze`.
- В работе: слои `silver` и `gold`.
- За один запрос скачивается не больше 50 белков (`LIMIT` в `protein_api/downloader_to_raw.py`).
