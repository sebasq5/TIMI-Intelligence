-- Independent read-only oracle for the owner's local audit. Inclusive dates.
WITH doc AS (
 SELECT m.* FROM statement_movements m
 JOIN bank_statements b ON b.owner_id=m.owner_id AND b.gmail_msg_id=m.statement_msg_id
 WHERE b.equation_verified=1 AND m.owner_id=:owner
), mail AS (
 SELECT g.*, EXISTS(
   SELECT 1 FROM reconciliation_links l JOIN doc d ON d.id=l.statement_movement_id
    WHERE l.owner_id=g.owner_id AND l.gmail_tx_id=g.id AND l.match_level='VERIFIED_REF_AMOUNT'
 ) AS exact_match, EXISTS(
   SELECT 1 FROM reconciliation_links l JOIN doc d ON d.id=l.statement_movement_id
    WHERE l.owner_id=g.owner_id AND l.gmail_tx_id=g.id
 ) AS linked, EXISTS(
   SELECT 1 FROM doc d WHERE d.entity=g.entity AND abs(d.signed_cents)=g.amount_cents
    AND (d.signed_cents>0)=(g.tx_type='INCOME')
    AND ABS(julianday(d.tx_date)-julianday(g.tx_date))<=1
 ) AS possible
 FROM imported_transactions g WHERE g.owner_id=:owner
 AND g.verification_status IN ('CONFIRMED','PENDING_REVIEW','DUPLICATE_CANDIDATE')
 AND g.tx_type IN ('INCOME','EXPENSE') AND g.amount_cents IS NOT NULL
), ledger AS (
 SELECT 'pdf:'||id AS k,tx_date,signed_cents AS cents,'Sin clasificar' AS cat,0 AS provisional,description AS merchant
 FROM doc WHERE is_internal_transfer=0 AND signed_cents<>0
 UNION ALL
 SELECT 'gmail:'||id,tx_date,IIF(tx_type='INCOME',amount_cents,-amount_cents),
 CASE lower(coalesce(category,'')) WHEN '' THEN 'Sin clasificar' WHEN 'sin_clasificar' THEN 'Sin clasificar'
 WHEN 'alimentacion' THEN 'Alimentación' ELSE upper(substr(category,1,1))||substr(category,2) END,
 (verification_status<>'CONFIRMED' OR linked OR possible),merchant
 FROM mail WHERE NOT exact_match
)
SELECT * FROM ledger WHERE date(tx_date)=tx_date AND tx_date BETWEEN :start AND :end
