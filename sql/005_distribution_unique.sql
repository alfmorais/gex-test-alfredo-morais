-- Task 0025: garante no máximo uma linha por (order_id, channel).
-- Executar uma vez em banco existente, após backup. O diretório sql/ só é
-- aplicado automaticamente em volumes MySQL vazios.

-- 1) Diagnóstico (deve retornar linhas apenas se houver duplicatas)
SELECT order_id, channel, COUNT(*) AS total
FROM distribution_status
GROUP BY order_id, channel
HAVING COUNT(*) > 1;

-- 2) Remover duplicatas mantendo a linha mais antiga (menor id)
-- Antes de executar em produção, exporte as duplicatas para análise:
--   SELECT ds.* FROM distribution_status ds
--   JOIN (
--       SELECT order_id, channel, MIN(id) AS keep_id
--       FROM distribution_status
--       GROUP BY order_id, channel
--       HAVING COUNT(*) > 1
--   ) dup
--     ON dup.order_id = ds.order_id
--    AND dup.channel = ds.channel
--    AND ds.id <> dup.keep_id;
DELETE ds FROM distribution_status ds
JOIN distribution_status keep
  ON keep.order_id = ds.order_id
 AND keep.channel = ds.channel
 AND keep.id < ds.id;

-- 3) Constraint de unicidade
ALTER TABLE distribution_status
  ADD CONSTRAINT uk_distribution_order_channel UNIQUE (order_id, channel);
