-- Task 0033: telefone normalizado e flag de validade.
-- Telefones inválidos são sinalizados em leads.phone_valid; leads.phone
-- permanece NULL para não gravar dado inválido. O consumer distribui
-- normalized_phone (E.164) e phone_valid em dist.*.
ALTER TABLE leads
    ADD COLUMN phone_valid BOOLEAN NULL AFTER phone;
