# Клиент нормализации адресов (Ahunter)

Контракт локального клиента `src/ahunter_client.py`. Реальный HTTP-API Ahunter
подключается, если заданы переменные окружения.

## Переменные окружения

- `AHUNTER_URL` — базовый URL сервиса (без завершающего `/`)
- `AHUNTER_API_KEY` — ключ доступа

Если переменные пустые, используется `StubAddressNormalizer` (локальный regex-парсер).

## Интерфейс

```python
normalize_address(raw: str) -> AddressParts
```

### AddressParts

| Поле | Описание |
|------|----------|
| `raw` | исходная строка |
| `normalized` | нормализованная строка целиком |
| `region` | регион |
| `city` | город / населённый пункт |
| `street` | улица |
| `house` | дом |
| `building` | корпус / строение |
| `room` | помещение / офис / квартира |
| `postal_code` | индекс |
| `source` | `ahunter` или `stub` |

## HTTP (ожидаемый контракт при наличии URL)

- `POST {AHUNTER_URL}/normalize`
- Заголовок: `Authorization: Bearer {AHUNTER_API_KEY}` или `X-API-Key`
- Тело: `{"query": "<адрес>"}`
- Ответ JSON с полями адреса (маппинг в `AhunterClient`)

При ошибке сети/ответа клиент логирует предупреждение и падает обратно на stub
для конкретного адреса (сверка не должна падать целиком).
