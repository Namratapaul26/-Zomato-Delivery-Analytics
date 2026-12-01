SELECT COUNT(*) FROM orders;
-- TOTAL REVENUE
SELECT
    SUM(order_amount) AS total_revenue
FROM orders;

-- TOTAL ORDERS
SELECT
    COUNT(*) AS total_orders
FROM orders;

-- AVERAGE ORDER VALUE
SELECT
    AVG(order_amount) AS avg_order_value
FROM orders;

--

