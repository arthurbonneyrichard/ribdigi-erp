-- Read-only assessment for the single-store package restructure.
-- SELECT statements only. Run on every database (main, and each desk database if
-- DESK_DATABASE_URLS is set). See docs/SUBSCRIPTION_PACKAGES_PROPOSAL_2026-12.md.

-- 1. Companies by package, industry and status
SELECT package_code, industry, status, COUNT(*) AS companies
FROM tenants
GROUP BY package_code, industry, status
ORDER BY package_code, industry, status;

-- 2. Companies with more than one active store, or an allowance above one.
--    effective_allowance: the override if set, else today's catalogue (pro 5, enterprise 10, else 1).
SELECT t.slug, t.industry, t.package_code, t.status, t.max_stores_override,
       COALESCE(t.max_stores_override,
                CASE t.package_code WHEN 'professional' THEN 5 WHEN 'enterprise' THEN 10 ELSE 1 END)
         AS effective_allowance,
       (SELECT COUNT(*) FROM stores s WHERE s.tenant_id = t.id AND s.is_active) AS active_stores
FROM tenants t
WHERE (SELECT COUNT(*) FROM stores s WHERE s.tenant_id = t.id AND s.is_active) > 1
   OR COALESCE(t.max_stores_override,
               CASE t.package_code WHEN 'professional' THEN 5 WHEN 'enterprise' THEN 10 ELSE 1 END) > 1
ORDER BY active_stores DESC, t.slug;

-- 3. Companies already using a feature that the proposed matrix moves up a package
SELECT u.feature, t.package_code, t.industry, COUNT(DISTINCT t.id) AS companies
FROM (
  SELECT 'online_store' AS feature, tenant_id FROM ecommerce_storefronts WHERE is_enabled
  UNION ALL SELECT 'booking_link', tenant_id FROM restaurant_booking_links
  UNION ALL SELECT 'digital_menu', tenant_id FROM restaurant_menu_settings WHERE is_published
  UNION ALL SELECT 'api_keys', tenant_id FROM api_keys WHERE revoked_at IS NULL
  UNION ALL SELECT 'webhooks', tenant_id FROM webhook_endpoints WHERE is_active
  UNION ALL SELECT 'report_schedules', tenant_id FROM report_schedules WHERE enabled
  UNION ALL SELECT 'automation', tenant_id FROM automation_rules WHERE is_active
  UNION ALL SELECT 'crm', tenant_id FROM crm_leads
  UNION ALL SELECT 'coupons', tenant_id FROM sales_coupons WHERE is_active
  UNION ALL SELECT 'gift_cards', tenant_id FROM gift_cards
  UNION ALL SELECT 'layaway', tenant_id FROM pos_layaways
  UNION ALL SELECT 'serials', tenant_id FROM product_serials
  UNION ALL SELECT 'bins', tenant_id FROM warehouse_bins WHERE is_active
  UNION ALL SELECT 'cost_centres', tenant_id FROM cost_centres WHERE is_active
  UNION ALL SELECT 'price_tiers', tenant_id FROM product_price_tiers
  UNION ALL SELECT 'extra_warehouses', tenant_id FROM warehouses WHERE is_active GROUP BY tenant_id HAVING COUNT(*) > 1
  UNION ALL SELECT 'stock_transfers', tenant_id FROM stock_transfers
  UNION ALL SELECT 'bank_reconciliation', tenant_id FROM bank_statements
  UNION ALL SELECT 'cheques', tenant_id FROM cheques
  UNION ALL SELECT 'budgets', tenant_id FROM account_budgets
  UNION ALL SELECT 'custom_roles', tenant_id FROM custom_roles WHERE is_active
  UNION ALL SELECT 'payroll', tenant_id FROM hrm_payroll_runs
  UNION ALL SELECT 'ai_report_templates', tenant_id FROM ai_report_templates
  UNION ALL SELECT 'scheduled_backup', tenant_id FROM backup_settings WHERE enabled
) u
JOIN tenants t ON t.id = u.tenant_id
GROUP BY u.feature, t.package_code, t.industry
ORDER BY u.feature, t.package_code, t.industry;

-- 4. Restaurants with online ordering switched on (stored in tenant JSON)
SELECT slug, package_code
FROM tenants
WHERE CAST(document_numbering AS TEXT) LIKE '%"restaurant_online_orders": true%'
   OR CAST(document_numbering AS TEXT) LIKE '%"restaurant_online_orders":true%';

-- 5. Companies with a custom module list (these do not follow package defaults)
SELECT slug, industry, package_code, enabled_modules
FROM tenants
WHERE enabled_modules IS NOT NULL AND CAST(enabled_modules AS TEXT) NOT IN ('null', '[]');

-- 6. What each company is billed, so no agreed amount changes by accident
SELECT t.slug, t.package_code, p.code AS plan_code, p.interval, p.amount AS plan_amount,
       p.currency AS plan_currency, a.price_override_amount, a.price_override_currency,
       a.consent_amount, a.consent_currency, a.auto_renew, a.billing_status,
       t.currency AS company_currency, t.subscription_ends_at
FROM tenants t
LEFT JOIN tenant_billing_accounts a ON a.tenant_id = t.id
LEFT JOIN platform_billing_plans p ON p.id = a.plan_id
ORDER BY t.slug;

-- 7. The live price catalogue (may differ from the seed prices in code)
SELECT code, package_code, industry, interval, amount, currency, is_active
FROM platform_billing_plans
ORDER BY industry, package_code, interval, currency;
