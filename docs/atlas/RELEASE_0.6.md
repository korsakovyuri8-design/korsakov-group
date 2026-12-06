# Выпуск Atlas 0.6.x: что сделать по шагам

Состояние: код в ветке `ccr-8fb05e5f-zaxjly`, CI зелёный. На рабочем сервере и на телефоне
ничего из сделанного после 0.4.1 не запускалось. Этот документ — порядок действий для издателя.

## 1. Сервер

1. Развернуть backend из этой ветки тем же способом, каким разворачивался 0.4.1
   (`scripts/ops/atlas-041-guarded-cutover.py` и связанные скрипты; откат — `atlas-backend-cutover-rollback.py`).
2. Установить зависимости заново: в `hotelbot/requirements.txt` добавлены Pillow, pypdfium2 и ограничение `opentelemetry-api<1.46`.
3. Для фото и сканов установить Tesseract: `apt-get install tesseract-ocr tesseract-ocr-eng tesseract-ocr-rus`.
4. Опубликовать маршрут nginx для фото:
   `python3 scripts/ops/atlas-publish-native-api-routes.py --check`, затем `--apply`.
5. Проверить базовый сценарий прежним скриптом `scripts/ops/atlas-live-api-smoke.py`.
6. Проверить новые адреса: `python3 scripts/ops/atlas-features-smoke.py`.
   Скрипт создаёт вымышленную поездку-пример, проверяет адреса и удаляет её. Строки ответа:
   - `OK` — адрес работает;
   - `OFF` — адрес работает, но функция выключена на сервере (это нормально для статуса рейса и ИИ);
   - `MISSING` — ответил nginx или старая версия: адрес нужно опубликовать в nginx по образцу `/demo/trip`;
   - `FAIL` — неожиданный ответ, пришлите вывод.

Новые адреса по сравнению с 0.4.1: `/demo/import/image`, `/demo/capabilities`, `/demo/flight-status`, `/demo/item/remove`.
Пропускает ли существующая конфигурация nginx последние три, из репозитория не видно — это и проверяет шаг 6.

Необязательные функции (по умолчанию выключены, образец переменных — `deploy/atlas.env.example`):
- чтение незнакомых документов с ИИ — `docs/atlas/ASSIST_AND_OCR.md`;
- живой статус рейса — `docs/atlas/FLIGHT_STATUS.md` (адаптер не проверен на живом сервисе).

## 2. Приложение

1. Собрать подписанный AAB из `atlas-android-native` (версия и versionCode — в `app/build.gradle`).
2. Пройти `docs/atlas/DEVICE_CHECKLIST.md` на телефоне до загрузки в Play.
3. Загрузить в закрытый тест. В Play Console:
   - подтвердить разрешение на уведомления (`POST_NOTIFICATIONS`) и `RECEIVE_BOOT_COMPLETED`;
   - обновить форму Data safety по `docs/google-play/data-safety-inventory.md`;
   - текст «Что нового» — `docs/google-play/release-notes-0.6.md`.
4. Утвердить и опубликовать политику конфиденциальности: черновик в `atlas-frontend/src/lib/privacy/copy.ts`
   уже описывает фото, ИИ по согласию, напоминания, передачу в другие приложения и статус рейса.

## 3. После выпуска

- В приложении: «Настройки» → «Что умеет сервер сейчас» показывает, включены ли фото, ИИ и статус рейса.
- Тестерам отправить дополнение из `docs/atlas/TESTER_BRIEF_2026-12-04.md` (раздел про 0.6).
