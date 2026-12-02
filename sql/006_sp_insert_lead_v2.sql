-- Task 0031: SP v2 com handler de rollback, upsert idempotente e
-- is_new_event. A procedure 002 permanece como histórico.
DROP PROCEDURE IF EXISTS sp_insert_lead;

DELIMITER $$

CREATE PROCEDURE sp_insert_lead (
    IN p_name VARCHAR(255),
    IN p_email VARCHAR(255),
    IN p_phone VARCHAR(50),
    IN p_phone_valid BOOLEAN,
    IN p_gateway VARCHAR(100),
    IN p_transaction_id VARCHAR(255),
    IN p_product_name VARCHAR(255),
    IN p_amount DECIMAL(10,2),
    IN p_event VARCHAR(100),
    IN p_correlation_id VARCHAR(255),
    IN p_gateway_transaction_time DATETIME,
    IN p_lag_seconds INT
)
BEGIN
    DECLARE v_lead_id BIGINT;
    DECLARE v_order_id BIGINT;
    DECLARE v_is_new_event TINYINT DEFAULT 0;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    START TRANSACTION;

    INSERT INTO leads (name, email, phone, phone_valid)
    VALUES (p_name, p_email, p_phone, p_phone_valid)
    ON DUPLICATE KEY UPDATE id = LAST_INSERT_ID(id);
    SET v_lead_id = LAST_INSERT_ID();

    INSERT INTO orders (lead_id, gateway, transaction_id, product_name, amount)
    VALUES (v_lead_id, p_gateway, p_transaction_id, p_product_name, p_amount)
    ON DUPLICATE KEY UPDATE id = LAST_INSERT_ID(id);
    SET v_order_id = LAST_INSERT_ID();

    INSERT INTO lead_events (order_id, correlation_id, event, gateway_transaction_time, persisted_at, lag_seconds)
    VALUES (v_order_id, p_correlation_id, p_event, p_gateway_transaction_time, NOW(), p_lag_seconds)
    ON DUPLICATE KEY UPDATE id = id;
    SET v_is_new_event = (ROW_COUNT() = 1);

    COMMIT;

    SELECT v_lead_id AS lead_id, v_order_id AS order_id, v_is_new_event AS is_new_event;
END $$

DELIMITER ;
