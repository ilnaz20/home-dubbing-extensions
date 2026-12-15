# Home Dubbing (Safari & Chrome Extensions + Backend)

Полный проект системы синхронного закадрового перевода видео в браузере: расширения для Safari (Xcode-проект) и Chrome, а также серверная часть распознавания речи, перевода и синтеза.

## Структура репозитория

- `Safari/` — Xcode-проект (`Home Dubbing.xcodeproj`) с macOS/Safari Web Extension (`SafariWebExtensionHandler.swift` + ресурсы расширения в `Safari/Home Dubbing Extension/Resources/`)
- `Chrome/` — расширение для Chromium/Chrome (`manifest.json`, `popup.html`, `popup.js`, `player.js`)
- `server/` — Python-бэкенд (`home-dubbing.service`, слушает `127.0.0.1:18765` за Nginx):
  - `api.py` — HTTP API приёма заданий, авторизации по Bearer-токену (`DUB_TOKEN`) и выдачи аудиодорожек
  - `engine.py` — движок обработки (распознавание, перевод через SentencePiece/CTranslate2, синтез речи)
  - `requirements.txt`, `demo/`, `deploy/`, `.env.example`.

## Как клиент обращается к серверу

По умолчанию в настройках расширения указан адрес `https://ai.iloveputinnnn.ru/home-dubbing` (Nginx проксирует на `http://127.0.0.1:18765/`):
- Авторизация выполняется по заголовку `Authorization: Bearer <DUB_TOKEN>` (Nginx проверяет её через внутренний `auth_request` на `/api/auth`).
- Клиент отправляет URL/медиа на `/home-dubbing/api/jobs`, получает статус задачи и готовую русскую аудиодорожку, которая синхронизируется с видеоплеером на странице (`player.js`).

## Запуск сервера

```bash
cd server
cp .env.example .env
# Задать DUB_TOKEN длиной >= 24 символов
pip install -r requirements.txt
python api.py
```
