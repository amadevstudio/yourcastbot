#!/bin/bash
set -euo pipefail
#
# Yandex.Disk backup script v1.0 by Sergey Lukonin (neblog.info) https://neblog.info/skript-bekapa-na-yandeks-disk
#
# Modified
#
# # # # # # # # # # НАСТРОЙКИ БЕКАПА MYSQL # # # # # # # # # #

# # Сервер БД
# MYSQL_SERVER=mysql.some-server.ru

# # Юзер, под которым будем делать бекап доступных баз, руту mysql обычно доступны все БД, отдельному пользователю обычно доступна БД конкретного проекта
# MYSQL_USER=some-user

# # Пароль пользователя базы данных (Пароль от рута сервера и от рута mysql разные не путайте)
# MYSQL_PASSWORD=some-password

# # # # # # # # # # ОБЩИЕ НАСТРОЙКИ # # # # # # # # # #

# Название проекта, используется в логах и именах архивов
PROJECT='YourcastBot'

# Максимальное количество хранимых на Яндекс.Диске бекапов (0 - хранить все бекапы):
MAX_BACKUPS='14'

# Дата, используется в именах архивов
DATE=`date '+%Y-%m-%d'`

# Work dir is the only positional arg (token comes from the environment so
# it does not show up in `ps`).
HOME_DIR="${1:?work dir required}"
BACKUP_DIR="$HOME_DIR/backup"
umask 077  # the archives hold the whole database: readable by their owner only
DIRS="db"

# Yandex.Disk токен (как получить - см. на neblog.info)
TOKEN="${YANDEX_DISK_BACKUP_TOKEN:-}"
export TOKEN
export YANDEX_DISK_BACKUP_TOKEN="$TOKEN"

# Имя лог-файла, хранится в директории, указанной в $BACKUP_DIR
LOGFILE='backup.log'
# it keeps its last 512 KB: a few lines a night made it grow for good
if [ -f "$BACKUP_DIR/$LOGFILE" ] && [ "$(stat -c %s "$BACKUP_DIR/$LOGFILE")" -gt 1048576 ]; then
    tail -c 524288 "$BACKUP_DIR/$LOGFILE" > "$BACKUP_DIR/$LOGFILE.tmp" && mv "$BACKUP_DIR/$LOGFILE.tmp" "$BACKUP_DIR/$LOGFILE"
fi

# E-mail для отправки результата выполнения скрипта. Оставьте пустым, если отправлять результаты не требуется.
# sendLog="$2"
sendLog=""

# Отправлять только ошибки (true). Укажите false, если нужно отправлять логи при любом результате выполнения скрипта.
sendLogErrorsOnly='false'

# # # # # # # # # # КОНЕЦ НАСТРОЕК # # # # # # # # # # # # # 
# # # # # # # # ДАЛЬШЕ НИЧЕГО НЕ МЕНЯЕМ! # # # # # # # # # #

if [ -z "$TOKEN" ]; then
    echo "YANDEX_DISK_BACKUP_TOKEN is empty" >&2
    exit 1
fi

mkdir -p "$BACKUP_DIR"
exec 9>"$BACKUP_DIR/backup.lock"
if ! flock -n 9; then
    echo "Backup already running" >&2
    exit 0
fi

function mailing()
{
    if [ ! $sendLog = '' ];then
        if [ "$sendLogErrorsOnly" == true ];
        then
            if echo "$1" | grep -q 'error'
            then   
                echo "$2" | mail -s "$1" $sendLog > /dev/null
            fi
        else
            echo "$2" | mail -s "$1" $sendLog > /dev/null
        fi
    fi
}

function logger()
{
    echo "["`date "+%Y-%m-%d %H:%M:%S"`"] File $BACKUP_DIR: $1" >> $BACKUP_DIR/$LOGFILE
}

function parseJson()
{
    local output=""
    regex="(\"$1\":[\"]?)([^\",\}]+)([\"]?)"
    if [[ $2 =~ $regex ]]; then output=${BASH_REMATCH[2]}; fi
    printf '%s\n' "$output"
}

function checkError()
{
    parseJson 'error' "$1"
}

# The token goes to curl as its config on stdin: an argument is in /proc/<pid>/cmdline for the whole upload.
function authConfig()
{
    printf 'header = "Authorization: OAuth %s"\n' "$TOKEN"
}

function getUploadUrl()
{
    json_out=$(authConfig | curl -s -K - \
        "https://cloud-api.yandex.net:443/v1/disk/resources/upload/?path=app:/${backupName}&overwrite=true")
    json_error=$(checkError "$json_out")
    if [[ $json_error != '' ]];
    then
        logger "$PROJECT - Yandex.Disk error: $json_error"
        mailing "$PROJECT - Yandex.Disk backup error" "ERROR copy file $FILENAME. Yandex.Disk error: $json_error"
        echo ''
    else
        parseJson 'href' "$json_out"
    fi
}

function uploadFile
{
    local json_out
    local uploadUrl
    local http_code
    uploadUrl=$(getUploadUrl | tr -d '\r')
    if [[ $uploadUrl != '' ]];
    then
        json_out=$(mktemp)
        curl_exit=0
        http_code=$(authConfig | curl -sS -K - -o "$json_out" -w "%{http_code}" \
            --connect-timeout 30 --max-time 3600 \
            -T "$1" -- "$uploadUrl") || curl_exit=$?
        if [[ "$curl_exit" -ne 0 || ( "$http_code" != 201 && "$http_code" != 200 ) ]];
        then
            logger "$PROJECT - Yandex.Disk upload curl=$curl_exit HTTP $http_code $(tr '\n' ' ' < "$json_out")"
            mailing "$PROJECT - Yandex.Disk backup error" "ERROR copy file $FILENAME. curl=$curl_exit HTTP $http_code"
            rm -f "$json_out"
            return 1
        else
            logger "$PROJECT - Copying file to Yandex.Disk success"
            mailing "$PROJECT - Yandex.Disk backup success" "SUCCESS copy file $FILENAME"
            rm -f "$json_out"
            return 0
        fi
    else
        echo 'Some errors occured. Check log file for detail'
        return 1
    fi
}

function backups_list() {
    # Unique names from the JSON API. The old grep on flattened JSON matched
    # each file twice, so "/ 2" looked like a mysql+files pair count.
    python3 - <<'PY'
import json, os, urllib.request
tok = os.environ.get("YANDEX_DISK_BACKUP_TOKEN") or os.environ.get("TOKEN", "")
req = urllib.request.Request(
    "https://cloud-api.yandex.net/v1/disk/resources?path=app:/&sort=created&limit=100",
    headers={"Authorization": "OAuth " + tok},
)
with urllib.request.urlopen(req, timeout=30) as r:
    data = json.loads(r.read().decode())
for it in (data.get("_embedded") or {}).get("items") or []:
    name = it.get("name") or ""
    if name.endswith(".tar.gz"):
        print(name)
PY
}

function backups_count() {
    backups_list | wc -l
}

function remove_old_backups() {
    local files
    local count
    local old_bkps
    local name
    mapfile -t files < <(backups_list)
    count=${#files[@]}
    old_bkps=$((count - MAX_BACKUPS))
    if [ "$old_bkps" -gt 0 ]; then
        logger "Удаляем старые бекапы с Яндекс.Диска ($old_bkps of $count)"
        for name in "${files[@]:0:old_bkps}"; do
            if [ -z "$name" ] || [ "$name" = "$backupName" ]; then
                logger "Skip deleting empty or just-uploaded name: '$name'"
                continue
            fi
            authConfig | curl -X DELETE -s -K - \
                "https://cloud-api.yandex.net:443/v1/disk/resources?path=app:/${name}&permanently=true"
        done
    fi
}

if [ "${FORCE_BACKUP:-}" != 1 ] && [ -f "$BACKUP_DIR/last_success" ] \
    && [ "$(cat "$BACKUP_DIR/last_success")" = "$DATE" ]; then
    logger "--- $PROJECT SKIP BACKUP $DATE (already succeeded today) ---"
    exit 0
fi

logger "--- $PROJECT START BACKUP $DATE ---"
# logger "Выгружаем дампы баз"
# mkdir $BACKUP_DIR/$DATE
# for i in `mysql -h $MYSQL_SERVER -u $MYSQL_USER -p$MYSQL_PASSWORD -e'show databases;' | grep -v information_schema | grep -v Database`;
#     do mysqldump -h $MYSQL_SERVER -u $MYSQL_USER -p$MYSQL_PASSWORD $i > $BACKUP_DIR/$DATE/$i.sql;
# done

# logger "Создаем архив mysql $BACKUP_DIR/$DATE-mysql-$PROJECT.tar.gz"
# tar -czf $BACKUP_DIR/$DATE-mysql-$PROJECT.tar.gz $BACKUP_DIR/$DATE
# rm -rf $BACKUP_DIR/$DATE

# The bot writes while we run and the db is in WAL mode: tar over the live
# files can pair a main file with a -wal from another moment. Archive
# copies made by SQLite's backup API, checked by integrity_check.
STAGE_DIR="$BACKUP_DIR/stage"
rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/$DIRS"
for src in "$HOME_DIR/$DIRS"/*.db; do
    if ! snap_out=$(python3 "$HOME_DIR/scripts/db_snapshot.py" "$src" "$STAGE_DIR/$DIRS/$(basename "$src")" 2>&1); then
        logger "$PROJECT - snapshot error: $snap_out"
        rm -rf "$STAGE_DIR"
        exit 1
    fi
    logger "Копия базы: $snap_out"
done

logger "Создаем архив баз $BACKUP_DIR/$DATE-files-$PROJECT.tar.gz"
find "$BACKUP_DIR" -type f -name "*.gz" -delete
tar_status=0
tar -czf "$BACKUP_DIR/$DATE-files-$PROJECT.tar.gz" -C "$STAGE_DIR" "$DIRS" || tar_status=$?
rm -rf "$STAGE_DIR"
if [ $tar_status -ne 0 ]; then
    logger "$PROJECT - tar error: exit $tar_status"
    exit 1
fi

# FILENAME=$DATE-mysql-$PROJECT.tar.gz
# logger "Выгружаем на Яндекс.Диск архив mysql $BACKUP_DIR/$DATE-mysql-$PROJECT.tar.gz"
# backupName=$DATE-mysql-$PROJECT.tar.gz
# uploadFile $BACKUP_DIR/$DATE-mysql-$PROJECT.tar.gz

FILENAME=$DATE-files-$PROJECT.tar.gz
logger "Выгружаем на Яндекс.Диск архив с файлами $BACKUP_DIR/$DATE-files-$PROJECT.tar.gz"
backupName=$DATE-files-$PROJECT.tar.gz
upload_status=0
uploadFile "$BACKUP_DIR/$DATE-files-$PROJECT.tar.gz" || upload_status=$?

if [ $upload_status -eq 0 ]; then
    logger "Удаляем локальный архив после успешной заливки"
    rm -f "$BACKUP_DIR/$FILENAME"
    echo "$DATE" > "$BACKUP_DIR/last_success"
    if [ $MAX_BACKUPS -gt 0 ]; then
        remove_old_backups
    fi
else
    logger "Локальный архив оставлен после ошибки: $BACKUP_DIR/$FILENAME"
fi

logger "Завершение скрипта бекапа"
exit $upload_status
