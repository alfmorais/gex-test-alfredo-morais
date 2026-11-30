-- Corrige colunas JSON gravadas como string dupla-codificada (webhook 0003).
-- Executar uma vez em banco existente, após backup. O diretório sql/ só é
-- aplicado automaticamente em volumes MySQL vazios.

UPDATE raw_payloads
SET body = CAST(JSON_UNQUOTE(body) AS JSON)
WHERE JSON_TYPE(body) = 'STRING';

UPDATE raw_payloads
SET headers = CAST(JSON_UNQUOTE(headers) AS JSON)
WHERE JSON_TYPE(headers) = 'STRING';

UPDATE raw_payloads
SET raw_payload = CAST(JSON_UNQUOTE(raw_payload) AS JSON)
WHERE JSON_TYPE(raw_payload) = 'STRING';

UPDATE raw_payloads
SET decrypted_body = CAST(JSON_UNQUOTE(decrypted_body) AS JSON)
WHERE JSON_TYPE(decrypted_body) = 'STRING';

UPDATE raw_payloads
SET decrypted_body = NULL
WHERE decrypted_body = CAST('{}' AS JSON);
