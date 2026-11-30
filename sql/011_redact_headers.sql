UPDATE raw_payloads
SET headers = JSON_REMOVE(headers, '$.authorization', '$.cookie', '$.x-api-key',
                          '$.x-forwarded-for', '$.x-real-ip', '$.x-signature')
WHERE JSON_CONTAINS_PATH(headers, 'one', '$.authorization', '$.cookie', '$.x-api-key',
                         '$.x-forwarded-for', '$.x-real-ip', '$.x-signature');
